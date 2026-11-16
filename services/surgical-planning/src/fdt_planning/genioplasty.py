"""Sliding/advancement genioplasty model: rigid motion of a chin bone segment, bonded soft tissue.

MODEL AND LIMITATIONS (stated plainly)
* The chin segment is the set of bone mesh nodes on the positive side of the osteotomy plane and within
  ``roi_radius_mm`` of ``plane_point_mm``; it moves rigidly (rotation about its centroid, then translation).
  All other bone nodes are fixed.
* Soft tissue is PERFECTLY BONDED to bone through shared mesh nodes. No sliding, no periosteal
  detachment, no muscle action/pull, no gap or bone-step modelling, no gravity, no swelling.
* Homogeneous soft tissue with generic literature parameters (not patient specific).
* Voxel-conforming (staircase) tet mesh of the given edge length; bone tets that straddle the plane are
  sheared by the prescribed motion (they are fully prescribed and not part of the solution).
* Results are ESTIMATES and are not clinically validated.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from scipy.spatial.transform import Rotation

from fdt_biomechanics import (
    Material, SolveResult, SolverOptions, TetMesh, build_tet_mesh_from_labels, check_mesh_quality,
    interpolate_displacement, literature_bone, literature_soft_tissue, solve_static,
)

from .procedures import DATA_STATUS, NOT_VALIDATED_WARNING, Procedure, VolumeGeometry, as_geometry, register_procedure

MAX_TRANSLATION_MM = 20.0
MAX_ROTATION_DEG = 30.0


def _vec3(v, name):
    a = np.asarray(v, dtype=float)
    if a.shape != (3,):
        raise ValueError(f"{name} must have 3 components, got shape {a.shape}")
    if not np.all(np.isfinite(a)):
        raise ValueError(f"{name} must be finite, got {a.tolist()}")
    return tuple(float(x) for x in a)


@dataclass
class GenioplastyPlan:
    """Osteotomy plane + rigid motion of the chin segment (LPS mm, degrees).

    ``plane_normal`` points towards the mobilised segment (segment = positive side of the plane).
    Guards (ValueError): zero/non-finite normal, non-finite numbers, ``|translation| > 20 mm``,
    any ``|rotation component| > 30 deg``, ``roi_radius_mm <= 0``.
    ``rotation_deg`` is (rx, ry, rz): extrinsic XYZ Euler angles about the segment centroid.
    """

    plane_point_mm: tuple
    plane_normal: tuple
    translation_mm: tuple = (0.0, 0.0, 0.0)
    rotation_deg: tuple = (0.0, 0.0, 0.0)
    roi_radius_mm: float = 40.0
    basis: str = "USER_DEFINED"

    def __post_init__(self):
        self.plane_point_mm = _vec3(self.plane_point_mm, "plane_point_mm")
        self.plane_normal = _vec3(self.plane_normal, "plane_normal")
        self.translation_mm = _vec3(self.translation_mm, "translation_mm")
        self.rotation_deg = _vec3(self.rotation_deg, "rotation_deg")
        if not math.isfinite(float(self.roi_radius_mm)) or float(self.roi_radius_mm) <= 0:
            raise ValueError(f"roi_radius_mm must be a positive finite number, got {self.roi_radius_mm}")
        self.roi_radius_mm = float(self.roi_radius_mm)
        n = np.linalg.norm(self.plane_normal)
        if n < 1e-9:
            raise ValueError("plane_normal must be non-zero (it defines the osteotomy plane orientation)")
        self.plane_normal = tuple(float(x) for x in np.asarray(self.plane_normal) / n)
        t = np.linalg.norm(self.translation_mm)
        if t > MAX_TRANSLATION_MM:
            raise ValueError(
                f"|translation| = {t:.1f} mm exceeds the {MAX_TRANSLATION_MM:.0f} mm guard: genioplasty advancements "
                "beyond this are outside the range this model supports"
            )
        if max(abs(r) for r in self.rotation_deg) > MAX_ROTATION_DEG:
            raise ValueError(
                f"rotation {self.rotation_deg} deg exceeds the {MAX_ROTATION_DEG:.0f} deg per-axis guard of this model"
            )

    @property
    def is_zero(self) -> bool:
        return not np.any(self.translation_mm) and not np.any(self.rotation_deg)

    def to_dict(self) -> dict:
        return {
            "plane_point_mm": list(self.plane_point_mm),
            "plane_normal": list(self.plane_normal),
            "translation_mm": list(self.translation_mm),
            "rotation_deg": list(self.rotation_deg),
            "roi_radius_mm": self.roi_radius_mm,
            "basis": self.basis,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "GenioplastyPlan":
        return cls(
            d["plane_point_mm"], d["plane_normal"], d.get("translation_mm", (0, 0, 0)),
            d.get("rotation_deg", (0, 0, 0)), d.get("roi_radius_mm", 40.0), d.get("basis", "USER_DEFINED"),
        )


@dataclass
class DefaultPlan:
    """Result of :func:`default_genioplasty_plan`. ``plan`` is None (with ``reason``) when unavailable."""

    plan: Optional[GenioplastyPlan]
    basis: str = "HEURISTIC_UNREVIEWED"
    reason: Optional[str] = None
    rationale: Optional[str] = None

    @property
    def available(self) -> bool:
        return self.plan is not None

    def to_dict(self) -> dict:
        return {
            "available": self.available,
            "reason": self.reason,
            "plan": self.plan.to_dict() if self.plan else None,
            "basis": self.basis,
            "rationale": self.rationale,
        }


def default_genioplasty_plan(labels_zyx: np.ndarray, geometry, bone_label: int) -> DefaultPlan:
    """Transparent heuristic default plan (UNREVIEWED; a clinician must review/replace it).

    Anterior = -y (LPS), superior = +z. Using the bone voxels: take the lowest 12% of the bone bounding-box
    height; of those, the most anterior 35% (by y); the plane point is the centroid (x,y) of that region
    at z = zmin + 12% of the height; the plane normal points inferior (0,0,-1) so the chin (below the
    plane) is the positive side; translation = 5 mm anterior (0,-5,0); no rotation; the ROI radius is
    1.25x the largest distance from the plane point to that region (min 15 mm).
    """
    geo = as_geometry(geometry)
    lab = np.asarray(labels_zyx)
    mask = lab == bone_label
    if not mask.any():
        return DefaultPlan(None, reason=f"bone label {bone_label} is absent from the label volume")
    idx = np.argwhere(mask)[:, ::-1].astype(float)  # (x,y,z) indices
    pts = geo.index_to_world(idx)
    zmin, zmax = pts[:, 2].min(), pts[:, 2].max()
    h = zmax - zmin
    if h <= 0:
        return DefaultPlan(None, reason="bone label has zero vertical extent")
    z_plane = zmin + 0.12 * h
    low = pts[pts[:, 2] <= z_plane]
    ymin, ymax = low[:, 1].min(), low[:, 1].max()
    ant = low[low[:, 1] <= ymin + 0.35 * (ymax - ymin)]
    c = ant.mean(axis=0)
    p = np.array([c[0], c[1], z_plane])
    radius = max(15.0, 1.25 * float(np.linalg.norm(ant - p, axis=1).max()))
    plan = GenioplastyPlan(tuple(p), (0, 0, -1), (0, -5, 0), (0, 0, 0), radius, basis="HEURISTIC_UNREVIEWED")
    rationale = (
        f"lowest 12% of the bone bounding-box height (z <= {z_plane:.1f} mm), most anterior 35% in y; "
        "plane normal inferior, 5 mm anterior advancement. Heuristic, not reviewed by a clinician."
    )
    return DefaultPlan(plan, "HEURISTIC_UNREVIEWED", None, rationale)


# --------------------------------------------------------------------------------------------------
def rigid_matrix(centroid: np.ndarray, rotation_deg, translation_mm) -> np.ndarray:
    """4x4 matrix M with x' = c + R (x - c) + t."""
    R = Rotation.from_euler("xyz", rotation_deg, degrees=True).as_matrix()
    M = np.eye(4)
    M[:3, :3] = R
    M[:3, 3] = np.asarray(centroid) - R @ np.asarray(centroid) + np.asarray(translation_mm)
    return M


