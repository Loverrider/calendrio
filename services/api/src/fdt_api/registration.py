"""Registration jobs (run in the worker processes) publish a NEW, independently encrypted study atomically.

Parent studies and originals stay immutable. The derived study is staged under its own data key with ``published=0`` (invisible
to every list/access check), manifest last, and becomes visible in ONE DB transaction that also copies the parent's shares.
Cancel / crash / failure before that transaction leave nothing visible and the staged files are crypto-erased."""
from __future__ import annotations

import hashlib
import time
import uuid
from pathlib import Path
from typing import Literal, Optional

import numpy as np
import SimpleITK as sitk
from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fdt_registration import (apply_transform, fit_landmarks, register_images, register_surfaces,
                              transform_image_geometry, validate_rigid)
from fdt_registration.rigid import validation_metrics
from fdt_schema import SYNTHETIC_NOTE, ProvenanceStep, QCIssue, RegistrationSummary, with_synthetic_note

from . import glb, pipelines
from .jobs import JobError
from .auth import Principal
from .audit import Actor
from .store import new_id, now_iso, sha256_file


class RegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    fixed_source_id: uuid.UUID
    moving_source_id: uuid.UUID
    method: Literal["landmarks", "surface_icp", "mutual_information"]
    fixed_layer_id: Optional[uuid.UUID] = None
    moving_layer_id: Optional[uuid.UUID] = None
    fixed_landmarks_mm: Optional[list[list[float]]] = Field(None, max_length=2000)
    moving_landmarks_mm: Optional[list[list[float]]] = Field(None, max_length=2000)
    validation_fixed_mm: Optional[list[list[float]]] = Field(None, max_length=2000)
    validation_moving_mm: Optional[list[list[float]]] = Field(None, max_length=2000)
    initial_transform: Optional[list[list[float]]] = None
    max_iterations: int = Field(200, ge=1, le=1000)
    max_rms_mm: float = Field(5.0, gt=0, le=100)
    max_correspondence_mm: float = Field(20.0, gt=0, le=200)
    min_overlap: float = Field(0.25, gt=0, le=1)

    @model_validator(mode="after")
    def check_inputs(self):
        if self.fixed_source_id == self.moving_source_id:
            raise ValueError("select two different sources")
        for a, b, minimum in [
            (self.moving_landmarks_mm, self.fixed_landmarks_mm, 3),
            (self.validation_moving_mm, self.validation_fixed_mm, 1),
        ]:
            if a is None and b is None:
                continue
            if a is None or b is None or len(a) != len(b) or len(a) < minimum:
                raise ValueError(f"paired point lists require equal counts and at least {minimum} points")
            if any(len(p) != 3 for p in [*a, *b]):
                raise ValueError("each landmark must have three LPS-mm coordinates")
        if self.method == "landmarks" and self.moving_landmarks_mm is None:
            raise ValueError("landmark registration requires paired landmarks")
        if self.method == "surface_icp" and (self.fixed_layer_id is None or self.moving_layer_id is None):
            raise ValueError("surface ICP requires a fixed and moving surface layer")
        if self.initial_transform is not None:
            validate_rigid(self.initial_transform)
        if self.moving_landmarks_mm is not None:
            fit_landmarks(self.moving_landmarks_mm, self.fixed_landmarks_mm, max_rms_mm=self.max_rms_mm,
                          validation_moving=self.validation_moving_mm, validation_fixed=self.validation_fixed_mm)
        return self


def _sources(manifest, request):
    by_id = {source.id: source for source in manifest.sources}
    fixed, moving = by_id.get(request["fixed_source_id"]), by_id.get(request["moving_source_id"])
    if fixed is None or moving is None:
        raise ValueError("selected source is not in this study")
    for source in [fixed, moving]:
        if source.kind.value == "METADATA":
            raise ValueError("registration requires imaging or mesh sources")
    return fixed, moving


def _surface_layer(manifest, source_id, layer_id):
    layer = next((layer for layer in manifest.layers if layer.id == layer_id), None)
    if layer is None or source_id not in layer.source_ids or not layer.artifact or layer.data_status.value == "MISSING":
        raise ValueError("surface layer must belong to the selected source and have a mesh")
    return layer


def _accumulated_transform(manifest, source_id):
    matrix = np.eye(4)
    for registration in manifest.registrations:
        if registration.moving_source_id == source_id:
            matrix = np.asarray(registration.matrix_moving_to_fixed_lps) @ matrix
    return validate_rigid(matrix)


