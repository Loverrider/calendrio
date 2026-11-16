#!/usr/bin/env python
"""Write SYNTHETIC demo data to ``data/demo/``.

EVERYTHING produced here is SYNTHETIC: an analytic head phantom (ellipsoids with HU-like values), not patient
data and not anatomically accurate. The DICOM files carry FAKE PHI on purpose (to exercise PHI filtering).

Outputs:
  phantom_ct_dicom.zip     CT-like DICOM series (one file per slice) in a zip
  phantom_ct.nii.gz        the same volume as NIfTI
  phantom_labels.nii.gz    ground-truth label volume (1 soft tissue, 2 skull-like shell, 3 mandible-like U + chin)
  phantom_labels.json      fdt_sidecar naming the labels (structure + anatomical class)
"""
from __future__ import annotations

import argparse
import json
import shutil
import tempfile
import zipfile
from pathlib import Path

from fdt_ingestion import synthetic as syn

LABELS = {
    "1": {"structure": "soft_tissue", "anatomical_class": "SOFT_TISSUE"},
    "2": {"structure": "skull", "anatomical_class": "SKELETAL"},
    "3": {"structure": "mandible", "anatomical_class": "SKELETAL"},
}


def make(out: Path, shape=(96, 112, 96), spacing=(1.5, 1.5, 1.5), seed: int = 0) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    vol, labels, geom = syn.make_head_phantom(shape_zyx=shape, spacing=spacing, seed=seed)
    paths = {"nifti": syn.write_nifti(vol, geom, out / "phantom_ct.nii.gz"),
             "labels": syn.write_nifti(labels, geom, out / "phantom_labels.nii.gz")}
    sidecar = {"fdt_sidecar": 1, "synthetic": True,
               "labels": {"phantom_labels.nii.gz": LABELS},
               "note": "SYNTHETIC phantom; not patient data"}
    (out / "phantom_labels.json").write_text(json.dumps(sidecar, indent=1))
    paths["sidecar"] = out / "phantom_labels.json"
    with tempfile.TemporaryDirectory() as td:
        files = syn.write_dicom_series(vol, geom, Path(td) / "dicom", modality="CT")
        zpath = out / "phantom_ct_dicom.zip"
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(files):
                z.write(f, f"dicom/{Path(f).name}")
    paths["zip"] = zpath
    return paths


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "data" / "demo"))
    a = ap.parse_args()
    for k, p in make(Path(a.out)).items():
        print(f"{k:8s} {p}  ({p.stat().st_size / 1e6:.2f} MB)")