def segment_predicate(points: np.ndarray, plan: GenioplastyPlan) -> np.ndarray:
    """True for points on the positive side of the plane and within the ROI sphere."""
    d = np.asarray(points, float) - np.asarray(plan.plane_point_mm)
    return (d @ np.asarray(plan.plane_normal) > 0) & (np.linalg.norm(d, axis=1) <= plan.roi_radius_mm)


@dataclass
class GenioplastyProblem:
    """Prepared (meshed) problem; reusable across material samples."""

    mesh: TetMesh
    plan: GenioplastyPlan
    bone_label: int
    soft_label: int
    moved_nodes: np.ndarray
    bone_nodes: np.ndarray
    dirichlet: dict
    segment_centroid: np.ndarray
    matrix: np.ndarray
    quality_before: object
    domain: Optional[dict] = None  # computational-domain crop record (None = whole volume meshed)
    artificial_nodes: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int64))


DEFAULT_DOMAIN_MARGIN_MM = 60.0


def compute_domain_crop(shape_zyx, geo: VolumeGeometry, plan: GenioplastyPlan, margin_mm: float) -> dict:
    """Axis-aligned *index* box (clamped to the volume) containing the sphere of radius
    ``roi_radius_mm + margin_mm`` around ``plane_point_mm``. Works for any (also rotated) direction matrix:
    the box is axis-aligned in voxel-index space, so the crop is a plain array slice.

    Returns ``lo_xyz``/``hi_xyz`` (hi exclusive), the cropped grid origin (world, mm) and which faces of the box
    are interior to the original volume (the artificial cut)."""
    if margin_mm is None or not math.isfinite(float(margin_mm)) or margin_mm < 0:
        raise ValueError(f"domain_margin_mm must be a non-negative finite number or None, got {margin_mm}")
    D = np.asarray(geo.direction, float).reshape(3, 3)
    s = np.asarray(geo.spacing_mm, float)
    o = np.asarray(geo.origin_mm, float)
    n_xyz = np.asarray(shape_zyx, int)[::-1]
    Dinv = np.linalg.inv(D)
    c = (Dinv @ (np.asarray(plan.plane_point_mm) - o)) / s
    r = plan.roi_radius_mm + float(margin_mm)
    half = r * np.linalg.norm(Dinv, axis=1) / s
    lo = np.clip(np.floor(c - half).astype(int), 0, n_xyz)
    hi = np.clip(np.ceil(c + half).astype(int) + 1, 0, n_xyz)
    if np.any(hi <= lo):
        raise ValueError("plane_point_mm lies far outside the image volume: the sphere of radius roi_radius_mm + "
                         "domain_margin_mm around it does not intersect the volume")
    faces = []
    for a, name in enumerate("xyz"):
        if lo[a] > 0:
            faces.append(name + "-")
        if hi[a] < n_xyz[a]:
            faces.append(name + "+")
    return {
        "margin_mm": float(margin_mm), "lo_xyz": lo, "hi_xyz": hi, "origin_mm": o + D @ (lo * s),
        "cut_faces": faces, "original_shape_zyx": [int(v) for v in shape_zyx],
    }


