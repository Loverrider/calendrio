"""Stabilised mixed displacement-pressure P1/P1 element ("mixed", polynomial pressure projection).

Formulation (per reference volume, isochoric-volumetric split, growth g, F = Fe Fg, Fg = g I, Fe = F/g, Je = J/g^3):

    Pi(u, p) = int g^3 W_iso(Fe) + p (J - g^3) - g^3 p^2 / (2 kappa) dV  -  1/2 int (alpha/mu) (p - Pi0 p)^2 dV

p is a continuous P1 field, u is P1, ``Pi0`` the L2 projection onto element-wise constants (Dohrmann-Bochev
polynomial pressure projection; for P1 on a tet ``(p - Pi0 p)`` at node a is ``p_a - mean(p)`` and the
stabilisation matrix is ``alpha V/(20 mu) (I - 1/4 1 1^T)``).  The finite compliance ``1/kappa`` keeps the system
non-singular for every nu < 1/2 (also with all-Dirichlet displacement boundaries).

Residuals / tangent (element, a = node, i = component):
    R_u[a,i] = V (g^2 P_iso + pbar J F^-T)_iJ G_aJ
    R_p[a]   = V/4 (J - g^3) - g^3 V/(20 kappa) (p_a + 4 pbar) - alpha V/(20 mu) (p_a - pbar)
    K_uu = V G (g A_iso + pbar d(J F^-T)/dF) G,  K_up = K_pu^T = V/4 J F^-T . G,
    K_pp = -g^3 V/(20 kappa) (I + 11^T) - alpha V/(20 mu) (I - 1/4 11^T)
The linear (small-strain) variant replaces P_iso by 2 mu dev(eps), J - 1 by tr(eps), J F^-T by I.
"""
from __future__ import annotations

import numpy as np

from . import kernels as k

_I3 = np.eye(3)


def mixed_element(con, idx, xel, pe, G, V, *, small: bool, alpha: float, tangent: bool):
    """Return (fe (c,16), Ke (c,16,16) or None, J (c,)). ``xel`` (c,4,3) current node coordinates,
    ``pe`` (c,4) nodal pressures, ``idx`` the global element indices (material lookup)."""
    c = len(idx)
    F = k.defgrad(G, xel)
    mu = con.mu[idx]
    kap = con.kappa[idx]
    if small:
        H = F - _I3[None]
        eps = k.small_strain(H)
        tr = np.einsum("eii->e", eps)
        Piso = 2.0 * mu[:, None, None] * (eps - (tr / 3.0)[:, None, None] * _I3[None])
        A = k.tangent_small_deviatoric(mu) if tangent else None
        cof = np.broadcast_to(_I3, (c, 3, 3))
        Jm = 1.0 + tr  # J - g^3 with g = 1 is tr(eps)
        J = np.linalg.det(F)
        g3 = np.ones(c)
    else:
        Piso, _ = con.iso_PA(idx, F, False)
        A = None
        J = np.linalg.det(F)
        FiT = np.linalg.inv(F).transpose(0, 2, 1)
        cof = J[:, None, None] * FiT
        g = np.ones(c) if con.g is None else con.g[idx]
        g3 = g**3
        Jm = J
    pbar = pe.mean(axis=1)
    Pu = Piso + pbar[:, None, None] * cof
    fu = np.einsum("eiJ,eaJ->eai", Pu, G) * V[:, None, None]
    Rp = (0.25 * V * (Jm - g3))[:, None] - (g3 * V / (20.0 * kap))[:, None] * (pe + 4.0 * pbar[:, None]) \
        - (alpha * V / (20.0 * mu))[:, None] * (pe - pbar[:, None])
    fe = np.concatenate([fu, Rp[:, :, None]], axis=2).reshape(c, 16)
    if not tangent:
        return fe, None, J
    if small:
        Kuu = np.einsum("eiJkL,eaJ,ebL->eaibk", A, G, G, optimize=True) * V[:, None, None, None, None]
    else:
        Kuu = con.iso_Ke(idx, F, G, V) + k.dcof_Ke(F, pbar, G, V)
    cG = np.einsum("eiJ,eaJ->eai", cof, G) * (0.25 * V)[:, None, None]  # (c,4,3)
    Ke = np.zeros((c, 4, 4, 4, 4))
    Ke[:, :, :3, :, :3] = Kuu
    Ke[:, :, :3, :, 3] = cG[:, :, :, None]
    Ke[:, :, 3, :, :3] = cG[:, None, :, :]
    e4 = np.eye(4)[None]
    Kpp = -(g3 * V / (20.0 * kap))[:, None, None] * (e4 + 1.0) - (alpha * V / (20.0 * mu))[:, None, None] * (e4 - 0.25)
    Ke[:, :, 3, :, 3] = Kpp
    return fe, Ke.reshape(c, 16, 16), J
