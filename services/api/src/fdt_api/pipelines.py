"""Job bodies (run inside a worker's job process): ingestion (ingest -> reconstruct -> manifest) and genioplasty
simulation. Plaintext exists only in ``ctx.scratch`` (private 0700 dir removed at job end); everything stored is
encrypted through ``Store``."""
from __future__ import annotations

import logging
import hashlib
import io
import json
import math
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Optional

import numpy as np
import SimpleITK as sitk
from fdt_planning import (
    NOT_VALIDATED_WARNING, GenioplastyPlan as PlanModel, default_genioplasty_plan, estimate_free_dofs,
    prepare_genioplasty, run_material_ensemble, solve_prepared,
)
from fdt_schema import (
    SYNTHETIC_NOTE, AnatomicalClass, DataStatus, DisplacementStats, EnsembleSummary, Layer, MaterialSummary, QCIssue,
    QualitySummary, Representation, Severity, SimulationSummary, SolverSummary, StudyManifest, GenioplastyPlan,
    is_synthetic_input,
)

from . import glb
from .config import Settings
from .jobs import JobCancelled, JobContext, JobError
from .store import Store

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
def _materialise_originals(store: Store, study_id: str, meta: dict, inp: Path) -> int:
    """Decrypt every original into the private scratch tree under its uploaded relative path, verifying the plaintext
    sha256 recorded at upload time. Raises JobError if any original no longer matches (refuse to process modified data)."""
    inp.mkdir(parents=True, exist_ok=True, mode=0o700)
    n = 0
    for rec in meta["originals"]:
        rel = rec["relpath"]
        dest = inp / rel
        k = 1
        while dest.exists():
            k += 1
            dest = inp / f"{Path(rel).parent.as_posix()}/{Path(rel).stem}__dup{k}{Path(rel).suffix}".lstrip("./")
        try:
            sha = store.get_to(study_id, rec["file"], dest)
        except Exception as e:
            from .crypto import IntegrityError
            if isinstance(e, IntegrityError):
                raise JobError("an original failed its authenticated-decryption check (stored ciphertext was modified): "
                               "refusing to process it") from None
            raise
        if sha != rec["sha256"]:
            raise JobError(f"original #{n + 1} no longer matches the sha256 recorded at upload: refusing to process modified data")
        n += 1
    return n


def run_ingestion(ctx: JobContext, store: Store, settings: Settings, params: dict) -> dict:
    from fdt_ingestion import ingest_paths
    from fdt_reconstruction import reconstruct

    study_id = ctx.job["study_id"]
    ctx.update("uploading", 0.02)
    meta = store.study_meta(study_id)
    inp = ctx.scratch / "input"
    shutil.rmtree(inp, ignore_errors=True)
    n = _materialise_originals(store, study_id, meta, inp)
    ctx.log(f"verified {n} original(s) against their recorded sha256")
    ctx.check_cancel()
    ctx.update("ingesting", 0.1)
    result = ingest_paths([inp], ctx.scratch / "ingest")
    ctx.check_cancel()
    ctx.update("reconstructing", 0.45)
    out = ctx.scratch / "out"
    layers, rec_issues = reconstruct(result, out)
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
    if not store.exists(study_id):
        raise JobError("study was deleted while ingestion was running")
    for sub in ("layers", "labels"):  # encrypt derived artifacts into the study
        if (out / sub).is_dir():
            for f in sorted((out / sub).rglob("*")):
                if f.is_file():
                    store.put_file(study_id, f.relative_to(out).as_posix(), f)
    store.write_manifest(manifest)
    store.set_status(study_id, "ready", n_sources=len(result.sources), n_layers=len(layers))
    return {"study_id": study_id, "n_sources": len(result.sources), "n_layers": len(layers)}


def job_ingestion(ctx: JobContext, store: Store, settings: Settings, params: dict) -> dict:
    return run_ingestion(ctx, store, settings, params)


def job_simulation(ctx: JobContext, store: Store, settings: Settings, params: dict) -> dict:
    return run_simulation(ctx, store, settings, ctx.job["study_id"], params["simulation_id"], params["request"],
                          max_dofs=params.get("max_dofs"))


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


