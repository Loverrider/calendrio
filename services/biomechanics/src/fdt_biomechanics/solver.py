"""Static finite-deformation FEM on linear (P1) tetrahedra.

Total-Lagrangian formulation, vectorised numpy/scipy assembly.

* Linear elasticity: small strain, one sparse direct solve.
* Hyperelastic (neo-Hookean / Mooney-Rivlin): Newton-Raphson with the analytic consistent tangent,
  incremental load stepping of the Dirichlet data (adaptive halving on failure), a linear-elastic
  predictor at the start of each load step, and a backtracking line search that rejects any trial
  with det(F) <= 0 or no residual decrease. Convergence: ||R_free|| <= rtol * ref, where ref =
  max(||R_free at start of step||, ||internal force||).

Dirichlet data: ``{node_index: (3,) displacement}``; a NaN component means "that component is free"
(e.g. symmetry planes). Nodes whose three components are all prescribed (typically bone, treated as
rigid) and the tets whose nodes are all fully prescribed are removed from the unknowns/assembly.

KNOWN NUMERICAL LIMITATION: P1 tets with a near-incompressible material suffer volumetric locking
(over-stiff, under-predicted displacement as nu -> 0.5). The default cap is nu <= 0.45
(``SolverOptions.max_poisson``); capped materials and nu >= 0.4 produce an entry in
``SolveResult.warnings``. No mixed (u-p) formulation is implemented.
"""
from __future__ import annotations

import time
import warnings as _warnings
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

from .materials import Material
from .mesh import TetMesh
from .quality import MeshQualityReport, check_mesh_quality, signed_volumes

_I3 = np.eye(3)


@dataclass
class SolverOptions:
    n_load_steps: int = 4
    rtol: float = 1e-8
    max_iter: int = 30
    max_halvings: int = 6  # load-step halvings allowed relative to the nominal step
    max_poisson: float = 0.45
    direct_max_dofs: int = 120_000  # above this many free dofs use preconditioned CG instead of LU
    line_search_max: int = 12
    cg_rtol: float = 1e-11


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

    @property
    def valid(self) -> bool:
        return bool(self.converged and self.n_inverted_after == 0 and np.all(np.isfinite(self.displacement)))

    def raise_if_invalid(self) -> None:
        """Raise RuntimeError if the solve did not converge or produced inverted elements."""
        if not self.converged:
            raise RuntimeError(
                f"static solve did not converge (final relative residual {self.final_residual:.3e}, "
                f"load fraction reached {self.load_fraction_reached:.3f}, step halvings {self.n_step_halvings})"
            )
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
        }
        if include_arrays:
            d["displacement"] = np.asarray(self.displacement).tolist()
        return d


# --------------------------------------------------------------------------------------------------
# kinematics / constitutive kernels
# --------------------------------------------------------------------------------------------------
class _Geom:
    """Reference geometry of a set of tets: shape-function gradients G (K,4,3) and volumes V (K,)."""

    def __init__(self, nodes: np.ndarray, tets: np.ndarray):
        X = nodes[tets]
        Dm = (X[:, 1:] - X[:, :1]).transpose(0, 2, 1)  # columns = edge vectors
        det = np.linalg.det(Dm)
        if np.any(det <= 0):
            raise ValueError("reference mesh contains non-positively oriented tets")
        inv = np.linalg.inv(Dm)  # rows = grad N_1..3
        self.G = np.concatenate([-inv.sum(axis=1, keepdims=True), inv], axis=1)
        self.V = det / 6.0
        self.tets = tets


def _defgrad(G: np.ndarray, x_el: np.ndarray) -> np.ndarray:
    return np.einsum("eai,eaJ->eiJ", x_el, G)


def _stress(F, c10, c01, lam):
    """First Piola-Kirchhoff stress of the generalised compressible Mooney-Rivlin kernel."""
    J = np.linalg.det(F)
    lnJ = np.log(J)
    FiT = np.linalg.inv(F).transpose(0, 2, 1)
    C = np.einsum("eiJ,eiK->eJK", F, F)
    I1 = np.einsum("eii->e", C)
    FC = np.einsum("eiJ,eJK->eiK", F, C)
    P = (
        2 * c10[:, None, None] * F
        + 2 * c01[:, None, None] * (I1[:, None, None] * F - FC)
        + (-2 * c10 - 4 * c01 + lam * lnJ)[:, None, None] * FiT
    )
    return P


