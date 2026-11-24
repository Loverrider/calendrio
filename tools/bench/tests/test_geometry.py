"""Geometry metrics on analytic shapes: ICP recovery, Chamfer/HD95 values, camera errors, scene round trip."""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import numpy as np
import pytest

from parted_bench import geometry as geo
from parted_bench.cli import main
from parted_bench.glb import Mesh, read_meshes
from parted_bench.report import regenerate

# ------------------------------------------------------------------------------------- helpers


def uv_sphere(radius=1.0, centre=(0, 0, 0), scale=(1, 1, 1), n_u=96, n_v=48) -> Mesh:
    v, u = np.meshgrid(np.linspace(0, math.pi, n_v + 1), np.linspace(0, 2 * math.pi, n_u, endpoint=False), indexing="ij")
    pts = np.stack([np.sin(v) * np.cos(u), np.cos(v), np.sin(v) * np.sin(u)], axis=-1).reshape(-1, 3)
    pts = pts * radius * np.array(scale) + np.array(centre)
    idx = np.arange((n_v + 1) * n_u).reshape(n_v + 1, n_u)
    a, b = idx[:-1], idx[1:]
    a2, b2 = np.roll(a, -1, axis=1), np.roll(b, -1, axis=1)
    faces = np.concatenate([np.stack([a, b, a2], -1).reshape(-1, 3), np.stack([a2, b, b2], -1).reshape(-1, 3)])
    return Mesh("head", pts, faces)


def rotation(axis, deg) -> np.ndarray:
    a = np.asarray(axis, float)
    a /= np.linalg.norm(a)
    t = math.radians(deg)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(t) * k + (1 - math.cos(t)) * k @ k


def transformed(mesh: Mesh, s: float, rot: np.ndarray, t) -> Mesh:
    return Mesh(mesh.name, s * mesh.vertices @ rot.T + np.asarray(t), mesh.faces)


def write_glb(path: Path, meshes: list[Mesh]) -> None:
    """Hand-built GLB: one node and one triangle primitive per mesh (float32 positions, uint32 indices)."""
    blob, views, accessors, mesh_defs, nodes = b"", [], [], [], []
    for i, m in enumerate(meshes):
        pos, idx = m.vertices.astype("<f4").tobytes(), m.faces.astype("<u4").reshape(-1).tobytes()
        views += [{"buffer": 0, "byteOffset": len(blob), "byteLength": len(pos)}]
        blob += pos
        views += [{"buffer": 0, "byteOffset": len(blob), "byteLength": len(idx)}]
        blob += idx
        accessors += [
            {"bufferView": 2 * i, "componentType": 5126, "count": len(m.vertices), "type": "VEC3"},
            {"bufferView": 2 * i + 1, "componentType": 5125, "count": m.faces.size, "type": "SCALAR"},
        ]
        mesh_defs.append({"primitives": [{"mode": 4, "attributes": {"POSITION": 2 * i}, "indices": 2 * i + 1}]})
        nodes.append({"name": m.name, "mesh": i})
    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": list(range(len(meshes)))}],
        "nodes": nodes,
        "meshes": mesh_defs,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    js = json.dumps(doc).encode()
    js += b" " * (-len(js) % 4)
    blob += b"\0" * (-len(blob) % 4)
    total = 12 + 8 + len(js) + 8 + len(blob)
    path.write_bytes(
        struct.pack("<4sII", b"glTF", 2, total)
        + struct.pack("<II", len(js), 0x4E4F534A) + js
        + struct.pack("<II", len(blob), 0x004E4942) + blob
    )


# ------------------------------------------------------------------------------------- glb + sampling


def test_glb_roundtrip(tmp_path):
    sphere = uv_sphere(2.0, n_u=16, n_v=8)
    write_glb(tmp_path / "a.glb", [sphere])
    (back,) = read_meshes(tmp_path / "a.glb")
    assert back.name == "head" and back.faces.shape == sphere.faces.shape
    np.testing.assert_allclose(back.vertices, sphere.vertices, atol=1e-6)


