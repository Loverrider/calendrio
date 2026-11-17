"""Linear solvers for the (tangent) systems of the static solver.

* ``direct``  : SuperLU. Newton uses the legacy strategy: GMRES preconditioned by the stored LU of the
  reference (small-strain) operator, refactorising the tangent only when GMRES stalls.
* ``amg``     : smoothed-aggregation algebraic multigrid (pyamg) with the six rigid-body modes as the
  near-nullspace, used as preconditioner of CG (SPD tangent). If CG breaks down (tangent not SPD) or does not
  converge it falls back to GMRES, then BiCGStab, then a rebuilt hierarchy, then a direct factorisation.
  The hierarchy of a previous tangent is reused as a (stale) preconditioner and rebuilt only when the Krylov
  iteration count grows ("rebuild lag").
* saddle-point systems of the mixed formulation: GMRES with a block upper-triangular preconditioner
  ``[K_uu B^T; 0 -S]`` where ``K_uu^-1`` is one AMG V-cycle and ``S`` the lumped pressure Schur complement.

pyamg is imported lazily; ``require_pyamg`` raises an informative ImportError if it is missing.
"""
from __future__ import annotations

import time
import warnings as _warnings

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla


def have_pyamg() -> bool:
    try:
        import pyamg  # noqa: F401
        return True
    except Exception:
        return False


def require_pyamg():
    try:
        import pyamg
        return pyamg
    except ImportError as e:  # pragma: no cover
        raise ImportError(
            "the AMG solver needs the optional dependency 'pyamg' (pip install 'fdt-biomechanics[amg]' "
            "or `pip install pyamg`); use SolverOptions(linear_solver='direct') to avoid it"
        ) from e


def rigid_body_modes(coords: np.ndarray, free_dofs: np.ndarray, ndn: int = 3) -> np.ndarray:
    """Near-nullspace (nf,6) restricted to the free dofs: 3 translations + 3 rotations about the centroid."""
    node = free_dofs // ndn
    comp = free_dofs % ndn
    x = coords[node] - coords.mean(axis=0)
    B = np.zeros((len(free_dofs), 6))
    for j in range(3):
        B[comp == j, j] = 1.0
    # rotation about axis j: u = e_j x x
    for j in range(3):
        e = np.zeros(3)
        e[j] = 1.0
        rot = np.cross(e[None, :], x)  # (nf,3)
        m = comp < 3
        B[m, 3 + j] = rot[m, comp[m]]
    return B


