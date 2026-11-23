"""Static finite-deformation FEM on linear (P1) tetrahedra.

Total-Lagrangian formulation, vectorised numpy/scipy assembly with a pre-computed sparsity pattern.

* Linear elasticity: small strain, one linear solve.
* Hyperelastic (neo-Hookean / Mooney-Rivlin / Ogden): Newton-Raphson with the analytic consistent tangent,
  incremental load stepping of the Dirichlet data (adaptive halving on failure), a linear-elastic
  predictor at the start of each load step, and a backtracking line search that rejects any trial
  with det(F) <= 0 or no residual decrease. Convergence: ||R_free|| <= rtol * ref, where ref =
  max(||R_free at start of step||, ||internal force||).
* Linear solvers (``SolverOptions.linear_solver``): ``direct`` (SuperLU), ``amg`` (smoothed-aggregation AMG
  with rigid-body near-nullspace as CG preconditioner, inexact Newton with Eisenstat-Walker forcing terms)
  or ``auto`` (direct below ``amg_min_dofs`` free dofs, AMG above). See ``linsolve.py``.
* Formulations (``SolverOptions.formulation``): ``displacement`` (default, unchanged) or ``mixed`` (stabilised
  P1/P1 displacement-pressure, locking-free, see ``mixed.py``).
* Optional isotropic volumetric growth ``growth=`` (F = Fe g I) and nodal dead loads ``loads=``.

Dirichlet data: ``{node_index: (3,) displacement}``; a NaN component means "that component is free"
(e.g. symmetry planes). Nodes whose three components are all prescribed (typically bone, treated as
rigid) and the tets whose nodes are all fully prescribed are removed from the unknowns/assembly.

KNOWN NUMERICAL LIMITATION of ``formulation='displacement'``: P1 tets with a near-incompressible material
suffer volumetric locking (over-stiff, under-predicted displacement as nu -> 0.5). The default cap is
nu <= 0.45 (``SolverOptions.max_poisson``); capped materials and nu >= 0.4 produce an entry in
``SolveResult.warnings``. Use ``formulation='mixed'`` (cap ``max_poisson_mixed``) for nu -> 0.5.
"""
from __future__ import annotations

try:
    import resource  # POSIX only
except ImportError:  # Windows
    resource = None
import time
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import scipy.sparse as sp

from . import kernels as _k
from .assembly import PatternAssembler
from .constitutive import Constitutive
from .linsolve import TangentSolver, have_pyamg, rigid_body_modes
from .materials import Material
from .mesh import TetMesh
from .mixed import mixed_element
from .quality import MeshQualityReport, check_mesh_quality, signed_volumes

# backwards-compatible private names (the old tests import _stress/_tangent from this module)
_Geom = _k.Geom
_defgrad = _k.defgrad
_stress = _k.legacy_stress
_tangent = _k.legacy_tangent
_tangent_linear = _k.tangent_linear
_element_matrices = _k.element_matrices
_element_forces = _k.element_forces

_FORMULATIONS = {"displacement": "displacement", "mixed": "mixed", "mixed_up": "mixed", "mixed_p1p1": "mixed"}


@dataclass
class SolverOptions:
    n_load_steps: int = 4
    rtol: float = 1e-8
    max_iter: int = 30
    max_halvings: int = 6  # load-step halvings allowed relative to the nominal step
    max_poisson: float = 0.45
    direct_max_dofs: int = 120_000  # linear_solver='auto' without pyamg: above this use CG+ILU instead of LU
    line_search_max: int = 12
    cg_rtol: float = 1e-11
    # ---- scalable solver / formulation (all opt-in; defaults keep the old behaviour for small problems) ----
    formulation: str = "displacement"  # "displacement" | "mixed"
    max_poisson_mixed: float = 0.49999  # Poisson cap used by the locking-free formulation
    linear_solver: str = "auto"  # "auto" | "direct" | "amg"
    amg_min_dofs: int = 30_000  # 'auto': AMG above this many free dofs
    krylov_maxiter: int = 500
    amg_max_coarse: int = 500
    amg_theta: float = 0.0  # strength-of-connection threshold of the aggregation
    inexact_newton: bool = True  # Eisenstat-Walker forcing terms for Krylov linear solves
    ew_gamma: float = 0.9
    ew_alpha: float = 2.0
    eta_max: float = 0.1
    eta_initial: float = 0.02
    predictor_rtol: float = 1e-4  # Krylov tolerance of the linear predictor of each load step
    ppp_alpha: float = 1.0  # pressure-projection stabilisation constant of the mixed formulation
    chunk: int = 60_000  # elements per kernel chunk (memory bound)


