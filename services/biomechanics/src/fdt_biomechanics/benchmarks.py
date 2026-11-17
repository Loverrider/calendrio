"""Reproducible benchmarks (not part of the default pytest run).

    python -m fdt_biomechanics.benchmarks solver  [--sizes 50000 150000 400000] [--models linear neo_hookean]
    python -m fdt_biomechanics.benchmarks locking [--quick]
    python -m fdt_biomechanics.benchmarks mesher
    python -m fdt_biomechanics.benchmarks sphere
    python -m fdt_biomechanics.benchmarks growth
    python -m fdt_biomechanics.benchmarks all

Thread usage is capped at 2 BLAS/OpenMP threads (set before numpy is imported when run as ``__main__``).
Each solver case runs in its own subprocess so that the reported peak RSS is the peak of that case only.
Results are printed as markdown tables and (with ``--json out.json``) saved.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "2")

import argparse
import json
import resource
import subprocess
import sys
import time

import numpy as np

from .materials import literature_bone, literature_soft_tissue
from .mesh import build_tet_mesh_from_labels
from .solver import SolverOptions, solve_static


# --------------------------------------------------------------------------------------------------
# 1. scalable solver: bone-prescribed soft-tissue-like block
# --------------------------------------------------------------------------------------------------
def bone_soft_problem(n: int, bone_radius_frac: float = 0.22, spacing: float = 1.0):
    """Soft cube (n^3 voxels, ``spacing`` mm edge) with a spherical rigid 'bone' inside; the bone nodes get a
    prescribed rigid rotation (0.05 rad about z) + translation (~2.5% of the edge); the cube surface is free."""
    lab = np.full((n, n, n), 2, np.uint8)
    z, y, x = np.mgrid[:n, :n, :n]
    c = (n - 1) / 2
    lab[((x - c) ** 2 + (y - c) ** 2 + (z - c) ** 2) < (bone_radius_frac * n) ** 2] = 1
    mesh = build_tet_mesh_from_labels(lab, (spacing,) * 3, (0, 0, 0), np.eye(3), [1, 2], spacing)
    bone = mesh.nodes_of_label(1)
    cen = np.full(3, c * spacing)
    th = 0.05
    R = np.array([[np.cos(th), -np.sin(th), 0], [np.sin(th), np.cos(th), 0], [0, 0, 1]])
    shift = np.array([0.5, 0.0, 0.3]) * n * spacing / 20
    d = {int(i): (R @ (mesh.nodes[i] - cen) + cen - mesh.nodes[i]) + shift for i in bone}
    return mesh, d


def n_for_dofs(target_dofs: int) -> int:
    """Approximate cube size n giving ``target_dofs`` free dofs (3 * (n+1)^3 * (1 - bone fraction))."""
    best, bd = 6, 1e18
    for n in range(6, 140):
        bone = 4.0 / 3.0 * np.pi * (0.22 * n) ** 3
        free = 3 * ((n + 1) ** 3 - bone)
        if abs(free - target_dofs) < bd:
            best, bd = n, abs(free - target_dofs)
    return best


def _case_solver(n: int, model: str, solver: str, formulation: str = "displacement", nu: float | None = None,
                 save: str | None = None) -> dict:
    t0 = time.perf_counter()
    mesh, d = bone_soft_problem(n)
    t_mesh = time.perf_counter() - t0
    soft = literature_soft_tissue(model)
    if nu is not None:
        p = dict(soft.params)
        p["poisson_ratio"] = nu
        from .materials import Material
        soft = Material(model, p)
    mats = {1: literature_bone(), 2: soft}
    opts = SolverOptions(linear_solver=solver, formulation=formulation, max_poisson_mixed=0.49999)
    t1 = time.perf_counter()
    r = solve_static(mesh, mats, d, opts)
    wall = time.perf_counter() - t1
    si = r.solver_info
    out = {
        "n": n, "model": model, "solver_requested": solver, "formulation": formulation,
        "free_dofs": int(r.n_free_dofs), "tets": int(mesh.n_tets), "converged": bool(r.converged),
        "newton_iterations": int(r.iterations), "load_steps": int(r.n_load_steps_used),
        "solve_wall_s": wall, "mesh_s": t_mesh, "solver_used": si.get("solver"),
        "krylov_per_solve": si.get("krylov_iterations"), "krylov_total": si.get("krylov_iterations_total"),
        "setup_s": si.get("setup_time_s"), "linear_solve_s": si.get("solve_time_s"),
        "assembly_s": si.get("assembly_time_s"), "residual_s": si.get("residual_time_s"),
        "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0,
        "max_disp": float(np.abs(r.displacement).max()),
    }
    if save:
        np.save(save, r.displacement)
    return out


def _run_case_subprocess(**kw) -> dict:
    args = [sys.executable, "-m", "fdt_biomechanics.benchmarks", "_case", json.dumps(kw)]
    p = subprocess.run(args, capture_output=True, text=True)
    if p.returncode != 0:
        return {"error": p.stderr[-2000:], **kw}
    return json.loads(p.stdout.strip().splitlines()[-1])


def bench_solver(sizes=(50_000, 150_000, 400_000), models=("linear", "neo_hookean"), compare_direct_up_to=60_000,
                 out=None):
    rows = []
    for tgt in sizes:
        n = n_for_dofs(tgt)
        for model in models:
            rows.append(_run_case_subprocess(n=n, model=model, solver="amg"))
            print(_fmt_solver_row(rows[-1]), flush=True)
    # agreement with the direct solver at a size where both run
    agree = []
    n = n_for_dofs(compare_direct_up_to)
    for model in models:
        base = f"/tmp/fdt_bench_u_{n}_{model}"
        ra = _run_case_subprocess(n=n, model=model, solver="amg", save=base + "_amg.npy")
        rd = _run_case_subprocess(n=n, model=model, solver="direct", save=base + "_direct.npy")
        ua, ud = np.load(base + "_amg.npy"), np.load(base + "_direct.npy")
        err = float(np.abs(ua - ud).max() / np.abs(ud).max())
        agree.append({"model": model, "n": n, "free_dofs": ra.get("free_dofs"), "rel_inf_diff": err,
                      "amg_s": ra.get("solve_wall_s"), "direct_s": rd.get("solve_wall_s"),
                      "amg_rss_mb": ra.get("peak_rss_mb"), "direct_rss_mb": rd.get("peak_rss_mb")})
        print("agreement", agree[-1], flush=True)
    res = {"scaling": rows, "agreement": agree}
    if out:
        json.dump(res, open(out, "w"), indent=1)
    return res


def _fmt_solver_row(r):
    if "error" in r:
        return f"ERROR {r['error'][-300:]}"
    return (f"| {r['model']:12s} | {r['free_dofs']:8d} | {r['solver_used']:>10s} | {r['newton_iterations']:3d} | "
            f"{r['solve_wall_s']:7.1f} | {r['assembly_s']:7.1f} | {r['linear_solve_s']:7.1f} | {r['krylov_total']} | "
            f"{r['peak_rss_mb'] / 1024:5.2f} |")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m fdt_biomechanics.benchmarks")
    ap.add_argument("what", choices=["solver", "locking", "mesher", "sphere", "growth", "all", "_case"])
    ap.add_argument("payload", nargs="?")
    ap.add_argument("--sizes", type=int, nargs="*", default=[50_000, 150_000, 400_000])
    ap.add_argument("--models", nargs="*", default=["linear", "neo_hookean"])
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    if a.what == "_case":
        print(json.dumps(_case_solver(**json.loads(a.payload))))
        return 0
    results = {}
    if a.what in ("solver", "all"):
        print("| model | free dofs | solver | Newton | wall s | assembly s | linear solve s | Krylov its | peak RSS GB |")
        results["solver"] = bench_solver(tuple(a.sizes if not a.quick else [20_000]), tuple(a.models),
                                         compare_direct_up_to=15_000 if a.quick else 60_000)
    for name in ("locking", "mesher", "sphere", "growth"):
        if a.what in (name, "all"):
            from . import benchmarks_studies as bs
            results[name] = getattr(bs, f"bench_{name}")(quick=a.quick)
    if a.json:
        json.dump(results, open(a.json, "w"), indent=1, default=float)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