def test_sampling_is_uniform_and_seeded():
    sphere = uv_sphere(1.0)
    a = geo.sample_surface([sphere], 50_000, np.random.default_rng(0))
    b = geo.sample_surface([sphere], 50_000, np.random.default_rng(0))
    np.testing.assert_array_equal(a, b)
    radii = np.linalg.norm(a, axis=1)
    assert 0.99 < radii.min() and radii.max() <= 1.0 + 1e-9
    # Uniform by area: y = cos(polar angle) is uniform on [-1, 1] for a sphere.
    assert abs(a[:, 1].mean()) < 0.01 and abs(np.mean(a[:, 1] ** 2) - 1 / 3) < 0.01


# ------------------------------------------------------------------------------------- metrics


def test_chamfer_of_concentric_spheres_equals_offset():
    rng = np.random.default_rng(0)
    a = geo.sample_surface([uv_sphere(1.0)], 60_000, rng)
    b = geo.sample_surface([uv_sphere(1.05)], 60_000, rng)
    m = geo.chamfer_hd95(a, b)
    assert m["chamfer"] == pytest.approx(0.05, rel=0.03)
    assert m["hd95"] == pytest.approx(0.05, rel=0.05)


def test_chamfer_identical_is_near_zero_and_empty_is_none():
    pts = geo.sample_surface([uv_sphere(1.0)], 20_000, np.random.default_rng(1))
    assert geo.chamfer_hd95(pts, pts)["chamfer"] == 0.0
    assert geo.chamfer_hd95(pts, pts[:0])["chamfer"] is None


def test_umeyama_exact_recovery():
    rng = np.random.default_rng(3)
    x = rng.normal(size=(500, 3))
    rot = rotation([1, 2, 3], 37)
    y = 1.7 * x @ rot.T + [0.3, -1.0, 2.0]
    sim = geo.umeyama(x, y)
    assert sim.scale == pytest.approx(1.7, rel=1e-9)
    np.testing.assert_allclose(sim.rotation, rot, atol=1e-9)
    np.testing.assert_allclose(sim.translation, [0.3, -1.0, 2.0], atol=1e-9)


def test_icp_recovers_scaled_rotated_ellipsoid():
    gt = uv_sphere(1.0, scale=(1.0, 1.4, 1.9))
    rot = rotation([0.3, 1.0, 0.2], 20)
    rec = transformed(gt, 0.7, rot.T, [0.2, -0.1, 0.15])  # rec -> gt must be scale 1/0.7 and rotation rot
    rng = np.random.default_rng(0)
    src = geo.sample_surface([rec], 20_000, rng)
    dst = geo.sample_surface([gt], 20_000, rng)
    sim = geo.icp_similarity(src, dst)
    assert sim.scale == pytest.approx(1 / 0.7, rel=0.01)
    assert geo.rotation_angle_deg(sim.rotation, rot) < 1.0
    aligned = sim.apply(src)
    assert geo.chamfer_hd95(aligned, dst)["chamfer"] < 0.01 * 1.9


def test_icp_recovers_sphere_scale_and_shift():
    gt = uv_sphere(1.0)
    rec = transformed(gt, 0.5, np.eye(3), [3.0, 1.0, -2.0])
    rng = np.random.default_rng(0)
    sim = geo.icp_similarity(geo.sample_surface([rec], 15_000, rng), geo.sample_surface([gt], 15_000, rng))
    assert sim.scale == pytest.approx(2.0, rel=0.01)
    np.testing.assert_allclose(sim.apply(np.array([[3.0, 1.0, -2.0]]))[0], [0, 0, 0], atol=0.02)


def test_icp_is_robust_to_an_extra_part():
    gt = uv_sphere(1.0, scale=(1.0, 1.3, 1.6))
    rec = transformed(gt, 1.0, np.eye(3), [0.05, 0.0, 0.0])
    bump = uv_sphere(0.15, centre=(0.0, 1.5, 0.0), n_u=24, n_v=12)  # a small blob the GT does not have
    rng = np.random.default_rng(0)
    sim = geo.icp_similarity(geo.sample_surface([rec, bump], 20_000, rng), geo.sample_surface([gt], 20_000, rng))
    assert sim.scale == pytest.approx(1.0, abs=0.03)


# ------------------------------------------------------------------------------------- cameras


def lookat_camera(position, target, size=(640, 480), f_px=900.0, role="front"):
    rot, t = geo.lookat_extrinsics(position, target, [0, 1, 0])
    return {
        "role": role, "R": rot.tolist(), "t": t.tolist(), "focal_px": f_px, "width": size[0], "height": size[1],
        "K": [[f_px, 0, size[0] / 2], [0, f_px, size[1] / 2], [0, 0, 1]],
    }


