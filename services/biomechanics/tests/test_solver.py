import numpy as np
import pytest
from scipy.optimize import brentq

from fdt_biomechanics import (
    Material, MaterialModel, SolverOptions, build_tet_mesh_from_labels, interpolate_displacement,
    literature_bone, literature_soft_tissue, solve_static,
)
from helpers import box_mesh, face_nodes

E, NU = 1000.0, 0.3


def mat(model="linear", E=E, nu=NU):
    return Material(model, {"young_modulus_kpa": E, "poisson_ratio": nu})


def boundary_dirichlet(mesh, fn):
    return {int(n): fn(mesh.nodes[n]) for n in mesh.boundary_nodes()}


# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("model", ["linear", "neo_hookean", "mooney_rivlin"])
def test_patch_test_affine(model):
    mesh = box_mesh((4, 4, 4), (2.0, 3.0, 4.0))
    rng = np.random.default_rng(1)
    A = 0.03 * rng.standard_normal((3, 3))
    b = np.array([0.1, -0.2, 0.05])
    m = mat(model) if model != "mooney_rivlin" else Material(model, {"c10_kpa": 100.0, "c01_kpa": 50.0, "poisson_ratio": NU})
    dir_ = boundary_dirichlet(mesh, lambda x: A @ x + b)
    res = solve_static(mesh, {1: m}, dir_, SolverOptions(n_load_steps=2))
    assert res.converged and res.n_inverted_after == 0
    exact = mesh.nodes @ A.T + b
    err = np.abs(res.displacement - exact).max()
    print(f"patch[{model}] max err {err:.3e}, iterations {res.iterations}")
    assert err < 1e-8
    interior = np.setdiff1d(np.arange(mesh.n_nodes), mesh.boundary_nodes())
    assert len(interior) > 0


def test_uniaxial_tension_linear():
    L, W = 10.0, 2.0
    mesh = box_mesh((2, 2, 5), (W, W, L))
    eps = 0.01
    d = {}

    def add(nodes, comp, val):
        for n in nodes:
            v = d.setdefault(int(n), np.full(3, np.nan))
            v[comp] = val

    add(face_nodes(mesh, 0, 0.0), 0, 0.0)
    add(face_nodes(mesh, 1, 0.0), 1, 0.0)
    add(face_nodes(mesh, 2, 0.0), 2, 0.0)
    top = face_nodes(mesh, 2, L)
    add(top, 2, eps * L)
    res = solve_static(mesh, {1: mat()}, d, SolverOptions())
    assert res.converged
    u = res.displacement
    uz_err = abs(u[top, 2].mean() - eps * L) / (eps * L)
    lat = u[face_nodes(mesh, 0, W), 0]  # x = W face
    lat_exact = -NU * eps * W
    lat_err = abs(lat.mean() - lat_exact) / abs(lat_exact)
    F_top = res.internal_force[top, 2].sum()
    F_exact = E * eps * W * W
    f_err = abs(F_top - F_exact) / F_exact
    print(f"uniaxial linear: uz err {uz_err:.2e}, lateral err {lat_err:.2e}, force err {f_err:.2e}")
    assert uz_err < 0.01 and lat_err < 0.01 and f_err < 0.01


def test_neo_hookean_uniaxial_stretch_vs_semi_analytic():
    L, W = 10.0, 2.0
    lam_stretch = 1.3
    E_, nu = 800.0, 0.35
    mesh = box_mesh((2, 2, 5), (W, W, L))
    mu = E_ / (2 * (1 + nu))
    lam = 2 * mu * nu / (1 - 2 * nu)

    def p_xx(l):  # first PK lateral stress for stretches (l, l, lam_stretch); free lateral faces -> 0
        J = l * l * lam_stretch
        return mu * l + (lam * np.log(J) - mu) / l

    l_lat = brentq(p_xx, 0.5, 1.0)
    Jx = l_lat**2 * lam_stretch
    P_zz = mu * lam_stretch + (lam * np.log(Jx) - mu) / lam_stretch
    d = {}

    def add(nodes, comp, val):
        for n in nodes:
            d.setdefault(int(n), np.full(3, np.nan))[comp] = val

    add(face_nodes(mesh, 0, 0.0), 0, 0.0)
    add(face_nodes(mesh, 1, 0.0), 1, 0.0)
    add(face_nodes(mesh, 2, 0.0), 2, 0.0)
    top = face_nodes(mesh, 2, L)
    add(top, 2, (lam_stretch - 1) * L)
    res = solve_static(mesh, {1: mat("neo_hookean", E_, nu)}, d, SolverOptions(n_load_steps=3))
    assert res.converged and res.n_inverted_after == 0
    lat = res.displacement[face_nodes(mesh, 0, W), 0].mean()
    l_fe = 1.0 + lat / W
    F_fe = res.internal_force[top, 2].sum()
    F_ref = P_zz * W * W
    e_lat = abs(l_fe - l_lat) / l_lat
    e_F = abs(F_fe - F_ref) / abs(F_ref)
    print(f"NH uniaxial: lateral stretch fe {l_fe:.8f} ref {l_lat:.8f} err {e_lat:.2e}; force err {e_F:.2e}; its {res.iterations}")
    assert e_lat < 0.01 and e_F < 0.01


