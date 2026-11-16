import numpy as np
import pytest

from fdt_biomechanics import Material, SolverOptions, literature_bone, literature_soft_tissue
from fdt_planning import (
    GenioplastyPlan, default_genioplasty_plan, get_procedure, list_procedures, run_material_ensemble,
    simulate_genioplasty,
)
from fdt_planning.genioplasty import prepare_genioplasty
from phantom import BONE, SOFT, make_phantom, skin_point

PLAN = GenioplastyPlan((0, -24, -12), (0, 0, -1), (0, -5, 0), (0, 0, 0), 30)
ADV = 5.0
FRONT = [(0, -1, -0.4), (0, -1, -0.55)]  # skin directly in front of / below the chin
# Far points: vertex, upper-rear and lateral skin (>= 55 mm from the chin segment). NOTE (measured, not hidden):
# skin further down at the back, e.g. direction (0,1,0.5), still moves ~9% of the advance in -z, because the
# soft tissue behind the fixed block is stretched/contracted by the bulk response (nu = 0.45); it is therefore
# not used as a 'far' point here.
FAR = [(0, 0, 1), (0, 0.3, 1), (1, 0, 0.2)]
ALL_PTS = np.array([skin_point(v) for v in FRONT + FAR])


@pytest.fixture(scope="module")
def phantom():
    return make_phantom()


@pytest.fixture(scope="module")
def results(phantom):
    lab, geo = phantom
    out = {}
    for model in ("linear", "neo_hookean"):
        out[model] = simulate_genioplasty(lab, geo, BONE, SOFT, PLAN, None, SolverOptions(n_load_steps=4),
                                          ALL_PTS, material_model=model)
    return out


def test_registry_lists_unimplemented_families():
    procs = {p["name"]: p for p in list_procedures()}
    assert procs["genioplasty"]["implemented"] is True
    for name in ("orthognathic", "rhinoplasty"):
        assert procs[name]["implemented"] is False
        with pytest.raises(NotImplementedError):
            get_procedure(name)
    with pytest.raises(KeyError):
        get_procedure("does-not-exist")
    assert get_procedure("genioplasty").implemented


def test_segment_selection_counts(phantom):
    lab, geo = phantom
    prob = prepare_genioplasty(lab, geo, BONE, SOFT, PLAN, 4.0)
    m = prob.mesh
    bone = prob.bone_nodes
    moved = prob.moved_nodes
    assert 0 < len(moved) < len(bone)
    x = m.nodes[moved]
    assert (x[:, 2] < -12).all()  # positive side of a plane with inferior normal = below z=-12
    rest = np.setdiff1d(bone, moved)
    assert (m.nodes[rest][:, 2] >= -12).all() or (np.linalg.norm(m.nodes[rest] - [0, -24, -12], axis=1) > 30).any()
    # exactly the chin nodes below the plane: chin x[-8.5,7.5]... 5 nodes in x, 5 in y, 3 in z
    assert len(moved) == 120
    # dirichlet: moved nodes carry the translation, other bone nodes zero
    d = prob.dirichlet
    assert all(np.allclose(d[int(n)], [0, -5, 0]) for n in moved)
    assert all(np.allclose(d[int(n)], 0) for n in rest)


def test_translation_front_points_follow_far_points_do_not(results):
    adv_dir = np.array([0, -1.0, 0])
    for model, r in results.items():
        assert r.solve.converged and r.solve.n_inverted_after == 0, model
        assert r.inside_mask.all()
        u = r.displacement_at_points
        proj = u @ adv_dir / ADV
        n_front = len(FRONT)
        print(model, "front fractions", proj[:n_front].round(3), "far fractions", (np.linalg.norm(u[n_front:], axis=1) / ADV).round(3))
        assert (proj[:n_front] > 0.5).all(), model
        assert (proj[:n_front] <= 1.0 + 0.02).all(), model  # small tolerance for P1 overshoot
        assert (np.linalg.norm(u[n_front:], axis=1) < 0.05 * ADV).all(), model


