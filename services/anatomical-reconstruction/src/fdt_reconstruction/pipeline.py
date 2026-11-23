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
                        QCIssue, Representation, Severity, SourceRecord, Uncertainty, is_synthetic_input,
                        utcnow_iso, with_synthetic_note)

import time

from . import error_model as emod
from . import meshops
from . import segmentation as seg
from . import subvoxel as sub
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
                       representation=Representation.SURFACE_MESH, hygiene: bool = False,
                       vertex_attrs: Optional[dict] = None, attr_provenance=None) -> Optional[Layer]:
        notes = list(notes or [])
        provenance = list(provenance)
        sha = provenance[0].input_sha256 if provenance else []
        if len(faces) == 0:
            self.issue("WARNING", "EMPTY_SURFACE", f"{name}: no surface could be extracted", source_ids[0] if source_ids else None)
            return None
        lid = str(uuid.uuid4())
        normals = None
        lods_spec = list(self.cfg.lod_fractions) if hygiene else []
        if hygiene:  # sub-voxel mode: hygiene, full-resolution LOD0, LODs with measured deviation
            n_in = len(faces)
            verts, faces, hrep = meshops.hygiene(verts, faces)
            hrep["faces_in"], hrep["faces_out"] = int(n_in), int(len(faces))
            provenance.append(_step("mesh_hygiene", dict(hrep, normals="area-weighted smooth vertex normals",
                                                         orientation="nesting-aware: closed components at even depth outward (positive signed volume), "
                                                                 "enclosed cavity shells at odd depth inward (negative)"),
                                    sha))
            if not (hrep["closed"] and hrep["edge_manifold"]):
                self.issue("WARNING", "SURFACE_NOT_WATERTIGHT_MANIFOLD",
                           f"{name}: surface is not a closed 2-manifold after hygiene", source_ids[0] if source_ids else None, lid)
            normals = meshops.vertex_normals_area(verts, faces)
            if len(faces) > self.cfg.max_faces and not lods_spec:
                lods_spec = [self.cfg.decimation_target_faces / len(faces)]
                notes.append(f"LOD0 has {len(faces)} faces (> {self.cfg.max_faces}); it is kept at full resolution and "
                             "a lower level of detail was generated for display")
        else:
            n_before = len(faces)
            verts, faces, dnote = surf.maybe_decimate(verts, faces, self.cfg.max_faces, self.cfg.decimation_target_faces)
            if dnote:
                notes.append(dnote)
                if "decimated with" in dnote:
                    provenance.append(_step("decimation", {"method": "quadric", "faces_before": int(n_before),
                                                            "faces_after": int(len(faces)),
                                                            "max_faces": self.cfg.max_faces}, sha))
                else:
                    self.issue("WARNING", "DECIMATION_SKIPPED", f"{name}: {dnote}", source_ids[0] if source_ids else None, lid)
        attrs = vertex_attrs or {}
        if attrs and attr_provenance:
            provenance.append(attr_provenance)
        stats = surf.write_glb(verts, faces, self.out / "layers" / f"{lid}.glb", vertex_attributes=attrs, normals=normals)
        if lods_spec:
            lod_entries = []
            for i, frac in enumerate(sorted(set(float(x) for x in lods_spec), reverse=True), start=1):
                target = max(100, int(len(faces) * frac))
                try:
                    v2, f2 = meshops.decimate(verts, faces, target)
                    v2, f2, _ = meshops.clean_mesh(v2, f2)
                    f2, _ = meshops.orient_outward(v2, f2)
                    dev = meshops.surface_deviation(verts, faces, v2, f2)
                    a2 = {k: meshops.transfer_vertex_attr(verts, a, v2) for k, a in attrs.items()}
                    rel = f"layers/{lid}.lod{i}.glb"
                    st2 = surf.write_glb(v2, f2, self.out / rel, vertex_attributes=a2,
                                         normals=meshops.vertex_normals_area(v2, f2))
                    lod_entries.append({"level": i, "artifact": rel, "n_faces": int(len(f2)),
                                        "n_vertices": int(len(v2)), "target_face_fraction": frac,
                                        "watertight": bool(st2.watertight), "deviation_to_lod0": dev})
                except Exception as e:  # missing backend / failure: LOD0 stays, never silent
                    self.issue("WARNING", "LOD_FAILED", f"{name}: LOD {i} not generated: {type(e).__name__}: {e}"[:300],
                               source_ids[0] if source_ids else None, lid)
            if lod_entries:
                provenance.append(_step("lod_generation", {
                    "method": "quadric edge-collapse decimation (fast_simplification)", "lod0": f"layers/{lid}.glb",
                    "lod0_faces": int(len(faces)), "lod0_is_scientific_reference": True,
                    "deviation_metric": "sampled symmetric Hausdorff of the LOD to LOD0 (mm), see deviation_to_lod0",
                    "lods": lod_entries}, sha))
                notes.append("levels of detail: " + ", ".join(f"{e['artifact']} ({e['n_faces']} faces, max deviation "
                                                              f"{e['deviation_to_lod0']['hausdorff_mm']:.3f} mm)" for e in lod_entries))
        synthetic = is_synthetic_input(source_ids, self.result.sources)  # never present phantom data as measurements
        layer = Layer(id=lid, name=name, structure=structure, anatomical_class=cls, data_status=status,
                      representation=representation, acquisition_method=acq, source_ids=source_ids,
                      resolution_mm=resolution, transform=transform, provenance=provenance, uncertainty=uncertainty,
                      geometry_stats=stats, artifact=f"layers/{lid}.glb",
                      notes=with_synthetic_note(notes) if synthetic else notes, synthetic=synthetic)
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

    @property
    def subv(self) -> bool:
        return self.cfg.surface_method == "subvoxel"

    def _extract_iso(self, arr, mask, iso, vol, notes_list, name, sid, bone_half_max_soft=None, t_bone=None):
        """Sub-voxel extraction with the same truncation flagging as the legacy path."""
        if bone_half_max_soft is not None:
            v, f, info = sub.iso_surface_bone_local_half_max(arr, mask, bone_half_max_soft, t_bone, vol.spacing,
                                                             vol.origin, vol.direction)
        else:
            v, f, info = sub.iso_surface_in_mask(arr, mask, iso, vol.spacing, vol.origin, vol.direction)
        if info.get("truncated"):
            msg = (f"{name}: structure touches the volume boundary; the surface is closed by a flat cap exactly on the "
                   "image boundary which is NOT anatomy")
            notes_list.append(msg)
            self.issue("INFO", "SURFACE_TRUNCATED_AT_VOLUME_BOUNDARY", msg, sid)
        return v, f, info

    def _iso_step(self, vol, sha, iso, what, extra=None):
        p = {"library": "skimage.measure.marching_cubes", "level": float(iso), "field": what,
             "interpolation": "trilinear along grid edges (sub-voxel), topology fixed by the segmentation mask",
             "spacing_mm": list(map(float, vol.spacing)), "padding": "antisymmetric about the iso-value: flat cap on the image boundary"}
        p.update(extra or {})
        return _step("marching_cubes", p, sha)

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
        iso_skin, iso_info = float(t_skin), None
        if self.subv and not cbct and cfg.skin_iso == "auto":
            iso_skin, iso_info = sub.estimate_skin_iso(arr, vol.spacing, t_skin, t_bone)
            if "fallback" in iso_info:
                self.issue("WARNING", "SKIN_ISO_FALLBACK",
                           f"skin iso-value estimation not possible ({iso_info['fallback']}); fixed "
                           f"{t_skin:.0f} used", rec.id)
        t_mask = iso_skin if self.subv else t_skin
        body = seg.largest_component(arr > t_mask)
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
        common = {"method": method, "skin_lower": float(t_mask), "bone_lower": float(t_bone),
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
        skin_params = dict(common, layer_label_ids=[1, 2], lower_hu=float(t_mask) if not cbct else None)
        skin_mask = labels > 0
        bone_notes = notes_common + ["bone is one unseparated layer (skull and mandible are NOT split)"]
        bone_params = dict(common, layer_label_ids=[2], lower_hu=float(t_bone) if not cbct else None)
        if not self.subv:  # ------------------------------------------------------------ legacy path (unchanged)
            v, f = self._extract(skin_mask, vol, skin_notes, "Skin", rec.id)
            skin = self.add_mesh_layer(
                name="Skin", structure="skin", cls=AnatomicalClass.SOFT_TISSUE, status=DataStatus.SEGMENTED, acq=acq,
                source_ids=[rec.id], verts=v, faces=f, transform=transform, resolution=res, uncertainty=unc,
                notes=skin_notes,
                provenance=[_step("threshold_segmentation", skin_params, sha), self._mc_step(vol, sha)])
            bone_layer = None
            if bone.any():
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
            return
        # ---------------------------------------------------------------- sub-voxel path
        soft = float(iso_info["tissue_plateau"]) if iso_info and "tissue_plateau" in iso_info else 40.0
        skin_params.update(skin_iso_mode=cfg.skin_iso, skin_iso_hu=float(iso_skin), iso_estimation=iso_info,
                           surface_method="subvoxel")
        bone_params.update(bone_iso_mode=cfg.bone_iso, surface_method="subvoxel")
        unc_skin = emod.evidence_uncertainty("skin", vol.spacing)
        unc_bone = emod.evidence_uncertainty("bone", vol.spacing)
        sv, sf, sinfo = self._extract_iso(arr, skin_mask, iso_skin, vol, skin_notes, "Skin", rec.id)
        skin_notes.append(f"surface = iso-surface of the grey values at {iso_skin:.1f} (" + (
            "half-maximum between the estimated air and tissue plateaus" if iso_info and "fallback" not in iso_info
            else "fixed threshold") + ") with sub-voxel interpolation")
        bv = bf = None
        bone_extra = {}
        if bone.any():
            if cfg.bone_iso == "local_half_max" and not cbct:
                bv, bf, binfo = self._extract_iso(arr, bone, t_bone, vol, bone_notes, "Bone (unseparated)", rec.id,
                                                  bone_half_max_soft=soft, t_bone=t_bone)
                bone_extra = {"iso": "local half-maximum of (a - soft)/(local peak - soft)", "soft_level_hu": soft,
                              "bone_plateau_p98": binfo.get("bone_plateau_p98")}
                bone_notes.append("bone surface at the LOCAL half-maximum of the normalised intensity")
            else:
                bv, bf, binfo = self._extract_iso(arr, bone, t_bone, vol, bone_notes, "Bone (unseparated)", rec.id)
                bone_extra = {"iso": float(t_bone)}
                bone_notes.append(f"bone surface = iso-surface at the fixed bone threshold {t_bone:.0f}; for cortical "
                                  "bone (peak >> threshold) this lies outside the half-maximum by up to ~1 sigma of the PSF")
            if cfg.detect_thin_structures and not cbct:
                rep = sub.thin_bone_report(arr, bone, body, t_bone, soft, vol.spacing)
                bone_params["thin_structure_report"] = rep
                if rep["missed_area_mm2"] > 0 or rep["pv_limited_area_mm2"] > 0:
                    msg = (f"thin bone cannot be captured faithfully by a global threshold: estimated "
                           f"{rep['pv_limited_area_mm2']:.0f} mm2 of bone surface is partial-volume limited (plates thinner "
                           f"than the PSF: position/thickness biased) and {rep['missed_area_mm2']:.0f} mm2 of sheet-like "
                           f"sub-threshold ridges (thin plates e.g. orbital floor, sinus walls) were NOT segmented; "
                           "nothing was added")
                    bone_notes.append(msg)
                    self.issue("WARNING" if rep["missed_area_mm2"] > 0.02 * max(1.0, float(bone.sum())) else "INFO",
                               "THIN_BONE_UNDERSEGMENTED", msg, rec.id)
        thick_attrs, thick_prov = None, None
        if cfg.thickness_map and bv is not None and len(bf) and len(sf):
            t0 = time.time()
            sv2, sf2, _ = meshops.hygiene(sv, sf)
            bv2, bf2, _ = meshops.hygiene(bv, bf)
            tm = meshops.soft_tissue_thickness(sv2, sf2, bv2, bf2, cfg.thickness_max_mm, cfg.thickness_sentinel_mm)
            thick_attrs = {"_THICKNESS": tm["normal"], "_THICKNESS_CP": tm["closest"]}
            ok = tm["normal"] >= 0
            okc = tm["closest"] >= 0
            thick_prov = _step("soft_tissue_thickness", {
                "map_data_status": "ESTIMATED", "attributes": {
                    "_THICKNESS": "mm, distance along the inward smooth (area-weighted) vertex normal to the first hit on the bone surface",
                    "_THICKNESS_CP": "mm, closest-point distance to the bone surface"},
                "sentinel_mm": cfg.thickness_sentinel_mm, "max_distance_mm": cfg.thickness_max_mm,
                "n_vertices": int(len(sv2)), "n_no_hit_normal": int(tm["n_no_hit"]), "n_no_hit_closest": int((~okc).sum()),
                "normal_mm_mean": float(tm["normal"][ok].mean()) if ok.any() else None,
                "normal_mm_p5_p95": [float(np.percentile(tm["normal"][ok], 5)), float(np.percentile(tm["normal"][ok], 95))] if ok.any() else None,
                "closest_mm_mean": float(tm["closest"][okc].mean()) if okc.any() else None,
                "method": "ray (trimesh RayMeshIntersector) and closest point (rtree) against the reconstructed bone surface",
                "basis": "measured from reconstructed surfaces; not an anatomical ground truth",
                "wall_time_s": round(time.time() - t0, 2)}, sha)
            sv, sf = sv2, sf2
            if tm["n_no_hit"]:
                self.issue("INFO", "THICKNESS_NO_BONE_HIT",
                           f"{tm['n_no_hit']} of {len(sv2)} skin vertices have no bone hit along the inward normal "
                           f"(sentinel {cfg.thickness_sentinel_mm})", rec.id)
        bone_layer = None
        if bv is not None:
            bone_layer = self.add_mesh_layer(
                name="Bone (unseparated)", structure="bone", cls=AnatomicalClass.SKELETAL, status=DataStatus.SEGMENTED,
                acq=acq, source_ids=[rec.id], verts=bv, faces=bf, transform=transform, resolution=res,
                uncertainty=unc_bone, notes=bone_notes, hygiene=True,
                provenance=[_step("threshold_segmentation", bone_params, sha),
                            self._iso_step(vol, sha, t_bone if cfg.bone_iso != "local_half_max" else 0.5,
                                           "intensity (HU)" if cfg.bone_iso != "local_half_max" else "normalised intensity",
                                           bone_extra)])
        else:
            self.issue("WARNING", "NO_BONE_FOUND", "no bone voxels survived thresholding; no bone layer created", rec.id)
        skin = self.add_mesh_layer(
            name="Skin", structure="skin", cls=AnatomicalClass.SOFT_TISSUE, status=DataStatus.SEGMENTED, acq=acq,
            source_ids=[rec.id], verts=sv, faces=sf, transform=transform, resolution=res, uncertainty=unc_skin,
            notes=skin_notes, hygiene=True, vertex_attrs=thick_attrs, attr_provenance=thick_prov,
            provenance=[_step("threshold_segmentation", skin_params, sha),
                        self._iso_step(vol, sha, iso_skin, "intensity (HU)")])
        if skin and bone_layer:
            skin.adjacent_layer_ids.append(bone_layer.id)
            bone_layer.adjacent_layer_ids.append(skin.id)
            self.layers.remove(skin)
            self.layers.insert(self.layers.index(bone_layer), skin)  # skin first, as in the legacy order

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
        params = {"method": "otsu", "threshold": float(t), "largest_component": True,
                  "fill_holes": "3D then per axial slice", "label_volume": rel, "label_volume_sha256": lsha,
                  "label_map": {"0": "background", "1": "soft tissue"}, "layer_label_ids": [1]}
        if not self.subv:
            v, f = self._extract(body, vol, notes, "Skin", rec.id)
            self.add_mesh_layer(name="Skin", structure="skin", cls=AnatomicalClass.SOFT_TISSUE,
                                status=DataStatus.SEGMENTED, acq=AcquisitionMethod.MR, source_ids=[rec.id], verts=v,
                                faces=f, transform=transform, resolution=res, uncertainty=unc, notes=notes,
                                provenance=[_step("otsu_segmentation", params, sha), self._mc_step(vol, sha)])
            return
        v, f, _info = self._extract_iso(arr, body, float(t), vol, notes, "Skin", rec.id)
        notes.append("surface = iso-surface of the MR intensity at the Otsu threshold (between-class variance maximum; "
                     "NOT a half-maximum of local plateaus, MR intensities are not calibrated)")
        params.update(surface_method="subvoxel", iso_hu=None, iso_value=float(t))
        self.add_mesh_layer(name="Skin", structure="skin", cls=AnatomicalClass.SOFT_TISSUE,
                            status=DataStatus.SEGMENTED, acq=AcquisitionMethod.MR, source_ids=[rec.id], verts=v,
                            faces=f, transform=transform, resolution=res, uncertainty=emod.evidence_uncertainty(
                                "skin", vol.spacing), notes=notes, hygiene=True,
                            provenance=[_step("otsu_segmentation", params, sha),
                                        self._iso_step(vol, sha, float(t), "MR intensity (a.u.)")])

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
        surfs = {}
        thin_info: dict = {}
        if self.subv:
            surfs = sub.label_surfaces(arr, ids, vol.spacing, vol.origin, vol.direction, self.cfg.label_smoothing_voxels,
                                       info_out=thin_info)
        else:
            thin_info = sub.thin_voxel_fractions(arr, ids)
        for lid in ids:
            info = vol.label_info.get(lid, {})
            name = label_map[str(lid)]
            structure = str(info.get("structure") or name).strip().lower().replace(" ", "_")
            cls_raw = str(info.get("anatomical_class", "")).upper()
            cls = AnatomicalClass(cls_raw) if cls_raw in _VALID_CLASS else AnatomicalClass(seg.classify_name(structure, name))
            notes = []
            mask = arr == lid
            params = {"method": "label_mask", "label_id": lid, "label_name": name, "label_volume": rel,
                      "label_volume_sha256": lsha, "label_map": label_map,
                      "class_basis": "sidecar" if cls_raw in _VALID_CLASS else "keyword table"}
            thin = thin_info.get(lid)
            thin_frac = float(thin["thin_voxel_fraction"]) if thin else 0.0
            if thin:
                params["thin_structure"] = dict(thin, protected_by_margin_floor=bool(self.subv))
            if not self.subv:
                v, f = self._extract(mask, vol, notes, name, rec.id)
                layer = self.add_mesh_layer(
                    name=name, structure=structure, cls=cls, status=DataStatus.SEGMENTED,
                    acq=AcquisitionMethod.SEGMENTATION_FILE, source_ids=[rec.id], verts=v, faces=f, transform=transform,
                    resolution=res, uncertainty=unc, notes=notes,
                    provenance=[_step("label_surface_extraction", params, sha), self._mc_step(vol, sha)])
            else:
                v, f = surfs.get(lid, (np.zeros((0, 3)), np.zeros((0, 3), np.int64)))
                if bool(mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any()
                        or mask[:, :, 0].any() or mask[:, :, -1].any()):
                    msg = (f"{name}: structure touches the volume boundary; the surface is closed by a flat cap at the "
                           "boundary which is NOT anatomy")
                    notes.append(msg)
                    self.issue("INFO", "SURFACE_TRUNCATED_AT_VOLUME_BOUNDARY", msg, rec.id)
                notes.append("smooth surface from a constrained smoothed-occupancy partition; shared interfaces with "
                             "touching labels are coincident (see provenance)")
                params["surface_method"] = "subvoxel"
                layer = self.add_mesh_layer(
                    name=name, structure=structure, cls=cls, status=DataStatus.SEGMENTED,
                    acq=AcquisitionMethod.SEGMENTATION_FILE, source_ids=[rec.id], verts=v, faces=f, transform=transform,
                    resolution=res, uncertainty=emod.evidence_uncertainty("label", vol.spacing), notes=notes,
                    hygiene=True,
                    provenance=[_step("label_surface_extraction", params, sha),
                                _step("marching_cubes", {
                                    "library": "skimage.measure.marching_cubes", "level": 0.0,
                                    "field": "g_l = O'_l - max_{k != l} O'_k with O_k = Gaussian(indicator of label k)",
                                    "sigma_voxels": self.cfg.label_smoothing_voxels,
                                    "constraint": "winner pinned to the original label at every voxel centre "
                                                  "(surface stays within +-0.5 voxel of the binary boundary)",
                                    "shared_interfaces": "g_A = -g_B on both sides of an A|B interface: identical "
                                                         "vertices on every grid edge (coincident to float precision)",
                                    "spacing_mm": list(map(float, vol.spacing)), "zero_padding_voxels": "sigma-dependent"},
                                      sha)])
            if layer:
                made[lid] = layer
                if thin_frac > 0.01:
                    run = thin["thin_run_vox"]
                    self.issue("WARNING", "THIN_STRUCTURE_PARTIAL_VOLUME",
                               f"{name}: {100 * thin_frac:.1f}% of its voxels lie in runs of <= {run} voxels along a grid "
                               "axis; thickness and volume of such parts are limited by the voxel size "
                               + ("(sub-voxel margin floor keeps the binary thickness; a structure thinner than one voxel "
                                  "cannot be resolved)" if self.subv else
                                  "(smoothed-binary path: thin parts are shrunk by the smoothing)"),
                               rec.id, layer.id)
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
        frame = rec.frame_declared or "LPS"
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
        params = {"frame_declared": rec.frame_declared,
                  "frame_used": frame, "unit_declared": rec.unit_declared,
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