def _block_problem(n=(4, 4, 4), shear=0.0, comp=0.3):
    mesh = box_mesh(n, (4.0, 4.0, 4.0))
    d = {}
    for nn in face_nodes(mesh, 2, 0.0):
        d[int(nn)] = np.zeros(3)
    for nn in face_nodes(mesh, 2, 4.0):
        d[int(nn)] = np.array([shear, 0.0, -comp * 4.0])
    return mesh, d


def test_newton_converges_quadratically():
    mesh, d = _block_problem(shear=1.0, comp=0.3)
    res = solve_static(mesh, {1: mat("neo_hookean")}, d, SolverOptions(n_load_steps=1, rtol=1e-10))
    h = np.array(res.residual_history)
    print("newton history", h)
    assert res.converged and res.n_inverted_after == 0
    assert h[-1] <= 1e-10
    assert np.all(np.diff(h) < 0), "residual must decrease monotonically"
    # quadratic-like: once below 1e-2 the next residual is at most ~ r^1.5
    k = np.flatnonzero(h < 1e-2)
    assert len(k) >= 2
    for i in k[:-1]:
        assert h[i + 1] <= 10 * h[i] ** 1.5


def test_violent_step_triggers_halving_or_reports_failure():
    mesh = box_mesh((4, 4, 4), (4.0, 4.0, 4.0))
    c = np.array([2.0, 2.0, 2.0])
    ang = np.deg2rad(150.0)  # large twist of the top face about z
    R = np.array([[np.cos(ang), -np.sin(ang), 0], [np.sin(ang), np.cos(ang), 0], [0, 0, 1]])
    d = {int(n): np.zeros(3) for n in face_nodes(mesh, 2, 0.0)}
    for n in face_nodes(mesh, 2, 4.0):
        x = mesh.nodes[n]
        d[int(n)] = (R @ (x - c) + c) - x
    res = solve_static(mesh, {1: mat("neo_hookean")}, d, SolverOptions(n_load_steps=1))
    print("violent: converged", res.converged, "halvings", res.n_step_halvings, "load", res.load_fraction_reached)
    assert res.n_step_halvings > 0  # one giant step cannot be taken directly
    if res.converged:
        assert res.n_inverted_after == 0 and res.min_detJ > 0
        res.raise_if_invalid()
    else:
        assert res.load_fraction_reached < 1.0
        with pytest.raises(RuntimeError):
            res.raise_if_invalid()


def test_impossible_inversion_is_reported_not_hidden():
    # prescribe the top face through the bottom face: no admissible solution
    mesh, d = _block_problem(comp=1.6)
    res = solve_static(mesh, {1: mat("neo_hookean")}, d, SolverOptions(n_load_steps=2, max_halvings=3))
    assert not res.converged
    assert not res.valid
    with pytest.raises(RuntimeError):
        res.raise_if_invalid()
    assert any("did not converge" in w for w in res.warnings)


def test_linear_solver_inverted_elements_reported():
    mesh, d = _block_problem(comp=1.6)
    res = solve_static(mesh, {1: mat("linear")}, d, SolverOptions())
    assert res.converged and res.n_inverted_after > 0
    with pytest.raises(RuntimeError):
        res.raise_if_invalid()


def test_mesh_refinement_convergence_manufactured():
    # u = grad(psi) with psi = 0.05 exp(x) sin(y) harmonic -> div u = 0, curl u = 0 -> Navier eq. holds
    # with zero body force for ANY (lambda, mu); exact solution of the Dirichlet problem on the cube.
    def u_ex(x):
        return 0.05 * np.array([np.exp(x[0]) * np.sin(x[1]), np.exp(x[0]) * np.cos(x[1]), 0.0])

    errs = []
    for n in (4, 8, 16):
        mesh = box_mesh((n, n, n), (1.0, 1.0, 1.0))
        res = solve_static(mesh, {1: mat("linear", 1000.0, 0.3)}, boundary_dirichlet(mesh, u_ex))
        exact = np.array([u_ex(x) for x in mesh.nodes])
        errs.append(np.sqrt(np.mean(np.sum((res.displacement - exact) ** 2, axis=1))))
    print("refinement errors", errs, "ratios", [errs[i] / errs[i + 1] for i in range(2)])
    assert errs[0] > errs[1] > errs[2] > 0
    # P1 nodal error ~ h^2 -> ratio -> 4 per halving. Measured on the Kuhn mesh: ratios rise towards 4
    # (pre-asymptotic at the coarse end), so require >2 for the first and >3 (order > 1.58) for the finest pair.
    assert errs[0] / errs[1] > 2.0 and errs[1] / errs[2] > 3.0


