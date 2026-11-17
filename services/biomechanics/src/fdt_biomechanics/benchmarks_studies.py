"""Numerical studies used for the documentation tables (locking, mesher quality, sphere-in-sphere, growth).

Each ``bench_*`` function prints markdown rows and returns a JSON-able dict. Not run by default pytest.
"""
from __future__ import annotations

import time

import numpy as np

from .materials import Material
from .mesh import TetMesh, build_tet_mesh_from_labels
from .solver import SolverOptions, solve_static


# --------------------------------------------------------------------------------------------------
# 3-D Cook's membrane (shear load), P1 displacement vs mixed
# --------------------------------------------------------------------------------------------------
def cook_mesh(n: int, nz: int | None = None, thickness: float = 10.0) -> TetMesh:
    """Cook's membrane geometry (corners (0,0), (48,44), (48,60), (0,44) in the xy plane, extruded in z by
    ``thickness``), n x n x nz cells split into Kuhn tets."""
    nz = nz or max(1, n // 4)
    lab = np.ones((nz, n, n), np.uint8)
    sp = (1.0 / n, 1.0 / n, 1.0 / nz)
    m = build_tet_mesh_from_labels(lab, sp, (0.5 * sp[0], 0.5 * sp[1], 0.5 * sp[2]), np.eye(3), [1], min(sp))
    xi, eta, ze = m.nodes[:, 0], m.nodes[:, 1], m.nodes[:, 2]
    y0 = 44.0 * xi
    y1 = 44.0 + 16.0 * xi
    nodes = np.stack([48.0 * xi, y0 + eta * (y1 - y0), thickness * ze], axis=1)
    return TetMesh(nodes=nodes, tets=m.tets, cell_label=m.cell_label, info={"cook_n": n, "nz": nz})


def cook_problem(mesh: TetMesh, traction_y: float = 1.0 / 16.0):
    """Clamp x=0 (all components), shear traction ``traction_y`` (force/area) on the face x=48."""
    nodes = mesh.nodes
    tol = 1e-9
    clamp = np.flatnonzero(np.abs(nodes[:, 0]) < tol)
    d = {int(i): np.zeros(3) for i in clamp}
    bf = mesh.boundary_faces()
    on_right = np.all(np.abs(nodes[bf][:, :, 0] - 48.0) < tol, axis=1)
    f = np.zeros((len(nodes), 3))
    tri = nodes[bf[on_right]]
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    for a in range(3):
        np.add.at(f[:, 1], bf[on_right][:, a], traction_y * area / 3.0)
    corner = np.flatnonzero((np.abs(nodes[:, 0] - 48.0) < tol) & (np.abs(nodes[:, 1] - 60.0) < tol))
    return d, f, corner


def cook_tip(mesh, n, nu, formulation, model="linear", E=70.0, solver="auto", opts=None):
    d, f, corner = cook_problem(mesh)
    mat = Material(model, {"young_modulus_kpa": E, "poisson_ratio": nu})
    o = opts or SolverOptions(formulation=formulation, linear_solver=solver, max_poisson=0.5, max_poisson_mixed=0.5)
    r = solve_static(mesh, {1: mat}, d, o, loads=f)
    return r, float(r.displacement[corner, 1].mean())


def bench_locking(quick: bool = False):
    nus = (0.3, 0.45, 0.49, 0.499, 0.4999)
    levels = (2, 4, 8, 16) if quick else (2, 4, 8, 16, 32)
    ref_n = 32 if quick else 64
    out = {"levels": list(levels), "ref_n": ref_n, "rows": []}
    print("Cook's membrane 3-D (thickness 10, E=70, shear load 1 total on x=48), tip u_y; reference = mixed, "
          f"n={ref_n}")
    for nu in nus:
        m_ref = cook_mesh(ref_n)
        t0 = time.perf_counter()
        r_ref, u_ref = cook_tip(m_ref, ref_n, nu, "mixed", solver="amg" if ref_n >= 32 else "auto")
        # Richardson using the previous level
        m_prev = cook_mesh(ref_n // 2)
        _, u_prev = cook_tip(m_prev, ref_n // 2, nu, "mixed")
        u_extrap = u_ref + (u_ref - u_prev) / 3.0
        row = {"nu": nu, "u_ref_mixed": u_ref, "u_richardson": u_extrap, "disp": [], "mixed": []}
        for n in levels:
            m = cook_mesh(n)
            _, ud = cook_tip(m, n, nu, "displacement")
            _, um = cook_tip(m, n, nu, "mixed")
            row["disp"].append(ud)
            row["mixed"].append(um)
        out["rows"].append(row)
        print(f"nu={nu}: ref {u_ref:.4f} (Richardson {u_extrap:.4f}) [{time.perf_counter() - t0:.0f}s]")
        print("  P1  :", " ".join(f"{u:8.4f} ({u / u_ref:5.2f})" for u in row["disp"]))
        print("  mixed:", " ".join(f"{u:8.4f} ({u / u_ref:5.2f})" for u in row["mixed"]), flush=True)
    return out