def _tangent(F, c10, c01, lam):
    """A_iJkL = dP_iJ/dF_kL, shape (K,3,3,3,3)."""
    J = np.linalg.det(F)
    lnJ = np.log(J)
    Fi = np.linalg.inv(F)  # Fi[J,i]
    FiT = Fi.transpose(0, 2, 1)
    C = np.einsum("eiJ,eiK->eJK", F, F)
    b = np.einsum("eiJ,ekJ->eik", F, F)
    I1 = np.einsum("eii->e", C)
    dd = np.einsum("ik,JL->iJkL", _I3, _I3)
    c10_ = c10[:, None, None, None, None]
    c01_ = c01[:, None, None, None, None]
    I1_ = I1[:, None, None, None, None]
    clog = (-2 * c10 - 4 * c01 + lam * lnJ)[:, None, None, None, None]
    lam_ = lam[:, None, None, None, None]
    A = 2 * c10_ * dd[None]
    t_I2 = (
        2 * np.einsum("eiJ,ekL->eiJkL", F, F)
        + I1_ * dd[None]
        - (
            np.einsum("ik,eLJ->eiJkL", _I3, C)
            + np.einsum("eiL,ekJ->eiJkL", F, F)
            + np.einsum("eik,JL->eiJkL", b, _I3)
        )
    )
    A = A + 2 * c01_ * t_I2
    A = A - clog * np.einsum("eJk,eLi->eiJkL", Fi, Fi)
    A = A + lam_ * np.einsum("eiJ,ekL->eiJkL", FiT, FiT)
    return A


def _tangent_linear(mu, lam):
    A = (
        lam[:, None, None, None, None] * np.einsum("iJ,kL->iJkL", _I3, _I3)[None]
        + mu[:, None, None, None, None]
        * (np.einsum("ik,JL->iJkL", _I3, _I3) + np.einsum("iL,Jk->iJkL", _I3, _I3))[None]
    )
    return A


def _element_matrices(A, G, V):
    Ke = np.einsum("eiJkL,eaJ,ebL->eaibk", A, G, G, optimize=True) * V[:, None, None, None, None]
    return Ke.reshape(len(V), 12, 12)


def _element_forces(P, G, V):
    return (np.einsum("eiJ,eaJ->eai", P, G) * V[:, None, None]).reshape(len(V), 12)


class _FreeAssembler:
    """Fixed-sparsity assembly of the free-free block of the global tangent."""

    def __init__(self, tets: np.ndarray, free_index: np.ndarray, nf: int):
        K = len(tets)
        dofs = (3 * tets[:, :, None] + np.arange(3)[None, None, :]).reshape(K, 12)
        self.dofs = dofs
        fr = free_index[np.repeat(dofs[:, :, None], 12, axis=2)]
        fc = free_index[np.repeat(dofs[:, None, :], 12, axis=1)]
        m = ((fr >= 0) & (fc >= 0)).ravel()
        self.mask = m
        key = fr.ravel()[m].astype(np.int64) * nf + fc.ravel()[m]
        order = np.argsort(key, kind="stable")
        ks = key[order]
        start = np.flatnonzero(np.r_[True, ks[1:] != ks[:-1]])
        uniq = ks[start]
        self.order, self.start = order, start
        self.indices = (uniq % nf).astype(np.int32)
        rows = uniq // nf
        self.indptr = np.r_[0, np.cumsum(np.bincount(rows, minlength=nf))].astype(np.int32)
        self.nf = nf

    def assemble(self, Ke: np.ndarray) -> sp.csr_matrix:
        data = np.add.reduceat(Ke.ravel()[self.mask][self.order], self.start)
        return sp.csr_matrix((data, self.indices, self.indptr), shape=(self.nf, self.nf))

    def force(self, fe: np.ndarray, ndof: int) -> np.ndarray:
        return np.bincount(self.dofs.ravel(), weights=fe.ravel(), minlength=ndof)