@dataclass
class SolveResult:
    displacement: np.ndarray
    converged: bool
    iterations: int
    residual_history: list
    final_residual: float
    min_detJ: float
    quality_after: MeshQualityReport
    n_inverted_after: int
    n_inverted_prescribed_only: int
    volume_before: dict
    volume_after: dict
    wall_time_s: float
    warnings: list
    internal_force: np.ndarray = field(repr=False, default=None)
    load_fraction_reached: float = 1.0
    n_load_steps_used: int = 0
    n_step_halvings: int = 0
    model: str = "linear"
    n_free_dofs: int = 0
    n_active_tets: int = 0
    linear_solver: str = "direct"
    formulation: str = "displacement"
    pressure: Optional[np.ndarray] = field(repr=False, default=None)  # (N,) kPa (mixed only; NaN = no pressure dof)
    element_J: Optional[np.ndarray] = field(repr=False, default=None)  # (K,) det F of every mesh tet
    solver_info: dict = field(default_factory=dict)

    @property
    def valid(self) -> bool:
        return bool(
            self.converged
            and self.n_inverted_after == 0
            and np.all(np.isfinite(self.displacement))
            and (len(self.residual_history) == 0 or np.all(np.isfinite(np.asarray(self.residual_history, dtype=float))))
        )

    def raise_if_invalid(self) -> None:
        """Raise RuntimeError if the solve did not converge or produced inverted elements."""
        if not self.converged:
            reason = f"; reason(s): {' | '.join(str(w) for w in self.warnings)}" if self.warnings else ""
            raise RuntimeError(
                f"static solve did not converge (final relative residual {self.final_residual:.3e}, "
                f"load fraction reached {self.load_fraction_reached:.3f}, step halvings {self.n_step_halvings})"
                + reason
            )
        if len(self.residual_history) and not np.all(np.isfinite(np.asarray(self.residual_history, dtype=float))):
            raise RuntimeError("non-finite residual history: the solve cannot be reported as converged")
        if self.n_inverted_after > 0:
            raise RuntimeError(f"{self.n_inverted_after} inverted element(s) in the deformed mesh")
        if not np.all(np.isfinite(self.displacement)):
            raise RuntimeError("non-finite displacement")

    def to_dict(self, include_arrays: bool = False) -> dict:
        def f(v):
            v = float(v)
            return v if np.isfinite(v) else None

        d = {
            "converged": bool(self.converged),
            "iterations": int(self.iterations),
            "final_residual": f(self.final_residual),
            "residual_history": [f(r) for r in self.residual_history],
            "min_detJ": f(self.min_detJ),
            "quality_after": self.quality_after.to_dict(),
            "n_inverted_after": int(self.n_inverted_after),
            "n_inverted_prescribed_only": int(self.n_inverted_prescribed_only),
            "volume_before": {str(k): f(v) for k, v in self.volume_before.items()},
            "volume_after": {str(k): f(v) for k, v in self.volume_after.items()},
            "wall_time_s": f(self.wall_time_s),
            "warnings": list(self.warnings),
            "load_fraction_reached": f(self.load_fraction_reached),
            "n_load_steps_used": int(self.n_load_steps_used),
            "n_step_halvings": int(self.n_step_halvings),
            "model": self.model,
            "n_free_dofs": int(self.n_free_dofs),
            "n_active_tets": int(self.n_active_tets),
            "linear_solver": self.linear_solver,
            "formulation": self.formulation,
            "solver_info": {k: (f(v) if isinstance(v, float) else v) for k, v in self.solver_info.items()},
        }
        if include_arrays:
            d["displacement"] = np.asarray(self.displacement).tolist()
        return d


