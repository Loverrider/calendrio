"""Job bodies: ingestion (ingest -> reconstruct -> manifest) and genioplasty simulation."""
from __future__ import annotations

import logging
import math
import os
import shutil
import time
from pathlib import Path
from typing import Any, Optional

import numpy as np
import SimpleITK as sitk
from fdt_planning import (
    NOT_VALIDATED_WARNING, GenioplastyPlan as PlanModel, default_genioplasty_plan, estimate_free_dofs,
    prepare_genioplasty, run_material_ensemble, solve_prepared,
)
from fdt_schema import (
    AnatomicalClass, DataStatus, DisplacementStats, EnsembleSummary, Layer, MaterialSummary, QCIssue,
    QualitySummary, Representation, Severity, SimulationSummary, SolverSummary, StudyManifest, GenioplastyPlan,
)

from . import glb
from .config import Settings
from .jobs import JobContext, JobError
from .store import Store, now_iso, sha256_file, write_json_atomic

log = logging.getLogger("fdt_api.pipelines")

BONE_SURFACE_WARNING = ("Bone surface is shown with the segment moved rigidly; the osteotomy cut itself is not "
                        "re-meshed, triangles crossing the plane are stretched")
ENSEMBLE_WARNING = ("Ensemble varies material parameters only (in this model only Poisson's ratio affects "
                    "displacement); geometric, boundary-condition and biological uncertainty are NOT included — "
                    "the map underestimates true uncertainty")
PARAMS_WARNING = "Material parameters are generic literature values, not patient-specific"
BONDED_WARNING = ("Perfectly bonded tissue: no sliding, no muscle action, no healing or oedema — "
                  "immediate mechanical deformation only")


# ====================================================================================== ingestion
def _verify_originals(study_dir: Path) -> list[Path]:
    files = sorted(p for p in (study_dir / "originals").iterdir() if p.is_file())
    for p in files:
        expected = p.name.split("_", 1)[0]
        if sha256_file(p) != expected:
            raise JobError(f"original '{p.name}' no longer matches its sha256: refusing to process modified data")
    return files


def _build_input_tree(study_dir: Path, files: list[Path], meta: dict, work: Path) -> Path:
    """Symlink originals under their uploaded relative paths (needed for folder/DICOM layout)."""
    inp = work / "input"
    inp.mkdir(parents=True, exist_ok=True)
    names: dict = meta.get("files", {})
    for p in files:
        rel = names.get(p.name) or p.name.split("_", 1)[-1]
        dest = inp / rel
        k = 1
        while dest.exists() or dest.is_symlink():
            k += 1
            dest = inp / f"{Path(rel).parent.as_posix()}/{Path(rel).stem}__dup{k}{Path(rel).suffix}".lstrip("./")
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(p.resolve(), dest)
    return inp


def run_ingestion(ctx: JobContext, store: Store, study_id: str) -> dict:
    from fdt_ingestion import ingest_paths
    from fdt_reconstruction import reconstruct

    d = store.study_dir(study_id)
    ctx.update("uploading", 0.02)
    files = _verify_originals(d)
    meta = store.study_meta(study_id)
    work = d / "work"
    shutil.rmtree(work, ignore_errors=True)
    inp = _build_input_tree(d, files, meta, work)
    ctx.check_cancel()
    ctx.update("ingesting", 0.1)
    result = ingest_paths([inp], work / "ingest")
    ctx.check_cancel()
    ctx.update("reconstructing", 0.45)
    layers, rec_issues = reconstruct(result, d)
    ctx.check_cancel()
    ctx.update("writing manifest", 0.9)
    issues: list[QCIssue] = list(result.issues) + list(rec_issues)
    usable = [l for l in layers if l.data_status != DataStatus.MISSING]
    if not result.volumes and not result.meshes:
        why = "; ".join(sorted({i.message for i in result.issues if i.severity == Severity.ERROR})[:5]) or \
            "no readable volume or mesh among the uploaded files"
        issues.append(QCIssue(severity=Severity.ERROR, code="NO_USABLE_SOURCES",
                              message=f"No usable volume or mesh source was found, so no layers were built. Reason: {why}"[:900]))
    elif not usable:
        issues.append(QCIssue(severity=Severity.ERROR, code="NO_LAYERS_CREATED",
                              message="Sources were read but no anatomical layer could be built from them "
                                      "(see the other QC issues)."))
    manifest = StudyManifest(study_id=study_id, created_at=meta["created_at"], sources=result.sources,
                             layers=layers, qc={"issues": issues}, simulations=[])
    with store.lock(study_id):
        if not store.exists(study_id):
            raise JobError("study was deleted while ingestion was running")
        store.write_manifest(manifest)
    shutil.rmtree(work, ignore_errors=True)  # extracted archives / symlinks; originals are untouched
    return {"study_id": study_id, "n_sources": len(result.sources), "n_layers": len(layers)}