# --------------------------------------------------------------------------------------------------
# linear algebra
# --------------------------------------------------------------------------------------------------
class _LinSolver:
    def __init__(self, K: sp.csr_matrix, opts: SolverOptions, warnings: list):
        self.K, self.opts, self.warnings = K, opts, warnings
        self.n = K.shape[0]
        if self.n <= opts.direct_max_dofs:
            self.kind = "direct"
            self.lu = spla.splu(K.tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.1,
                                options={"SymmetricMode": True})  # ~40% faster than COLAMD on 3-D meshes
        else:
            self.kind = "cg+ilu"
            ilu = spla.spilu(K.tocsc(), drop_tol=1e-4, fill_factor=10)
            self.M = spla.LinearOperator(K.shape, ilu.solve)

    def solve(self, b: np.ndarray) -> np.ndarray:
        if self.kind == "direct":
            return self.lu.solve(b)
        x, info = spla.cg(self.K, b, rtol=self.opts.cg_rtol, maxiter=2000, M=self.M)
        if info != 0:
            x, info = spla.gmres(self.K, b, rtol=self.opts.cg_rtol, restart=100, maxiter=50, M=self.M)
            if info != 0:
                self.warnings.append("iterative linear solver did not reach tolerance")
        return x


class _NewtonLinearSolver:
    """Solves tangent systems. Strategy: GMRES preconditioned by a stored sparse LU (initially the LU of
    the small-strain operator; refreshed by a fresh factorisation of the tangent whenever GMRES stalls).
    Falls back to a plain factorisation for the whole solve when the system is above the direct-solver
    size threshold (preconditioned CG with ILU) - slow, but dependency-free."""

    def __init__(self, lin: "_LinSolver", opts: SolverOptions, warnings: list):
        self.pre, self.opts, self.warnings = lin, opts, warnings
        self.n_factor = 0
        self.n_gmres = 0

    def solve(self, Kt: sp.csr_matrix, b: np.ndarray) -> np.ndarray:
        if self.pre.kind == "direct":
            M = spla.LinearOperator(Kt.shape, self.pre.solve)
            x, info = spla.gmres(Kt, b, M=M, rtol=1e-11, atol=0.0, restart=40, maxiter=1)
            if info == 0 and np.linalg.norm(Kt @ x - b) <= 1e-9 * np.linalg.norm(b):
                self.n_gmres += 1
                return x
            self.pre = _LinSolver(Kt, self.opts, self.warnings)  # refresh preconditioner = exact factorisation
            self.n_factor += 1
            return self.pre.solve(b)
        return _LinSolver(Kt, self.opts, self.warnings).solve(b)


# --------------------------------------------------------------------------------------------------
def _assemble_linear_full(geom: _Geom, mu, lam, ndof):
    A = _tangent_linear(mu, lam)
    Ke = _element_matrices(A, geom.G, geom.V)
    dofs = (3 * geom.tets[:, :, None] + np.arange(3)[None, None, :]).reshape(len(geom.V), 12)
    rows = np.repeat(dofs[:, :, None], 12, axis=2).ravel()
    cols = np.repeat(dofs[:, None, :], 12, axis=1).ravel()
    return sp.coo_matrix((Ke.ravel(), (rows, cols)), shape=(ndof, ndof)).tocsr()