def test_interpolation_affine_exact_and_snapping():
    lab = np.ones((6, 6, 6), dtype=np.uint8)
    R = np.array([[0.8, -0.6, 0], [0.6, 0.8, 0], [0, 0, 1.0]])
    mesh = build_tet_mesh_from_labels(lab, (0.9, 1.1, 1.3), (3.0, 2.0, -1.0), R, [1], 1.5)
    rng = np.random.default_rng(3)
    A = rng.standard_normal((3, 3))
    b = rng.standard_normal(3)
    disp = mesh.nodes @ A.T + b
    # random interior points = random convex combinations inside random tets
    ti = rng.integers(0, mesh.n_tets, 500)
    w = rng.dirichlet(np.ones(4), 500)
    pts = np.einsum("pa,pak->pk", w, mesh.nodes[mesh.tets[ti]])
    out, mask = interpolate_displacement(mesh, disp, pts)
    assert mask.all()
    assert np.abs(out - (pts @ A.T + b)).max() < 1e-10
    # points outside: near surface snapped, far away rejected
    bf = mesh.boundary_faces()
    fc = mesh.nodes[bf].mean(axis=1)
    nrm = np.cross(mesh.nodes[bf][:, 1] - mesh.nodes[bf][:, 0], mesh.nodes[bf][:, 2] - mesh.nodes[bf][:, 0])
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
    near = fc[:5] + 0.2 * nrm[:5]
    far = fc[:5] + 50.0 * nrm[:5]
    out_n, m_n = interpolate_displacement(mesh, disp, near)
    out_f, m_f = interpolate_displacement(mesh, disp, far)
    assert m_n.all() and not m_f.any()
    assert np.all(out_f == 0.0)
    assert np.linalg.norm(out_n - (near @ A.T + b), axis=1).max() < np.linalg.norm(A, 2) * 1.5 * mesh.mean_edge_mm + 1e-9


def test_bone_nodes_prescribed_rigid_and_soft_follows():
    lab = np.zeros((8, 8, 16), dtype=np.uint8)
    lab[:, :, :4] = 1  # bone
    lab[:, :, 4:] = 2  # soft
    mesh = build_tet_mesh_from_labels(lab, (1, 1, 1), (0, 0, 0), np.eye(3), [1, 2], 1.0)
    bone = mesh.nodes_of_label(1)
    d = {int(n): np.array([0.0, 0.0, 1.0]) for n in bone}
    res = solve_static(mesh, {1: literature_bone(), 2: literature_soft_tissue("neo_hookean")}, d)
    assert res.converged
    assert np.allclose(res.displacement[bone], [0, 0, 1.0])
    # a rigid translation of everything bonded = rigid translation of the soft body too
    assert np.abs(res.displacement - [0, 0, 1.0]).max() < 1e-8


def test_materials_and_not_implemented():
    for m in ("ogden", "viscoelastic", "poroelastic"):
        with pytest.raises(NotImplementedError):
            Material(m, {})
    with pytest.raises(ValueError):
        Material("nope", {})
    with pytest.raises(ValueError):
        Material("linear", {"young_modulus_kpa": 10.0})
    s = literature_soft_tissue()
    assert s.basis == "LITERATURE" and not s.patient_specific and "not" in s.reference.lower()
    assert s.params["poisson_ratio"] <= 0.45
    assert MaterialModel.OGDEN.value == "ogden"


def test_poisson_cap_warning():
    mesh, d = _block_problem(comp=0.1)
    res = solve_static(mesh, {1: mat("linear", 100.0, 0.49)}, d, SolverOptions())
    assert any("capped" in w for w in res.warnings)


def test_mooney_rivlin_equals_neo_hookean_when_c01_zero():
    mesh, d = _block_problem(shear=0.5, comp=0.2)
    mu = E / (2 * (1 + NU))
    nh = solve_static(mesh, {1: mat("neo_hookean")}, d, SolverOptions(n_load_steps=2))
    mr = solve_static(mesh, {1: Material("mooney_rivlin", {"c10_kpa": mu / 2, "c01_kpa": 0.0, "poisson_ratio": NU})}, d,
                      SolverOptions(n_load_steps=2))
    assert np.abs(nh.displacement - mr.displacement).max() < 1e-9


def test_tangent_matches_finite_difference():
    from fdt_biomechanics.solver import _stress, _tangent
    rng = np.random.default_rng(0)
    F = np.eye(3)[None] + 0.2 * rng.standard_normal((1, 3, 3))
    c10, c01, lam = np.array([30.0]), np.array([10.0]), np.array([200.0])
    A = _tangent(F, c10, c01, lam)[0]
    h = 1e-6
    for k in range(3):
        for L in range(3):
            Fp, Fm = F.copy(), F.copy()
            Fp[0, k, L] += h
            Fm[0, k, L] -= h
            dP = (_stress(Fp, c10, c01, lam) - _stress(Fm, c10, c01, lam))[0] / (2 * h)
            assert np.abs(dP - A[:, :, k, L]).max() < 1e-5 * max(1, np.abs(A).max())