# ====================================================================================== genioplasty inputs
class GenioplastyInputs:
    """Label volume + geometry + labels + layers of the source that supports a genioplasty."""

    def __init__(self, labels, geometry, bone_label, soft_label, source_id, label_rel, soft_layers, bone_layers):
        self.labels, self.geometry = labels, geometry
        self.bone_label, self.soft_label = bone_label, soft_label
        self.source_id, self.label_rel = source_id, label_rel
        self.soft_layers, self.bone_layers = soft_layers, bone_layers


def _layer_label_info(layer: Layer) -> Optional[tuple[str, Any, dict]]:
    for step in reversed(layer.provenance):
        p = step.params
        if "label_volume" in p:
            ids = p.get("layer_label_ids")
            ids = ids if ids else ([p["label_id"]] if "label_id" in p else [])
            return p["label_volume"], ids, p.get("label_map", {})
    return None


def find_genioplasty_inputs(store: Store, manifest: StudyManifest) -> tuple[Optional[GenioplastyInputs], Optional[str]]:
    d = store.study_dir(manifest.study_id)
    reasons: list[str] = []
    for bl in manifest.layers:
        if bl.data_status == DataStatus.MISSING or bl.anatomical_class != AnatomicalClass.SKELETAL:
            continue
        info = _layer_label_info(bl)
        if not info or not info[1]:
            continue
        rel, ids, lmap = info
        lpath = d / rel
        if not lpath.is_file():
            reasons.append(f"label volume {rel} of layer '{bl.name}' is missing")
            continue
        bone_label = int(ids[0])
        soft_label = None
        for k, v in lmap.items():
            if str(v).strip().lower() == "soft tissue":
                soft_label = int(k)
        if soft_label is None:
            for sl in manifest.layers:
                if sl.anatomical_class == AnatomicalClass.SOFT_TISSUE and sl.data_status != DataStatus.MISSING:
                    si = _layer_label_info(sl)
                    if si and si[0] == rel and si[1] and int(si[1][-1]) != bone_label and len(si[1]) == 1:
                        soft_label = int(si[1][0])
        if soft_label is None:
            reasons.append(f"no soft-tissue label found next to bone label {bone_label} in {rel}")
            continue
        img = sitk.ReadImage(str(lpath))
        labels = sitk.GetArrayFromImage(img)
        geometry = {"spacing": img.GetSpacing(), "origin": img.GetOrigin(), "direction": np.asarray(img.GetDirection()).reshape(3, 3)}
        sid = bl.source_ids[0]
        soft_layers = [l for l in manifest.layers if sid in l.source_ids and l.anatomical_class == AnatomicalClass.SOFT_TISSUE
                       and l.representation == Representation.SURFACE_MESH and l.artifact]
        bone_layers = [l for l in manifest.layers if sid in l.source_ids and l.anatomical_class == AnatomicalClass.SKELETAL
                       and l.representation == Representation.SURFACE_MESH and l.artifact]
        if not soft_layers:
            reasons.append("the source has no soft-tissue surface layer to display the result on")
            continue
        return GenioplastyInputs(labels, geometry, bone_label, soft_label, sid, rel, soft_layers, bone_layers), None
    return None, ("; ".join(reasons) if reasons else
                  "no reconstructed label volume with a bone label exists in this study (a CT/CBCT or a "
                  "segmentation file with a skeletal label is required)")


def genioplasty_defaults(store: Store, manifest: StudyManifest) -> dict:
    inp, reason = find_genioplasty_inputs(store, manifest)
    if inp is None:
        return {"available": False, "reason": reason, "plan": None, "basis": "HEURISTIC_UNREVIEWED"}
    dp = default_genioplasty_plan(inp.labels, inp.geometry, inp.bone_label)
    out = dp.to_dict()
    if out.get("plan"):
        out["plan"].pop("basis", None)  # contract plan shape has no 'basis'
    return out