def scene_camera(position, target, up=(0, 1, 0), f_px=900.0, size=(640, 480), role="front"):
    return {
        "name": f"photo_{role}", "kind": "photo", "source_photo_role": role, "position": list(position),
        "target": list(target), "up": list(up), "fov_y_deg": math.degrees(2 * math.atan(size[1] / 2 / f_px)),
        "width": size[0], "height": size[1], "near": 0.1, "far": 100, "intrinsics_status": "fitted",
        "focal_px": f_px,
    }


def test_camera_errors_identity_and_perturbations():
    target = np.zeros(3)
    gt = lookat_camera([0, 0, 10], target)
    ok = geo.camera_errors([scene_camera([0, 0, 10], target)], [gt], target, None)["front"]
    assert ok["rotation_error_deg"] == pytest.approx(0, abs=1e-6)
    assert ok["position_error_pct_of_distance"] == pytest.approx(0, abs=1e-9)
    assert ok["focal_error_pct"] == pytest.approx(0, abs=1e-9)

    # 5% of the distance sideways, focal +10%, camera orbited 3 degrees around the target.
    side = geo.camera_errors([scene_camera([0.5, 0, 10], target, f_px=990.0)], [gt], target, None)["front"]
    assert side["position_error_pct_of_distance"] == pytest.approx(5.0, rel=1e-6)
    assert side["focal_error_pct"] == pytest.approx(10.0, rel=1e-6)
    yaw = math.radians(3)
    orbit = geo.camera_errors([scene_camera([10 * math.sin(yaw), 0, 10 * math.cos(yaw)], target)], [gt], target, None)
    assert orbit["front"]["rotation_error_deg"] == pytest.approx(3.0, rel=1e-6)


def test_camera_errors_aligned_removes_frame_difference():
    target = np.zeros(3)
    gt = lookat_camera([0, 0, 10], target)
    s, rot, t = 0.5, rotation([0, 1, 0], 25), np.array([1.0, 2.0, -1.0])
    sim = geo.Similarity(s, rot, t)  # rec -> gt: x_gt = s * R * x_rec + t
    rec_pos = rot.T @ (np.array([0.0, 0.0, 10.0]) - t) / s
    rec_target = rot.T @ (target - t) / s
    cam = scene_camera(rec_pos, rec_target, up=rot.T @ np.array([0.0, 1.0, 0.0]))
    absolute = geo.camera_errors([cam], [gt], target, None)["front"]
    aligned = geo.camera_errors([cam], [gt], target, sim)["front"]
    assert absolute["position_error_pct_of_distance"] > 10 and absolute["rotation_error_deg"] > 20
    assert aligned["rotation_error_deg"] == pytest.approx(0, abs=1e-6)
    assert aligned["position_error_pct_of_distance"] == pytest.approx(0, abs=1e-6)


def test_camera_focal_is_normalised_to_gt_image_height():
    target = np.zeros(3)
    gt = lookat_camera([0, 0, 10], target, size=(640, 480), f_px=900.0)
    half = scene_camera([0, 0, 10], target, size=(320, 240), f_px=450.0)  # same camera at half resolution
    assert geo.camera_errors([half], [gt], target, None)["front"]["focal_error_pct"] == pytest.approx(0, abs=1e-9)


# ------------------------------------------------------------------------------------- end to end


def make_gt_dir(tmp_path: Path, meshes: list[Mesh], mpu=0.15) -> Path:
    gt_dir = tmp_path / "subject"
    gt_dir.mkdir()
    write_glb(gt_dir / "geometry.glb", meshes)
    target = np.zeros(3)
    cam = lookat_camera([0, 0, 10], target)
    cam["height"], cam["width"] = 480, 640
    (gt_dir / "ground_truth.json").write_text(
        json.dumps({
            "schema": "parted-ground-truth/1", "subject_id": "unit-sphere", "meters_per_unit": mpu,
            "head_target": [0, 0, 0], "mesh": "geometry.glb", "cameras": [cam],
        })
    )
    return gt_dir


