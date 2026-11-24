"""parted-engine command line: validate, render, parity, synth."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .scene import Scene, SceneError, load_scene


def _load(path: str) -> Scene | None:
    try:
        return load_scene(path)
    except SceneError as exc:
        print(f"INVALID: {path}", file=sys.stderr)
        for problem in exc.problems:
            print(f"  ERROR: {problem}", file=sys.stderr)
        return None


def cmd_validate(args: argparse.Namespace) -> int:
    scene = _load(args.scene)
    if scene is None:
        return 1
    for w in scene.warnings:
        print(f"WARNING: {w}")
    d = scene.data
    print(
        f"OK: parted-scene/1, {len(d['nodes'])} node(s), {len(d['cameras'])} camera(s), "
        f"{d['hair']['curve_count']} curve(s), {len(d['files'])} file(s) verified"
    )
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    scene = _load(args.scene)
    if scene is None:
        return 1
    names = [c["name"] for c in scene.cameras] if args.camera == "all" else [args.camera]
    for n in names:
        try:
            scene.camera(n)
        except KeyError as exc:
            print(f"ERROR: {exc.args[0]}", file=sys.stderr)
            return 1

    from . import render as render_mod

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    try:
        session = render_mod.Session(scene, device=args.device, seed=args.seed)
    except render_mod.DeviceError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    cameras: dict[str, dict] = {}
    for name in names:
        cam = scene.camera(name)
        noisy = session.render(name, spp=args.spp, hair=not args.no_hair, denoise=False, exr_path=out / f"{name}.exr")
        entry = {"width": cam["width"], "height": cam["height"], "seconds": round(noisy.seconds, 3)}
        shown = noisy
        if args.denoise:
            den = session.render(
                name, spp=args.spp, hair=not args.no_hair, denoise=True, exr_path=out / f"{name}.denoised.exr"
            )
            entry["seconds_denoised"] = round(den.seconds, 3)
            shown = den
        render_mod.write_png(shown.rgba, out / f"{name}.png")
        cameras[name] = entry
        print(f"{name}: {cam['width']}x{cam['height']} {args.spp} spp {session.device.kind} {noisy.seconds:.2f}s")
    info = {
        "bpy_version": render_mod.bpy_version(),
        "device": {"kind": session.device.kind, "name": session.device.name},
        "device_requested": args.device,
        "spp": args.spp,
        "seed": args.seed,
        "denoise": bool(args.denoise),
        "hair": not args.no_hair,
        "png": "denoised" if args.denoise else "noisy",
        "cameras": cameras,
        "scene_files_sha256": scene.file_hashes,
    }
    (out / "render.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return 0


def cmd_parity(args: argparse.Namespace) -> int:
    scene = _load(args.scene)
    if scene is None:
        return 1
    from .parity import run_parity

    report = run_parity(scene, Path(args.out), spp=args.spp, device=args.device, seed=args.seed)
    if not report["cameras"]:
        print("ERROR: no camera has reference_web/<camera>.png and .nohair.png", file=sys.stderr)
        return 1
    for name, c in report["cameras"].items():
        if "error" in c:
            print(f"{name}: ERROR {c['error']}")
        else:
            print(
                f"{name}: IoU head-only {c['iou_head_only']:.4f}, with hair {c['iou_with_hair']:.4f}, "
                f"F head-only {c['fscore_head_only']:.4f}, F with hair {c['fscore_with_hair']:.4f}"
            )
    print("PARITY " + ("PASSED" if report["passed"] else "FAILED"))
    return 0 if report["passed"] else 1


def cmd_synth(args: argparse.Namespace) -> int:
    scene = _load(args.scene)
    if scene is None:
        return 1
    from . import render as render_mod
    from . import synth as synth_mod
    from .synth_rig import RigError, load_rig

    try:
        rig = load_rig(args.rig)
        synth_mod.run_synth(scene, rig, Path(args.out), spp=args.spp, seed=args.seed, device=args.device)
    except (RigError, synth_mod.SynthError, render_mod.DeviceError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"wrote synthetic subject {rig.name} to {args.out}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="parted-engine", description="Parted local reference engine (Blender Cycles).")
    sub = p.add_subparsers(dest="command", required=True)

    v = sub.add_parser("validate", help="validate a parted-scene/1 directory")
    v.add_argument("scene")
    v.set_defaults(func=cmd_validate)

    r = sub.add_parser("render", help="path-trace scene cameras")
    r.add_argument("scene")
    r.add_argument("--camera", default="all", help="camera name or 'all' (default)")
    r.add_argument("--spp", type=int, default=128)
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--device", choices=["auto", "gpu", "cpu"], default="auto")
    r.add_argument("--no-hair", action="store_true", help="hide the hair curves")
    r.add_argument("--denoise", action="store_true", help="also write <camera>.denoised.exr (OIDN)")
    r.add_argument("--out", required=True)
    r.set_defaults(func=cmd_render)

    q = sub.add_parser("parity", help="compare Cycles silhouettes with reference_web renders")
    q.add_argument("scene")
    q.add_argument("--out", required=True)
    q.add_argument("--spp", type=int, default=16)
    q.add_argument("--seed", type=int, default=0)
    q.add_argument("--device", choices=["auto", "gpu", "cpu"], default="auto")
    q.set_defaults(func=cmd_parity)

    y = sub.add_parser("synth", help="render a synthetic benchmark subject (photos, EXIF, manifest, ground truth)")
    y.add_argument("scene")
    y.add_argument("--rig", required=True, help="rig JSON (see engine/rigs/)")
    y.add_argument("--out", required=True, help="subject directory to write")
    y.add_argument("--spp", type=int, default=128)
    y.add_argument("--seed", type=int, default=0)
    y.add_argument("--device", choices=["auto", "gpu", "cpu"], default="auto")
    y.set_defaults(func=cmd_synth)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