# ====================================================================================== simulation
def _fail_summary(sim_id: str, plan: GenioplastyPlan, model: str, message: str) -> SimulationSummary:
    return SimulationSummary(simulation_id=sim_id, plan=plan, status="failed", material_model=model,
                             warnings=["Not clinically validated", f"Simulation failed: {message}"])


def _guard_dofs(settings: Settings, problem, model: str, edge: float) -> int:
    dofs = estimate_free_dofs(problem)
    limit = settings.max_dofs(model)
    if dofs > limit:
        hint = math.ceil(edge * (dofs / limit) ** (1.0 / 3.0) * 10) / 10.0
        raise JobError(
            f"Estimated {dofs} free degrees of freedom exceeds the limit of {limit} for the '{model}' material "
            f"model (FDT_MAX_DOFS). Increase target_edge_mm (currently {edge:g} mm; roughly {hint:g} mm or more "
            "should fit) or reduce roi_radius_mm / domain_margin_mm. The mesh is never coarsened silently.")
    return dofs


def run_simulation(ctx: JobContext, store: Store, settings: Settings, study_id: str, sim_id: str, req: dict) -> dict:
    t_start = time.time()
    plan_in = req["plan"]
    plan_schema = GenioplastyPlan(**{k: plan_in[k] for k in
                                     ("plane_point_mm", "plane_normal", "translation_mm", "rotation_deg", "roi_radius_mm")})
    model = req["material_model"]
    edge = float(req["target_edge_mm"])
    n_ens = int(req["ensemble_samples"])
    margin = req.get("domain_margin_mm", 60.0)
    sdir = store.sim_dir(study_id, sim_id)
    sdir.mkdir(parents=True, exist_ok=True)
    try:
        summary = _simulate(ctx, store, settings, study_id, sim_id, plan_schema, model, edge, n_ens, margin, sdir)
    except BaseException as e:
        from .jobs import JobCancelled
        if not isinstance(e, JobCancelled) and store.exists(study_id):
            msg = str(e) if isinstance(e, JobError) else f"{type(e).__name__}: {e}"
            for f in (sdir / "layers").glob("*.glb") if (sdir / "layers").is_dir() else []:
                f.unlink()  # never leave a deformed mesh behind for a failed simulation
            write_json_atomic(sdir / "summary.json", _fail_summary(sim_id, plan_schema, model, msg).model_dump(mode="json"))
        elif isinstance(e, JobCancelled):
            shutil.rmtree(sdir, ignore_errors=True)
        raise
    write_json_atomic(sdir / "summary.json", summary.model_dump(mode="json"))
    with store.lock(study_id):
        if not store.exists(study_id):
            raise JobError("study was deleted while the simulation was running")
        m = store.read_manifest(study_id)
        m.simulations.append(summary)
        store.write_manifest(m)
    store.audit("simulation_finished", study_id, simulation_id=sim_id)
    return {"simulation_id": sim_id, "study_id": study_id, "total_wall_time_s": round(time.time() - t_start, 2)}