# --------------------------------------------------------------------------------------------------
# the discrete model: internal force / tangent for the unknown vector X (u [, p] per node)
# --------------------------------------------------------------------------------------------------
class _Model:
    def __init__(self, nodes, tets, con: Constitutive, ndn: int, free_mask: np.ndarray, *, mixed: bool,
                 small: bool, alpha: float, chunk: int):
        self.nodes, self.tets, self.con = nodes, tets, con
        self.N = len(nodes)
        self.ndn = ndn
        self.mixed, self.small, self.alpha = mixed, small, alpha
        self.geom = _k.Geom(nodes, tets)
        self.G, self.V = self.geom.G, self.geom.V
        self.K = len(tets)
        self.ndof = ndn * self.N
        self.asm = PatternAssembler(tets, self.N, ndn, free_mask)
        self.chunks = [(a, min(a + chunk, self.K)) for a in range(0, self.K, chunk)]
        self.sub_chunk = 8192
        self.t_assemble = 0.0
        self.t_residual = 0.0

    def _positions(self, X):
        Xr = X.reshape(self.N, self.ndn)
        return self.nodes + Xr[:, :3], (Xr[:, 3] if self.mixed else None)

    def _elem(self, a, b, x, p, small, tangent):
        """(fe (c,nd), Ke or None, J) for elements a:b; None if det F <= 0 in a non-small kernel."""
        con = self.con
        idx = np.arange(a, b)
        tt = self.tets[a:b]
        G, V = self.G[a:b], self.V[a:b]
        xel = x[tt]
        F = _k.defgrad(G, xel)
        J = np.linalg.det(F)
        if not small and J.min() <= 0:
            return None, None, J
        if self.mixed:
            fe, Ke, J = mixed_element(con, idx, xel, p[tt], G, V, small=small, alpha=self.alpha, tangent=tangent)
            return fe, Ke, J
        if small:
            eps = _k.small_strain(F - _k._I3[None])
            tr = np.einsum("eii->e", eps)
            lam, mu = con.lam[idx], con.mu[idx]
            P = lam[:, None, None] * tr[:, None, None] * _k._I3[None] + 2 * mu[:, None, None] * eps
            fe = _k.element_forces(P, G, V)
            Ke = _k.linear_Ke(lam, mu, G, V).reshape(len(V), 12, 12) if tangent else None
            return fe, Ke, J
        P, _ = con.displacement_PA(idx, F, False)
        fe = _k.element_forces(P, G, V)
        Ke = con.displacement_Ke(idx, F, G, V) if tangent else None
        return fe, Ke, J

    def internal(self, X, ref=False):
        """Internal force vector (ndof,) or None when an element has det F <= 0."""
        t0 = time.perf_counter()
        small = ref or self.small
        x, p = self._positions(X)
        fe = np.empty((self.K, 4 * self.ndn))
        for a, b in self.chunks:
            f_, _, _ = self._elem(a, b, x, p, small, False)
            if f_ is None:
                self.t_residual += time.perf_counter() - t0
                return None
            fe[a:b] = f_
        out = self.asm.force(fe, self.ndof)
        self.t_residual += time.perf_counter() - t0
        return out

    def tangent(self, X, ref=False):
        t0 = time.perf_counter()
        small = ref or self.small
        x, p = self._positions(X)
        data = self.asm.new_data()
        sub = self.sub_chunk
        for a, b in self.chunks:
            if b - a <= sub:
                _, Ke, _ = self._elem(a, b, x, p, small, True)
            else:  # small kernel sub-chunks stay cache-resident; one bincount per block
                Ke = np.empty((b - a, 4 * self.ndn, 4 * self.ndn))
                for a2 in range(a, b, sub):
                    b2 = min(a2 + sub, b)
                    Ke[a2 - a: b2 - a] = self._elem(a2, b2, x, p, small, True)[1]
            self.asm.add(data, a, b, Ke)
        K = self.asm.finish(data)
        self.t_assemble += time.perf_counter() - t0
        return K

    def min_J(self, X):
        x, _ = self._positions(X)
        F = _k.defgrad(self.G, x[self.tets])
        return float(np.linalg.det(F).min())


def _norm_formulation(name: str) -> str:
    try:
        return _FORMULATIONS[str(name).lower()]
    except KeyError:
        raise ValueError(f"unknown formulation {name!r}; valid: {sorted(set(_FORMULATIONS.values()))}") from None


