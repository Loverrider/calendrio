#!/usr/bin/env python3
"""Download a small set of PUBLIC, de-identified head datasets into data/public/<name>/ (git-ignored).

Every file is content-addressed (the URL ends with its sha256) and is verified against the pinned sha256
before being kept; TLS verification is never disabled. A ``SOURCE.json`` is written next to the files of each dataset
(source URL, sha256, size, licence/terms text, citation, provenance caveats).

Usage: python scripts/fetch_public_data.py [--only NAME ...] [--out data/public] [--list]
Exit code 0 even if some hosts fail (failures are printed and written to data/public/FETCH_FAILURES.json).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BASE = "https://github.com/Slicer/SlicerTestingData/releases/download/SHA256/"
SAMPLEDATA_PY = ("https://github.com/Slicer/Slicer/blob/main/Modules/Scripted/SampleData/SampleData.py "
                 "(source list of sample data URLs)")
CITATION_SLICER = ("Fedorov A, Beichel R, Kalpathy-Cramer J, et al. 3D Slicer as an image computing platform for the "
                   "Quantitative Imaging Network. Magn Reson Imaging 2012;30(9):1323-41. doi:10.1016/j.mri.2012.05.001 "
                   "; data: Slicer/SlicerTestingData (https://github.com/Slicer/SlicerTestingData)")
TERMS_DONATED = ("SampleData.py acknowledgement text of 3D Slicer: 'MRHead, CBCT-MR Head, and CT-MR Brain data sets were "
                 "donated to 3D Slicer project by the persons visible in the images, to be used without any "
                 "restrictions.' (No formal SPDX licence is attached to the files; terms are this statement.)")
TERMS_DENTAL = ("No dataset-specific licence or terms statement is published for 'CBCT Dental Surgery' in "
                "SampleData.py or in the SlicerTestingData README. It is distributed publicly by the 3D Slicer project as "
                "sample/testing data (de-identified: gipl volume, no DICOM header). The files are NOT redistributed in "
                "this repository (data/ is git-ignored); treat as 'public sample data, terms unspecified'.")

DATASETS = {
    "dental_surgery": {
        "title": "CBCT Dental Surgery (pre-/post-operative CBCT of one patient)",
        "terms": TERMS_DENTAL, "citation": CITATION_SLICER,
        "files": [
            ("PreDentalSurgery.gipl.gz", "7bfa16945629c319a439f414cfb7edddd2a97ba97753e12eede3b56a0eb09968"),
            ("PostDentalSurgery.gipl.gz", "4cdc3dc35519bb57daeef4e5df89c00849750e778809e94971d3876f95cc7bbd"),
        ],
    },
    "cbct_mr_head": {
        "title": "CBCT-MR Head (CBCT + MR of the same subject)",
        "terms": TERMS_DONATED, "citation": CITATION_SLICER,
        "files": [
            ("DZ-CBCT.nrrd", "4ce7aa75278b5a7b757ed0c8d7a6b3caccfc3e2973b020532456dbc8f3def7db"),
            ("DZ-MR.nrrd", "b5e9f8afac58d6eb0e0d63d059616c25a98e0beb80f3108410b15260a6817842"),
        ],
    },
    "ct_mr_brain": {
        "title": "CT-MR Brain (CT, MR T1, MR T2 of the same subject)",
        "terms": TERMS_DONATED, "citation": CITATION_SLICER,
        "files": [
            ("CT-brain.nrrd", "6a5b6caccb76576a863beb095e3bfb910c50ca78f4c9bf043aa42f976cfa53d1"),
            ("MR-brain-T1.nrrd", "2da3f655ed20356ee8cdf32aa0f8f9420385de4b6e407d28e67f9974d7ce1593"),
            ("MR-brain-T2.nrrd", "fa1fe5910a69182f2b03c0150d8151ac6c75df986449fb5a6c5ae67141e0f5e7"),
        ],
    },
    "mrhead": {
        "title": "MRHead (single MR T1 head)",
        "terms": TERMS_DONATED, "citation": CITATION_SLICER,
        "files": [("MR-head.nrrd", "cc211f0dfd9a05ca3841ce1141b292898b2dd2d3f08286affadf823a7e58df93")],
    },
}


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def download(url: str, dest: Path, expected: str) -> None:
    """Stream to dest.part, verify sha256, then rename. Uses system proxy env + CA bundle (never verify=False)."""
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "fdt-fetch/1.0"})
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            f.write(chunk)
    if h.hexdigest() != expected:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"sha256 mismatch for {url}: got {h.hexdigest()} expected {expected}")
    os.replace(tmp, dest)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", help="dataset names (default: all)")
    ap.add_argument("--out", default=str(REPO / "data" / "public"))
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    if a.list:
        for k, v in DATASETS.items():
            print(k, "-", v["title"], [f for f, _ in v["files"]])
        return 0
    out = Path(a.out)
    failures = []
    for name in (a.only or DATASETS):
        if name not in DATASETS:
            print(f"unknown dataset {name}", file=sys.stderr)
            continue
        ds = DATASETS[name]
        d = out / name
        d.mkdir(parents=True, exist_ok=True)
        recs = []
        for fname, sha in ds["files"]:
            dest, url = d / fname, BASE + sha
            try:
                if dest.exists() and sha256_file(dest) == sha:
                    print(f"[{name}] {fname}: present, sha256 ok")
                else:
                    t0 = time.time()
                    download(url, dest, sha)
                    print(f"[{name}] {fname}: downloaded {dest.stat().st_size/1e6:.1f} MB in {time.time()-t0:.1f}s, sha256 ok")
                recs.append({"file": fname, "url": url, "sha256": sha, "size_bytes": dest.stat().st_size})
            except Exception as e:
                msg = f"{type(e).__name__}: {e}"
                print(f"[{name}] {fname}: FAILED {url} -> {msg}", file=sys.stderr)
                failures.append({"dataset": name, "file": fname, "url": url, "error": msg})
        if recs:
            (d / "SOURCE.json").write_text(json.dumps({
                "dataset": name, "title": ds["title"], "files": recs,
                "host": "github.com/Slicer/SlicerTestingData release assets (content-addressed by sha256)",
                "listed_in": SAMPLEDATA_PY, "terms": ds["terms"], "citation": ds["citation"],
                "de_identification": "Files carry no DICOM patient header (gipl/nrrd). Faces are visible in the images "
                                      "(donated by the subjects per Slicer for MRHead/CBCT-MR/CT-MR; unspecified for dental).",
            }, indent=2))
    (out / "FETCH_FAILURES.json").write_text(json.dumps(failures, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
