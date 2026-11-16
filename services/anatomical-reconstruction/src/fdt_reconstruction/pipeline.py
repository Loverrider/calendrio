"""``reconstruct``: IngestionResult -> anatomical layers (non-destructive; never invents structures)."""
from __future__ import annotations

import hashlib
import math
import uuid
from pathlib import Path
from typing import Optional

import numpy as np
from fdt_ingestion import IngestionResult
from fdt_ingestion.loaded import LoadedMesh, LoadedVolume
from fdt_schema import (ENGINE_VERSION, AcquisitionMethod, AnatomicalClass, DataStatus, Layer, ProvenanceStep,
                        QCIssue, Representation, Severity, SourceRecord, Uncertainty, utcnow_iso)

from . import segmentation as seg
from . import surface as surf
from .config import ReconstructionConfig

ENGINE = "fdt_reconstruction"
_VALID_CLASS = {e.value for e in AnatomicalClass}
_VALID_STATUS = {e.value for e in DataStatus if e is not DataStatus.MISSING}
_VALID_ACQ = {e.value for e in AcquisitionMethod}

_MISSING_SPECS = {
    AnatomicalClass.SKELETAL: ("Bone (no data)", "bone"),
    AnatomicalClass.CARTILAGINOUS: ("Cartilage (no data)", "cartilage"),
    AnatomicalClass.MUSCULAR: ("Muscles (no data)", "muscle"),
    AnatomicalClass.SOFT_TISSUE: ("Soft tissue (no data)", "soft_tissue"),
}


def _step(step: str, params: dict, sha: list[str]) -> ProvenanceStep:
    return ProvenanceStep(step=step, engine=ENGINE, engine_version=ENGINE_VERSION, params=params,
                          input_sha256=sha, timestamp=utcnow_iso())