def find_genioplasty_inputs(store: Store, manifest: StudyManifest, work: Path) -> tuple[Optional[GenioplastyInputs], Optional[str]]:
    """``work`` is a private scratch dir: the label volume is decrypted there, read, and the plaintext file removed at once."""
    sid0 = manifest.study_id
    reasons: list[str] = []
    for bl in manifest.layers:
        if bl.data_status == DataStatus.MISSING or bl.anatomical_class != AnatomicalClass.SKELETAL:
            continue
        info = _layer_label_info(bl)
        if not info or not info[1]:
            continue
        rel, ids, lmap = info
        if not store.has_file(sid0, rel):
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
        lpath = work / f"lab-{uuid.uuid4().hex[:8]}-{Path(rel).name}"
        store.get_to(sid0, rel, lpath)
        try:
            img = sitk.ReadImage(str(lpath))
        finally:
            lpath.unlink(missing_ok=True)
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
    with store.request_scratch() as work:
        inp, reason = find_genioplasty_inputs(store, manifest, work)
    if inp is None:
        return {"available": False, "reason": reason, "plan": None, "basis": "HEURISTIC_UNREVIEWED"}
    dp = default_genioplasty_plan(inp.labels, inp.geometry, inp.bone_label)
    out = dp.to_dict()
    if out.get("plan"):
        out["plan"].pop("basis", None)  # contract plan shape has no 'basis'
    return out


# ====================================================================================== simulation
def _fail_summary(sim_id: str, plan: GenioplastyPlan, model: str, message: str,
                  synthetic_input: bool = False) -> SimulationSummary:
    warnings = ["Not clinically validated", f"Simulation failed: {message}"]
    return SimulationSummary(simulation_id=sim_id, plan=plan, status="failed", material_model=model,
                             warnings=[SYNTHETIC_NOTE] + warnings if synthetic_input else warnings,
                             synthetic_input=synthetic_input)


def _study_has_synthetic(store: Store, study_id: str) -> bool:
    """Conservative flag for a failed simulation whose inputs were not resolved: any synthetic source in the study."""
    try:
        m = store.read_manifest(study_id)
        return m is not None and any(s.synthetic for s in m.sources)
    except Exception:
        return True  # cannot tell: a false "synthetic" is acceptable, a miss is not


def _guard_dofs(limit: int, problem, model: str, edge: float) -> int:
    dofs = estimate_free_dofs(problem)
    if dofs > limit:
        hint = math.ceil(edge * (dofs / limit) ** (1.0 / 3.0) * 10) / 10.0
        raise JobError(
            f"Estimated {dofs} free degrees of freedom exceeds the limit of {limit} for the '{model}' material "
            f"model (FDT_MAX_DOFS). Increase target_edge_mm (currently {edge:g} mm; roughly {hint:g} mm or more "
            "should fit) or reduce roi_radius_mm / domain_margin_mm. The mesh is never coarsened silently.")
    return dofs


def run_simulation(ctx: JobContext, store: Store, settings: Settings, study_id: str, sim_id: str, req: dict,
                   max_dofs: Optional[int] = None) -> dict:
    t_start = time.time()
    plan_in = req["plan"]
    plan_schema = GenioplastyPlan(**{k: plan_in[k] for k in
                                     ("plane_point_mm", "plane_normal", "translation_mm", "rotation_deg", "roi_radius_mm")})
    model = req["material_model"]
    edge = float(req["target_edge_mm"])
    n_ens = int(req["ensemble_samples"])
    margin = req.get("domain_margin_mm", 60.0)
    limit = int(max_dofs) if max_dofs else settings.max_dofs(model)
    rel = store.sim_rel(sim_id)
    store.remove_tree(study_id, rel + ".partial")  # leftovers of a killed earlier attempt
    try:
        summary = _simulate(ctx, store, study_id, sim_id, plan_schema, model, edge, n_ens, margin, limit, req)
    except BaseException as e:
        if not isinstance(e, JobCancelled) and store.exists(study_id):
            msg = str(e) if isinstance(e, JobError) else f"{type(e).__name__}: {e}"
            store.remove_tree(study_id, rel + ".partial")  # never leave a deformed mesh behind for a failed simulation
            store.remove_tree(study_id, rel)
            store.put_json(study_id, f"{rel}/summary.json", _fail_summary(
                sim_id, plan_schema, model, msg, _study_has_synthetic(store, study_id)).model_dump(mode="json"))
        raise
    # publish: the directory becomes visible only once summary + deformed layers are complete
    store.remove_tree(study_id, rel)
    store.rename_tree(study_id, rel + ".partial", rel)
    if not store.exists(study_id):
        raise JobError("study was deleted while the simulation was running")
    m = store.read_manifest(study_id)
    if all(s.simulation_id != summary.simulation_id for s in m.simulations):
        m.simulations.append(summary)
        store.write_manifest(m)
    store.remove_tree(study_id, rel + ".ckpt")
    return {"simulation_id": sim_id, "study_id": study_id, "total_wall_time_s": round(time.time() - t_start, 2)}