def _image(ingested, source):
    matches = [s for s in ingested.sources if s.sha256 == source.sha256 and
               s.filename == source.filename and s.kind == source.kind]
    if len(matches) != 1 or matches[0].id not in ingested.volumes:
        raise JobError("cannot unambiguously reload the selected intensity volume from its originals")
    volume = ingested.volumes[matches[0].id]
    if volume.is_label:
        raise JobError("mutual information needs intensity images; label maps require landmarks or surface ICP")
    image = sitk.GetImageFromArray(volume.array)
    image.SetSpacing(tuple(volume.spacing))
    image.SetOrigin(tuple(volume.origin))
    image.SetDirection(tuple(np.asarray(volume.direction).ravel()))
    return image


def _estimate(ctx, store, study_id, manifest, body, workspace):
    fixed, moving = _sources(manifest, body)
    initial = body.get("initial_transform")
    fitted = None
    if body.get("moving_landmarks_mm") is not None:
        fitted = fit_landmarks(body["moving_landmarks_mm"], body["fixed_landmarks_mm"],
                               max_rms_mm=body["max_rms_mm"])
        initial = fitted.matrix
    start = time.monotonic()

    def checkpoint():
        ctx.check_cancel()
        if time.monotonic() - start > 120:
            raise JobError("registration exceeded its 120 second optimization time limit")

    ctx.update("registering", 0.2)
    if body["method"] == "landmarks":
        result = fitted
    elif body["method"] == "surface_icp":
        fl = _surface_layer(manifest, fixed.id, body["fixed_layer_id"])
        ml = _surface_layer(manifest, moving.id, body["moving_layer_id"])
        fv, _ = glb.read_glb_mesh_bytes(store.read_bytes(study_id, fl.artifact))
        mv, _ = glb.read_glb_mesh_bytes(store.read_bytes(study_id, ml.artifact))
        result = register_surfaces(mv, fv, initial=initial, max_iterations=body["max_iterations"],
                                   max_rms_mm=body["max_rms_mm"], min_overlap=body["min_overlap"],
                                   max_correspondence_mm=body["max_correspondence_mm"], check_cancel=checkpoint)
    else:
        from fdt_ingestion import ingest_paths
        tree = workspace / "input"
        pipelines._materialise_originals(store, study_id, store.study_meta(study_id), tree)  # decrypt + sha256 check
        ingested = ingest_paths([tree], workspace / "ingest")
        checkpoint()
        fi = transform_image_geometry(_image(ingested, fixed), _accumulated_transform(manifest, fixed.id))
        mi = transform_image_geometry(_image(ingested, moving), _accumulated_transform(manifest, moving.id))
        result = register_images(fi, mi, initial=initial, max_iterations=body["max_iterations"],
                                 min_overlap=body["min_overlap"], check_cancel=checkpoint)
    checkpoint()
    result.metrics["validation_tre"] = validation_metrics(
        result.matrix, body.get("validation_moving_mm"), body.get("validation_fixed_mm"),
        fitted_moving=np.asarray(body["moving_landmarks_mm"]) if fitted is not None else None,
        fitted_fixed=np.asarray(body["fixed_landmarks_mm"]) if fitted is not None else None)
    if fitted is not None and body["method"] != "landmarks":
        result.metrics["initial_landmark_fre"] = fitted.metrics["fre"]
    return result, fixed, moving


def _copy_stored(ctx, store, parent_id, child_id, rel, mode=0o600, expect_sha=None):
    """Re-encrypt one stored file from the parent's data key into the child's (streaming, never plaintext on disk)."""
    sink = store.open_sink(child_id, rel, mode)
    h = hashlib.sha256()
    try:
        for chunk in store.iter_chunks(parent_id, rel):
            h.update(chunk)
            sink.write(chunk)
        if expect_sha is not None and h.hexdigest() != expect_sha:
            raise JobError("an original no longer matches its recorded sha256: refusing to derive a study from modified data")
        sink.commit()
    except BaseException:
        sink.abort()
        raise
    return h.hexdigest()