def _peak_rss_mb() -> float:
    """Peak resident set size of this process in MiB (POSIX ``resource``; Windows PeakWorkingSetSize)."""
    if resource is not None:
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    try:
        import ctypes
        from ctypes import wintypes

        class _PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

        pmc = _PMC()
        pmc.cb = ctypes.sizeof(_PMC)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
        if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
            return pmc.PeakWorkingSetSize / (1024.0 * 1024.0)
    except Exception:  # noqa: BLE001 - memory telemetry must never break a solve
        pass
    return 0.0  # unknown; 0.0 (not NaN) so JSON responses stay valid


def _check_rigid_body_modes(nodes: np.ndarray, active_tets: np.ndarray, pmask_u: np.ndarray) -> None:
    """Raise ValueError if any connected component of the active tets keeps a free rigid-body mode.

    For each component (connectivity through shared nodes) the 6 infinitesimal rigid-body modes (3 translations,
    3 rotations about the component centroid, coordinates scaled by the component size) are restricted to the
    prescribed (Dirichlet) dofs of that component. If that (n_prescribed x 6) matrix has relative rank < 6
    (s_min / s_max < 1e-8) the static problem is singular: the body can move freely.
    """
    import scipy.sparse.csgraph as csg

    N = len(nodes)
    t = np.asarray(active_tets)
    if len(t) == 0:
        return
    rows = np.repeat(t[:, 0], 3)
    cols = t[:, 1:].ravel()
    graph = sp.coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(N, N))
    _, comp = csg.connected_components(graph, directed=False)
    tcomp = comp[t[:, 0]]
    for k, c in enumerate(np.unique(tcomp)):
        cn = np.unique(t[tcomp == c].ravel())
        xc = nodes[cn]
        ctr = xc.mean(axis=0)
        L = float(np.linalg.norm(xc - ctr, axis=1).max())
        y = (xc - ctr) / (L if L > 0 else 1.0)
        R = np.zeros((len(cn), 3, 6))
        R[:, 0, 0] = R[:, 1, 1] = R[:, 2, 2] = 1.0
        # rotation about axis e_j: e_j x y
        R[:, 1, 3], R[:, 2, 3] = -y[:, 2], y[:, 1]
        R[:, 0, 4], R[:, 2, 4] = y[:, 2], -y[:, 0]
        R[:, 0, 5], R[:, 1, 5] = -y[:, 1], y[:, 0]
        RP = R[pmask_u[cn]]  # (n_prescribed_dofs, 6)
        sv = np.linalg.svd(RP, compute_uv=False) if len(RP) else np.zeros(0)
        n_ok = int(np.sum(sv > 1e-8 * sv[0])) if len(sv) and sv[0] > 0 else 0
        if n_ok < 6:
            raise ValueError(
                f"under-constrained: component {k} has {6 - n_ok} free rigid-body mode(s); "
                "prescribe more displacement components"
            )


def _growth_per_tet(mesh: TetMesh, growth) -> Optional[np.ndarray]:
    if growth is None:
        return None
    if isinstance(growth, dict):
        g = np.ones(mesh.n_tets)
        for l, v in growth.items():
            g[mesh.cell_label == int(l)] = float(v)
    else:
        g = np.asarray(growth, dtype=float).reshape(-1)
        if len(g) != mesh.n_tets:
            raise ValueError(f"growth array must have one value per tet ({mesh.n_tets}), got {len(g)}")
    if not np.all(np.isfinite(g)) or np.any(g <= 0):
        raise ValueError("growth factors must be finite and > 0")
    return g


