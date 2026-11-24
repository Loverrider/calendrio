"""Command line: parted-bench validate | run | report | charuco | geometry | calibrate."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .common import BenchError, repo_root


def _cmd_validate(args: argparse.Namespace) -> int:
    from .manifest import resolve_subject_dir, validate_subject

    subject_dir = resolve_subject_dir(args.subject_dir)
    result = validate_subject(subject_dir, fill_sha=args.fill_sha)
    for warning in result.warnings:
        print(f"warning: {warning}")
    if result.filled:
        print(f"filled {result.filled} sha256 value(s) in manifest.json")
    if result.errors:
        for error in result.errors:
            print(f"error: {error}", file=sys.stderr)
        print(f"INVALID: {subject_dir} ({len(result.errors)} error(s))", file=sys.stderr)
        return 1
    print(f"OK: {subject_dir}")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    from .manifest import resolve_subject_dir
    from .pipeline import run_subject
    from .report import regenerate

    out_dir = Path(args.out)
    target = run_subject(
        resolve_subject_dir(args.subject),
        Path(args.renders),
        args.engine,
        out_dir,
        Path(args.debug_dir) if args.debug_dir else None,
    )
    md, js = regenerate(out_dir)
    print(f"wrote {target}\nwrote {md}\nwrote {js}")
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    from .report import regenerate

    md, js = regenerate(Path(args.out))
    print(f"wrote {md}\nwrote {js}")
    return 0


def _cmd_charuco(args: argparse.Namespace) -> int:
    from .charuco import SPEC, write_board

    path = write_board(Path(args.out))
    print(f"wrote {path}")
    print("spec:", ", ".join(f"{k}={v}" for k, v in SPEC.items()))
    print("Print on A4 at 100% scale, then measure one square with a ruler and note the real size.")
    return 0


def _fmt_mm(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def _cmd_geometry(args: argparse.Namespace) -> int:
    from .geometry import run_geometry
    from .report import regenerate

    out_dir = Path(args.out)
    target, report = run_geometry(Path(args.gt), Path(args.scene), out_dir, args.label)
    shape = report["shape"]
    for region in ("whole", "face"):
        for mode in ("absolute", "aligned"):
            block = shape[mode][region]
            print(
                f"{region:5s} {mode:8s} chamfer {_fmt_mm(block['chamfer_mm'])} mm  hd95 {_fmt_mm(block['hd95_mm'])} mm"
            )
    cameras = report["cameras"]["aligned"]
    print(f"{len(cameras)} camera(s) compared; scale error (physical) {_fmt_mm(report['scale']['physical_error_pct'])} %")
    md, js = regenerate(out_dir)
    print(f"wrote {target}\nwrote {md}\nwrote {js}")
    return 0


def _cmd_calibrate(args: argparse.Namespace) -> int:
    from .calibrate import calibrate_subject
    from .manifest import resolve_subject_dir

    target, result = calibrate_subject(resolve_subject_dir(args.subject_dir), args.k1)
    for warning in result["warnings"]:
        print(f"warning: {warning}")
    print(
        f"focal {result['focal_px']:.1f} px, reprojection RMS {result['reprojection_rms_px']:.3f} px, "
        f"{result['n_corners']} corners, board tilt {result['board_tilt_deg']:.1f} deg"
    )
    print(f"wrote {target}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="parted-bench", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("validate", help="validate a subject manifest (schema, files, sha256, rules)")
    p.add_argument("subject_dir", help="subject folder (or an id under $PARTED_DATA_DIR/subjects)")
    p.add_argument("--fill-sha", action="store_true", help="write missing sha256 values into manifest.json")
    p.set_defaults(func=_cmd_validate)

    default_out = str(repo_root() / "docs" / "validation")
    p = sub.add_parser("run", help="benchmark one subject against the renders of one engine")
    p.add_argument("--subject", required=True, help="subject folder (or an id under $PARTED_DATA_DIR/subjects)")
    p.add_argument("--renders", required=True, help="folder with <engine>/<role>.png, <engine>/poses.json, run.json")
    p.add_argument("--engine", required=True, choices=["fibres", "legacy"])
    p.add_argument("--out", default=default_out, help="output folder (default: docs/validation)")
    p.add_argument("--debug-dir", help="optional folder for alignment contact sheets (refused inside the repo for real subjects)")
    p.set_defaults(func=_cmd_run)

    p = sub.add_parser("report", help="regenerate report.md/report.json from <out>/subjects/*.json")
    p.add_argument("--out", default=default_out)
    p.set_defaults(func=_cmd_report)

    p = sub.add_parser("charuco", help="generate the printable ChArUco A4 board")
    p.add_argument("--out", required=True, help="output PNG, e.g. board.png")
    p.set_defaults(func=_cmd_charuco)

    p = sub.add_parser("geometry", help="shape/pose/focal/scale error of an exported scene against a synthetic ground truth")
    p.add_argument("--gt", required=True, help="<subject_dir>/ground_truth.json written by parted-engine synth")
    p.add_argument("--scene", required=True, help="exported parted-scene/1 directory")
    p.add_argument("--out", default=default_out, help="output folder (default: docs/validation)")
    p.add_argument("--label", help="name of this reconstruction in the report (default: the scene folder name)")
    p.set_defaults(func=_cmd_geometry)

    p = sub.add_parser("calibrate", help="estimate the focal length from the ChArUco photo, write calibration.json")
    p.add_argument("subject_dir", help="subject folder (or an id under $PARTED_DATA_DIR/subjects)")
    p.add_argument("--k1", action="store_true", help="also estimate the radial distortion k1")
    p.set_defaults(func=_cmd_calibrate)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except BenchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
