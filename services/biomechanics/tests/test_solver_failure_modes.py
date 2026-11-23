"""The solver must never report a non-finite or under-constrained solve as converged / valid."""
import dataclasses

import numpy as np
import pytest

import fdt_biomechanics.solver as solver_mod
from fdt_biomechanics import Material, SolverOptions, TetMesh, solve_static
from helpers import box_mesh, face_nodes

NH = Material("neo_hookean", {"young_modulus_kpa": 1000.0, "poisson_ratio": 0.3})
LIN = Material("linear", {"young_modulus_kpa": 1000.0, "poisson_ratio": 0.3})


def _one_node_pinned(mesh):
    return {0: np.zeros(3)}, {int(face_nodes(mesh, 2, 1.0)[0]): np.array([0.0, 0.0, -5.0])}


def _fixed_bottom_pulled_top(mesh, dz):
    d = {int(n): np.zeros(3) for n in face_nodes(mesh, 2, 0.0)}
    d.update({int(n): np.array([0.0, 0.0, dz]) for n in face_nodes(mesh, 2, 1.0)})
    return d


# ---- rigid-body pre-check -----------------------------------------------------------------------
@pytest.mark.parametrize("formulation,material", [("mixed", NH), ("displacement", NH), ("displacement", LIN)])
def test_one_pinned_node_is_rejected_before_solving(formulation, material):
    mesh = box_mesh((4, 4, 4))
    pin, force = _one_node_pinned(mesh)
    with pytest.raises(ValueError, match="under-constrained"):
        solve_static(mesh, {1: material}, pin, SolverOptions(formulation=formulation), loads=force)


def test_no_prescribed_dofs_is_rejected():
    mesh = box_mesh((2, 2, 2))
    with pytest.raises(ValueError, match="under-constrained"):
        solve_static(mesh, {1: LIN}, {}, SolverOptions(), loads={0: np.array([0.0, 0.0, 1.0])})


def test_collinear_pins_leave_a_rotation_mode():
    mesh = box_mesh((2, 2, 2))
    edge = np.flatnonzero((np.abs(mesh.nodes[:, 0]) < 1e-9) & (np.abs(mesh.nodes[:, 1]) < 1e-9))
    with pytest.raises(ValueError, match=r"1 free rigid-body mode"):
        solve_static(mesh, {1: LIN}, {int(n): np.zeros(3) for n in edge}, SolverOptions())


def test_two_components_only_one_constrained_is_rejected():
    a = box_mesh((2, 2, 2))
    b = box_mesh((2, 2, 2))
    nodes = np.vstack([a.nodes, b.nodes + np.array([5.0, 0.0, 0.0])])
    tets = np.vstack([a.tets, b.tets + a.n_nodes])
    mesh = TetMesh(nodes, tets, np.concatenate([a.cell_label, b.cell_label]))
    # fully fix the whole bottom of component A only; component B is left floating
    d = _fixed_bottom_pulled_top(a, 0.02)
    with pytest.raises(ValueError, match=r"under-constrained: component 1 has 6 free rigid-body mode"):
        solve_static(mesh, {1: NH}, d, SolverOptions(n_load_steps=1))
    # constraining both components makes the problem well posed
    d.update({int(n) + a.n_nodes: np.zeros(3) for n in face_nodes(b, 2, 0.0)})
    d.update({int(n) + a.n_nodes: np.array([0.0, 0.0, 0.02]) for n in face_nodes(b, 2, 1.0)})
    res = solve_static(mesh, {1: NH}, d, SolverOptions(n_load_steps=1))
    assert res.converged and res.valid


def test_symmetry_planes_with_partial_components_are_accepted():
    # uniaxial tension: three symmetry planes (one component each) + prescribed top face remove all 6 modes
    mesh = box_mesh((2, 2, 2))
    d = {}
    for axis in range(3):
        for n in face_nodes(mesh, axis, 0.0):
            d.setdefault(int(n), np.full(3, np.nan))[axis] = 0.0
    for n in face_nodes(mesh, 2, 1.0):
        d.setdefault(int(n), np.full(3, np.nan))[2] = 0.01
    res = solve_static(mesh, {1: LIN}, d, SolverOptions())
    assert res.converged and res.valid