def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class _Reconstructor:
    def __init__(self, result: IngestionResult, out_dir: Path, cfg: ReconstructionConfig):
        self.result, self.out, self.cfg = result, Path(out_dir), cfg
        self.layers: list[Layer] = []
        self.issues: list[QCIssue] = []

    def issue(self, sev, code, msg, source_id=None, layer_id=None):
        self.issues.append(QCIssue(severity=Severity(sev), code=code, message=msg, source_id=source_id,
                                   layer_id=layer_id))

    # ------------------------------------------------------------------ layer creation
    def add_mesh_layer(self, *, name, structure, cls, status, acq, source_ids, verts, faces, transform,
                       provenance, resolution=None, uncertainty=None, notes=None,
                       representation=Representation.SURFACE_MESH) -> Optional[Layer]:
        notes = list(notes or [])
        provenance = list(provenance)
        sha = provenance[0].input_sha256 if provenance else []
        if len(faces) == 0:
            self.issue("WARNING", "EMPTY_SURFACE", f"{name}: no surface could be extracted", source_ids[0] if source_ids else None)
            return None
        n_before = len(faces)
        verts, faces, dnote = surf.maybe_decimate(verts, faces, self.cfg.max_faces, self.cfg.decimation_target_faces)
        lid = str(uuid.uuid4())
        if dnote:
            notes.append(dnote)
            if "decimated with" in dnote:
                provenance.append(_step("decimation", {"method": "quadric", "faces_before": int(n_before),
                                                        "faces_after": int(len(faces)),
                                                        "max_faces": self.cfg.max_faces}, sha))
            else:
                self.issue("WARNING", "DECIMATION_SKIPPED", f"{name}: {dnote}", source_ids[0] if source_ids else None, lid)
        stats = surf.write_glb(verts, faces, self.out / "layers" / f"{lid}.glb")
        layer = Layer(id=lid, name=name, structure=structure, anatomical_class=cls, data_status=status,
                      representation=representation, acquisition_method=acq, source_ids=source_ids,
                      resolution_mm=resolution, transform=transform, provenance=provenance, uncertainty=uncertainty,
                      geometry_stats=stats, artifact=f"layers/{lid}.glb", notes=notes)
        self.layers.append(layer)
        return layer

    # ------------------------------------------------------------------ volumes
    def volume(self, sid: str, vol: LoadedVolume):
        rec = self.result.source(sid)
        if vol.is_label:
            return self.label_volume(rec, vol)
        mod = (vol.modality or rec.modality or "").upper() or None
        arr = vol.array
        if mod in ("CT", "CBCT"):
            return self.ct_like(rec, vol, cbct=(mod == "CBCT"))
        if mod == "MR":
            return self.mr(rec, vol)
        if mod is None and arr.size and float(arr.min()) <= -500:
            self.issue("WARNING", "MODALITY_ASSUMED_CT",
                       "modality not declared; intensity range reaches <= -500 so the volume was ASSUMED to be "
                       "calibrated CT (HU). Declare the modality in a sidecar to remove this assumption.", sid)
            return self.ct_like(rec, vol, cbct=False, assumed=True)
        self.issue("WARNING", "MODALITY_UNKNOWN",
                   f"volume modality '{mod}' is not CT/CBCT/MR; no layers were created from it", sid)

    def _vol_common(self, vol: LoadedVolume):
        sx, sy, sz = vol.spacing
        M = surf.index_to_world_matrix(vol.spacing, vol.origin, vol.direction)
        unc = Uncertainty(kind="surface_position", value_mm=float(0.5 * math.sqrt(sx**2 + sy**2 + sz**2)),
                          basis="half voxel diagonal; a geometric bound from the voxel size, not validated against "
                                "ground truth")
        return M.tolist(), list(map(float, vol.spacing)), unc

    def _save_labels(self, rec: SourceRecord, vol: LoadedVolume, labels: np.ndarray) -> tuple[str, str]:
        rel = f"labels/{rec.id}.nii.gz"
        seg.write_label_volume(labels, vol.spacing, vol.origin, vol.direction, self.out / rel)
        return rel, _file_sha(self.out / rel)

    def _extract(self, mask, vol, notes_list: list[str], name: str, sid: str):
        v, f = surf.extract_surface(mask, vol.spacing, vol.origin, vol.direction, self.cfg.smoothing_mm)
        border = bool(mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any()
                      or mask[:, :, 0].any() or mask[:, :, -1].any())
        if border:
            msg = (f"{name}: structure touches the volume boundary; the surface is closed by a flat cap at the "
                   "boundary which is NOT anatomy")
            notes_list.append(msg)
            self.issue("INFO", "SURFACE_TRUNCATED_AT_VOLUME_BOUNDARY", msg, sid)
        return v, f

    def _mc_step(self, vol, sha):
        sm = self.cfg.smoothing_mm if self.cfg.smoothing_mm is not None else 0.5 * min(vol.spacing)
        return _step("marching_cubes", {"library": "skimage.measure.marching_cubes", "level": 0.5,
                                         "smoothing_mm": float(sm), "spacing_mm": list(map(float, vol.spacing)),
                                         "zero_padding_voxels": 2}, sha)

    def ct_like(self, rec, vol: LoadedVolume, cbct: bool, assumed: bool = False):
        cfg = self.cfg
        arr = vol.array
        sha = [rec.sha256]
        acq = AcquisitionMethod.CBCT if cbct else AcquisitionMethod.CT
        if cbct:
            try:
                t_skin, t_bone = seg.multiotsu_thresholds(arr, 3)
            except Exception as e:
                self.issue("ERROR", "CBCT_THRESHOLD_FAILED", f"multi-Otsu failed: {e}", rec.id)
                return
            self.issue("WARNING", "CBCT_UNCALIBRATED_THRESHOLD",
                       f"CBCT intensities are not calibrated HU; thresholds chosen by multi-Otsu "
                       f"(soft tissue > {t_skin:.1f}, bone >= {t_bone:.1f}). Segmentation is approximate.", rec.id)
            method = "multi_otsu"
        else:
            t_skin, t_bone = cfg.skin_threshold_hu, cfg.bone_threshold_hu
            method = "threshold"
        voxvol = float(np.prod(vol.spacing))
        min_vox = max(1, int(math.ceil(cfg.min_component_mm3 / voxvol)))
        body = seg.largest_component(arr > t_skin)
        if not body.any():
            self.issue("ERROR", "NO_TISSUE_FOUND", "no voxels above the soft-tissue threshold", rec.id)
            return
        body = seg.fill_body(body)
        bone_raw = (arr >= t_bone) & body
        bone, n_removed, v_removed = seg.remove_small(bone_raw, min_vox)
        labels = np.zeros(arr.shape, dtype=np.uint8)
        labels[body] = 1
        labels[bone] = 2
        rel, lsha = self._save_labels(rec, vol, labels)
        transform, res, unc = self._vol_common(vol)
        label_map = {"0": "background", "1": "soft tissue", "2": "bone"}
        common = {"method": method, "skin_lower": float(t_skin), "bone_lower": float(t_bone),
                  "largest_component": True, "fill_holes": "3D then per axial slice",
                  "min_component_mm3": cfg.min_component_mm3, "min_component_voxels": min_vox,
                  "removed_small_components": {"bone": n_removed, "bone_voxels": v_removed},
                  "label_volume": rel, "label_volume_sha256": lsha, "label_map": label_map}
        notes_common = []
        if assumed:
            notes_common.append("modality assumed CT from intensity range (not declared)")
        if cbct:
            notes_common.append("CBCT thresholds are uncalibrated (multi-Otsu); not HU")
        skin_notes = notes_common + ["boundary of the largest connected component above the soft-tissue threshold; "
                                     "anything connected to the head (e.g. positioning aids) is included"]
        skin_params = dict(common, layer_label_ids=[1, 2], lower_hu=float(t_skin) if not cbct else None)
        skin_mask = labels > 0
        v, f = self._extract(skin_mask, vol, skin_notes, "Skin", rec.id)
        skin = self.add_mesh_layer(
            name="Skin", structure="skin", cls=AnatomicalClass.SOFT_TISSUE, status=DataStatus.SEGMENTED, acq=acq,
            source_ids=[rec.id], verts=v, faces=f, transform=transform, resolution=res, uncertainty=unc,
            notes=skin_notes,
            provenance=[_step("threshold_segmentation", skin_params, sha), self._mc_step(vol, sha)])
        bone_layer = None
        if bone.any():
            bone_notes = notes_common + ["bone is one unseparated layer (skull and mandible are NOT split)"]
            bone_params = dict(common, layer_label_ids=[2], lower_hu=float(t_bone) if not cbct else None)
            v, f = self._extract(bone, vol, bone_notes, "Bone (unseparated)", rec.id)
            bone_layer = self.add_mesh_layer(
                name="Bone (unseparated)", structure="bone", cls=AnatomicalClass.SKELETAL,
                status=DataStatus.SEGMENTED, acq=acq, source_ids=[rec.id], verts=v, faces=f, transform=transform,
                resolution=res, uncertainty=unc, notes=bone_notes,
                provenance=[_step("threshold_segmentation", bone_params, sha), self._mc_step(vol, sha)])
        else:
            self.issue("WARNING", "NO_BONE_FOUND", "no bone voxels survived thresholding; no bone layer created", rec.id)
        if skin and bone_layer:
            skin.adjacent_layer_ids.append(bone_layer.id)
            bone_layer.adjacent_layer_ids.append(skin.id)

    def mr(self, rec, vol: LoadedVolume):
        cfg = self.cfg
        arr = vol.array
        sha = [rec.sha256]
        t = seg.otsu_threshold(arr)
        body = seg.largest_component(arr > t)
        if not body.any():
            self.issue("ERROR", "NO_TISSUE_FOUND", "Otsu foreground is empty", rec.id)
            return
        body = seg.fill_body(body)
        labels = body.astype(np.uint8)
        rel, lsha = self._save_labels(rec, vol, labels)
        transform, res, unc = self._vol_common(vol)
        self.issue("WARNING", "MR_BONE_NOT_SEGMENTED",
                   "MR does not reliably depict cortical bone; only a skin surface was created, no bone layer", rec.id)
        notes = ["Otsu foreground of an MR intensity image; includes any signal connected to the head",
                 "bone is not segmented from MR"]
        v, f = self._extract(body, vol, notes, "Skin", rec.id)
        params = {"method": "otsu", "threshold": float(t), "largest_component": True,
                  "fill_holes": "3D then per axial slice", "label_volume": rel, "label_volume_sha256": lsha,
                  "label_map": {"0": "background", "1": "soft tissue"}, "layer_label_ids": [1]}
        self.add_mesh_layer(name="Skin", structure="skin", cls=AnatomicalClass.SOFT_TISSUE,
                            status=DataStatus.SEGMENTED, acq=AcquisitionMethod.MR, source_ids=[rec.id], verts=v,
                            faces=f, transform=transform, resolution=res, uncertainty=unc, notes=notes,
                            provenance=[_step("otsu_segmentation", params, sha), self._mc_step(vol, sha)])

    def label_volume(self, rec, vol: LoadedVolume):
        sha = [rec.sha256]
        arr = vol.array
        ids = [int(i) for i in np.unique(arr) if int(i) != 0]
        if not ids:
            self.issue("WARNING", "LABEL_VOLUME_EMPTY", "label volume contains no foreground labels", rec.id)
            return
        out_dtype = np.uint8 if max(ids) < 256 and arr.min() >= 0 else np.uint16
        rel, lsha = self._save_labels(rec, vol, arr.astype(out_dtype))
        transform, res, unc = self._vol_common(vol)
        names = vol.label_names or {}
        made: dict[int, Layer] = {}
        label_map = {"0": "background"}
        for lid in ids:
            info = vol.label_info.get(lid, {})
            name = str(names.get(lid) or info.get("structure") or info.get("name") or f"Label {lid}")
            label_map[str(lid)] = name
        for lid in ids:
            info = vol.label_info.get(lid, {})
            name = label_map[str(lid)]
            structure = str(info.get("structure") or name).strip().lower().replace(" ", "_")
            cls_raw = str(info.get("anatomical_class", "")).upper()
            cls = AnatomicalClass(cls_raw) if cls_raw in _VALID_CLASS else AnatomicalClass(seg.classify_name(structure, name))
            notes = []
            mask = arr == lid
            v, f = self._extract(mask, vol, notes, name, rec.id)
            params = {"method": "label_mask", "label_id": lid, "label_name": name, "label_volume": rel,
                      "label_volume_sha256": lsha, "label_map": label_map,
                      "class_basis": "sidecar" if cls_raw in _VALID_CLASS else "keyword table"}
            layer = self.add_mesh_layer(
                name=name, structure=structure, cls=cls, status=DataStatus.SEGMENTED,
                acq=AcquisitionMethod.SEGMENTATION_FILE, source_ids=[rec.id], verts=v, faces=f, transform=transform,
                resolution=res, uncertainty=unc, notes=notes,
                provenance=[_step("label_surface_extraction", params, sha), self._mc_step(vol, sha)])
            if layer:
                made[lid] = layer
        # adjacency between labels that touch in the grid
        if len(made) > 1:
            pairs = set()
            for ax in range(3):
                a = np.moveaxis(arr, ax, 0)
                x, y = a[:-1].ravel(), a[1:].ravel()
                sel = (x != y) & (x != 0) & (y != 0)
                for p in np.unique(np.stack([x[sel], y[sel]], 1), axis=0):
                    pairs.add((int(min(p)), int(max(p))))
            for a_id, b_id in pairs:
                if a_id in made and b_id in made:
                    made[a_id].adjacent_layer_ids.append(made[b_id].id)
                    made[b_id].adjacent_layer_ids.append(made[a_id].id)

    # ------------------------------------------------------------------ meshes
    def mesh(self, sid: str, m: LoadedMesh):
        rec = self.result.source(sid)
        d = m.declared or {}
        sha = [rec.sha256]
        frame = (rec.frame_declared.value if hasattr(rec.frame_declared, "value") else rec.frame_declared) or "LPS"
        notes = []
        F = np.diag([-1.0, -1.0, 1.0, 1.0]) if frame == "RAS" else np.eye(4)
        S = np.diag([m.unit_scale_applied] * 3 + [1.0])
        transform = (F @ S).tolist()
        acq_s = str(d.get("acquisition_method", "")).upper()
        acq = AcquisitionMethod(acq_s) if acq_s in _VALID_ACQ else AcquisitionMethod.UNKNOWN
        st = str(d.get("data_status", "")).upper()
        if st in _VALID_STATUS:
            status = DataStatus(st)
        elif st:
            self.issue("WARNING", "SIDECAR_INVALID", f"data_status '{st}' not valid for a geometry layer; ignored", sid)
            st = ""
        if not st:
            if acq == AcquisitionMethod.SURFACE_SCAN:
                status = DataStatus.MEASURED
            else:
                status = DataStatus.SEGMENTED
                notes.append("status not declared; assumed derived segmentation")
        structure = str(d.get("structure") or m.name or Path(rec.filename).stem).strip().lower().replace(" ", "_")
        name = str(d.get("name") or d.get("structure") or m.name or structure)
        cls_raw = str(d.get("anatomical_class", "")).upper()
        cls = AnatomicalClass(cls_raw) if cls_raw in _VALID_CLASS else AnatomicalClass(
            seg.classify_name(structure, name, rec.filename))
        verts = (m.vertices @ F[:3, :3].T)
        params = {"frame_declared": rec.frame_declared.value if rec.frame_declared else None,
                  "frame_used": frame, "unit_declared": rec.unit_declared.value if rec.unit_declared else None,
                  "unit_scale_applied_by_ingestion": m.unit_scale_applied,
                  "axis_flip": "x,y negated (RAS->LPS)" if frame == "RAS" else "none"}
        if rec.frame_declared is None:
            notes.append("frame not declared; LPS assumed")
        if rec.unit_declared is None:
            notes.append("unit not declared; millimetres assumed (no rescaling performed)")
        if m.faces is not None:
            faces = np.asarray(m.faces, dtype=np.int64)
            rep = Representation.SURFACE_MESH
            step = "mesh_passthrough"
        else:
            verts, faces = surf.tet_boundary(verts, np.asarray(m.cells_tet, dtype=np.int64))
            rep = Representation.TET_MESH
            step = "tet_boundary_extraction"
            params["n_tets"] = int(len(m.cells_tet))
            notes.append("artifact is the boundary surface of the tetrahedral mesh; volumetric cells stay in the source")
        # orientation check for closed meshes
        import trimesh
        tm = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
        if tm.is_watertight and surf.signed_volume(verts, faces) < 0:
            faces = np.ascontiguousarray(faces[:, ::-1])
            notes.append("face winding was inward; flipped to outward")
            params["winding_flipped"] = True
        self.add_mesh_layer(name=name, structure=structure, cls=cls, status=status, acq=acq, source_ids=[sid],
                            verts=verts, faces=faces, transform=transform, notes=notes, representation=rep,
                            provenance=[_step(step, params, sha)])

    # ------------------------------------------------------------------ inventory
    def missing_inventory(self):
        present = {l.anatomical_class for l in self.layers if l.data_status != DataStatus.MISSING}
        for cls, (name, structure) in _MISSING_SPECS.items():
            if cls not in present:
                self.layers.append(Layer(
                    name=name, structure=structure, anatomical_class=cls, data_status=DataStatus.MISSING,
                    representation=Representation.NONE, acquisition_method=AcquisitionMethod.UNKNOWN,
                    notes=["No source data supports this class; nothing was inferred or invented."]))