def estimate_free_dofs(problem: "GenioplastyProblem") -> int:
    """Number of unknown displacement components (what the sparse solve will have to determine)."""
    N = problem.mesh.n_nodes
    if not problem.dirichlet:
        return 3 * N
    keys = np.fromiter(problem.dirichlet.keys(), dtype=np.int64, count=len(problem.dirichlet))
    vals = np.asarray([problem.dirichlet[int(k)] for k in keys], dtype=float).reshape(-1, 3)
    prescribed = np.zeros((N, 3), dtype=bool)
    prescribed[keys] = ~np.isnan(vals)
    return int((~prescribed).sum())


def prepare_genioplasty(labels_zyx, geometry, bone_label, soft_label, plan: GenioplastyPlan, target_edge_mm=4.0,
                        domain_margin_mm: Optional[float] = DEFAULT_DOMAIN_MARGIN_MM):
    geo = as_geometry(geometry)
    labels_zyx = np.asarray(labels_zyx)
    domain = None
    mesh_geo = geo
    if domain_margin_mm is not None:
        crop = compute_domain_crop(labels_zyx.shape, geo, plan, domain_margin_mm)
        lo, hi = crop["lo_xyz"], crop["hi_xyz"]
        labels_zyx = labels_zyx[lo[2]:hi[2], lo[1]:hi[1], lo[0]:hi[0]]
        mesh_geo = VolumeGeometry(geo.spacing_mm, tuple(crop["origin_mm"]), geo.direction)
        domain = crop
        if not np.any(labels_zyx == bone_label):
            raise ValueError(
                f"no bone (label {bone_label}) lies within roi_radius_mm + domain_margin_mm = "
                f"{plan.roi_radius_mm + float(domain_margin_mm):.0f} mm of plane_point_mm: the osteotomy plane is far "
                "from the bone. Check plane_point_mm (LPS mm) and the ROI radius.")
    mesh = build_tet_mesh_from_labels(
        labels_zyx, mesh_geo.spacing_mm, mesh_geo.origin_mm, np.asarray(mesh_geo.direction),
        [bone_label, soft_label], target_edge_mm
    )
    if bone_label not in set(mesh.cell_label.tolist()):
        raise ValueError(f"bone label {bone_label} produced no mesh cells (too small for target_edge_mm={target_edge_mm}?)")
    if soft_label not in set(mesh.cell_label.tolist()):
        raise ValueError(f"soft-tissue label {soft_label} produced no mesh cells")
    bone_nodes = mesh.nodes_of_label(bone_label)
    sel = segment_predicate(mesh.nodes[bone_nodes], plan)
    moved = bone_nodes[sel]
    if len(moved) == 0:
        raise ValueError(
            "the chin segment is empty: no bone node lies on the positive side of the osteotomy plane within "
            f"roi_radius_mm={plan.roi_radius_mm}. Check plane_point_mm, the direction of plane_normal "
            "(it must point towards the chin segment) and the ROI radius."
        )
    if len(moved) == len(bone_nodes):
        raise ValueError(
            "the chin segment would be the ENTIRE bone (all bone nodes are on the mobilised side): move the "
            "osteotomy plane or reduce roi_radius_mm so that part of the bone stays fixed."
        )
    centroid = mesh.nodes[moved].mean(axis=0)
    M = rigid_matrix(centroid, plan.rotation_deg, plan.translation_mm)
    x = mesh.nodes[moved]
    disp_moved = (x @ M[:3, :3].T + M[:3, 3]) - x
    dirichlet = {int(n): np.zeros(3) for n in bone_nodes}
    for n, dv in zip(moved, disp_moved):
        dirichlet[int(n)] = dv
    artificial = np.zeros(0, dtype=np.int64)
    if domain is not None:
        artificial = _artificial_boundary_nodes(mesh, mesh_geo, domain, labels_zyx.shape)
        clash = np.intersect1d(artificial, moved)
        if len(clash):
            raise ValueError(
                f"{len(clash)} mobilised bone node(s) lie on the artificial domain boundary; increase domain_margin_mm")
        for n in artificial:
            dirichlet.setdefault(int(n), np.zeros(3))  # on top of the bone conditions (bone nodes stay as they are)
        size = ((domain["hi_xyz"] - domain["lo_xyz"]) * np.asarray(geo.spacing_mm)).tolist()
        domain = {
            "margin_mm": domain["margin_mm"], "cut_faces": list(domain["cut_faces"]),
            "index_box_xyz": {"lo": domain["lo_xyz"].tolist(), "hi_exclusive": domain["hi_xyz"].tolist()},
            "original_shape_zyx": domain["original_shape_zyx"], "cropped_shape_zyx": list(labels_zyx.shape),
            "cropped_origin_mm": [float(v) for v in domain["origin_mm"]], "extent_mm_xyz": [float(v) for v in size],
            "n_artificially_fixed_nodes": int(len(artificial)),
            "_geo": mesh_geo,
        }
    return GenioplastyProblem(
        mesh, plan, bone_label, soft_label, moved, bone_nodes, dirichlet, centroid, M,
        check_mesh_quality(mesh.nodes, mesh.tets), domain=domain, artificial_nodes=artificial,
    )