class _Krylov:
    @staticmethod
    def cg(K, b, M, rtol, maxiter):
        its = [0]

        def cb(_):
            its[0] += 1

        x, info = spla.cg(K, b, rtol=rtol, atol=0.0, maxiter=maxiter, M=M, callback=cb)
        return x, its[0], info == 0

    @staticmethod
    def gmres(K, b, M, rtol, maxiter, restart=60):
        its = [0]

        def cb(_):
            its[0] += 1

        x, info = spla.gmres(K, b, rtol=rtol, atol=0.0, restart=restart, maxiter=max(1, maxiter // restart + 1),
                             M=M, callback=cb, callback_type="pr_norm")
        return x, its[0], info == 0

    @staticmethod
    def bicgstab(K, b, M, rtol, maxiter):
        its = [0]

        def cb(_):
            its[0] += 1

        x, info = spla.bicgstab(K, b, rtol=rtol, atol=0.0, maxiter=maxiter, M=M, callback=cb)
        return x, its[0], info == 0


def _true_ok(K, x, b, rtol):
    r = np.linalg.norm(K @ x - b)
    return bool(np.isfinite(r) and r <= 1.5 * rtol * np.linalg.norm(b) + 1e-300)


class TangentSolver:
    """Strategy object: ``solve(K, b, rtol)`` for successive (changing) matrices ``K``."""

    def __init__(self, kind: str, opts, warns: list, *, B=None, coords=None, free_dofs=None,
                 saddle: dict | None = None, ref_K=None, ndn: int = 3):
        self.kind, self.opts, self.warns = kind, opts, warns
        self.B = B
        self.saddle = saddle  # {"iu","ip","schur_diag"} for mixed
        self.ml = None
        self.ml_iters0 = None
        self.n_setup = 0
        self.t_setup = 0.0
        self.t_solve = 0.0
        self.krylov_iters: list = []
        self.method_used = set()
        self.fallbacks = 0
        self.lu = None
        self.lu_ref = None
        self.n_factor = 0
        self.ref_K = ref_K
        self.ndn = ndn
        self.n = 0

    # ---------------------------------------------------------------- direct
    def _factor(self, K):
        t0 = time.perf_counter()
        if self.saddle is not None:
            lu = spla.splu(K.tocsc(), permc_spec="MMD_AT_PLUS_A")
        else:
            lu = spla.splu(K.tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.1,
                           options={"SymmetricMode": True})
        self.t_setup += time.perf_counter() - t0
        self.n_factor += 1
        self.n_setup += 1
        return lu

    def _solve_direct(self, K, b, is_ref=False):
        t0 = time.perf_counter()
        if is_ref:
            if self.lu_ref is None:
                self.lu_ref = self._factor(K)
                if self.lu is None:
                    self.lu = self.lu_ref
            self.method_used.add("direct")
            x = self.lu_ref.solve(b)
            self.t_solve += time.perf_counter() - t0
            return x
        if self.lu is None:
            self.lu = self._factor(K)
            self.method_used.add("direct")
            x = self.lu.solve(b)
            self.krylov_iters.append(0)
            self.t_solve += time.perf_counter() - t0
            return x
        # legacy: GMRES preconditioned by the stored LU, refactor when it stalls
        M = spla.LinearOperator(K.shape, self.lu.solve)
        x, info = spla.gmres(K, b, M=M, rtol=1e-11, atol=0.0, restart=40, maxiter=1)
        if info == 0 and np.linalg.norm(K @ x - b) <= 1e-9 * np.linalg.norm(b):
            self.krylov_iters.append(1)
            self.method_used.add("direct+gmres(lu)")
            self.t_solve += time.perf_counter() - t0
            return x
        self.t_solve += time.perf_counter() - t0
        self.lu = self._factor(K)
        t1 = time.perf_counter()
        x = self.lu.solve(b)
        self.krylov_iters.append(0)
        self.t_solve += time.perf_counter() - t1
        return x

    # ---------------------------------------------------------------- AMG
    def _build_amg(self, K):
        pyamg = require_pyamg()
        t0 = time.perf_counter()
        A = K
        B = self.B
        kw = dict(max_coarse=self.opts.amg_max_coarse, max_levels=12)
        if B is not None:
            kw["B"] = B
            kw["BH"] = B
        n = K.shape[0]
        regular = self.ndn == 3 and n % 3 == 0 and self.saddle is None and self._regular_blocks
        if regular:
            A = sp.bsr_matrix(K, blocksize=(3, 3))
            kw["presmoother"] = ("block_gauss_seidel", {"sweep": "symmetric", "iterations": 1})
            kw["postsmoother"] = ("block_gauss_seidel", {"sweep": "symmetric", "iterations": 1})
        else:
            A = K.tocsr()
            kw["presmoother"] = ("gauss_seidel", {"sweep": "symmetric", "iterations": 1})
            kw["postsmoother"] = ("gauss_seidel", {"sweep": "symmetric", "iterations": 1})
        kw["strength"] = ("symmetric", {"theta": self.opts.amg_theta})
        with _warnings.catch_warnings():
            _warnings.simplefilter("ignore")
            self.ml = pyamg.smoothed_aggregation_solver(A, **kw)
        self._ml_matrix_is_bsr = regular
        self.t_setup += time.perf_counter() - t0
        self.n_setup += 1
        self.ml_iters0 = None

    _regular_blocks = False

    def _solve_amg_spd(self, K, b, rtol):
        o = self.opts
        t0 = time.perf_counter()
        if self.ml is None:
            self._build_amg(K)
        for attempt in range(2):
            M = self.ml.aspreconditioner(cycle="V")
            x, it, ok = _Krylov.cg(K, b, M, rtol, o.krylov_maxiter)
            ok = ok and _true_ok(K, x, b, rtol)
            if ok:
                self.method_used.add("amg-cg")
                if self.ml_iters0 is None:
                    self.ml_iters0 = max(it, 6)
                elif it > 1.6 * self.ml_iters0 + 4:
                    self.ml = None  # rebuild for the next solve
                self.krylov_iters.append(it)
                self.t_solve += time.perf_counter() - t0
                return x
            if attempt == 0:
                # tangent probably not SPD or hierarchy stale: GMRES / BiCGStab with the same preconditioner
                for name, fn in (("amg-gmres", _Krylov.gmres), ("amg-bicgstab", _Krylov.bicgstab)):
                    x, it2, ok = fn(K, b, M, rtol, o.krylov_maxiter)
                    if ok and _true_ok(K, x, b, rtol):
                        self.method_used.add(name)
                        self.fallbacks += 1
                        self.krylov_iters.append(it + it2)
                        self.ml = None
                        self.t_solve += time.perf_counter() - t0
                        return x
                self._build_amg(K)  # rebuild from the current tangent and retry
        # last resort: direct
        self.warns.append("AMG-Krylov did not converge: fell back to a direct factorisation for one tangent solve")
        self.fallbacks += 1
        self.t_solve += time.perf_counter() - t0
        lu = self._factor(K)
        x = lu.solve(b)
        self.method_used.add("direct(fallback)")
        self.krylov_iters.append(0)
        return x

    # ---------------------------------------------------------------- saddle point
    def _build_saddle(self, K):
        pyamg = require_pyamg()
        t0 = time.perf_counter()
        iu, ip = self.saddle["iu"], self.saddle["ip"]
        Kuu = K[iu][:, iu].tocsr()
        kw = dict(max_coarse=self.opts.amg_max_coarse, max_levels=12)
        if self.B is not None:
            kw["B"] = self.B
            kw["BH"] = self.B
        kw["presmoother"] = ("gauss_seidel", {"sweep": "symmetric", "iterations": 1})
        kw["postsmoother"] = ("gauss_seidel", {"sweep": "symmetric", "iterations": 1})
        kw["strength"] = ("symmetric", {"theta": self.opts.amg_theta})
        with _warnings.catch_warnings():
            _warnings.simplefilter("ignore")
            self.ml = pyamg.smoothed_aggregation_solver(Kuu, **kw)
        self.t_setup += time.perf_counter() - t0
        self.n_setup += 1
        self.ml_iters0 = None

    def _solve_saddle(self, K, b, rtol):
        o = self.opts
        t0 = time.perf_counter()
        iu, ip = self.saddle["iu"], self.saddle["ip"]
        sd = self.saddle["schur_diag"]
        if self.ml is None:
            self._build_saddle(K)
        for attempt in range(2):
            Kup = K[iu][:, ip].tocsr()
            ml = self.ml
            amgM = ml.aspreconditioner(cycle="V")
            n = K.shape[0]

            def apply(r, ml=ml, Kup=Kup, amgM=amgM):
                ru, rp = r[iu], r[ip]
                yp = -rp / sd
                yu = amgM.matvec(ru - Kup @ yp)
                y = np.empty_like(r)
                y[iu], y[ip] = yu, yp
                return y

            M = spla.LinearOperator((n, n), matvec=apply, dtype=float)
            x, it, ok = _Krylov.gmres(K, b, M, rtol, o.krylov_maxiter, restart=80)
            if ok and _true_ok(K, x, b, rtol):
                self.method_used.add("amg-block-gmres")
                if self.ml_iters0 is None:
                    self.ml_iters0 = max(it, 10)
                elif it > 1.6 * self.ml_iters0 + 5:
                    self.ml = None
                self.krylov_iters.append(it)
                self.t_solve += time.perf_counter() - t0
                return x
            if attempt == 0:
                self._build_saddle(K)
        self.warns.append("block-preconditioned GMRES did not converge: direct factorisation used for one solve")
        self.fallbacks += 1
        self.t_solve += time.perf_counter() - t0
        lu = self._factor(K)
        x = lu.solve(b)
        self.method_used.add("direct(fallback)")
        self.krylov_iters.append(0)
        return x

    # ---------------------------------------------------------------- public
    def _solve_ilu(self, K, b, rtol):
        t0 = time.perf_counter()
        ilu = spla.spilu(K.tocsc(), drop_tol=1e-4, fill_factor=10)
        M = spla.LinearOperator(K.shape, ilu.solve)
        x, it, ok = _Krylov.cg(K, b, M, rtol, 2000)
        if not ok:
            x, it2, ok = _Krylov.gmres(K, b, M, rtol, 5000, restart=100)
            it += it2
            if not ok:
                self.warns.append("iterative linear solver did not reach tolerance")
        self.method_used.add("cg+ilu")
        self.krylov_iters.append(it)
        self.t_solve += time.perf_counter() - t0
        return x

    def solve(self, K, b, rtol=1e-10, is_ref=False):
        self.n = K.shape[0]
        if self.kind == "direct":
            return self._solve_direct(K, b, is_ref=is_ref)
        if self.kind == "ilu":
            return self._solve_ilu(K, b, rtol)
        if self.saddle is not None:
            return self._solve_saddle(K, b, rtol)
        return self._solve_amg_spd(K, b, rtol)

    def info(self) -> dict:
        return {
            "solver": "+".join(sorted(self.method_used)) or self.kind,
            "kind": self.kind,
            "n_setups": int(self.n_setup),
            "n_factorisations": int(self.n_factor),
            "krylov_iterations": [int(i) for i in self.krylov_iters],
            "krylov_iterations_total": int(sum(self.krylov_iters)),
            "fallbacks": int(self.fallbacks),
            "setup_time_s": float(self.t_setup),
            "solve_time_s": float(self.t_solve),
        }