def reconstruct(result: IngestionResult, out_dir: Path, config: Optional[ReconstructionConfig] = None):
    """Build layers from an IngestionResult. Writes ``out_dir/layers/<layer_id>.glb`` (canonical LPS mm) and
    ``out_dir/labels/<source_id>.nii.gz``. Returns ``(layers, issues)`` (issues raised by reconstruction only)."""
    r = _Reconstructor(result, Path(out_dir), config or ReconstructionConfig())
    r.out.mkdir(parents=True, exist_ok=True)
    for sid, vol in result.volumes.items():
        try:
            r.volume(sid, vol)
        except Exception as e:
            r.issue("ERROR", "RECONSTRUCTION_FAILED", f"volume reconstruction failed: {type(e).__name__}: {e}"[:400], sid)
    for sid, m in result.meshes.items():
        try:
            r.mesh(sid, m)
        except Exception as e:
            r.issue("ERROR", "RECONSTRUCTION_FAILED", f"mesh reconstruction failed: {type(e).__name__}: {e}"[:400], sid)
    r.missing_inventory()
    for l in r.layers:
        if l.data_status == DataStatus.MISSING:
            r.issue("INFO", "LAYER_CLASS_MISSING", f"no data for {l.anatomical_class.value}: '{l.name}' listed as MISSING",
                    layer_id=l.id)
    return r.layers, r.issues