def _artificial_boundary_nodes(mesh: TetMesh, mesh_geo: VolumeGeometry, domain: dict, cropped_shape_zyx) -> np.ndarray:
    """Mesh nodes lying on crop faces that are interior to the original volume (cell faces sit at index -0.5 and n-0.5)."""
    D = np.asarray(mesh_geo.direction, float)
    s = np.asarray(mesh_geo.spacing_mm, float)
    idx = np.linalg.solve(D, (mesh.nodes - np.asarray(mesh_geo.origin_mm)).T).T / s  # (N,3) xyz
    n_xyz = np.asarray(cropped_shape_zyx)[::-1]
    on = np.zeros(len(mesh.nodes), dtype=bool)
    tol = 1e-6
    for f in domain["cut_faces"]:
        a = "xyz".index(f[0])
        target = -0.5 if f[1] == "-" else n_xyz[a] - 0.5
        on |= np.abs(idx[:, a] - target) < tol
    return np.flatnonzero(on).astype(np.int64)


def _outside_domain_mask(points: np.ndarray, problem: "GenioplastyProblem") -> np.ndarray:
    """Points beyond a *cut* face of the cropped box (faces on the original volume boundary are not tested)."""
    d = problem.domain
    out = np.zeros(len(points), dtype=bool)
    if d is None or not d["cut_faces"]:
        return out
    geo = d["_geo"]
    D = np.asarray(geo.direction, float)
    s = np.asarray(geo.spacing_mm, float)
    idx = np.linalg.solve(D, (points - np.asarray(d["cropped_origin_mm"])).T).T / s
    n_xyz = np.asarray(d["cropped_shape_zyx"])[::-1]
    for f in d["cut_faces"]:
        a = "xyz".index(f[0])
        out |= (idx[:, a] < -0.5) if f[1] == "-" else (idx[:, a] > n_xyz[a] - 0.5)
    return out