class _Loaded:
    """Stand-in for a SolveResult restored from a checkpoint (the ensemble aggregator reads only these fields)."""

    def __init__(self, valid, disp, inside):
        self.valid, self.displacement_at_points, self.inside_mask = bool(valid), disp, inside


def _install_ensemble_checkpoints(ctx: JobContext, store: Store, study_id: str, ckpt_rel: str, fingerprint: str):
    """Wrap ``fdt_planning.ensemble.solve_prepared`` for THIS job process so every completed ensemble sample is stored
    (encrypted) and a retry resumes from the stored samples. The sampling is deterministic (seed 0), so the call index
    identifies the sample. Returns (state, restore)."""
    import fdt_planning.ensemble as ens_mod

    state = {"i": 0, "resumed": 0, "saved": 0}
    meta_rel = f"{ckpt_rel}/meta.json"
    if store.has_file(study_id, meta_rel):
        try:
            if store.read_json(study_id, meta_rel).get("fingerprint") != fingerprint:
                store.remove_tree(study_id, ckpt_rel)
        except Exception:
            store.remove_tree(study_id, ckpt_rel)
    store.put_json(study_id, meta_rel, {"fingerprint": fingerprint})
    real = ens_mod.solve_prepared

    def wrapped(problem, materials, options, pts, *a, **kw):
        i = state["i"]
        state["i"] += 1
        rel = f"{ckpt_rel}/sample-{i:03d}.npz"
        if store.has_file(study_id, rel):
            try:
                z = np.load(io.BytesIO(store.read_bytes(study_id, rel)))
                state["resumed"] += 1
                ctx.log(f"ensemble sample {i + 1}: restored from checkpoint")
                return _Loaded(z["valid"], z["disp"], z["inside"])
            except Exception:
                ctx.log(f"ensemble sample {i + 1}: checkpoint unreadable, recomputing", "WARNING")
        r = real(problem, materials, options, pts, *a, **kw)
        buf = io.BytesIO()
        np.savez(buf, valid=np.asarray(bool(r.valid)), disp=np.asarray(r.displacement_at_points), inside=np.asarray(r.inside_mask))
        store.put_bytes(study_id, rel, buf.getvalue())
        state["saved"] += 1
        ctx.log(f"ensemble sample {i + 1}: solved and checkpointed")
        return r

    ens_mod.solve_prepared = wrapped
    return state, lambda: setattr(ens_mod, "solve_prepared", real)


