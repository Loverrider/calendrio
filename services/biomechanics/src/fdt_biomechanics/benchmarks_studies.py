"""Numerical studies used for the documentation tables (locking, mesher quality, sphere-in-sphere, growth).

Each ``bench_*`` function prints markdown rows and returns a JSON-able dict. Not run by default pytest.
"""
from __future__ import annotations

import time

import numpy as np

from .materials import Material
from .mesh import TetMesh, build_tet_mesh_from_labels
from .solver import SolverOptions, solve_static


# --------------------------------------------------------------------------------------------------
# 3-D Cook's membrane (shear load), P1 displacement vs mixed
# --------------------------------------------------------------------------------------------------
def cook_mesh(n: int, nz: int | None = None, thickness: float = 10.0) -> TetMesh:
    """Cook's membrane geometry (corners (0,0), (48,44), (48,60), (0,44) in the xy plane, extruded in z by
    ``thickness``), n x n x nz cells split into Kuhn tets."""
    nz = nz or max(1, n // 4)
    lab = np.ones((nz, n, n), np.uint8)
    sp = (1.0 / n, 1.0 / n, 1.0 / nz)
    m = build_tet_mesh_from_labels(lab, sp, (0.5 * sp[0], 0.5 * sp[1], 0.5 * sp[2]), np.eye(3), [1], min(sp))
    xi, eta, ze = m.nodes[:, 0], m.nodes[:, 1], m.nodes[:, 2]
    y0 = 44.0 * xi
    y1 = 44.0 + 16.0 * xi
    nodes = np.stack([48.0 * xi, y0 + eta * (y1 - y0), thickness * ze], axis=1)
    return TetMesh(nodes=nodes, tets=m.tets, cell_label=m.cell_label, info={"cook_n": n, "nz": nz})


def cook_problem(mesh: TetMesh, traction_y: float = 1.0 / 16.0):
    """Clamp x=0 (all components), shear traction ``traction_y`` (force/area) on the face x=48."""
    nodes = mesh.nodes
    tol = 1e-9
    clamp = np.flatnonzero(np.abs(nodes[:, 0]) < tol)
    d = {int(i): np.zeros(3) for i in clamp}
    bf = mesh.boundary_faces()
    on_right = np.all(np.abs(nodes[bf][:, :, 0] - 48.0) < tol, axis=1)
    f = np.zeros((len(nodes), 3))
    tri = nodes[bf[on_right]]
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    for a in range(3):
        np.add.at(f[:, 1], bf[on_right][:, a], traction_y * area / 3.0)
    corner = np.flatnonzero((np.abs(nodes[:, 0] - 48.0) < tol) & (np.abs(nodes[:, 1] - 60.0) < tol))
    return d, f, corner


def cook_tip(mesh, n, nu, formulation, model="linear", E=70.0, solver="auto", opts=None):
    d, f, corner = cook_problem(mesh)
    mat = Material(model, {"young_modulus_kpa": E, "poisson_ratio": nu})
    o = opts or SolverOptions(formulation=formulation, linear_solver=solver, max_poisson=0.5, max_poisson_mixed=0.5)
    r = solve_static(mesh, {1: mat}, d, o, loads=f)
    return r, float(r.displacement[corner, 1].mean())


def bench_locking(quick: bool = False):
    nus = (0.3, 0.45, 0.49, 0.499, 0.4999)
    levels = (2, 4, 8, 16) if quick else (2, 4, 8, 16, 32)
    ref_n = 32 if quick else 64
    out = {"levels": list(levels), "ref_n": ref_n, "rows": []}
    print("Cook's membrane 3-D (thickness 10, E=70, shear load 1 total on x=48), tip u_y; reference = mixed, "
          f"n={ref_n}")
    for nu in nus:
        m_ref = cook_mesh(ref_n)
        t0 = time.perf_counter()
        r_ref, u_ref = cook_tip(m_ref, ref_n, nu, "mixed", solver="amg" if ref_n >= 32 else "auto")
        # Richardson using the previous level
        m_prev = cook_mesh(ref_n // 2)
        _, u_prev = cook_tip(m_prev, ref_n // 2, nu, "mixed")
        u_extrap = u_ref + (u_ref - u_prev) / 3.0
        row = {"nu": nu, "u_ref_mixed": u_ref, "u_richardson": u_extrap, "disp": [], "mixed": []}
        for n in levels:
            m = cook_mesh(n)
            _, ud = cook_tip(m, n, nu, "displacement")
            _, um = cook_tip(m, n, nu, "mixed")
            row["disp"].append(ud)
            row["mixed"].append(um)
        out["rows"].append(row)
        print(f"nu={nu}: ref {u_ref:.4f} (Richardson {u_extrap:.4f}) [{time.perf_counter() - t0:.0f}s]")
        print("  P1  :", " ".join(f"{u:8.4f} ({u / u_ref:5.2f})" for u in row["disp"]))
        print("  mixed:", " ".join(f"{u:8.4f} ({u / u_ref:5.2f})" for u in row["mixed"]), flush=True)
    return out


# --------------------------------------------------------------------------------------------------
# sphere-in-sphere: rigid inner sphere expanded radially inside an elastic shell (Lame), staircase vs smooth
# --------------------------------------------------------------------------------------------------
def sphere_phantom(n=56, r_out=24.0, r_in=10.0, spacing=1.0):
    lab = np.zeros((n, n, n), np.uint8)
    z, y, x = np.mgrid[:n, :n, :n]
    c = (n - 1) / 2
    r = np.sqrt((x - c) ** 2 + (y - c) ** 2 + (z - c) ** 2) * spacing
    lab[r < r_out] = 2
    lab[r < r_in] = 1
    center = np.full(3, c * spacing)
    return lab, (spacing,) * 3, (0.0, 0.0, 0.0), np.eye(3), center


def lame_shell(a, R, delta, E, nu):
    """u_r(r) = B r + C/r^2 for a shell a<r<R: u(a) = delta, sigma_rr(R) = 0 (linear elasticity)."""
    mu = E / (2 * (1 + nu))
    lam = 2 * mu * nu / (1 - 2 * nu)
    kap = lam + 2 * mu / 3
    # sigma_rr = 3 kap B - 4 mu C / r^3
    C = delta / (4 * mu * a / (3 * kap * R**3) + 1 / a**2)
    B = 4 * mu * C / (3 * kap * R**3)
    return B, C, mu, kap


def lame_stress(r, B, C, mu, kap):
    srr = 3 * kap * B - 4 * mu * C / r**3
    stt = 3 * kap * B + 2 * mu * C / r**3
    vm = np.abs(stt - srr)
    return srr, stt, vm


def sphere_study_case(mesh, center, a, R, delta=0.5, E=30.0, nu=0.3, formulation="displacement"):
    from .fields import element_fields
    bone = mesh.nodes_of_label(1)
    rv = mesh.nodes[bone] - center
    d = {int(i): delta * rv[k] / a for k, i in enumerate(bone)}  # rigid-inner uniform scaling: u = delta r_hat on |r| = a
    soft = Material("linear", {"young_modulus_kpa": E, "poisson_ratio": nu})
    bone_m = Material("linear", {"young_modulus_kpa": 1e6, "poisson_ratio": 0.3})
    res = solve_static(mesh, {1: bone_m, 2: soft}, d, SolverOptions(formulation=formulation, max_poisson=0.5))
    B, C, mu, kap = lame_shell(a, R, delta, E, nu)
    r = np.maximum(np.linalg.norm(mesh.nodes - center, axis=1), 1e-9)
    uex = (B * r + C / r**2)[:, None] * (mesh.nodes - center) / r[:, None]
    softn = np.setdiff1d(mesh.nodes_of_label(2), bone)
    err = res.displacement[softn] - uex[softn]
    e_l2 = float(np.sqrt(np.sum(err**2) / np.sum(uex[softn] ** 2)))
    bn = mesh.boundary_nodes()
    bn = np.setdiff1d(bn, bone)
    e_out = float(np.sqrt(np.sum((res.displacement[bn] - uex[bn]) ** 2) / np.sum(uex[bn] ** 2)))
    ur_out = float(np.mean(np.sum(res.displacement[bn] * (mesh.nodes[bn] - center), axis=1) / r[bn]))
    ur_ex_out = float(B * R + C / R**2)
    fl = element_fields(mesh, res, {1: bone_m, 2: soft}, max_poisson=0.5)
    cen = mesh.nodes[mesh.tets].mean(axis=1)
    rc = np.linalg.norm(cen - center, axis=1)
    sel = (mesh.cell_label == 2) & (rc < a + 2.0 * mesh.edge_length_stats()["mean"])
    vm_ex_a = float(lame_stress(np.array([a]), B, C, mu, kap)[2][0])
    vm_ex = lame_stress(rc[sel], B, C, mu, kap)[2]
    ratio = fl["von_mises"][sel] / vm_ex
    return {
        "n_tets": int(mesh.n_tets), "edge_mean_mm": mesh.edge_length_stats()["mean"],
        "L2_rel_error_u": e_l2, "outer_surface_L2_rel_error": e_out,
        "outer_ur_mean": ur_out, "outer_ur_exact": ur_ex_out,
        "vm_global_max_ratio": float(fl["von_mises"][mesh.cell_label == 2].max() / vm_ex_a),
        "sed_max_over_exact_a": float(fl["strain_energy_density"][mesh.cell_label == 2].max()),
        "vm_peak_ratio_innerlayer": float(ratio.max()), "vm_p95_ratio": float(np.percentile(ratio, 95)),
        "vm_p05_ratio": float(np.percentile(ratio, 5)), "vm_exact_at_a": vm_ex_a,
        "sed_total": float(np.sum(fl["strain_energy_density"] * np.abs(mesh.volumes()))),
        "sed_total_over_exact": float(np.sum((fl["strain_energy_density"] * np.abs(mesh.volumes()))[mesh.cell_label == 2])
                                      / (-2 * np.pi * a**2 * delta * lame_stress(np.array([a]), B, C, mu, kap)[0][0])),
        "sed_top1pct_share": float(np.sort(fl["strain_energy_density"][mesh.cell_label == 2]
                                           * np.abs(mesh.volumes())[mesh.cell_label == 2])[::-1][
            : max(1, int(0.01 * (mesh.cell_label == 2).sum()))].sum()
            / np.sum((fl["strain_energy_density"] * np.abs(mesh.volumes()))[mesh.cell_label == 2])),
        "converged": bool(res.converged),
    }


def bench_sphere(quick: bool = False):
    from .smoothmesh import build_smooth_tet_mesh_from_labels
    lab, sp, o, d, c = sphere_phantom()
    a, R = 10.0, 24.0
    edges = (6.0, 4.0, 3.0) if quick else (6.0, 4.0, 3.0, 2.4)
    out = {"edges": list(edges), "staircase": [], "smooth": []}
    print("Radial expansion of a rigid inner sphere (a=10, R=24, delta=0.5, E=30, nu=0.3): analytic Lame reference")
    for h in edges:
        ms = build_tet_mesh_from_labels(lab, sp, o, d, [1, 2], h)
        mm = build_smooth_tet_mesh_from_labels(lab, sp, o, d, [1, 2], h, fallback=False)
        rs = sphere_study_case(ms, c, a, R)
        rm = sphere_study_case(mm, c, a, R)
        out["staircase"].append(rs)
        out["smooth"].append(rm)
        print(f"h={h}: staircase L2 {rs['L2_rel_error_u']:.3f} outer {rs['outer_surface_L2_rel_error']:.3f} "
              f"vm gmax/exact {rs['vm_global_max_ratio']:.2f} p95 {rs['vm_p95_ratio']:.2f} "
              f"U/Uex {rs['sed_total_over_exact']:.2f} top1% {rs['sed_top1pct_share']:.2f} | "
              f"smooth L2 {rm['L2_rel_error_u']:.3f} outer {rm['outer_surface_L2_rel_error']:.3f} "
              f"vm gmax/exact {rm['vm_global_max_ratio']:.2f} p95 {rm['vm_p95_ratio']:.2f} "
              f"U/Uex {rm['sed_total_over_exact']:.2f} top1% {rm['sed_top1pct_share']:.2f}", flush=True)
    return out


# --------------------------------------------------------------------------------------------------
# growth: analytic references
# --------------------------------------------------------------------------------------------------
def eshelby_shell(a, R, e, E, nu):
    """Linear thick-sphere solution of an inclusion (r<a) with isotropic free strain ``e`` in a homogeneous
    elastic sphere of outer radius R (free surface): returns (A, B, C) with u_r = A r (r<a), B r + C/r^2 (r>a)."""
    mu = E / (2 * (1 + nu))
    lam = 2 * mu * nu / (1 - 2 * nu)
    kap = lam + 2 * mu / 3
    # unknowns A,B,C:  A a = B a + C/a^2 ;  3k(A-e) = 3k B - 4 mu C/a^3 ;  3k B = 4 mu C/R^3
    M = np.array([[a, -a, -1 / a**2], [3 * kap, -3 * kap, 4 * mu / a**3], [0, 3 * kap, -4 * mu / R**3]])
    rhs = np.array([0.0, 3 * kap * e, 0.0])
    return np.linalg.solve(M, rhs)


def growth_pins(mesh, center, uex_fn):
    """Minimal rigid-motion constraints for a spherically symmetric problem: node nearest the centre fully
    prescribed, one node near the x axis (y,z) and one near the y axis (z) prescribed from the exact field."""
    x = mesh.nodes - center
    n0 = int(np.argmin(np.linalg.norm(x, axis=1)))
    nx = int(np.argmin(np.linalg.norm(x - np.array([6.0, 0, 0]), axis=1) + 100 * (np.arange(len(x)) == n0)))
    ny = int(np.argmin(np.linalg.norm(x - np.array([0, 6.0, 0]), axis=1) + 100 * (np.arange(len(x)) == n0)))
    d = {n0: uex_fn(x[n0])}
    ux = uex_fn(x[nx])
    d[nx] = np.array([np.nan, ux[1], ux[2]])
    uy = uex_fn(x[ny])
    d[ny] = np.array([np.nan, np.nan, uy[2]])
    return d


def bench_growth(quick: bool = False):
    from .fields import element_fields
    from .smoothmesh import build_smooth_tet_mesh_from_labels
    out = {}
    # 1/2 : exact cases on a box
    lab = np.ones((6, 6, 6), np.uint8)
    mesh = build_tet_mesh_from_labels(lab, (1, 1, 1), (0, 0, 0), np.eye(3), [1], 1.0)
    nodes = mesh.nodes
    n0 = int(np.argmin(np.linalg.norm(nodes - nodes.min(axis=0), axis=1)))
    nx = int(np.argmin(np.linalg.norm(nodes - nodes.min(axis=0) - [4, 0, 0], axis=1)))
    ny = int(np.argmin(np.linalg.norm(nodes - nodes.min(axis=0) - [0, 4, 0], axis=1)))
    pins = {n0: np.zeros(3), nx: np.array([np.nan, 0, 0]), ny: np.array([np.nan, np.nan, 0.0])}
    E, nu = 100.0, 0.4
    mat = Material("neo_hookean", {"young_modulus_kpa": E, "poisson_ratio": nu})
    rows = []
    for form in ("displacement", "mixed"):
        o = SolverOptions(formulation=form, n_load_steps=1)
        for g in (1.05, 1.2):
            r = solve_static(mesh, {1: mat}, pins, o, growth={1: g})
            ex = (g - 1) * (nodes - nodes[n0])
            fl = element_fields(mesh, r, {1: mat}, growth={1: g})
            ub = {k: 0.0 for k in ()}
            # constrained growth: all boundary nodes fixed
            dfix = {int(i): np.zeros(3) for i in mesh.boundary_nodes()}
            r2 = solve_static(mesh, {1: mat}, dfix, o, growth={1: g})
            fl2 = element_fields(mesh, r2, {1: mat}, growth={1: g})
            mu, lam = mat.lame()
            kap = lam + 2 * mu / 3
            if form == "mixed":
                p_ex = -kap * (g ** -3 - 1.0)
            else:
                sig = (mu * (g**-2 - 1.0) + lam * np.log(g**-3)) * g**3
                p_ex = -sig
            rows.append({"formulation": form, "g": g,
                         "free_expansion_max_err": float(np.abs(r.displacement - ex).max()),
                         "free_expansion_max_stress": float(np.abs(fl["cauchy"]).max()),
                         "constrained_pressure_rel_err": float(np.nanmax(np.abs(fl2["pressure"] - p_ex)) / abs(p_ex))})
    out["exact_cases"] = rows
    for r_ in rows:
        print(r_)
    # 3 : Eshelby inclusion vs linearised thick-sphere solution
    lab, sp, o_, d_, c = sphere_phantom(56, 24.0, 8.0)
    a, R = 8.0, 24.0
    es = []
    for h in ((4.0,) if quick else (4.0, 3.0)):
        m = build_smooth_tet_mesh_from_labels(lab, sp, o_, d_, [1, 2], h, fallback=False)
        for g in (1.01, 1.03):
            e = g - 1
            A, B, C = eshelby_shell(a, R, e, 30.0, 0.3)

            def uex(x):
                r = max(np.linalg.norm(x), 1e-9)
                f = A if r < a else B + C / r**3
                return f * x

            mm = {1: Material("neo_hookean", {"young_modulus_kpa": 30.0, "poisson_ratio": 0.3}),
                  2: Material("neo_hookean", {"young_modulus_kpa": 30.0, "poisson_ratio": 0.3})}
            res = solve_static(m, mm, growth_pins(m, c, uex), SolverOptions(n_load_steps=1), growth={1: g})
            x = m.nodes - c
            ue = np.array([uex(xx) for xx in x])
            rr = np.linalg.norm(x, axis=1)
            near = np.abs(rr - a) < 1.5
            ur = np.sum(res.displacement * x, axis=1) / np.maximum(rr, 1e-9)
            ur_ex = np.sum(ue * x, axis=1) / np.maximum(rr, 1e-9)
            # radial component (insensitive to the tiny rigid rotation left by the 3 pins)
            err = float(np.sqrt(np.sum((ur - ur_ex) ** 2) / np.sum(ur_ex**2)))
            es.append({"h": h, "g": g, "radial_L2_rel_err": err, "interface_ur_rel_err":
                       float(abs(ur[near].mean() - ur_ex[near].mean()) / abs(ur_ex[near].mean())), "converged": bool(res.converged)})
            print(es[-1], flush=True)
    out["eshelby"] = es
    return out


# --------------------------------------------------------------------------------------------------
def bench_mesher(quick: bool = False):
    from .smoothmesh import (build_smooth_tet_mesh_from_labels, hausdorff_to_isosurface, interior_face_conformity)
    lab, sp, o, d, c = sphere_phantom()
    rows = []
    print("Smooth mesher on sphere-in-sphere (R_out 24, R_in 10, voxel 1 mm)")
    for h in ((4.0, 3.0) if quick else (4.0, 3.0, 2.4)):
        t0 = time.perf_counter()
        m = build_smooth_tet_mesh_from_labels(lab, sp, o, d, [1, 2], h, fallback=False)
        t = time.perf_counter() - t0
        m2 = build_smooth_tet_mesh_from_labels(lab, sp, o, d, [1, 2], h, fallback=False)
        hd = hausdorff_to_isosurface(m, lab, sp, o, d, [1, 2])
        # interface fidelity: distance of interface nodes to the inner sphere
        bn = m.interface_nodes(1, 2)
        ri = np.linalg.norm(m.nodes[bn] - c, axis=1)
        q = m.info["quality"]
        row = {"h": h, "n_tets": m.n_tets, "time_s": t, "min_sj": q["min_scaled_jacobian"], "mean_sj": q["mean_scaled_jacobian"],
               "max_aspect": q["max_aspect_ratio"], "n_inverted": q["n_inverted"],
               "vol_err": {k: v["rel_error"] for k, v in m.info["volume_error_by_label"].items()},
               "hausdorff_mm": hd["hausdorff_mm"], "hausdorff_over_edge": hd["hausdorff_mm"] / h,
               "interface_radius_dev_max_mm": float(np.abs(ri - 10.0).max()),
               "conforming": interior_face_conformity(m)["conforming"],
               "deterministic": bool(np.array_equal(m.tets, m2.tets) and np.array_equal(m.nodes, m2.nodes))}
        rows.append(row)
        print(row, flush=True)
    return {"rows": rows}