def default_materials(model: str = "neo_hookean") -> dict:
    return {"bone": literature_bone(), "soft": literature_soft_tissue(model)}


@dataclass
class ProcedureResult:
    procedure: str
    plan: GenioplastyPlan
    solve: SolveResult
    displacement_at_points: np.ndarray
    inside_mask: np.ndarray
    moved_node_count: int
    moved_nodes: np.ndarray
    segment_centroid: np.ndarray
    rigid_matrix: np.ndarray
    mesh_stats: dict
    materials_used: dict
    warnings: list
    data_status: str = DATA_STATUS
    mesh: Optional[TetMesh] = field(default=None, repr=False)
    quality_before: object = field(default=None, repr=False)
    domain: Optional[dict] = None
    n_points_outside_domain: int = 0
    n_free_dofs: int = 0

    @property
    def valid(self) -> bool:
        return self.solve.valid

    def raise_if_invalid(self):
        self.solve.raise_if_invalid()

    def rigid_displacement_at(self, points: np.ndarray):
        """Rigid displacement (P,3) for points in the mobilised segment (same plane/ROI predicate), zero otherwise.
        Returns (displacement, moved_mask). Use it to show the post-operative bone surface vertices."""
        pts = np.asarray(points, float).reshape(-1, 3)
        mask = segment_predicate(pts, self.plan)
        out = np.zeros_like(pts)
        out[mask] = (pts[mask] @ self.rigid_matrix[:3, :3].T + self.rigid_matrix[:3, 3]) - pts[mask]
        return out, mask

    def displacement_stats(self) -> dict:
        m = np.linalg.norm(self.displacement_at_points, axis=1)[self.inside_mask] if self.inside_mask.any() else np.zeros(1)
        return {"max": float(m.max()), "mean": float(m.mean()), "p95": float(np.percentile(m, 95))}

    def to_dict(self) -> dict:
        q = self.solve.quality_after
        return {
            "procedure": self.procedure,
            "plan": self.plan.to_dict(),
            "material_model": self.solve.model,
            "materials": [dict(label=k, **v.to_dict() if hasattr(v, "to_dict") else v) for k, v in self.materials_used.items()],
            "solver": {
                "converged": bool(self.solve.converged),
                "iterations": int(self.solve.iterations),
                "final_residual": float(self.solve.final_residual),
                "n_nodes": int(self.mesh_stats["n_nodes"]),
                "n_tets": int(self.mesh_stats["n_tets"]),
                "wall_time_s": float(self.solve.wall_time_s),
            },
            "quality": {
                "inverted_elements_before": int(self.quality_before.n_inverted) if self.quality_before else 0,
                "inverted_elements_after": int(self.solve.n_inverted_after),
                "min_detJ_after": float(self.solve.min_detJ),
                "min_scaled_jacobian_before": float(self.quality_before.min_scaled_jacobian) if self.quality_before else None,
            },
            "displacement_stats_mm": self.displacement_stats(),
            "moved_node_count": int(self.moved_node_count),
            "segment_centroid_mm": [float(v) for v in self.segment_centroid],
            "rigid_matrix": self.rigid_matrix.tolist(),
            "mesh_stats": self.mesh_stats,
            "n_points_inside": int(self.inside_mask.sum()),
            "n_points_outside_domain": int(self.n_points_outside_domain),
            "domain": {k: v for k, v in (self.domain or {}).items() if not k.startswith("_")} or None,
            "n_free_dofs": int(self.n_free_dofs),
            "data_status": self.data_status,
            "warnings": list(self.warnings),
        }