# --------------------------------------------------------------------------------------------------
def solve_static(
    mesh: TetMesh,
    materials: dict,
    dirichlet: dict,
    options: Optional[SolverOptions] = None,
    *,
    growth=None,
    loads=None,
) -> SolveResult:
    """Solve the static equilibrium of ``mesh`` under prescribed displacements (and optional nodal dead loads).

    ``materials``: ``{label: Material}`` covering every label in ``mesh.cell_label``.
    ``dirichlet``: ``{node: (3,) displacement in mm}``, NaN components are free.
    ``growth``: isotropic volumetric growth factor per tet (array of length ``mesh.n_tets``) or ``{label: g}``
    (hyperelastic models only; ``F = Fe * g I``).
    ``loads``: ``{node: (3,) force}`` or an (N,3) array of nodal dead loads (kPa mm^2), applied incrementally
    together with the Dirichlet data.
    """
    t0 = time.perf_counter()
    opts = options or SolverOptions()
    warns: list = []
    formulation = _norm_formulation(opts.formulation)
    mixed = formulation == "mixed"
    nodes = np.asarray(mesh.nodes, dtype=float)
    tets = np.asarray(mesh.tets)
    N = len(nodes)
    ndn = 4 if mixed else 3
    ndof = ndn * N

    # ---- boundary data -----------------------------------------------------------------------
    ud = np.full((N, 3), np.nan)
    for n, v in dirichlet.items():
        n = int(n)
        if not (0 <= n < N):
            raise ValueError(f"dirichlet node index {n} out of range [0,{N})")
        v = np.asarray(v, dtype=float).reshape(3)
        if np.any(np.isinf(v)):
            raise ValueError("dirichlet displacement contains inf")
        ud[n] = v
    pmask_u = ~np.isnan(ud)  # (N,3)

    f_ext = np.zeros((N, 3))
    if loads is not None:
        if isinstance(loads, dict):
            for n, v in loads.items():
                f_ext[int(n)] += np.asarray(v, dtype=float).reshape(3)
        else:
            f_ext = np.asarray(loads, dtype=float).reshape(N, 3).copy()
        if not np.all(np.isfinite(f_ext)):
            raise ValueError("loads must be finite")

    # ---- materials ---------------------------------------------------------------------------
    cap = opts.max_poisson_mixed if mixed else opts.max_poisson
    labels = np.unique(mesh.cell_label)
    missing = [int(l) for l in labels if l not in materials]
    if missing:
        raise ValueError(f"no material given for mesh label(s) {missing}")
    mats: dict = {}
    for l in labels:
        m = materials[int(l)] if int(l) in materials else materials[l]
        capped = m.with_poisson_cap(cap)
        if capped is not m:
            warns.append(
                f"label {int(l)}: Poisson ratio {m.poisson_ratio:.3f} capped to {cap} "
                + ("(max_poisson_mixed)" if mixed else "(P1 tets lock volumetrically for near-incompressible "
                                                         "materials; use formulation='mixed')")
            )
        mats[int(l)] = capped

    g_all = _growth_per_tet(mesh, growth)

    # ---- active tets -------------------------------------------------------------------------
    free_u = ~pmask_u.ravel()  # (3N,) True = free displacement dof
    tet_free = free_u.reshape(N, 3)[tets].any(axis=(1, 2))
    active = np.flatnonzero(tet_free)
    vol_before = mesh.volume_by_label()
    ref_active_tets = tets[active]
    lab_active = mesh.cell_label[active]
    g_active = None if g_all is None else g_all[active]

    used_labels = [int(l) for l in np.unique(lab_active)]
    hyper = any(mats[l].model != "linear" for l in used_labels)
    model = "linear"
    if hyper:
        kinds = {mats[l].model for l in used_labels}
        model = "ogden" if "ogden" in kinds else ("mooney_rivlin" if "mooney_rivlin" in kinds else "neo_hookean")
        if "linear" in kinds:
            warns.append("linear material mixed with hyperelastic ones: linear materials are treated as "
                         "neo-Hookean with the same Lame constants in the nonlinear solve")
    elif g_all is not None and len(active):
        raise ValueError("growth requires a hyperelastic material model (neo_hookean, mooney_rivlin or ogden)")
    if not mixed and any(mats[l].poisson_ratio >= 0.4 for l in used_labels):
        warns.append("Poisson ratio >= 0.4 with P1 tetrahedra: volumetric locking can make the solution "
                     "stiffer than the continuum (displacement under-predicted); use formulation='mixed'")

    if len(active) and free_u.any():
        _check_rigid_body_modes(nodes, ref_active_tets, pmask_u)

    X = np.zeros(ndof)
    hist: list = []
    iters = 0
    converged = True
    load_reached = 1.0
    n_steps_used = 0
    n_halv = 0
    reaction = np.zeros(ndof)
    lin_kind = "direct"
    solver_info: dict = {"formulation": formulation}
    pressure = None
    udf_full = np.zeros(ndof)  # prescribed values in the X layout
    nf = 0

    if len(active) == 0 or not (free_u.any()):
        X.reshape(N, ndn)[:, :3] = np.where(pmask_u, ud, 0.0)
    else:
        # unknown layout: node-major (ux,uy,uz[,p]); p is an unknown only at nodes of active tets
        free_mask = np.zeros(ndof, dtype=bool)
        free_mask.reshape(N, ndn)[:, :3] = ~pmask_u
        if mixed:
            in_active = np.zeros(N, dtype=bool)
            in_active[ref_active_tets.ravel()] = True
            free_mask.reshape(N, ndn)[:, 3] = in_active
        con = Constitutive(lab_active, mats, formulation, g_active, hyper)
        mdl = _Model(nodes, ref_active_tets, con, ndn, free_mask, mixed=mixed, small=not hyper,
                     alpha=opts.ppp_alpha, chunk=opts.chunk)
        free = mdl.asm.free
        nf = len(free)
        pidx = np.flatnonzero(~free_mask)
        udf_full.reshape(N, ndn)[:, :3] = np.where(pmask_u, ud, 0.0)
        f_ext_full = np.zeros(ndof)
        f_ext_full.reshape(N, ndn)[:, :3] = f_ext
        fx_free = f_ext_full[free]

        mu_mean = float(con.mu.mean())
        f_floor = 1e-12 * mu_mean * float(mdl.V.sum()) ** (2.0 / 3.0)
        # residual weights (pressure rows carry volume units)
        wfull = None
        if mixed:
            wfull = np.ones(ndof)
            wfull[np.arange(N) * ndn + 3] = mu_mean / float(mdl.V.mean() ** (1.0 / 3.0))
            wfree = wfull[free]

        def wn(v):
            if wfull is None:
                return float(np.linalg.norm(v))
            return float(np.linalg.norm(v * (wfull if len(v) == ndof else wfree)))

        # ---- linear solver selection -----------------------------------------------------------
        req = opts.linear_solver.lower()
        if req not in ("auto", "direct", "amg"):
            raise ValueError("linear_solver must be 'auto', 'direct' or 'amg'")
        pyamg_ok = have_pyamg()
        if req == "amg":
            kind = "amg"
        elif req == "direct":
            kind = "direct"
        else:
            kind = "direct" if nf <= opts.amg_min_dofs else "amg"
            if kind == "amg" and not pyamg_ok:
                kind = "direct" if (nf <= opts.direct_max_dofs or mixed) else "ilu"
                warns.append("pyamg is not installed: linear_solver='auto' falls back to "
                             + ("SuperLU" if kind == "direct" else "CG+ILU") + " (pip install pyamg for the AMG solver)")
        lin_kind = kind
        solver_kw = {}
        if kind == "amg":
            ufree = np.flatnonzero(free % ndn < 3)
            B = rigid_body_modes(nodes, free[ufree], ndn)
            if mixed:
                ip = np.flatnonzero(free % ndn == 3)
                # lumped pressure Schur complement: sum over elements of V/4 (1/mu + g^3/kappa)
                gg = np.ones(len(mdl.V)) if g_active is None else g_active
                se = 0.25 * mdl.V * (1.0 / con.mu + gg**3 / con.kappa)
                sd_node = np.bincount(ref_active_tets.ravel(), weights=np.repeat(se, 4), minlength=N)
                solver_kw["saddle"] = {"iu": ufree, "ip": ip, "schur_diag": sd_node[free[ip] // ndn]}
                solver_kw["B"] = B
            else:
                solver_kw["B"] = B
        solver = TangentSolver(kind, opts, warns, ndn=ndn, **solver_kw)
        if kind == "amg" and not mixed:
            fd = free
            solver._regular_blocks = bool(
                nf % 3 == 0 and np.all(fd[0::3] % 3 == 0) and np.all(fd[1::3] == fd[0::3] + 1)
                and np.all(fd[2::3] == fd[0::3] + 2)
            )

        def cg_tol():
            return opts.cg_rtol

        # reference (small-strain) operator
        Kref = mdl.tangent(X, ref=True)

        if not hyper:
            X[:] = udf_full
            fp = mdl.internal(X, ref=True)  # = K_(:,p) u_p for the linear operator (free rows used)
            rhs = -fp[free] + fx_free
            sol = solver.solve(Kref, rhs, rtol=cg_tol(), is_ref=True)
            X[free] = sol
            fall = mdl.internal(X, ref=True)
            R = fall[free] - fx_free
            ref = max(wn(rhs), wn(fall), 1e-300)
            rel = float(wn(R) / ref)
            hist = [rel]
            iters = 1
            if not (np.isfinite(rel) and np.all(np.isfinite(X)) and np.all(np.isfinite(fall))):
                converged = False
                warns.append("non-finite solution or residual in the linear solve")
            else:
                converged = bool(rel <= max(opts.rtol, 1e-8)) or wn(R) < f_floor
                if not converged:
                    warns.append(f"linear solve relative residual {rel:.2e} above tolerance")
            n_steps_used = 1
            reaction = fall
        else:
            def resid(XX, s):
                fall = mdl.internal(XX)
                if fall is None:
                    return None
                return fall - s * f_ext_full

            def newton(X0, s, s_prev):
                XX = X0.copy()
                inc = np.zeros(ndof)
                inc[pidx] = (s - s_prev) * udf_full[pidx]
                XX[pidx] = s * udf_full[pidx]
                flin = mdl.internal(inc, ref=True)
                XX[free] += solver.solve(Kref, -flin[free] + (s - s_prev) * fx_free,
                                         rtol=opts.predictor_rtol if kind != "direct" else cg_tol(), is_ref=True)
                if not np.all(np.isfinite(XX)):
                    return False, X0, 0, [], "non-finite residual after predictor (non-finite predictor displacement)"
                fall = resid(XX, s)
                if fall is None:
                    return False, X0, 0, [], "predictor produced det(F) <= 0"
                R = fall[free]
                ref = max(wn(R), wn(fall), wn(s * fx_free), 1e-300)
                rn = wn(R)
                if not (np.all(np.isfinite(fall)) and np.isfinite(rn) and np.isfinite(ref)):
                    return False, X0, 0, [], "non-finite residual after predictor"
                h = [rn / ref]
                it = 0
                eta_prev, rn_prev = None, None
                while not (h[-1] <= opts.rtol or rn <= f_floor):
                    if it >= opts.max_iter:
                        return False, X0, it, h, "max iterations"
                    Kt = mdl.tangent(XX)
                    # Eisenstat-Walker forcing term (Krylov solvers only)
                    if kind != "direct" and opts.inexact_newton:
                        if eta_prev is None:
                            eta = opts.eta_initial
                        else:
                            eta = opts.ew_gamma * (rn / rn_prev) ** opts.ew_alpha
                            if opts.ew_gamma * eta_prev**opts.ew_alpha > 0.1:
                                eta = max(eta, opts.ew_gamma * eta_prev**opts.ew_alpha)
                        eta = float(np.clip(eta, 1e-12, opts.eta_max))
                        # never solve more loosely than needed to reach rtol in one more step
                        eta = min(eta, max(1e-12, 0.5 * opts.rtol * ref / max(rn, 1e-300)) if rn < 50 * opts.rtol * ref else eta)
                    else:
                        eta = 1e-10
                    try:
                        du = solver.solve(Kt, -R, rtol=eta)
                    except RuntimeError:
                        return False, X0, it, h, "singular tangent"
                    if not np.all(np.isfinite(du)):
                        return False, X0, it, h, "non-finite Newton step"
                    eta_prev, rn_prev = eta, rn
                    alpha, ok = 1.0, False
                    for _ in range(opts.line_search_max + 1):
                        ut = XX.copy()
                        ut[free] += alpha * du
                        ft = resid(ut, s) if np.all(np.isfinite(ut)) else None
                        if ft is not None and np.all(np.isfinite(ft)):
                            rt = wn(ft[free])
                            if rt < (1 - 1e-4 * alpha) * rn or rt <= f_floor:
                                ok = True
                                break
                        alpha *= 0.5
                    if not ok:
                        return False, X0, it, h, "line search failed"
                    XX, fall, R, rn = ut, ft, ft[free], rt
                    it += 1
                    h.append(rn / ref)
                if not np.all(np.isfinite(XX)):
                    return False, X0, it, h, "non-finite solution"
                return True, XX, it, h, ""

            base_ds = 1.0 / max(1, opts.n_load_steps)
            ds = base_ds
            s = 0.0
            attempts = 0
            max_attempts = 50 * max(1, opts.n_load_steps) + 2 ** (opts.max_halvings + 1)
            # initial state: growth (if any) may make X=0 non-equilibrated; that is handled by the Newton loop
            while s < 1.0 - 1e-12:
                attempts += 1
                s_try = min(1.0, s + ds)
                ok, X_new, it, h, why = newton(X, s_try, s)
                iters += it
                if ok:
                    X, s = X_new, s_try
                    hist.extend(h)
                    n_steps_used += 1
                    ds = min(base_ds, ds * 2)
                else:
                    n_halv += 1
                    hist.extend(h)
                    ds *= 0.5
                    if ds < base_ds / 2 ** opts.max_halvings or attempts > max_attempts:
                        converged = False
                        warns.append(
                            f"Newton failed at load fraction {s:.4f}+{s_try - s:.2e}: {why}; "
                            "result is the last converged load step"
                        )
                        break
            load_reached = s
            if converged is False and s == 0.0:
                X = np.zeros(ndof)
            fall = resid(X, 0.0) if (converged or s > 0) else None
            reaction = fall if fall is not None else np.zeros(ndof)
        info = solver.info()
        info.update({
            "n_free_dofs": int(nf),
            "assembly_time_s": float(mdl.t_assemble),
            "residual_time_s": float(mdl.t_residual),
            "peak_rss_mb": float(_peak_rss_mb()),
            "requested": opts.linear_solver,
        })
        solver_info.update(info)
        solver_info["linear_solver_kind"] = kind
        if mixed:
            pressure = np.full(N, np.nan)
            nodes_with_p = free_mask.reshape(N, ndn)[:, 3]
            pressure[nodes_with_p] = X.reshape(N, ndn)[nodes_with_p, 3]

    # ---- post-processing ---------------------------------------------------------------------
    disp = X.reshape(N, ndn)[:, :3].copy()
    if converged and not (np.all(np.isfinite(X)) and np.all(np.isfinite(hist))):
        converged = False
        warns.append("non-finite solution or residual history: solve rejected")
    x_def = nodes + disp
    quality_active = check_mesh_quality(x_def, ref_active_tets) if len(active) else check_mesh_quality(x_def, tets[:0])
    inactive = np.flatnonzero(~tet_free)
    n_inv_pres = 0
    if len(inactive):
        n_inv_pres = int((signed_volumes(x_def, tets[inactive]) < 0).sum())
        if n_inv_pres:
            warns.append(
                f"{n_inv_pres} fully-prescribed tet(s) are inverted by the prescribed motion (e.g. bone tets "
                "straddling an osteotomy plane in a voxel mesh); they do not enter the solution"
            )
    min_j = float("nan")
    Gall = None
    if len(active):
        Gd = _k.Geom(nodes, ref_active_tets).G
        min_j = float(np.linalg.det(_k.defgrad(Gd, x_def[ref_active_tets])).min())
    vol_after = mesh.volume_by_label(x_def)
    if quality_active.n_inverted:
        warns.append(f"{quality_active.n_inverted} inverted element(s) among tets with free nodes after the solve")
    if not converged:
        warns.append("solver did not converge")
    # J of every tet (reference tets are positively oriented: J = V_def / V_ref)
    vref = signed_volumes(nodes, tets)
    element_J = signed_volumes(x_def, tets) / np.where(vref != 0, vref, np.nan)
    solver_info["wall_time_s"] = time.perf_counter() - t0
    return SolveResult(
        displacement=disp,
        converged=bool(converged),
        iterations=int(iters),
        residual_history=[float(x) for x in hist],
        final_residual=float(hist[-1]) if hist else 0.0,
        min_detJ=min_j,
        quality_after=quality_active,
        n_inverted_after=int(quality_active.n_inverted),
        n_inverted_prescribed_only=n_inv_pres,
        volume_before=vol_before,
        volume_after=vol_after,
        wall_time_s=time.perf_counter() - t0,
        warnings=warns,
        internal_force=reaction.reshape(N, ndn)[:, :3].copy(),
        load_fraction_reached=float(load_reached),
        n_load_steps_used=n_steps_used,
        n_step_halvings=n_halv,
        model=model,
        n_free_dofs=int(nf),
        n_active_tets=int(len(active)),
        linear_solver=lin_kind,
        formulation=formulation,
        pressure=pressure,
        element_J=element_J,
        solver_info=solver_info,
    )