def test_result_metadata(results):
    r = results["neo_hookean"]
    assert r.data_status == "ESTIMATED"
    assert any(w.startswith("Not clinically validated") for w in r.warnings)
    assert r.moved_node_count == 120
    assert r.rigid_matrix.shape == (4, 4)
    assert np.allclose(r.rigid_matrix[:3, :3], np.eye(3)) and np.allclose(r.rigid_matrix[:3, 3], [0, -5, 0])
    assert r.mesh_stats["n_nodes"] > 0 and r.mesh_stats["n_tets"] > 0
    assert r.materials_used["soft"].basis == "LITERATURE"
    d = r.to_dict()
    import json
    json.dumps(d)  # JSON-safe
    assert d["solver"]["converged"] and d["quality"]["inverted_elements_after"] == 0
    r.raise_if_invalid()
    # rigid displacement for bone vertices
    c = r.segment_centroid
    pts = np.array([c, c + [0, 0, 15.0]])  # one in the segment, one above the plane
    du, mask = r.rigid_displacement_at(pts)
    assert mask.tolist() == [True, False]
    assert np.allclose(du[0], [0, -5, 0]) and np.allclose(du[1], 0)


def test_rotation_about_centroid_matrix(phantom):
    lab, geo = phantom
    plan = GenioplastyPlan((0, -24, -12), (0, 0, -1), (0, -2, 0), (10, 0, 0), 30)
    prob = prepare_genioplasty(lab, geo, BONE, SOFT, plan, 4.0)
    c = prob.segment_centroid
    # centroid maps to centroid + translation
    assert np.allclose(prob.matrix @ np.r_[c, 1], np.r_[c + [0, -2, 0], 1])
    assert np.linalg.det(prob.matrix[:3, :3]) == pytest.approx(1.0)


def test_zero_plan_zero_displacement(phantom):
    lab, geo = phantom
    plan = GenioplastyPlan((0, -24, -12), (0, 0, -1), (0, 0, 0), (0, 0, 0), 30)
    r = simulate_genioplasty(lab, geo, BONE, SOFT, plan, None, SolverOptions(n_load_steps=2), ALL_PTS)
    assert r.solve.converged
    assert np.abs(r.solve.displacement).max() < 1e-9
    assert np.abs(r.displacement_at_points).max() < 1e-9


def test_plan_guards():
    ok = dict(plane_point_mm=(0, 0, 0), plane_normal=(0, 0, 1))
    GenioplastyPlan(**ok, translation_mm=(0, -20, 0), rotation_deg=(30, 0, 0))
    with pytest.raises(ValueError, match="non-zero"):
        GenioplastyPlan((0, 0, 0), (0, 0, 0))
    with pytest.raises(ValueError, match="translation"):
        GenioplastyPlan(**ok, translation_mm=(0, 20.5, 0))
    with pytest.raises(ValueError, match="rotation"):
        GenioplastyPlan(**ok, rotation_deg=(0, 31, 0))
    with pytest.raises(ValueError, match="finite"):
        GenioplastyPlan(**ok, translation_mm=(np.nan, 0, 0))
    with pytest.raises(ValueError, match="finite"):
        GenioplastyPlan((np.inf, 0, 0), (0, 0, 1))
    with pytest.raises(ValueError):
        GenioplastyPlan(**ok, roi_radius_mm=0)
    with pytest.raises(ValueError):
        GenioplastyPlan(**ok, roi_radius_mm=float("nan"))


def test_empty_and_whole_bone_segments_raise(phantom):
    lab, geo = phantom
    below_everything = GenioplastyPlan((0, 0, -60), (0, 0, -1), (0, -1, 0), (0, 0, 0), 30)  # nothing below z=-60
    with pytest.raises(ValueError, match="empty"):
        simulate_genioplasty(lab, geo, BONE, SOFT, below_everything, None, None, ALL_PTS)
    everything = GenioplastyPlan((0, 0, 60), (0, 0, -1), (0, -1, 0), (0, 0, 0), 500)  # everything is below z=60
    with pytest.raises(ValueError, match="ENTIRE bone"):
        simulate_genioplasty(lab, geo, BONE, SOFT, everything, None, None, ALL_PTS)


