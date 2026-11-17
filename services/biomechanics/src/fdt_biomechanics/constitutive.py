"""Per-element constitutive tables and dispatch (legacy MR/NH, isochoric principal-stretch, small strain, growth)."""
from __future__ import annotations

from typing import Optional

import numpy as np

from . import kernels as k
from .materials import Material


class Constitutive:
    """Material parameters per element (``labels`` (K,)) and stress / tangent / energy evaluation.

    formulation == 'displacement': NH / MR / linear-as-NH use the legacy compressible kernel
    (lam/2 ln(J)^2); Ogden uses the isochoric kernel + kappa/2 (J-1)^2.
    formulation == 'mixed': the isochoric kernel for every hyperelastic material (the volumetric part is
    carried by the pressure field, see ``mixed.py``).
    ``growth`` (K,) isotropic growth factor g (None = no growth).
    """

    def __init__(self, labels: np.ndarray, mats: dict, formulation: str = "displacement",
                 growth: Optional[np.ndarray] = None, hyper: bool = True):
        K = len(labels)
        self.K = K
        self.formulation = formulation
        self.hyper = hyper
        self.g = None if growth is None else np.asarray(growth, dtype=float)
        self.mu = np.zeros(K)  # small-strain shear modulus
        self.lam = np.zeros(K)  # small-strain Lame lambda
        self.kappa = np.zeros(K)
        self.c10 = np.zeros(K)
        self.c01 = np.zeros(K)
        self.is_ogden = np.zeros(K, dtype=bool)
        nt = max(len(m.ogden_terms()[0]) for m in mats.values()) if mats else 1
        self.t_mu = np.zeros((K, nt))
        self.t_al = np.ones((K, nt))
        for l, m in mats.items():
            s = labels == l
            if not s.any():
                continue
            mu, lam = m.lame()
            self.mu[s], self.lam[s], self.kappa[s] = mu, lam, lam + 2 * mu / 3
            if m.model == "ogden":
                self.is_ogden[s] = True
            else:
                self.c10[s], self.c01[s], _ = m.mr_constants()
            tm, ta = m.ogden_terms()
            self.t_mu[s, : len(tm)] = tm
            self.t_al[s, : len(ta)] = ta
        # kernel selector: True -> isochoric principal-stretch kernel
        self.spectral = np.ones(K, dtype=bool) if formulation == "mixed" else self.is_ogden.copy()

    # ------------------------------------------------------------------------------------------
    def _legacy(self, Fe, idx, tangent=True):
        c10, c01, lam = self.c10[idx], self.c01[idx], self.lam[idx]
        P = k.legacy_stress(Fe, c10, c01, lam)
        A = k.legacy_tangent(Fe, c10, c01, lam) if tangent else None
        return P, A

    def _spectral_iso(self, Fe, idx, tangent=True):
        return k.ogden_iso_PA(Fe, self.t_mu[idx], self.t_al[idx], tangent)

    def _spectral_total(self, Fe, idx, tangent=True):
        P, A = self._spectral_iso(Fe, idx, tangent)
        Pv, Av = k.volumetric_PA(Fe, self.kappa[idx], tangent)
        return P + Pv, (A + Av if tangent else None)

    def _apply(self, fn, F, idx, tangent):
        if self.g is not None:
            return k.growth_wrap(lambda Fe, tangent=True: fn(Fe, idx, tangent), F, self.g[idx], tangent=tangent)
        return fn(F, idx, tangent)

    def displacement_PA(self, idx: np.ndarray, F: np.ndarray, tangent: bool = True):
        """P and A = dP/dF of the displacement formulation for elements ``idx`` with gradient ``F``."""
        P = np.empty_like(F)
        A = np.empty(F.shape + (3, 3)) if tangent else None
        sp_ = self.spectral[idx]
        for flag, fn in ((False, self._legacy), (True, self._spectral_total)):
            sel = np.flatnonzero(sp_ == flag)
            if len(sel) == 0:
                continue
            ii = idx[sel]
            Pi, Ai = self._apply(fn, F[sel], ii, tangent)
            P[sel] = Pi
            if tangent:
                A[sel] = Ai
        return P, A

    def iso_PA(self, idx: np.ndarray, F: np.ndarray, tangent: bool = True):
        """Isochoric part only (mixed formulation), with growth scaling: (g^2 P_iso(F/g), g A_iso(F/g))."""
        return self._apply(self._spectral_iso, F, idx, tangent)

    def _Ke_apply(self, fn, F, idx, G, V):
        if self.g is not None:
            g = self.g[idx]
            return g[:, None, None, None, None] * fn(F / g[:, None, None], idx, G, V)
        return fn(F, idx, G, V)

    def _legacy_Ke(self, Fe, idx, G, V):
        return k.legacy_Ke(Fe, self.c10[idx], self.c01[idx], self.lam[idx], G, V)

    def _spectral_total_Ke(self, Fe, idx, G, V):
        return k.ogden_iso_Ke(Fe, self.t_mu[idx], self.t_al[idx], G, V) + k.volumetric_Ke(Fe, self.kappa[idx], G, V)

    def _spectral_iso_Ke(self, Fe, idx, G, V):
        return k.ogden_iso_Ke(Fe, self.t_mu[idx], self.t_al[idx], G, V)

    def displacement_Ke(self, idx, F, G, V):
        """Element matrices (c,12,12) of the displacement formulation (no 4th-order tangent tensor)."""
        out = np.empty((len(idx), 4, 3, 4, 3))
        sp_ = self.spectral[idx]
        for flag, fn in ((False, self._legacy_Ke), (True, self._spectral_total_Ke)):
            sel = np.flatnonzero(sp_ == flag)
            if len(sel):
                out[sel] = self._Ke_apply(fn, F[sel], idx[sel], G[sel], V[sel])
        return out.reshape(len(idx), 12, 12)

    def iso_Ke(self, idx, F, G, V):
        """(c,4,3,4,3) element matrices of the (growth-scaled) isochoric part (mixed formulation)."""
        return self._Ke_apply(self._spectral_iso_Ke, F, idx, G, V)

    # ------------------------------------------------------------------------------------------
    def energy(self, idx: np.ndarray, F: np.ndarray) -> np.ndarray:
        """Strain-energy density per unit reference volume (isochoric + volumetric parts)."""
        g = np.ones(len(idx)) if self.g is None else self.g[idx]
        Fe = F / g[:, None, None]
        out = np.empty(len(idx))
        sp_ = self.spectral[idx]
        for flag in (False, True):
            sel = np.flatnonzero(sp_ == flag)
            if len(sel) == 0:
                continue
            ii = idx[sel]
            Fs = Fe[sel]
            J = np.linalg.det(Fs)
            if not flag:
                C = np.einsum("eiJ,eiK->eJK", Fs, Fs)
                I1 = np.einsum("eii->e", C)
                I2 = 0.5 * (I1**2 - np.einsum("eJK,eKJ->e", C, C))
                lnJ = np.log(J)
                c10, c01, lam = self.c10[ii], self.c01[ii], self.lam[ii]
                W = c10 * (I1 - 3 - 2 * lnJ) + c01 * (I2 - 3 - 4 * lnJ) + 0.5 * lam * lnJ**2
            else:
                W = k.ogden_energy(Fs, self.t_mu[ii], self.t_al[ii]) + 0.5 * self.kappa[ii] * (J - 1) ** 2
            out[sel] = W
        return g**3 * out

    def stress_cauchy(self, idx: np.ndarray, F: np.ndarray, pbar: Optional[np.ndarray] = None) -> np.ndarray:
        """Cauchy stress sigma = P F^T / J. For the mixed formulation pass the element pressure ``pbar``:
        sigma = (g^2/J) P_iso F^T + p I (the pressure is then the unknown, not kappa (J-1))."""
        J = np.linalg.det(F)
        if pbar is None:
            P, _ = self.displacement_PA(idx, F, tangent=False)
            return np.einsum("eiJ,ekJ->eik", P, F) / J[:, None, None]
        P, _ = self.iso_PA(idx, F, tangent=False)
        sig = np.einsum("eiJ,ekJ->eik", P, F) / J[:, None, None]
        return sig + pbar[:, None, None] * np.eye(3)[None]
