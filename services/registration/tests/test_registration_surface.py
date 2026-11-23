"""Surface registration and distance regressions."""

import numpy as np
import trimesh

from fdt_registration import Transform, register_surfaces_icp, surface_distance_per_vertex


def blob(subdiv=4, seed=0, radii=(40, 30, 22)):
    """Non-symmetric closed surface: ellipsoid + off-axis bumps (no rotational/mirror symmetry)."""
    m = trimesh.creation.icosphere(subdivisions=subdiv)
    v = m.vertices.copy()
    bump = (6 * np.exp(-np.sum((v - [0.8, 0.4, 0.2]) ** 2, 1) / 0.15) + 9 * np.exp(-np.sum((v - [-0.3, 0.9, -0.2]) ** 2, 1) / 0.08)
            - 5 * np.exp(-np.sum((v - [0.1, -0.6, 0.7]) ** 2, 1) / 0.2))
    v = v * (np.array(radii) + bump[:, None] * 0 ) + v * bump[:, None]
    return v, m.faces.copy()


def test_icp_recovers_known_pose():
    fv, ff = blob()
    T = Transform.rigid(rotvec_deg=[20, -15, 30], t=[6, -4, 9])  # fixed->moving
    mv = T.apply_to_points(fv)  # moving surface = fixed surface seen in the moving frame
    res = register_surfaces_icp(fv, ff, mv, ff, seed=0)
    pts = fv[::50]
    err = np.linalg.norm(res.transform.apply_to_points(pts) - T.apply_to_points(pts), axis=1)
    assert err.max() < 0.3 and res.rmse_trimmed_mm < 0.3, (err.max(), res.rmse_trimmed_mm)
    assert res.verdict == "ACCEPT" and res.converged


def test_icp_multistart_recovers_large_rotation_and_is_deterministic():
    fv, ff = blob()
    T = Transform.rigid(rotvec_deg=[0, 0, 150], t=[3, 2, -5])
    mv = T.apply_to_points(fv)
    r1 = register_surfaces_icp(fv, ff, mv, ff, seed=3)
    r2 = register_surfaces_icp(fv, ff, mv, ff, seed=3)
    assert np.array_equal(r1.transform.to_matrix(), r2.transform.to_matrix())
    assert np.linalg.norm(r1.transform.apply_to_points(fv[::50]) - T.apply_to_points(fv[::50]), axis=1).max() < 0.5
    assert r1.n_starts > 1


def test_icp_trimming_tolerates_missing_patch():
    fv, ff = blob()
    T = Transform.rigid(rotvec_deg=[10, 5, -12], t=[4, 4, 4])
    mv = T.apply_to_points(fv)
    keep = fv[:, 0] < 25  # moving surface lacks a cap (e.g. truncated scan), vertices dropped + faces re-indexed
    idx = -np.ones(len(fv), int)
    idx[keep] = np.arange(keep.sum())
    fk = idx[ff]
    fk = fk[(fk >= 0).all(1)]
    res = register_surfaces_icp(fv, ff, mv[keep], fk, trim_fraction=0.9)
    pts = fv[::50]
    assert np.linalg.norm(res.transform.apply_to_points(pts) - T.apply_to_points(pts), axis=1).max() < 1.0


def test_icp_fails_honestly_on_mismatched_shapes():
    fv, ff = blob()
    mv, mf = blob(radii=(40, 30, 22))
    mv = mv * np.array([1.6, 0.6, 1.4]) + [15, -10, 5]  # grossly different shape
    res = register_surfaces_icp(fv, ff, mv, mf, max_starts=4, max_iterations=40)
    assert res.rmse_trimmed_mm > 3.0, res.rmse_trimmed_mm
    assert res.verdict in ("REVIEW", "BLOCK") and res.reasons
    assert register_surfaces_icp(fv, ff, mv * 1.5, mf, block_rms_mm=1.0, multi_start=False, max_iterations=30).verdict == "BLOCK"


def test_per_vertex_distance_heatmap_data():
    fv, ff = blob()
    moved = fv + np.array([0.0, 0.0, 2.0])
    d = surface_distance_per_vertex(moved, fv, ff)
    assert d.shape == (len(fv),) and 0.0 < d.mean() < 2.1 and d.max() <= 2.05
    assert surface_distance_per_vertex(fv, fv, ff).max() < 1e-9