def solve_prepared(problem: GenioplastyProblem, materials: Optional[dict], options: Optional[SolverOptions],
                   surface_points: Optional[np.ndarray], material_model: str = "neo_hookean") -> ProcedureResult:
    """Solve an already-meshed problem. ``materials`` is ``{"bone": Material, "soft": Material}`` (also accepts
    label-keyed dicts); defaults to literature values."""
    if materials is None:
        materials = default_materials(material_model)
    bone_m = materials.get("bone", materials.get(problem.bone_label))
    soft_m = materials.get("soft", materials.get(problem.soft_label))
    if bone_m is None or soft_m is None:
        raise ValueError("materials must provide 'bone' and 'soft' (or the integer labels) entries")
    res = solve_static(problem.mesh, {problem.bone_label: bone_m, problem.soft_label: soft_m}, problem.dirichlet,
                       options or SolverOptions())
    if surface_points is None:
        pts = np.zeros((0, 3))
    else:
        pts = np.asarray(surface_points, float).reshape(-1, 3)
    n_outside = 0
    if len(pts):
        outside = _outside_domain_mask(pts, problem)
        disp = np.zeros((len(pts), 3))
        inside = np.zeros(len(pts), dtype=bool)
        if (~outside).any():
            d_in, i_in = interpolate_displacement(problem.mesh, res.displacement, pts[~outside])
            disp[~outside], inside[~outside] = d_in, i_in
        n_outside = int(outside.sum())
    else:
        disp, inside = np.zeros((0, 3)), np.zeros(0, dtype=bool)
    warns = [
        NOT_VALIDATED_WARNING,
        "Soft tissue is perfectly bonded to bone (no sliding, no periosteal detachment, no muscle action, "
        "no gap/bone-step modelling); skin is free.",
        "Voxel-conforming (staircase) tetrahedral mesh; soft tissue is one homogeneous material with generic "
        "literature parameters (not patient-specific).",
    ]
    if problem.domain is not None and len(problem.artificial_nodes):
        ext = problem.domain["extent_mm_xyz"]
        warns.append(
            f"Computational domain truncated to {ext[0]:.0f} x {ext[1]:.0f} x {ext[2]:.0f} mm around the osteotomy; "
            "displacement forced to zero at the artificial boundary")
    if n_outside:
        warns.append(f"{n_outside} of {len(pts)} surface points lie outside the truncated computational domain; "
                     "their displacement is set to zero")
    n_snap = int((~inside).sum()) - n_outside
    if len(pts) and n_snap > 0:
        warns.append(f"{n_snap} of {len(pts)} surface points lie farther than the snap distance "
                     "from the mesh; their displacement is reported as zero (inside_mask False)")
    warns.extend(res.warnings)
    stats = problem.mesh.stats()
    stats["n_moved_nodes"] = int(len(problem.moved_nodes))
    stats["n_bone_nodes"] = int(len(problem.bone_nodes))
    return ProcedureResult(
        procedure="genioplasty", plan=problem.plan, solve=res, displacement_at_points=disp, inside_mask=inside,
        moved_node_count=int(len(problem.moved_nodes)), moved_nodes=problem.moved_nodes,
        segment_centroid=problem.segment_centroid, rigid_matrix=problem.matrix, mesh_stats=stats,
        materials_used={"bone": bone_m, "soft": soft_m}, warnings=warns, mesh=problem.mesh,
        quality_before=problem.quality_before, domain=problem.domain, n_points_outside_domain=n_outside,
        n_free_dofs=int(res.n_free_dofs),
    )