def _simulate(ctx, store, study_id, sim_id, plan_schema, model, edge, n_ens, margin, limit, req) -> SimulationSummary:
    ctx.update("meshing", 0.03)
    manifest = store.read_manifest(study_id)
    if manifest is None:
        raise JobError("study has no manifest")
    inp, reason = find_genioplasty_inputs(store, manifest, ctx.scratch)
    if inp is None:
        raise JobError(f"genioplasty is not available: {reason}")
    plan = PlanModel(tuple(plan_schema.plane_point_mm), tuple(plan_schema.plane_normal),
                     tuple(plan_schema.translation_mm), tuple(plan_schema.rotation_deg), plan_schema.roi_radius_mm)
    # surface points: vertices of every soft-tissue surface layer of the source (skin)
    soft_v, soft_slices, n0 = [], {}, 0
    meshes: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for l in inp.soft_layers:
        v, f = glb.read_glb_mesh_bytes(store.read_bytes(study_id, l.artifact))
        meshes[l.id] = (v, f)
        soft_v.append(v.astype(np.float64))
        soft_slices[l.id] = slice(n0, n0 + len(v))
        n0 += len(v)
    pts = np.vstack(soft_v)
    ctx.check_cancel()
    try:
        problem = prepare_genioplasty(inp.labels, inp.geometry, inp.bone_label, inp.soft_label, plan, edge, margin)
    except ValueError as e:
        raise JobError(f"Cannot set up the genioplasty: {e}") from e
    dofs = _guard_dofs(limit, problem, model, edge)
    ctx.check_cancel()
    ctx.update(f"solving ({dofs} free dofs, {model})", 0.15)
    res = solve_prepared(problem, None, None, pts, model)
    try:
        res.raise_if_invalid()
    except RuntimeError as e:
        raise JobError(f"The simulation is not valid and no deformed mesh was produced: {e}") from e
    ctx.check_cancel()
    ens = None
    rel = store.sim_rel(sim_id)
    if n_ens > 0:
        fp = hashlib.sha256(json.dumps(req, sort_keys=True, default=str).encode()).hexdigest()[:16]
        state, restore = _install_ensemble_checkpoints(ctx, store, study_id, rel + ".ckpt", fp)

        def cb(i, n):
            ctx.check_cancel()
            ctx.update(f"ensemble {i + 1}/{n}", 0.55 + 0.35 * i / n)

        try:
            ens = run_material_ensemble(inp.labels, inp.geometry, inp.bone_label, inp.soft_label, plan, pts,
                                        n_samples=n_ens, seed=0, model=model, problem=problem, progress=cb)
        finally:
            restore()
        ctx.log(f"ensemble finished: {state['saved']} sample(s) solved, {state['resumed']} resumed from checkpoint, of {n_ens}")
    ctx.check_cancel()
    ctx.update("exporting", 0.92)
    part = rel + ".partial"
    deformed_ids: list[str] = []
    rdict = res.to_dict()
    for l in inp.soft_layers:
        v, f = meshes[l.id]
        sl = soft_slices[l.id]
        disp = res.displacement_at_points[sl].astype(np.float64)
        extra = {"_DISPLACEMENT": disp.astype(np.float32)}
        if ens is not None:
            extra["_UNCERTAINTY"] = ens.std_magnitude[sl].astype(np.float32)
        dv = v.astype(np.float64) + disp
        store.put_bytes(study_id, f"{part}/layers/{l.id}.glb",
                        glb.glb_bytes(dv.astype(np.float32), f, glb.vertex_normals(dv, f), extra))
        deformed_ids.append(l.id)
    for l in inp.bone_layers:
        v, f = glb.read_glb_mesh_bytes(store.read_bytes(study_id, l.artifact))
        disp, _mask = res.rigid_displacement_at(v.astype(np.float64))
        extra = {"_DISPLACEMENT": disp.astype(np.float32)}
        if ens is not None:
            extra["_UNCERTAINTY"] = np.zeros(len(v), dtype=np.float32)  # prescribed rigid motion: no spread in this model
        dv = v.astype(np.float64) + disp
        store.put_bytes(study_id, f"{part}/layers/{l.id}.glb",
                        glb.glb_bytes(dv.astype(np.float32), f, glb.vertex_normals(dv, f), extra))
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
    layers_in = list(inp.soft_layers) + list(inp.bone_layers)
    synthetic_input = any(l.synthetic for l in layers_in) or is_synthetic_input(
        {inp.source_id}.union(*(l.source_ids for l in layers_in)), manifest.sources)
    if synthetic_input:  # never present results computed on phantom data as patient-derived
        warnings.insert(0, SYNTHETIC_NOTE)
    q = rdict["quality"]
    summary = SimulationSummary(
        simulation_id=sim_id, plan=plan_schema, status="succeeded", material_model=model,
        materials=[MaterialSummary(**m) for m in rdict["materials"]],
        solver=SolverSummary(**rdict["solver"], n_free_dofs=int(res.n_free_dofs)), quality=QualitySummary(**q),
        deformed_layer_ids=deformed_ids, displacement_stats_mm=stats,
        ensemble=EnsembleSummary(n_samples=n_ens, max_std_mm=(ens.max_std_mm if ens else None)) if n_ens > 0 else None,
        data_status=DataStatus.ESTIMATED, warnings=warnings, domain=rdict.get("domain"),
        synthetic_input=synthetic_input,
    )
    store.put_json(study_id, f"{part}/summary.json", summary.model_dump(mode="json"))
    return summary