def _simulate(ctx, store, settings, study_id, sim_id, plan_schema, model, edge, n_ens, margin, sdir) -> SimulationSummary:
    ctx.update("meshing", 0.03)
    manifest = store.read_manifest(study_id)
    if manifest is None:
        raise JobError("study has no manifest")
    inp, reason = find_genioplasty_inputs(store, manifest)
    if inp is None:
        raise JobError(f"genioplasty is not available: {reason}")
    plan = PlanModel(tuple(plan_schema.plane_point_mm), tuple(plan_schema.plane_normal),
                     tuple(plan_schema.translation_mm), tuple(plan_schema.rotation_deg), plan_schema.roi_radius_mm)
    d = store.study_dir(study_id)
    # surface points: vertices of every soft-tissue surface layer of the source (skin)
    soft_v, soft_slices, n0 = [], {}, 0
    for l in inp.soft_layers:
        v, _f = glb.read_glb_mesh(d / l.artifact)
        soft_v.append(v.astype(np.float64))
        soft_slices[l.id] = slice(n0, n0 + len(v))
        n0 += len(v)
    pts = np.vstack(soft_v)
    ctx.check_cancel()
    try:
        problem = prepare_genioplasty(inp.labels, inp.geometry, inp.bone_label, inp.soft_label, plan, edge, margin)
    except ValueError as e:
        raise JobError(f"Cannot set up the genioplasty: {e}") from e
    dofs = _guard_dofs(settings, problem, model, edge)
    ctx.check_cancel()
    ctx.update(f"solving ({dofs} free dofs, {model})", 0.15)
    res = solve_prepared(problem, None, None, pts, model)
    try:
        res.raise_if_invalid()
    except RuntimeError as e:
        raise JobError(f"The simulation is not valid and no deformed mesh was produced: {e}") from e
    ctx.check_cancel()
    ens = None
    if n_ens > 0:
        def cb(i, n):
            ctx.check_cancel()
            ctx.update(f"ensemble {i + 1}/{n}", 0.55 + 0.35 * i / n)

        ens = run_material_ensemble(inp.labels, inp.geometry, inp.bone_label, inp.soft_label, plan, pts,
                                    n_samples=n_ens, seed=0, model=model, problem=problem, progress=cb)
    ctx.check_cancel()
    ctx.update("exporting", 0.92)
    deformed_ids: list[str] = []
    lay_dir = sdir / "layers"
    rdict = res.to_dict()
    max_disp_check = 0.0
    for l in inp.soft_layers:
        v, f = glb.read_glb_mesh(d / l.artifact)
        sl = soft_slices[l.id]
        disp = res.displacement_at_points[sl].astype(np.float64)
        extra = {"_DISPLACEMENT": disp.astype(np.float32)}
        if ens is not None:
            extra["_UNCERTAINTY"] = ens.std_magnitude[sl].astype(np.float32)
        dv = v.astype(np.float64) + disp
        glb.write_glb(lay_dir / f"{l.id}.glb", dv.astype(np.float32), f, glb.vertex_normals(dv, f), extra)
        deformed_ids.append(l.id)
        max_disp_check = max(max_disp_check, float(np.linalg.norm(disp, axis=1).max()))
    for l in inp.bone_layers:
        v, f = glb.read_glb_mesh(d / l.artifact)
        disp, _mask = res.rigid_displacement_at(v.astype(np.float64))
        extra = {"_DISPLACEMENT": disp.astype(np.float32)}
        if ens is not None:
            extra["_UNCERTAINTY"] = np.zeros(len(v), dtype=np.float32)  # prescribed rigid motion: no spread in this model
        dv = v.astype(np.float64) + disp
        glb.write_glb(lay_dir / f"{l.id}.glb", dv.astype(np.float32), f, glb.vertex_normals(dv, f), extra)
        deformed_ids.append(l.id)

    soft_all = np.linalg.norm(res.displacement_at_points, axis=1)
    inside = res.inside_mask
    sel = soft_all[inside] if inside.any() else np.zeros(1)
    stats = DisplacementStats(max=float(sel.max()), mean=float(sel.mean()), p95=float(np.percentile(sel, 95)))
    warnings = [NOT_VALIDATED_WARNING, PARAMS_WARNING, BONDED_WARNING]
    warnings += [w for w in res.warnings if w != NOT_VALIDATED_WARNING and w not in warnings
                 and not w.startswith("Soft tissue is perfectly bonded")]
    warnings.append(BONE_SURFACE_WARNING)
    if ens is not None:
        warnings.append(ENSEMBLE_WARNING)
        warnings += [w for w in ens.warnings if w not in warnings and not w.startswith("Not clinically validated")]
    q = rdict["quality"]
    return SimulationSummary(
        simulation_id=sim_id, plan=plan_schema, status="succeeded", material_model=model,
        materials=[MaterialSummary(**m) for m in rdict["materials"]],
        solver=SolverSummary(**rdict["solver"], n_free_dofs=int(res.n_free_dofs)), quality=QualitySummary(**q),
        deformed_layer_ids=deformed_ids, displacement_stats_mm=stats,
        ensemble=EnsembleSummary(n_samples=n_ens, max_std_mm=(ens.max_std_mm if ens else None)) if n_ens > 0 else None,
        data_status=DataStatus.ESTIMATED, warnings=warnings, domain=rdict.get("domain"),
    )