def simulate_genioplasty(
    labels_zyx, geometry, bone_label, soft_label, plan: GenioplastyPlan, materials=None, options=None,
    surface_points=None, target_edge_mm: float = 4.0, material_model: str = "neo_hookean",
    raise_on_failure: bool = False, domain_margin_mm: Optional[float] = DEFAULT_DOMAIN_MARGIN_MM,
) -> ProcedureResult:
    """Simulate a genioplasty. See the module docstring for the model and its limitations.

    ``materials``: ``{"bone": Material, "soft": Material}`` (or keyed by the integer labels); None -> literature
    defaults for ``material_model``. ``surface_points`` (P,3) LPS mm receive the interpolated displacement.
    ``domain_margin_mm`` (default 60): mesh only the index box containing the sphere of radius
    ``roi_radius_mm + domain_margin_mm`` around the plane point and fix (zero Dirichlet) the nodes on crop faces
    that are interior to the original volume; ``None`` meshes the whole volume.
    Non-convergence / inverted elements are reported in ``result.solve`` (and ``result.valid``); with
    ``raise_on_failure=True`` they raise RuntimeError.
    """
    problem = prepare_genioplasty(labels_zyx, geometry, bone_label, soft_label, plan, target_edge_mm,
                                  domain_margin_mm)
    result = solve_prepared(problem, materials, options, surface_points, material_model)
    if raise_on_failure:
        result.raise_if_invalid()
    return result


class GenioplastyProcedure(Procedure):
    name = "genioplasty"
    implemented = True
    description = "Advancement/sliding genioplasty: rigid chin segment, bonded soft tissue, static FEM"

    def simulate(self, *a, **k):
        return simulate_genioplasty(*a, **k)

    def default_plan(self, *a, **k):
        return default_genioplasty_plan(*a, **k)


register_procedure("genioplasty", True, GenioplastyProcedure.description, GenioplastyProcedure)