# ---- well-posed problems are untouched --------------------------------------------------------------
@pytest.mark.parametrize("formulation", ["displacement", "mixed"])
def test_well_posed_result_identical_with_and_without_precheck(formulation, monkeypatch):
    mesh = box_mesh((3, 3, 3))
    d = _fixed_bottom_pulled_top(mesh, 0.3)
    opts = SolverOptions(n_load_steps=2, formulation=formulation)
    res = solve_static(mesh, {1: NH}, d, opts)
    assert res.converged and res.valid
    res.raise_if_invalid()
    monkeypatch.setattr(solver_mod, "_check_rigid_body_modes", lambda *a, **k: None)
    ref = solve_static(mesh, {1: NH}, d, opts)
    assert np.array_equal(res.displacement, ref.displacement)
    assert res.residual_history == ref.residual_history


# ---- non-finite handling (pre-check bypassed / well-posed problem with a failing linear solver) -----------
def _patch_linear_solver(monkeypatch, which):
    """Make TangentSolver.solve return NaN for 'predictor' (is_ref=True) calls, 'step' (Newton) calls or 'all'."""
    real = solver_mod.TangentSolver.solve
    calls = {"n": 0}

    def fake(self, K, rhs, *a, **k):
        calls["n"] += 1
        out = real(self, K, rhs, *a, **k)
        is_pred = bool(k.get("is_ref"))
        if which == "all" or (which == "predictor") == is_pred:
            return np.full_like(out, np.nan)
        return out

    monkeypatch.setattr(solver_mod.TangentSolver, "solve", fake)
    return calls


def _assert_rejected(res, reason):
    assert res.converged is False
    assert res.valid is False
    assert any(reason in w for w in res.warnings), res.warnings
    with pytest.raises(RuntimeError, match=reason):
        res.raise_if_invalid()


@pytest.mark.parametrize("formulation", ["displacement", "mixed"])
def test_nan_predictor_is_failure(monkeypatch, formulation):
    mesh = box_mesh((3, 3, 3))
    _patch_linear_solver(monkeypatch, "predictor")
    res = solve_static(mesh, {1: NH}, _fixed_bottom_pulled_top(mesh, 0.3),
                       SolverOptions(n_load_steps=1, formulation=formulation))
    _assert_rejected(res, "non-finite residual after predictor")
    assert np.all(np.isfinite(res.displacement))


@pytest.mark.parametrize("formulation", ["displacement", "mixed"])
def test_nan_in_newton_step_is_failure(monkeypatch, formulation):
    mesh = box_mesh((3, 3, 3))
    calls = _patch_linear_solver(monkeypatch, "step")  # predictor fine, every Newton step NaN
    res = solve_static(mesh, {1: NH}, _fixed_bottom_pulled_top(mesh, 0.3),
                       SolverOptions(n_load_steps=1, formulation=formulation))
    assert calls["n"] >= 2
    _assert_rejected(res, "non-finite Newton step")


def test_nan_in_linear_path_is_failure(monkeypatch):
    mesh = box_mesh((3, 3, 3))
    _patch_linear_solver(monkeypatch, "all")
    res = solve_static(mesh, {1: LIN}, _fixed_bottom_pulled_top(mesh, 0.05), SolverOptions())
    _assert_rejected(res, "non-finite solution or residual in the linear solve")


def test_valid_is_false_for_non_finite_residual_history():
    mesh = box_mesh((2, 2, 2))
    res = solve_static(mesh, {1: LIN}, _fixed_bottom_pulled_top(mesh, 0.05), SolverOptions())
    assert res.valid
    bad = dataclasses.replace(res, residual_history=[1e-3, float("nan")])
    assert bad.converged and not bad.valid
    with pytest.raises(RuntimeError, match="non-finite residual history"):
        bad.raise_if_invalid()
    bad = dataclasses.replace(res, residual_history=[float("inf")])
    assert not bad.valid
