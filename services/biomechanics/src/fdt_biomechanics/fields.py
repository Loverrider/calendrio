"""Per-element output fields for visual QA and node mapping."""
from __future__ import annotations

from typing import Optional

import numpy as np

from . import kernels as k
from .constitutive import Constitutive
from .mesh import TetMesh
from .solver import SolveResult, _growth_per_tet


def element_fields(mesh: TetMesh, result: SolveResult, materials: dict, growth=None,
                   max_poisson: float = 0.49999) -> dict:
    """Per-tet fields of a solution (arrays of length ``mesh.n_tets``):

    ``stretches`` (K,3) principal stretches (descending), ``J`` volumetric ratio det F, ``volume_change`` J-1,
    ``cauchy`` (K,3,3), ``von_mises`` [kPa], ``pressure`` (-tr(sigma)/3, compression positive; for the mixed formulation -pbar, the mixed unknown p being the
    mean stress, tension positive; NaN for tets without a pressure dof),
    ``strain_energy_density`` [kPa = kJ/m^3] (per reference volume; includes the volumetric part).
    Linear materials use small-strain stress/energy. Materials are evaluated with the same constitutive tables
    the solver used (``result.formulation``)."""
    nodes, tets = np.asarray(mesh.nodes), np.asarray(mesh.tets)
    x = nodes + result.displacement
    Xe = nodes[tets]
    Dm = (Xe[:, 1:] - Xe[:, :1]).transpose(0, 2, 1)
    Dc = (x[tets][:, 1:] - x[tets][:, :1]).transpose(0, 2, 1)
    F = Dc @ np.linalg.inv(Dm)
    J = np.linalg.det(F)
    C = np.einsum("eiJ,eiK->eJK", F, F)
    stretches = np.sqrt(np.clip(np.linalg.eigvalsh(C), 0, None))[:, ::-1]
    labels = np.unique(mesh.cell_label)
    mats = {int(l): (materials[int(l)] if int(l) in materials else materials[l]) for l in labels}
    mats = {l: m.with_poisson_cap(max_poisson) for l, m in mats.items()}
    mixed = result.formulation == "mixed"
    hyper = any(m.model != "linear" for m in mats.values())
    g = _growth_per_tet(mesh, growth)
    con = Constitutive(mesh.cell_label, mats, result.formulation, g, hyper)
    idx = np.arange(len(tets))
    eye = np.eye(3)[None]
    pbar = None
    if mixed:
        pbar = result.pressure[tets].mean(axis=1)  # NaN where a node has no pressure dof (all-prescribed tets)
    if not hyper:
        eps = k.small_strain(F - eye)
        tr = np.einsum("eii->e", eps)
        sig = con.lam[:, None, None] * tr[:, None, None] * eye + 2 * con.mu[:, None, None] * eps
        sed = 0.5 * np.einsum("eij,eij->e", sig, eps)
        if mixed:
            dev = 2 * con.mu[:, None, None] * (eps - (tr / 3)[:, None, None] * eye)
            sig = dev + pbar[:, None, None] * eye
    else:
        sig = con.stress_cauchy(idx, F, pbar)
        sed = con.energy(idx, F)
    tr_s = np.einsum("eii->e", sig)
    dev = sig - (tr_s / 3)[:, None, None] * eye
    vm = np.sqrt(1.5 * np.einsum("eij,eij->e", dev, dev))
    return {
        "stretches": stretches, "J": J, "volume_change": J - 1.0, "cauchy": sig, "von_mises": vm,
        "pressure": -pbar if mixed else -tr_s / 3.0, "strain_energy_density": sed,
    }


def to_nodes(mesh: TetMesh, values: np.ndarray, weights: str = "volume") -> np.ndarray:
    """Average a per-tet field ((K,) or (K,...)) to the nodes, weighted by element volume (or uniformly)."""
    v = np.asarray(values, dtype=float)
    w = np.abs(mesh.volumes()) if weights == "volume" else np.ones(mesh.n_tets)
    N = mesh.n_nodes
    flat = v.reshape(len(v), -1)
    out = np.zeros((N, flat.shape[1]))
    den = np.zeros(N)
    for a in range(4):
        np.add.at(den, mesh.tets[:, a], w)
        for c in range(flat.shape[1]):
            out[:, c] += np.bincount(mesh.tets[:, a], weights=w * flat[:, c], minlength=N)
    out /= np.maximum(den, 1e-300)[:, None]
    return out.reshape((N,) + v.shape[1:])


def pressure_oscillation(mesh: TetMesh, pressure: np.ndarray) -> float:
    """Checkerboard indicator: RMS of the nodal pressure deviation from the average of its edge neighbours,
    divided by the RMS pressure variation (std). ~0 for a smooth field, O(1) or more for checkerboarding."""
    p = np.nan_to_num(np.asarray(pressure, float))
    pairs = np.array([(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)])
    a = mesh.tets[:, pairs[:, 0]].ravel()
    b = mesh.tets[:, pairs[:, 1]].ravel()
    key = np.unique(np.sort(np.stack([a, b], 1), axis=1), axis=0)
    N = mesh.n_nodes
    s = np.bincount(key[:, 0], weights=p[key[:, 1]], minlength=N) + np.bincount(key[:, 1], weights=p[key[:, 0]], minlength=N)
    c = np.bincount(key[:, 0], minlength=N) + np.bincount(key[:, 1], minlength=N)
    interior = np.setdiff1d(np.arange(N), mesh.boundary_nodes())
    lap = p[interior] - s[interior] / c[interior]
    sd = np.std(p[interior])
    return float(np.sqrt(np.mean(lap**2)) / max(sd, 1e-300))