def test_default_plan_lands_on_chin(phantom):
    lab, geo = phantom
    dp = default_genioplasty_plan(lab, geo, BONE)
    assert dp.available and dp.basis == "HEURISTIC_UNREVIEWED" and dp.plan.basis == "HEURISTIC_UNREVIEWED"
    p = np.array(dp.plan.plane_point_mm)
    assert -32 <= p[1] <= -14 and -26 <= p[2] <= -6 and abs(p[0]) <= 8  # inside the chin extent
    assert np.allclose(dp.plan.translation_mm, [0, -5, 0])  # 5 mm anterior
    assert dp.plan.plane_normal[2] < 0  # inferior normal
    r = simulate_genioplasty(lab, geo, BONE, SOFT, dp.plan, None, SolverOptions(), ALL_PTS, material_model="linear")
    assert r.solve.converged and r.moved_node_count > 0
    # absent bone label
    none = default_genioplasty_plan(lab, geo, 7)
    assert none.plan is None and "absent" in none.reason and not none.available
    assert none.to_dict()["available"] is False


def test_ensemble_std_nonzero_near_chin_and_reproducible(phantom):
    lab, geo = phantom
    kw = dict(surface_points=ALL_PTS, model="linear", options=SolverOptions(), target_edge_mm=4.0)
    e1 = run_material_ensemble(lab, geo, BONE, SOFT, PLAN, n_samples=6, seed=42, **kw)
    e2 = run_material_ensemble(lab, geo, BONE, SOFT, PLAN, n_samples=6, seed=42, **kw)
    e3 = run_material_ensemble(lab, geo, BONE, SOFT, PLAN, n_samples=6, seed=7, **kw)
    assert e1.converged.all() and e1.n_converged == 6
    assert (e1.std_magnitude >= 0).all()
    n_front = len(FRONT)
    print("ensemble std (mm)", e1.std_magnitude.round(4), "p5", e1.p5_magnitude.round(3), "p95", e1.p95_magnitude.round(3))
    assert e1.std_magnitude[:n_front].max() > 0  # non-zero near the chin (driven by nu)
    assert (e1.p5_magnitude <= e1.p95_magnitude + 1e-12).all()
    np.testing.assert_array_equal(e1.std_magnitude, e2.std_magnitude)
    np.testing.assert_array_equal(e1.mean_displacement, e2.mean_displacement)
    assert e1.sampled_params == e2.sampled_params
    assert e1.sampled_params != e3.sampled_params
    nus = [p["poisson_ratio"] for p in e1.sampled_params]
    assert min(nus) >= 0.35 and max(nus) <= 0.45
    assert e1.max_std_mm == e1.std_magnitude.max()


def test_ensemble_E_alone_does_not_change_linear_displacement(phantom):
    """Documented property: with displacement BCs and one homogeneous material, E drops out."""
    lab, geo = phantom
    out = []
    for E in (5.0, 80.0):
        soft = Material("linear", {"young_modulus_kpa": E, "poisson_ratio": 0.4})
        r = simulate_genioplasty(lab, geo, BONE, SOFT, PLAN, {"bone": literature_bone(), "soft": soft}, SolverOptions(),
                                 ALL_PTS)
        out.append(r.displacement_at_points)
    assert np.abs(out[0] - out[1]).max() < 1e-8


def test_ensemble_neo_hookean_runs_coarse(phantom):
    lab, geo = phantom
    e = run_material_ensemble(lab, geo, BONE, SOFT, PLAN, ALL_PTS, n_samples=2, seed=1, model="neo_hookean",
                              options=SolverOptions(n_load_steps=2), target_edge_mm=6.0)
    assert e.converged.all() and np.isfinite(e.std_magnitude).all()
