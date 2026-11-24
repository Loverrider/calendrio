"""Geometry, pose, focal and scale error of an exported Parted scene against a synthetic ground truth.

Definitions (also in docs/validation/README.md):
- Surfaces are sampled uniformly by area (fixed seed) from the triangle meshes of geometry.glb.
- Chamfer = 0.5 * (mean d(A -> B) + mean d(B -> A)); HD95 = max(p95 d(A -> B), p95 d(B -> A)); d = distance to
  the nearest sample of the other surface. Reported in GT scene units and in mm (GT meters_per_unit).
- "absolute": the reconstruction is compared as it is (both scenes are assumed to share the scene axes and
  origin). "aligned": after the best similarity (scale, rotation, translation) found by ICP, see `icp_similarity`.
- `sampling_floor`: the same GT surface sampled twice; no reconstruction can score below it (about 0.4-0.6 mm).
- Regions: "whole" = every mesh node; "face" = points of the `head` node in front of the ear plane (z > mean z of
  the GT ear nodes, else the head bbox centre z, in the GT frame), measured against the other head node surface.
- Cameras: every scene camera with `source_photo_role` is compared with the GT camera of that role. Rotation
  error = angle of R_rec R_gt^T; position error = |C_rec - C_gt| / |C_gt - head target| in %; focal error =
  (f_rec - f_gt) / f_gt in %, both focals in pixels normalised to the GT image height.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy.spatial import cKDTree

from .common import BenchError, git_info, package_versions, sha256_file, write_json
from .glb import GlbError, Mesh, read_meshes

GEOMETRY_SCHEMA = "parted-geometry-report/1"
GROUND_TRUTH_SCHEMA = "parted-ground-truth/1"
SAMPLES = 200_000
ICP_SAMPLES = 20_000
SEED = 0


# --------------------------------------------------------------------------------------- sampling


def sample_surface(meshes: list[Mesh], count: int, rng: np.random.Generator) -> np.ndarray:
    """`count` points uniformly distributed (by area) over all triangles of `meshes`."""
    tri = np.concatenate([m.vertices[m.faces] for m in meshes if len(m.faces)], axis=0)  # (T, 3, 3)
    if len(tri) == 0:
        raise BenchError("mesh has no triangles")
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area = 0.5 * np.linalg.norm(cross, axis=1)
    total = float(area.sum())
    if not total > 0:
        raise BenchError("mesh has zero surface area")
    cum = np.cumsum(area) / total
    pick = np.minimum(np.searchsorted(cum, rng.random(count)), len(tri) - 1)
    r1, r2 = np.sqrt(rng.random(count))[:, None], rng.random(count)[:, None]
    a, b, c = tri[pick, 0], tri[pick, 1], tri[pick, 2]
    return (1.0 - r1) * a + r1 * (1.0 - r2) * b + r1 * r2 * c


# --------------------------------------------------------------------------------------- distances


def directed_distances(a: np.ndarray, b_tree: cKDTree) -> np.ndarray:
    return b_tree.query(a, workers=1)[0]


def chamfer_hd95(a: np.ndarray, b: np.ndarray, a_tree: cKDTree | None = None, b_tree: cKDTree | None = None) -> dict:
    """Chamfer (mean of both directed means) and HD95 (max of both directed 95th percentiles).

    `a_tree` / `b_tree` are the surfaces the points of `b` / `a` are measured against (default: `a` / `b` itself);
    a region subset can thus be measured against the full surface of the other mesh."""
    if len(a) == 0 or len(b) == 0:
        return {"chamfer": None, "hd95": None, "n_a": len(a), "n_b": len(b)}
    d_ab = directed_distances(a, b_tree or cKDTree(b))
    d_ba = directed_distances(b, a_tree or cKDTree(a))
    return {
        "chamfer": 0.5 * (float(d_ab.mean()) + float(d_ba.mean())),
        "hd95": max(float(np.percentile(d_ab, 95)), float(np.percentile(d_ba, 95))),
        "n_a": len(a),
        "n_b": len(b),
    }


# --------------------------------------------------------------------------------------- alignment


@dataclass
class Similarity:
    scale: float
    rotation: np.ndarray  # (3, 3)
    translation: np.ndarray  # (3,)
    iterations: int = 0
    rmse: float = 0.0

    def apply(self, points: np.ndarray) -> np.ndarray:
        return self.scale * (np.asarray(points, dtype=np.float64) @ self.rotation.T) + self.translation

    @property
    def rotation_deg(self) -> float:
        return rotation_angle_deg(self.rotation, np.eye(3))


def umeyama(src: np.ndarray, dst: np.ndarray) -> Similarity:
    """Least-squares similarity src -> dst for corresponding 3D points (no reflection)."""
    mu_s, mu_d = src.mean(axis=0), dst.mean(axis=0)
    xs, xd = src - mu_s, dst - mu_d
    u, d, vt = np.linalg.svd(xd.T @ xs / len(src))
    sign = np.eye(3)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        sign[2, 2] = -1.0
    rot = u @ sign @ vt
    var_s = float((xs**2).sum() / len(src))
    scale = float((d * np.diag(sign)).sum() / var_s) if var_s > 0 else 1.0
    return Similarity(scale, rot, mu_d - scale * rot @ mu_s)


def _compose(outer: Similarity, inner: Similarity) -> Similarity:
    """x -> outer(inner(x))."""
    return Similarity(
        outer.scale * inner.scale,
        outer.rotation @ inner.rotation,
        outer.scale * outer.rotation @ inner.translation + outer.translation,
    )


def icp_similarity(
    src: np.ndarray, dst: np.ndarray, *, max_iter: int = 200, trim: float = 0.9, tol: float = 1e-9
) -> Similarity:
    """Symmetric trimmed ICP with scale, mapping `src` onto `dst`.

    There are no known correspondences, so they are re-estimated at every iteration. Initialisation: identity
    rotation (both scenes use the scene axes), scale = ratio of the bounding-box diagonals, translation =
    bounding-box centres. Each iteration pairs every src point with its nearest dst point and every dst point
    with its nearest src point (both directions, so the scale cannot collapse onto a subset), keeps the closest
    `trim` fraction of each (robust to missing or extra parts) and solves the pairs with Umeyama.
    """
    ext_s, ext_d = np.ptp(src, axis=0), np.ptp(dst, axis=0)
    s0 = float(np.linalg.norm(ext_d) / np.linalg.norm(ext_s))
    centre_s, centre_d = (src.max(0) + src.min(0)) / 2, (dst.max(0) + dst.min(0)) / 2
    current = Similarity(s0, np.eye(3), centre_d - s0 * centre_s)
    dst_tree = cKDTree(dst)
    previous = math.inf
    rmse = 0.0
    for iteration in range(1, max_iter + 1):
        moved = current.apply(src)
        d_fwd, i_fwd = dst_tree.query(moved, workers=1)
        d_bwd, i_bwd = cKDTree(moved).query(dst, workers=1)
        keep_f = d_fwd <= np.quantile(d_fwd, trim)
        keep_b = d_bwd <= np.quantile(d_bwd, trim)
        pairs_src = np.concatenate([moved[keep_f], moved[i_bwd[keep_b]]])
        pairs_dst = np.concatenate([dst[i_fwd[keep_f]], dst[keep_b.nonzero()[0]]])
        step = umeyama(pairs_src, pairs_dst)
        current = _compose(step, current)
        rmse = float(np.sqrt(np.mean(np.sum((step.apply(pairs_src) - pairs_dst) ** 2, axis=1))))
        if abs(previous - rmse) <= tol * max(1.0, float(np.linalg.norm(ext_d))):
            break
        previous = rmse
    current.iterations, current.rmse = iteration, rmse
    return current


def rotation_angle_deg(a: np.ndarray, b: np.ndarray) -> float:
    """Angle of the relative rotation a b^T in degrees."""
    cos = (np.trace(a @ b.T) - 1.0) / 2.0
    return math.degrees(math.acos(float(np.clip(cos, -1.0, 1.0))))


# --------------------------------------------------------------------------------------- cameras


def lookat_extrinsics(position, target, up) -> tuple[np.ndarray, np.ndarray]:
    """(R, t) scene -> OpenCV camera (x right, y down, z forward) for a scene.json look-at camera."""
    pos = np.asarray(position, dtype=np.float64)
    f = np.asarray(target, dtype=np.float64) - pos
    f /= np.linalg.norm(f)
    right = np.cross(f, np.asarray(up, dtype=np.float64))
    right /= np.linalg.norm(right)
    rot = np.stack([right, -np.cross(right, f), f])
    return rot, -rot @ pos


def scene_camera_focal_px(cam: dict) -> float:
    if cam.get("focal_px"):
        return float(cam["focal_px"])
    return (cam["height"] / 2.0) / math.tan(math.radians(cam["fov_y_deg"]) / 2.0)


def camera_errors(
    scene_cams: list[dict], gt_cams: list[dict], head_target: np.ndarray, similarity: Similarity | None
) -> dict[str, dict]:
    """Per-role pose/focal errors; `similarity` (rec frame -> GT frame) is applied to the cameras when given."""
    by_role = {c["role"]: c for c in gt_cams}
    out: dict[str, dict] = {}
    for cam in scene_cams:
        role = cam.get("source_photo_role")
        if role is None:
            continue
        gt = by_role.get(role)
        if gt is None:
            out[role] = {"error": f"no ground-truth camera with role {role!r}"}
            continue
        rot, t = lookat_extrinsics(cam["position"], cam["target"], cam["up"])
        centre = -rot.T @ t
        if similarity is not None:
            centre = similarity.apply(centre[None, :])[0]
            rot = rot @ similarity.rotation.T
        rot_gt, t_gt = np.array(gt["R"]), np.array(gt["t"])
        centre_gt = -rot_gt.T @ t_gt
        distance = float(np.linalg.norm(centre_gt - head_target))
        focal = scene_camera_focal_px(cam) * gt["height"] / cam["height"]
        out[role] = {
            "rotation_error_deg": rotation_angle_deg(rot, rot_gt),
            "position_error_pct_of_distance": 100.0 * float(np.linalg.norm(centre - centre_gt)) / distance,
            "focal_error_pct": 100.0 * (focal - gt["focal_px"]) / gt["focal_px"],
            "intrinsics_status": cam.get("intrinsics_status"),
        }
    return out


# --------------------------------------------------------------------------------------- scenes


def load_ground_truth(path: Path) -> dict:
    try:
        gt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BenchError(f"cannot read ground truth {path}: {exc}") from exc
    if gt.get("schema") != GROUND_TRUTH_SCHEMA:
        raise BenchError(f"{path}: expected schema {GROUND_TRUTH_SCHEMA!r}, found {gt.get('schema')!r}")
    return gt


def load_scene_json(scene_dir: Path) -> dict:
    path = scene_dir / "scene.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BenchError(f"cannot read {path}: {exc}") from exc


def _nodes(meshes: list[Mesh], name: str) -> list[Mesh]:
    return [m for m in meshes if m.name == name]


def ear_plane_z(gt_meshes: list[Mesh]) -> float:
    ears = [m for m in gt_meshes if m.name in ("ear_left", "ear_right")]
    if ears:
        return float(np.mean([(m.vertices[:, 2].min() + m.vertices[:, 2].max()) / 2 for m in ears]))
    head = _nodes(gt_meshes, "head") or gt_meshes
    return float(np.mean([(m.vertices[:, 2].min() + m.vertices[:, 2].max()) / 2 for m in head]))


def _mm(block: dict, mm_per_unit: float) -> dict:
    out = dict(block)
    for key in ("chamfer", "hd95"):
        out[f"{key}_units"] = block[key]
        out[f"{key}_mm"] = None if block[key] is None else block[key] * mm_per_unit
        del out[key]
    return out


def shape_metrics(
    gt_meshes: list[Mesh],
    rec_meshes: list[Mesh],
    mm_per_unit: float,
    samples: int | None = None,
    seed: int = SEED,
) -> tuple[dict, Similarity]:
    """Whole-head and face-region metrics, absolute and after the ICP similarity. Returns (metrics, similarity)."""
    samples = samples or SAMPLES
    rng = np.random.default_rng(seed)
    gt_whole = sample_surface(gt_meshes, samples, rng)
    rec_whole = sample_surface(rec_meshes, samples, rng)
    gt_head_meshes = _nodes(gt_meshes, "head") or gt_meshes
    rec_head_meshes = _nodes(rec_meshes, "head") or rec_meshes
    gt_head = sample_surface(gt_head_meshes, samples, rng)
    rec_head = sample_surface(rec_head_meshes, samples, rng)

    sub = np.random.default_rng(seed + 1)
    pick_rec = rec_whole[sub.choice(len(rec_whole), min(ICP_SAMPLES, len(rec_whole)), replace=False)]
    pick_gt = gt_whole[sub.choice(len(gt_whole), min(ICP_SAMPLES, len(gt_whole)), replace=False)]
    sim = icp_similarity(pick_rec, pick_gt)

    z_ear = ear_plane_z(gt_meshes)
    gt_tree_whole, gt_tree_head = cKDTree(gt_whole), cKDTree(gt_head)
    gt_face = gt_head[gt_head[:, 2] > z_ear]
    result: dict[str, Any] = {"ear_plane_z": z_ear}
    # Sampling floor: the same GT surface sampled twice. A perfect reconstruction cannot score below it.
    again = np.random.default_rng(seed + 2)
    gt_whole_b = sample_surface(gt_meshes, samples, again)
    gt_head_b = sample_surface(gt_head_meshes, samples, again)
    gt_face_b = gt_head_b[gt_head_b[:, 2] > z_ear]
    result["sampling_floor"] = {
        "whole": _mm(chamfer_hd95(gt_whole, gt_whole_b, a_tree=gt_tree_whole), mm_per_unit),
        "face": _mm(
            chamfer_hd95(gt_face, gt_face_b, a_tree=gt_tree_head, b_tree=cKDTree(gt_head_b)), mm_per_unit
        ),
    }
    for label, transform in (("absolute", None), ("aligned", sim)):
        rec_w = rec_whole if transform is None else transform.apply(rec_whole)
        rec_h = rec_head if transform is None else transform.apply(rec_head)
        rec_face = rec_h[rec_h[:, 2] > z_ear]
        whole = chamfer_hd95(gt_whole, rec_w, a_tree=gt_tree_whole)
        # Face region: region points against the full head surface of the other mesh.
        face = chamfer_hd95(gt_face, rec_face, a_tree=gt_tree_head, b_tree=cKDTree(rec_h) if len(rec_h) else None)
        result[label] = {"whole": _mm(whole, mm_per_unit), "face": _mm(face, mm_per_unit)}
    result["alignment"] = {
        "scale": sim.scale,
        "rotation_deg": sim.rotation_deg,
        "rotation": sim.rotation.tolist(),
        "translation": sim.translation.tolist(),
        "iterations": sim.iterations,
        "rmse_units": sim.rmse,
        "method": "symmetric trimmed ICP with scale (trim 0.9), init: identity rotation, bbox-diagonal scale, bbox centres",
    }
    return result, sim


def scale_error(scene_units: dict, gt_mpu: float, similarity: Similarity) -> dict:
    """Metric scale error. `raw` compares meters_per_unit directly; `physical` accounts for the unit change.

    One reconstruction unit corresponds to `similarity.scale` GT units, i.e. `scale * gt_mpu` metres, so the ideal
    reconstruction meters_per_unit is `scale * gt_mpu` and the physical error is mpu_rec / (scale * gt_mpu) - 1.
    """
    mpu = scene_units.get("meters_per_unit")
    out: dict[str, Any] = {
        "gt_meters_per_unit": gt_mpu,
        "scene_meters_per_unit": mpu,
        "scene_status": scene_units.get("meters_per_unit_status"),
        "raw_error_pct": None,
        "physical_error_pct": None,
    }
    if mpu:
        out["raw_error_pct"] = 100.0 * (mpu - gt_mpu) / gt_mpu
        out["physical_error_pct"] = 100.0 * (mpu / (similarity.scale * gt_mpu) - 1.0)
    return out


def run_geometry(gt_path: Path, scene_dir: Path, out_dir: Path, label: str | None = None) -> tuple[Path, dict]:
    gt = load_ground_truth(gt_path)
    gt_dir = gt_path.parent
    scene = load_scene_json(scene_dir)
    mesh_gt = gt_dir / gt.get("mesh", "geometry.glb")
    mesh_rec = scene_dir / scene.get("geometry_file", "geometry.glb")
    try:
        gt_meshes, rec_meshes = read_meshes(mesh_gt), read_meshes(mesh_rec)
    except (OSError, GlbError, KeyError) as exc:
        raise BenchError(f"cannot read geometry: {exc}") from exc
    if not gt_meshes or not rec_meshes:
        raise BenchError("a mesh file contains no triangle meshes")

    gt_mpu = float(gt["meters_per_unit"])
    shape, sim = shape_metrics(gt_meshes, rec_meshes, gt_mpu * 1000.0)
    head_target = np.array(gt["head_target"], dtype=np.float64)
    label = label or scene_dir.resolve().name
    report = {
        "schema": GEOMETRY_SCHEMA,
        "synthetic": True,
        "subject_id": gt.get("subject_id", gt_dir.name),
        "label": label,
        "gt_meters_per_unit": gt_mpu,
        "shape": shape,
        "cameras": {
            "absolute": camera_errors(scene["cameras"], gt["cameras"], head_target, None),
            "aligned": camera_errors(scene["cameras"], gt["cameras"], head_target, sim),
        },
        "scale": scale_error(scene.get("units", {}), gt_mpu, sim),
        "provenance": {
            "gt_mesh_sha256": sha256_file(mesh_gt),
            "scene_mesh_sha256": sha256_file(mesh_rec),
            "samples": SAMPLES,
            "seed": SEED,
            "git": git_info(),
            "packages": package_versions(),
        },
    }
    target = out_dir / "geometry" / f"{report['subject_id']}.{label}.json"
    write_json(target, report)
    return target, report