def _build_child(ctx, store, parent, child_id, result, fixed, moving, job_id):
    pid = parent.study_id
    pmeta = store.study_meta(pid)
    for rec in pmeta["originals"]:
        ctx.check_cancel()
        _copy_stored(ctx, store, pid, child_id, rec["file"], 0o400, rec["sha256"])
    child = parent.model_copy(deep=True)
    child.study_id, child.created_at = child_id, now_iso()
    # Simulations stay on their parent: their plans/results do not transfer to a changed alignment.
    child.simulations = []
    id_map = {layer.id: new_id() for layer in child.layers}
    to_move: set[str] = set()
    for layer in child.layers:
        if moving.id not in layer.source_ids:
            continue
        if len(layer.source_ids) != 1:
            raise JobError("cannot move a fused layer supported by multiple sources independently")
        info = pipelines._layer_label_info(layer)
        if info is not None:
            if not info[0].startswith("labels/") or not store.has_file(pid, info[0]):
                raise JobError("missing or invalid label volume for the moving source")
            to_move.add(info[0])
    transformed_labels = {}
    for rel in store.list_files(pid, "labels"):
        ctx.check_cancel()
        if rel not in to_move:
            _copy_stored(ctx, store, pid, child_id, rel)
            continue
        path = ctx.scratch / "moved" / Path(rel).name
        store.get_to(pid, rel, path)
        sitk.WriteImage(transform_image_geometry(sitk.ReadImage(str(path)), result.matrix), str(path), True)
        transformed_labels[rel] = sha256_file(path)
        store.put_file(child_id, rel, path)
        path.unlink()
    record = RegistrationSummary(parent_study_id=pid, fixed_source_id=fixed.id, moving_source_id=moving.id,
                                 input_sha256=[fixed.sha256, moving.sha256], **result.to_dict())
    if fixed.synthetic or moving.synthetic:  # the alignment is (partly) derived from phantom data
        record.synthetic_input = True
        record.warnings.insert(0, SYNTHETIC_NOTE)
    for old_layer, layer in zip(parent.layers, child.layers):
        ctx.check_cancel()
        layer.id = id_map[old_layer.id]
        layer.adjacent_layer_ids = [id_map[x] for x in layer.adjacent_layer_ids if x in id_map]
        if not old_layer.artifact:
            continue
        layer.artifact = f"layers/{layer.id}.glb"
        if moving.id not in old_layer.source_ids:
            store.put_bytes(child_id, layer.artifact, store.read_bytes(pid, old_layer.artifact))
            continue
        attributes = glb.read_glb_attributes_bytes(store.read_bytes(pid, old_layer.artifact))
        vertices = apply_transform(attributes["POSITION"], result.matrix)
        extras = {key: value for key, value in attributes.items() if key.startswith("_")}
        if "_DISPLACEMENT" in extras:
            extras["_DISPLACEMENT"] = extras["_DISPLACEMENT"] @ result.matrix[:3, :3].T
        data = glb.glb_bytes(vertices, attributes["indices"], extra=extras)
        store.put_bytes(child_id, layer.artifact, data)
        layer.transform = (result.matrix @ np.asarray(old_layer.transform)).tolist()
        if layer.geometry_stats is not None:
            layer.geometry_stats.bbox_min_mm = vertices.min(axis=0).tolist()
            layer.geometry_stats.bbox_max_mm = vertices.max(axis=0).tolist()
        params = {"registration_id": record.registration_id, "parent_study_id": pid,
                  "fixed_source_id": fixed.id, "moving_source_id": moving.id,
                  "matrix_moving_to_fixed_lps": result.matrix.tolist(), "method": result.method,
                  "alignment_data_status": "ESTIMATED", "output_mesh_sha256": hashlib.sha256(data).hexdigest()}
        info = pipelines._layer_label_info(old_layer)
        if info is not None:
            for step in reversed(old_layer.provenance):
                if step.params.get("label_volume") == info[0]:
                    params.update({key: value for key, value in step.params.items()
                                   if key in {"label_volume", "label_map", "layer_label_ids", "label_id"}})
                    break
            params["label_volume_sha256"] = transformed_labels[info[0]]
        layer.provenance.append(ProvenanceStep(step="rigid_registration", engine="fdt_registration",
                                              input_sha256=record.input_sha256, params=params))
        layer.notes.append("Spatial alignment ESTIMATED; acquisition/segmentation status describes the source anatomy")
        if record.synthetic_input:
            layer.synthetic = True
            layer.notes = with_synthetic_note(layer.notes)
        record.moved_layer_ids.append(layer.id)
    if not record.moved_layer_ids:
        raise JobError("the moving source has no surface layer to register")
    for issue in child.qc.issues:
        if issue.layer_id in id_map:
            issue.layer_id = id_map[issue.layer_id]
    for previous in child.registrations:
        previous.moved_layer_ids = [id_map[x] for x in previous.moved_layer_ids if x in id_map]
    child.registrations.append(record)
    child.qc.issues.append(QCIssue(severity="WARNING", code="REGISTRATION_ESTIMATED",
                                   message="; ".join(record.warnings), source_id=moving.id))
    pmeta.update(study_id=child_id, created_at=child.created_at, ingestion_job_id=job_id, registration_parent_study_id=pid)
    store.write_study_meta(child_id, pmeta)
    store.write_manifest(child)  # last file of the staged study
    return record, child


