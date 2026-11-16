#!/usr/bin/env python
"""Reproducible validation on the SYNTHETIC head phantom ONLY.

This verifies that the software does what it claims on data whose ground truth is known by construction
(volume ingestion in several formats -> segmentation/reconstruction -> mesh -> FEM). It says NOTHING about
clinical accuracy: the phantom is analytic, not anatomical, and no patient data was used.

Writes docs/validation/synthetic_report.json and docs/validation/synthetic_report.md.
Usage:  .venv/bin/python scripts/validate_synthetic.py [--out docs/validation]
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import SimpleITK as sitk
from scipy import ndimage

from fdt_biomechanics import SolverOptions
from fdt_ingestion import ingest_paths
from fdt_ingestion import synthetic as syn
from fdt_planning import default_genioplasty_plan, prepare_genioplasty, simulate_genioplasty, solve_prepared
from fdt_reconstruction import extract_surface, reconstruct
from fdt_schema import ENGINE_VERSION
from fdt_validation import average_symmetric_surface_distance, dice, hausdorff, hd95, surface_distances

SEED = 0
SHAPE = (96, 112, 96)
SPACING = (1.5, 1.5, 1.5)
LAYER_NAMES = {1: "soft tissue (body minus bone)", 2: "bone (skull shell + mandible)"}


def ground_truth(labels: np.ndarray) -> np.ndarray:
    """Ground truth in the reconstruction's label convention: 0 background, 1 soft tissue, 2 bone.
    The head body is the hole-filled foreground (the phantom's enclosed nasal cavity is inside the body)."""
    body = ndimage.binary_fill_holes(labels > 0)
    bone = (labels == 2) | (labels == 3)
    gt = np.zeros(labels.shape, np.uint8)
    gt[body] = 1
    gt[bone] = 2
    return gt


def resample_to(ref: sitk.Image, arr: np.ndarray, geom) -> np.ndarray:
    img = syn.to_sitk(arr.astype(np.uint8), geom)
    out = sitk.Resample(img, ref, sitk.Transform(), sitk.sitkNearestNeighbor, 0, sitk.sitkUInt8)
    return sitk.GetArrayFromImage(out)


def f(x):
    return None if x is None else float(x)


def reconstruct_format(vol, geom, kind: str, tmp: Path):
    d = tmp / kind
    d.mkdir(parents=True, exist_ok=True)
    if kind == "nifti":
        paths = [syn.write_nifti(vol, geom, d / "ct.nii.gz")]
    elif kind == "nrrd":
        paths = [syn.write_nrrd(vol, geom, d / "ct.nrrd")]
    elif kind == "metaimage":
        paths = [syn.write_mha(vol, geom, d / "ct.mha")]
    elif kind == "dicom_series":
        syn.write_dicom_series(vol, geom, d / "series", modality="CT")
        paths = [d / "series"]
    else:
        raise ValueError(kind)
    t0 = time.time()
    res = ingest_paths(paths, d / "work")
    layers, issues = reconstruct(res, d / "out")
    return res, layers, issues, d / "out", time.time() - t0


def partial_volume_variant(vol, gt, geom):
    """2x2x2 block-average of the HU volume (partial-volume effect) at 2x the voxel size, with majority-vote GT."""
    nz, ny, nx = (v // 2 * 2 for v in vol.shape)
    v = vol[:nz, :ny, :nx].astype(np.float64).reshape(nz // 2, 2, ny // 2, 2, nx // 2, 2).mean(axis=(1, 3, 5))
    g = gt[:nz, :ny, :nx].reshape(nz // 2, 2, ny // 2, 2, nx // 2, 2)
    body = (g > 0).mean(axis=(1, 3, 5)) >= 0.5
    bone = (g == 2).mean(axis=(1, 3, 5)) >= 0.5
    gtc = np.zeros(v.shape, np.uint8)
    gtc[body] = 1
    gtc[bone] = 2
    sp = tuple(2 * float(s) for s in geom.spacing)
    off = np.asarray(geom.direction) @ (0.5 * np.asarray(geom.spacing))  # centre of the 2x2x2 block
    return np.round(v).astype(np.int16), gtc, syn.Geometry(sp, tuple(np.asarray(geom.origin) + off), geom.direction)


def label_metrics(gt: np.ndarray, rec: np.ndarray, spacing) -> dict:
    out = {}
    for lab, name in LAYER_NAMES.items():
        a, b = rec == lab, gt == lab
        out[str(lab)] = {
            "name": name, "dice": f(dice(a, b)), "hd95_mm": f(hd95(a, b, spacing)),
            "hausdorff_mm": f(hausdorff(a, b, spacing)), "assd_mm": f(average_symmetric_surface_distance(a, b, spacing)),
            "voxels_reconstructed": int(a.sum()), "voxels_ground_truth": int(b.sum()),
        }
    return out


def main(out_dir: Path) -> dict:
    vol, labels, geom = syn.make_head_phantom(shape_zyx=SHAPE, spacing=SPACING, seed=SEED)
    gt = ground_truth(labels)
    spacing = tuple(float(s) for s in geom.spacing)
    report: dict = {
        "disclaimer": "SYNTHETIC phantom only. Verifies software correctness; says nothing about clinical accuracy.",
        "engine_version": ENGINE_VERSION, "seed": SEED, "phantom": {"shape_zyx": list(SHAPE), "spacing_mm": list(SPACING)},
        "python": platform.python_version(), "formats": {}, "surface_distance": {},
    }
    tmp = Path(tempfile.mkdtemp(prefix="fdt_validate_"))
    pv_vol, pv_gt, pv_geom = partial_volume_variant(vol, gt, geom)
    variants = [(k, "nifti" if k.startswith("nifti_") else k, vol, geom, gt) for k in ("nifti", "nrrd", "metaimage", "dicom_series")]
    variants.append(("nifti_partial_volume_3mm", "nifti", pv_vol, pv_geom, pv_gt))
    for kind, fmt, vol_k, geom_k, gt_k in variants:
        res, layers, issues, out, wall = reconstruct_format(vol_k, geom_k, fmt, tmp / kind)
        sid = next(iter(res.volumes))
        lay_bone = next(l for l in layers if l.structure == "bone")
        rel = lay_bone.provenance[0].params["label_volume"]
        rec_img = sitk.ReadImage(str(out / rel))
        gt_on_rec = resample_to(rec_img, gt_k, geom_k)
        rec = sitk.GetArrayFromImage(rec_img)
        sp = tuple(float(s) for s in rec_img.GetSpacing())
        entry = {"label_metrics": label_metrics(gt_on_rec, rec, sp), "wall_time_s_not_reproducible": round(wall, 2),
                 "qc_codes": sorted({i.code for i in list(res.issues) + list(issues)})}
        report["formats"][kind] = entry
        if kind == "nifti":
            # surface distances: reconstructed layer meshes vs the ground-truth label surface (raw marching cubes)
            import trimesh
            for structure, lab in (("bone", 2), ("skin", None)):
                lay = next(l for l in layers if l.structure == structure)
                m = trimesh.load(str(out / lay.artifact), force="mesh", process=False)
                mask = (gt == 2) if lab == 2 else (gt > 0)
                gv, gf = extract_surface(mask, geom.spacing, geom.origin, geom.direction, smoothing_mm=0.0)
                sd = surface_distances(np.asarray(m.vertices), np.asarray(m.faces), gv, gf)
                report["surface_distance"][structure] = sd.to_dict()
    # ---- one genioplasty run on the reconstructed (NIfTI) label volume
    res, layers, issues, out, _ = reconstruct_format(vol, geom, "nifti", Path(tempfile.mkdtemp(prefix="fdt_validate2_")))
    lay_bone = next(l for l in layers if l.structure == "bone")
    rec_img = sitk.ReadImage(str(out / lay_bone.provenance[0].params["label_volume"]))
    lab = sitk.GetArrayFromImage(rec_img)
    geo = {"spacing": rec_img.GetSpacing(), "origin": rec_img.GetOrigin(), "direction": np.asarray(rec_img.GetDirection()).reshape(3, 3)}
    dp = default_genioplasty_plan(lab, geo, 2)
    skin = next(l for l in layers if l.structure == "skin")
    import trimesh
    sk = np.asarray(trimesh.load(str(out / skin.artifact), force="mesh", process=False).vertices, float)
    t_advance = float(np.linalg.norm(dp.plan.translation_mm))
    runs = {}
    for name, model, edge, margin in [("linear_4mm_cropped", "linear", 4.0, 60.0), ("neo_hookean_6mm_cropped", "neo_hookean", 6.0, 60.0)]:
        t0 = time.time()
        r = simulate_genioplasty(lab, geo, 2, 1, dp.plan, None, SolverOptions(), sk, edge, model, domain_margin_mm=margin)
        d = r.to_dict()
        mag = np.linalg.norm(r.displacement_at_points, axis=1)
        runs[name] = {
            "model": model, "target_edge_mm": edge, "domain_margin_mm": margin, "converged": d["solver"]["converged"],
            "iterations": d["solver"]["iterations"], "final_residual": d["solver"]["final_residual"],
            "n_nodes": d["solver"]["n_nodes"], "n_tets": d["solver"]["n_tets"], "n_free_dofs": d["n_free_dofs"],
            "solver_wall_time_s_not_reproducible": round(d["solver"]["wall_time_s"], 2),
            "inverted_before": d["quality"]["inverted_elements_before"], "inverted_after": d["quality"]["inverted_elements_after"],
            "min_scaled_jacobian_before": d["quality"]["min_scaled_jacobian_before"], "min_detJ_after": d["quality"]["min_detJ_after"],
            "edge_mm": d["mesh_stats"]["edge_mm"], "mesh_quality_before": r.quality_before.to_dict(),
            "max_displacement_mm": float(mag.max()), "plan_translation_mm": t_advance,
            "max_displacement_over_translation": float(mag.max() / t_advance),
            "n_points_outside_domain": d["n_points_outside_domain"], "domain": d["domain"],
        }
        del t0
    # cropped vs uncropped (coarser mesh so the whole-head solve stays small)
    kw = dict(surface_points=sk, target_edge_mm=6.0, material_model="linear")
    full = simulate_genioplasty(lab, geo, 2, 1, dp.plan, None, SolverOptions(), domain_margin_mm=None, **kw)
    crop = simulate_genioplasty(lab, geo, 2, 1, dp.plan, None, SolverOptions(), domain_margin_mm=60.0, **kw)
    both = full.inside_mask & crop.inside_mask
    diff = np.linalg.norm(full.displacement_at_points - crop.displacement_at_points, axis=1)[both]
    near = np.linalg.norm(sk - np.asarray(dp.plan.plane_point_mm), axis=1) < dp.plan.roi_radius_mm
    near &= both
    dn = np.linalg.norm(full.displacement_at_points - crop.displacement_at_points, axis=1)[near]
    runs["crop_vs_full_linear_6mm"] = {
        "free_dofs_full": full.n_free_dofs, "free_dofs_cropped": crop.n_free_dofs,
        "max_diff_all_skin_points_mm": float(diff.max()), "max_diff_within_roi_mm": float(dn.max()),
        "p95_diff_within_roi_mm": float(np.percentile(dn, 95)), "plan_translation_mm": t_advance,
        "fraction_roi_points_diff_gt_1mm": float((dn > 1.0).mean()), "n_roi_points": int(near.sum()),
        "note": "cropped and full meshes use different cell lattices, so part of the difference is discretisation",
    }
    report["genioplasty_default_plan"] = dp.plan.to_dict()
    report["genioplasty_runs"] = runs
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "synthetic_report.json").write_text(json.dumps(report, indent=1, default=float))
    (out_dir / "synthetic_report.md").write_text(render_md(report))
    return report


def render_md(r: dict) -> str:
    L = [
        "# Synthetic validation report",
        "",
        "**Synthetic phantom only.** This report verifies that the software is correct on analytic data whose "
        "ground truth is known by construction. It says **nothing about clinical accuracy**: the phantom is not "
        "anatomical, no patient data was used, and none of these numbers transfer to real scans. Research prototype, "
        "not a medical device.",
        "",
        f"Engine {r['engine_version']}, seed {r['seed']}, phantom {r['phantom']['shape_zyx']} voxels at "
        f"{r['phantom']['spacing_mm']} mm. Regenerate with `.venv/bin/python scripts/validate_synthetic.py`.",
        "",
        "## Segmentation of the reconstructed label volume vs ground truth",
        "",
        "Ground truth: label 1 = hole-filled head minus bone, label 2 = skull shell + mandible. The CT is the noisy "
        "HU rendering of the same phantom; reconstruction is thresholding (skin > -300 HU, bone >= 300 HU) + largest "
        "component + hole filling. Dice / HD95 / ASSD on the voxel grid (mm).",
        "",
        "| format | label | Dice | HD95 mm | ASSD mm | Hausdorff mm |",
        "|---|---|---|---|---|---|",
    ]
    for k, e in r["formats"].items():
        for lab, m in e["label_metrics"].items():
            L.append(f"| {k} | {lab} {m['name']} | {m['dice']:.4f} | {m['hd95_mm']:.2f} | {m['assd_mm']:.3f} | {m['hausdorff_mm']:.2f} |")
    L += ["", "## Reconstructed surface vs ground-truth label surface (NIfTI path)", "",
          "Point-to-surface distances, both directions (sampling-limited, slight over-estimate; see "
          "`fdt_validation.surface_distances`). The reconstruction smooths by half a voxel; the ground truth here is the "
          "raw marching-cubes surface of the label volume.", "",
          "| surface | symmetric mean mm | HD95 mm | Hausdorff mm | sampling gap mm |", "|---|---|---|---|---|"]
    for k, s in r["surface_distance"].items():
        L.append(f"| {k} | {s['symmetric_mean']:.3f} | {s['hd95']:.3f} | {s['hausdorff']:.3f} | {s['sampling_resolution_mm']:.2f} |")
    L += ["", "## One genioplasty run (default plan, phantom)", ""]
    for name, run in r["genioplasty_runs"].items():
        if name.startswith("crop_vs_full"):
            L += [f"**Cropped vs whole-volume solution** (linear, 6 mm): free dofs {run['free_dofs_full']} -> "
                  f"{run['free_dofs_cropped']}; max difference within the ROI {run['max_diff_within_roi_mm']:.3f} mm "
                  f"(p95 {run['p95_diff_within_roi_mm']:.3f}; {100 * run['fraction_roi_points_diff_gt_1mm']:.1f}% of {run['n_roi_points']} ROI skin points differ by > 1 mm: staircase-boundary outliers), over all skin points {run['max_diff_all_skin_points_mm']:.3f} mm, "
                  f"advance {run['plan_translation_mm']:.1f} mm. {run['note']}.", ""]
            continue
        L += [f"**{name}**: converged={run['converged']}, iterations={run['iterations']}, residual "
              f"{run['final_residual']:.1e}, {run['n_nodes']} nodes / {run['n_tets']} tets / {run['n_free_dofs']} free dofs, "
              f"inverted elements before/after {run['inverted_before']}/{run['inverted_after']}, min scaled Jacobian before "
              f"{run['min_scaled_jacobian_before']:.3f}, min detJ after {run['min_detJ_after']:.3f}, max skin displacement "
              f"{run['max_displacement_mm']:.2f} mm for a {run['plan_translation_mm']:.1f} mm advance "
              f"({run['n_points_outside_domain']} skin vertices outside the truncated domain).", ""]
    L += ["## Limits of this report", "",
          "* One analytic phantom, one noise seed: no variability across anatomies, scanners or pathologies.",
          "* The ground truth shares assumptions with the thresholds (the phantom's HU values are exactly the ones the "
          "thresholds expect), so segmentation agreement is optimistic by construction.",
          "* The FEM numbers show numerical health (convergence, no inversion), not agreement with real tissue.",
          "* Solver wall times in the JSON are machine dependent and not reproducible."]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "docs" / "validation"))
    a = ap.parse_args()
    rep = main(Path(a.out))
    print(json.dumps({k: rep[k] for k in ("formats",)}, indent=1)[:2500])
    print("wrote", a.out)