def solve_static(
    mesh: TetMesh,
    materials: dict,
    dirichlet: dict,
    options: Optional[SolverOptions] = None,
) -> SolveResult:
    """Solve the static equilibrium of ``mesh`` under prescribed displacements (no body/surface loads).

    ``materials``: ``{label: Material}`` covering every label in ``mesh.cell_label``.
    ``dirichlet``: ``{node: (3,) displacement in mm}``, NaN components are free.
    """
    t0 = time.perf_counter()
    opts = options or SolverOptions()
    warns: list = []
    nodes = np.asarray(mesh.nodes, dtype=float)
    tets = np.asarray(mesh.tets)
    N = len(nodes)
    ndof = 3 * N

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
    pmask = ~np.isnan(ud).ravel()
    udf = np.where(pmask, ud.ravel(), 0.0)
    free = np.flatnonzero(~pmask)
    free_index = -np.ones(ndof, dtype=np.int64)
    free_index[free] = np.arange(len(free))
    nf = len(free)

    # ---- materials ---------------------------------------------------------------------------
    labels = np.unique(mesh.cell_label)
    missing = [int(l) for l in labels if l not in materials]
    if missing:
        raise ValueError(f"no material given for mesh label(s) {missing}")
    mats: dict = {}
    for l in labels:
        m = materials[int(l)] if int(l) in materials else materials[l]
        capped = m.with_poisson_cap(opts.max_poisson)
        if capped is not m:
            warns.append(
                f"label {int(l)}: Poisson ratio {m.poisson_ratio:.3f} capped to {opts.max_poisson} "
                "(P1 tets lock volumetrically for near-incompressible materials)"
            )
        mats[int(l)] = capped

    # ---- active tets -------------------------------------------------------------------------
    tet_free = (free_index.reshape(N, 3)[tets] >= 0).any(axis=(1, 2))
    active = np.flatnonzero(tet_free)
    vol_before = mesh.volume_by_label()
    ref_active_tets = tets[active]
    lab_active = mesh.cell_label[active]

    used_labels = [int(l) for l in np.unique(lab_active)]
    hyper = any(mats[l].model != "linear" for l in used_labels)
    model = "linear"
    if hyper:
        model = "mooney_rivlin" if any(mats[l].model == "mooney_rivlin" for l in used_labels) else "neo_hookean"
        if any(mats[l].model == "linear" for l in used_labels):
            warns.append("linear material mixed with hyperelastic ones: linear materials are treated as "
                         "neo-Hookean with the same Lame constants in the nonlinear solve")
    if any(mats[l].poisson_ratio >= 0.4 for l in used_labels):
        warns.append("Poisson ratio >= 0.4 with P1 tetrahedra: volumetric locking can make the solution "
                     "stiffer than the continuum (displacement under-predicted); no mixed formulation is used")

    u = np.zeros(ndof)
    hist: list = []
    iters = 0
    converged = True
    load_reached = 1.0
    n_steps_used = 0
    n_halv = 0
    reaction = np.zeros(ndof)
    lin_kind = "direct"

    if nf == 0:
        u = udf.copy()
    elif len(active) == 0:
        u = udf.copy()
    else:
        geom = _Geom(nodes, ref_active_tets)
        mu_t = np.array([mats[int(l)].lame()[0] for l in lab_active])
        lam_t = np.array([mats[int(l)].lame()[1] for l in lab_active])
        asm = _FreeAssembler(ref_active_tets, free_index, nf)
        # absolute force floor (kPa mm^2): a residual below this is round-off for any non-trivial load
        f_floor = 1e-12 * float(mu_t.mean()) * float(geom.V.sum()) ** (2.0 / 3.0)

        # linear (small-strain) operator: used for the linear solve and as Newton predictor
        Klin_full = _assemble_linear_full(geom, mu_t, lam_t, ndof)
        Kff = Klin_full[free][:, free].tocsr()
        Kfp = Klin_full[free][:, np.flatnonzero(pmask)].tocsr()
        pidx = np.flatnonzero(pmask)
        lin = _LinSolver(Kff, opts, warns)
        lin_kind = lin.kind
        nls = _NewtonLinearSolver(lin, opts, warns)

        if not hyper:
            rhs = -(Kfp @ udf[pidx])
            u = udf.copy()
            u[free] = lin.solve(rhs)
            R = (Klin_full @ u)[free]
            ref = max(np.linalg.norm(rhs), np.linalg.norm(Klin_full @ u), 1e-300)
            rel = float(np.linalg.norm(R) / ref)
            hist = [rel]
            iters = 1
            converged = bool(rel <= max(opts.rtol, 1e-8)) or np.linalg.norm(R) < f_floor
            if not converged:
                warns.append(f"linear solve relative residual {rel:.2e} above tolerance")
            n_steps_used = 1
            reaction = Klin_full @ u
        else:
            c10 = np.empty(len(lab_active)); c01 = np.empty(len(lab_active)); lam_h = np.empty(len(lab_active))
            for l in used_labels:
                c = mats[l].mr_constants()
                s = lab_active == l
                c10[s], c01[s], lam_h[s] = c
            G, V = geom.G, geom.V

            def eval_J(uu):
                F = _defgrad(G, (nodes + uu.reshape(N, 3))[ref_active_tets])
                return np.linalg.det(F), F

            def resid(uu):
                J, F = eval_J(uu)
                if J.min() <= 0:
                    return None, J.min()
                P = _stress(F, c10, c01, lam_h)
                fall = asm.force(_element_forces(P, G, V), ndof)
                return fall, J.min()

            def newton(u0, s, s_prev):
                uu = u0.copy()
                inc = s * udf - s_prev * udf
                uu[pidx] = s * udf[pidx]
                # linear predictor for the free dofs
                uu[free] += lin.solve(-(Kfp @ inc[pidx]))  # (initial factorisation: small-strain operator)
                fall, jm = resid(uu)
                if fall is None:
                    return False, u0, 0, [], "predictor produced det(F) <= 0"
                R = fall[free]
                ref = max(np.linalg.norm(R), np.linalg.norm(fall), 1e-300)
                rn = np.linalg.norm(R)
                h = [rn / ref]
                it = 0
                while h[-1] > opts.rtol and rn > f_floor:
                    if it >= opts.max_iter:
                        return False, u0, it, h, "max iterations"
                    J, F = eval_J(uu)
                    A = _tangent(F, c10, c01, lam_h)
                    Kt = asm.assemble(_element_matrices(A, G, V))
                    try:
                        du = nls.solve(Kt, -R)
                    except RuntimeError:
                        return False, u0, it, h, "singular tangent"
                    alpha, ok = 1.0, False
                    for _ in range(opts.line_search_max + 1):
                        ut = uu.copy()
                        ut[free] += alpha * du
                        ft, _jm = resid(ut)
                        if ft is not None:
                            rt = np.linalg.norm(ft[free])
                            if rt < (1 - 1e-4 * alpha) * rn or rt <= f_floor:
                                ok = True
                                break
                        alpha *= 0.5
                    if not ok:
                        return False, u0, it, h, "line search failed"
                    uu, fall, R, rn = ut, ft, ft[free], rt
                    it += 1
                    h.append(rn / ref)
                return True, uu, it, h, ""

            base_ds = 1.0 / max(1, opts.n_load_steps)
            ds = base_ds
            s = 0.0
            attempts = 0
            max_attempts = 50 * max(1, opts.n_load_steps) + 2 ** (opts.max_halvings + 1)
            while s < 1.0 - 1e-12:
                attempts += 1
                s_try = min(1.0, s + ds)
                ok, u_new, it, h, why = newton(u, s_try, s)
                iters += it
                if ok:
                    u, s = u_new, s_try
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
                u = np.zeros(ndof)
                u[pidx] = 0.0
            fall, _ = resid(u) if converged or s > 0 else (np.zeros(ndof), 1.0)
            reaction = fall if fall is not None else np.zeros(ndof)

    # ---- post-processing ---------------------------------------------------------------------
    disp = u.reshape(N, 3)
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
    if len(active):
        Gd = _Geom(nodes, ref_active_tets).G
        min_j = float(np.linalg.det(_defgrad(Gd, x_def[ref_active_tets])).min())
    vol_after = mesh.volume_by_label(x_def)
    if quality_active.n_inverted:
        warns.append(f"{quality_active.n_inverted} inverted element(s) among tets with free nodes after the solve")
    if not converged:
        warns.append("solver did not converge")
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
        internal_force=reaction.reshape(N, 3),
        load_fraction_reached=float(load_reached),
        n_load_steps_used=n_steps_used,
        n_step_halvings=n_halv,
        model=model,
        n_free_dofs=int(nf),
        n_active_tets=int(len(active)),
        linear_solver=lin_kind,
    )