def _before_publish(ctx) -> None:
    """Hook (no-op) between 'everything staged' and 'published'; the test-suite stretches it to kill/cancel the job here."""


def run_registration(ctx, store, parent_id, child_id, body):
    manifest = store.read_manifest(parent_id)
    if manifest is None:
        raise JobError("the parent study is not ready")
    prow = store.study_row(parent_id)
    if store.study_row(child_id) is not None:  # a retry of a failed job: start from a clean stage
        store.erase_study(child_id, Actor.system("registration"), reason="registration_retry", wait_jobs_s=0)
        store.db.run("DELETE FROM studies WHERE study_id=? AND status='deleted'", (child_id,))
    result, fixed, moving = _estimate(ctx, store, parent_id, manifest, body, ctx.scratch)
    ctx.update("writing registered study", 0.7)
    store.create_study(prow["owner_id"], study_id=child_id, job_id=ctx.job_id, parent_id=parent_id, published=False,
                       retain_until=prow["retain_until"])
    record, child = _build_child(ctx, store, manifest, child_id, result, fixed, moving, ctx.job_id)
    _before_publish(ctx)
    ctx.check_cancel()
    if not store.exists(parent_id):
        raise JobError("the parent study was deleted")
    store.publish_study(child_id, n_sources=len(child.sources), n_layers=len(child.layers), inherit_shares_from=parent_id)
    store.audit.log(Actor(ctx.job["owner_id"], "registration-job", "system"), "registration_completed", study_id=child_id,
                    object_type="study", object_id=child_id, parent_study_id=parent_id, registration_id=record.registration_id,
                    job_id=ctx.job_id)
    store.audit.log(Actor(ctx.job["owner_id"], "registration-job", "system"), "derived_study_created", study_id=child_id,
                    object_type="study", object_id=child_id, parent_study_id=parent_id, shares_inherited=True)
    return {"study_id": child_id, "parent_study_id": parent_id, "registration_id": record.registration_id}


def job_registration(ctx, store, settings, params):
    return run_registration(ctx, store, ctx.job["study_id"], params["child_id"], params["request"])


def install_routes(router, *, store, queue, supervisor, audit, current, study_access, actor, remote):
    @router.post("/studies/{study_id}/registrations", status_code=202)
    def create_registration(study_id: str, body: RegistrationRequest, request: Request, p: Principal = Depends(current)):
        _row, _lvl, sid = study_access(request, study_id, p, "write", "registration_requested")
        manifest = store.read_manifest(sid)
        if manifest is None:
            raise HTTPException(409, "the study's ingestion has not finished")
        data = body.model_dump(mode="json")
        try:
            fixed, moving = _sources(manifest, data)
            if data["method"] == "surface_icp":
                _surface_layer(manifest, fixed.id, data["fixed_layer_id"])
                _surface_layer(manifest, moving.id, data["moving_layer_id"])
            if data["method"] == "mutual_information" and any(s.kind.value != "VOLUME" for s in [fixed, moving]):
                raise ValueError("mutual information requires two intensity volumes")
            if not any(moving.id in layer.source_ids and layer.artifact for layer in manifest.layers):
                raise ValueError("the moving source has no reconstructed surface")
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        child_id, job_id = new_id(), new_id()
        audit.log(actor(p), "registration_requested", study_id=sid, object_type="study", object_id=sid, remote=remote(request),
                  job_id=job_id, derived_study_id=child_id, method=body.method)
        queue.submit("registration", study_id=sid, owner_id=p.user_id, job_id=job_id,
                     params={"child_id": child_id, "request": data})
        supervisor.ensure_started()
        return {"derived_study_id": child_id, "job_id": job_id}