def make_scene_dir(tmp_path: Path, name: str, meshes: list[Mesh], cameras: list[dict], mpu=None) -> Path:
    d = tmp_path / name
    d.mkdir()
    write_glb(d / "geometry.glb", meshes)
    (d / "scene.json").write_text(
        json.dumps({
            "units": {"name": "scene", "meters_per_unit": mpu, "meters_per_unit_status": "unknown" if mpu is None else "estimated"},
            "geometry_file": "geometry.glb", "cameras": cameras,
        })
    )
    return d


def test_run_geometry_and_report(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(geo, "SAMPLES", 40_000)
    head = uv_sphere(1.0, scale=(1.0, 1.3, 1.5))
    ear = Mesh("ear_left", head.vertices[:50] * 0.1 + [1.0, 0.0, -0.3], head.faces[:10] % 50)
    gt_dir = make_gt_dir(tmp_path, [head, ear], mpu=0.1)
    rec = transformed(head, 1.1, np.eye(3), [0.0, 0.0, 0.0])  # reconstruction 10% too big, same frame
    rec_ear = Mesh("ear_left", ear.vertices * 1.1, ear.faces)
    scene = make_scene_dir(tmp_path, "v2", [rec, rec_ear], [scene_camera([0, 0, 10.0], [0, 0, 0])], mpu=0.1 / 1.1 * 1.05)
    out = tmp_path / "out"
    code = main(["geometry", "--gt", str(gt_dir / "ground_truth.json"), "--scene", str(scene), "--out", str(out)])
    assert code == 0
    report = json.loads((out / "geometry" / "unit-sphere.v2.json").read_text())
    shape = report["shape"]
    # Absolute error is about the 10% oversize (mean over the surface, in mm); alignment removes it.
    assert shape["absolute"]["whole"]["chamfer_mm"] > 5 * shape["aligned"]["whole"]["chamfer_mm"]
    floor = shape["sampling_floor"]["whole"]["chamfer_mm"]
    assert 0 < floor < 2.0
    assert shape["aligned"]["whole"]["chamfer_mm"] < 1.5 * floor  # perfect up to the sampling floor
    assert shape["alignment"]["scale"] == pytest.approx(1 / 1.1, rel=0.01)
    assert shape["aligned"]["face"]["chamfer_mm"] is not None
    assert shape["absolute"]["face"]["n_a"] > 0
    # Scale: raw compares mpu directly; physical uses the alignment scale (0.1/1.1 * 1.05 vs 0.1 * (1/1.1) -> +5 %).
    assert report["scale"]["raw_error_pct"] == pytest.approx(100 * (0.1 / 1.1 * 1.05 - 0.1) / 0.1)
    assert report["scale"]["physical_error_pct"] == pytest.approx(5.0, abs=0.7)
    cams = report["cameras"]
    assert cams["aligned"]["front"]["focal_error_pct"] == pytest.approx(0, abs=1e-6)
    assert report["provenance"]["gt_mesh_sha256"] != report["provenance"]["scene_mesh_sha256"]
    assert "SINTETICO" in (out / "report.md").read_text(encoding="utf-8")
    summary = json.loads((out / "report.json").read_text())["geometry_synthetic"][0]
    assert summary["subject_id"] == "unit-sphere" and summary["label"] == "v2"
    capsys.readouterr()


def test_scale_is_null_without_meters_per_unit(tmp_path, monkeypatch):
    monkeypatch.setattr(geo, "SAMPLES", 40_000)
    head = uv_sphere(1.0)
    gt_dir = make_gt_dir(tmp_path, [head])
    scene = make_scene_dir(tmp_path, "v1", [head], [])
    _, report = geo.run_geometry(gt_dir / "ground_truth.json", scene, tmp_path / "out", "v1")
    assert report["scale"]["raw_error_pct"] is None and report["scale"]["physical_error_pct"] is None
    floor = report["shape"]["sampling_floor"]["whole"]["chamfer_mm"]
    assert report["shape"]["absolute"]["whole"]["chamfer_mm"] == pytest.approx(floor, rel=0.3)  # identical meshes
    assert report["cameras"]["absolute"] == {}


def test_regenerate_without_geometry_has_no_geometry_section(tmp_path):
    md, js = regenerate(tmp_path)
    assert "verità SINTETICA" not in md.read_text(encoding="utf-8")
    assert "geometry_synthetic" not in json.loads(js.read_text())
