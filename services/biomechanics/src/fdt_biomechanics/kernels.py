"""Vectorised element kernels (P1 tetrahedra): kinematics and constitutive laws.

Everything is written for batches of elements (leading axis ``e``) and is chunked by the callers.

Constitutive families
---------------------
* ``legacy``  : compressible generalised Mooney-Rivlin / neo-Hookean with a ``(lam/2) ln(J)^2`` volumetric
  term (the original kernel; ``legacy_stress`` / ``legacy_tangent``).
* ``iso``     : purely isochoric energy written in principal stretches (Ogden family; neo-Hookean and
  Mooney-Rivlin are the special cases N=1, alpha=2 and N=2, alpha=(2,-2)),
  ``W_iso = sum_p mu_p/alpha_p (lb_1^a + lb_2^a + lb_3^a - 3)``, ``lb_i = J^(-1/3) lambda_i``.
  The volumetric energy is added by the caller: ``kappa/2 (J-1)^2`` in the displacement formulation, or a
  pressure field in the mixed formulation.
* ``small``   : small-strain linear elasticity (deviatoric / volumetric split available).

Isotropic volumetric growth ``F = Fe Fg`` with ``Fg = g I``: the energy per reference volume is
``g^3 W(F/g)`` so ``P = g^2 P_W(F/g)`` and ``dP/dF = g A_W(F/g)`` (``growth_wrap``).
"""
from __future__ import annotations

import numpy as np

_I3 = np.eye(3)
CHUNK = 60_000  # elements per chunk in the heavy kernels (bounds temporary memory to a few hundred MB)


class Geom:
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


def defgrad(G: np.ndarray, x_el: np.ndarray) -> np.ndarray:
    return np.einsum("eai,eaJ->eiJ", x_el, G)


# --------------------------------------------------------------------------------------------------
# legacy compressible Mooney-Rivlin / neo-Hookean kernel (unchanged numerics)
# --------------------------------------------------------------------------------------------------
def legacy_stress(F, c10, c01, lam):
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


def legacy_tangent(F, c10, c01, lam):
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


def tangent_linear(mu, lam):
    A = (
        lam[:, None, None, None, None] * np.einsum("iJ,kL->iJkL", _I3, _I3)[None]
        + mu[:, None, None, None, None]
        * (np.einsum("ik,JL->iJkL", _I3, _I3) + np.einsum("iL,Jk->iJkL", _I3, _I3))[None]
    )
    return A


def element_matrices(A, G, V):
    """Ke[(a,i),(b,k)] = V sum_JL A_iJkL G_aJ G_bL, shape (K,12,12)."""
    Ke = np.einsum("eiJkL,eaJ,ebL->eaibk", A, G, G, optimize=True) * V[:, None, None, None, None]
    return Ke.reshape(len(V), 12, 12)


def element_forces(P, G, V):
    return (np.einsum("eiJ,eaJ->eai", P, G) * V[:, None, None]).reshape(len(V), 12)


# --------------------------------------------------------------------------------------------------
# derivative of the cofactor  d(J F^-T)_iJ / dF_kL
# --------------------------------------------------------------------------------------------------
def d_cofactor(F, J=None, FiT=None):
    """Return (J F^{-T} (K,3,3), d(J F^{-T})_iJ/dF_kL (K,3,3,3,3))."""
    if J is None:
        J = np.linalg.det(F)
    if FiT is None:
        FiT = np.linalg.inv(F).transpose(0, 2, 1)
    cof = J[:, None, None] * FiT
    D = J[:, None, None, None, None] * (
        np.einsum("eiJ,ekL->eiJkL", FiT, FiT) - np.einsum("ekJ,eiL->eiJkL", FiT, FiT)
    )
    return cof, D


# --------------------------------------------------------------------------------------------------
# isochoric principal-stretch (Ogden-family) kernel
# --------------------------------------------------------------------------------------------------
def _ogden_derivs(lam, mu, alpha):
    """Derivatives of W_iso(lam1,lam2,lam3) w.r.t. the principal stretches.

    lam (K,3); mu, alpha (K,Nt). Returns (W (K,), W_a (K,3), W_ab (K,3,3))."""
    J = lam[:, 0] * lam[:, 1] * lam[:, 2]
    lb = lam * (J ** (-1.0 / 3.0))[:, None]
    t = lb[:, None, :] ** alpha[:, :, None]  # (K,Nt,3)
    T = t.sum(axis=2)  # (K,Nt)
    c = mu / alpha
    W = (c * (T - 3.0)).sum(axis=1)
    al = alpha[:, :, None]
    tm = t - T[:, :, None] / 3.0  # (K,Nt,3)
    dT = al / lam[:, None, :] * tm
    Wa = (c[:, :, None] * dT).sum(axis=1)
    # second derivatives of T: d2T[b,c]
    a1 = alpha[:, :, None, None]
    lb_b = lam[:, None, :, None]
    lb_c = lam[:, None, None, :]
    eye = np.eye(3)[None, None]
    t_b = t[:, :, :, None]
    t_c = t[:, :, None, :]
    Tm = T[:, :, None, None]
    d2T = (
        -eye * a1 * tm[:, :, :, None] / lb_b**2
        + a1**2 / (lb_b * lb_c) * (t_b * (eye - 1.0 / 3.0) - (t_c - Tm / 3.0) / 3.0)
    )
    Wab = (c[:, :, None, None] * d2T).sum(axis=1)
    return W, Wa, Wab


def ogden_energy(F, mu, alpha):
    """Isochoric Ogden energy density per reference volume (no volumetric part)."""
    C = np.einsum("eiJ,eiK->eJK", F, F)
    w = np.clip(np.linalg.eigvalsh(C), 1e-300, None)
    return _ogden_derivs(np.sqrt(w), mu, alpha)[0]


def _ogden_core(F, mu, alpha, tol=1e-6):
    K = len(F)
    C = np.einsum("eiJ,eiK->eJK", F, F)
    c, Q = np.linalg.eigh(C)  # ascending, Q[:, :, a] = N_a
    c = np.clip(c, 1e-300, None)
    lam = np.sqrt(c)
    W, Wa, Wab = _ogden_derivs(lam, mu, alpha)
    Sa = Wa / lam  # principal 2nd PK stresses
    S = np.einsum("ea,eMa,eNa->eMN", Sa, Q, Q)
    lal = lam[:, :, None] * lam[:, None, :]
    D = Wab / lal  # D_aabb (a != b)
    diag = (np.einsum("eaa->ea", Wab) - Wa / lam) / lam**2
    ia = np.arange(3)
    D[:, ia, ia] = diag
    # gamma_ab = (S_a - S_b)/(c_a - c_b) with exact limit for (nearly) equal stretches
    dc = c[:, :, None] - c[:, None, :]
    dS = Sa[:, :, None] - Sa[:, None, :]
    scale = np.maximum(c[:, :, None], c[:, None, :])
    close = np.abs(dc) < tol * scale
    safe = np.where(close, 1.0, dc)
    gam = np.where(close, 0.5 * (diag[:, :, None] - D), dS / safe)
    gam[:, ia, ia] = 0.0
    return S, D, gam, Q


def ogden_iso_PA(F, mu, alpha, tangent=True, tol=1e-6):
    """First Piola-Kirchhoff stress and (optionally) the material tangent dP/dF of the isochoric
    principal-stretch energy. ``mu``, ``alpha``: (K,Nt).

    S = sum_a (W_a/lam_a) N_a(x)N_a;  DD (material tangent dS/dE) from the principal-axis formulas
    (Miehe 1993); equal stretches use the exact limit  gamma = (DD_aaaa - DD_aabb)/2.
    P = F S,  A_iJkL = delta_ik S_JL + F_iM DD_MJNL F_kN.
    """
    S, D, gam, Q = _ogden_core(F, mu, alpha, tol)
    P = np.einsum("eiM,eMN->eiN", F, S)
    if not tangent:
        return P, None
    Pa = np.einsum("eMa,eJa->eaMJ", Q, Q)  # N_a (x) N_a
    DD = np.einsum("eab,eaMJ,ebNL->eMJNL", D, Pa, Pa, optimize=True)
    Tab = np.einsum("eMa,eJb->eabMJ", Q, Q)  # N_a (x) N_b
    DD += np.einsum("eab,eabMJ,eabNL->eMJNL", gam, Tab, Tab, optimize=True)
    DD += np.einsum("eab,eabMJ,ebaNL->eMJNL", gam, Tab, Tab, optimize=True)
    A = np.einsum("ik,eJL->eiJkL", _I3, S) + np.einsum("eiM,eMJNL,ekN->eiJkL", F, DD, F, optimize=True)
    return P, A


def spatial_grads(F, G):
    """g_a = F^-T G_a  (K,4,3): gradients of the shape functions w.r.t. the current configuration."""
    return np.einsum("eJk,eaJ->eak", np.linalg.inv(F), G)


def _outer(x, y):
    """O[e,a,i,b,k] = x[e,a,i] y[e,b,k]."""
    return x[:, :, :, None, None] * y[:, None, None, :, :]


def _outer_sw(x, y):
    """O[e,a,i,b,k] = x[e,b,i] y[e,a,k]."""
    return x.transpose(0, 2, 1)[:, None, :, :, None] * y[:, :, None, None, :]


def _ab_ik(m_ab, n_ik):
    """O[e,a,i,b,k] = m[e,a,b] n[e,i,k]  (n may be (3,3) or (e,3,3))."""
    n = n_ik[None, None, :, None, :] if n_ik.ndim == 2 else n_ik[:, None, :, None, :]
    return m_ab[:, :, None, :, None] * n


def ogden_iso_Ke(F, mu, alpha, G, V, tol=1e-6):
    """Element matrices (K,4,3,4,3) of the isochoric principal-stretch energy (no (K,3,3,3,3) tensor)."""
    S, D, gam, Q = _ogden_core(F, mu, alpha, tol)
    f = np.einsum("eiM,eMc->eci", F, Q)  # F N_c
    gh = np.einsum("eaJ,eJc->eac", G, Q)  # N_c . G_a
    GSG = np.einsum("eaJ,eJL,ebL->eab", G, S, G)
    Ke = _ab_ik(GSG, _I3)
    # sum_cd D_cd (f_c,i gh_a,c)(f_d,k gh_b,d): define X[e,c,a,i] = f_c,i gh_a,c
    Xc = f[:, :, None, :] * gh.transpose(0, 2, 1)[:, :, :, None]  # (e,c,a,i)
    Ke += np.einsum("ecd,ecai,edbk->eaibk", D, Xc, Xc, optimize=True)
    # gamma terms: sum_cd g_cd f_c,i gh_a,d f_c,k gh_b,d  and  g_cd f_c,i gh_a,d f_d,k gh_b,c
    # term 2: Z[e,c,d,a,i] = f_c,i gh_a,d ; gam_cd Z_cdai Z'_cdbk with Z' = f_c,k gh_b,d
    Z = f[:, :, None, None, :] * gh.transpose(0, 2, 1)[:, None, :, :, None]  # (e,c,d,a,i)
    Ke += np.einsum("ecd,ecdai,ecdbk->eaibk", gam, Z, Z, optimize=True)
    # term 3: f_c,i gh_a,d f_d,k gh_b,c  = Z[c,d,a,i] * Z[d,c,b,k]
    Ke += np.einsum("ecd,ecdai,edcbk->eaibk", gam, Z, Z, optimize=True)
    return Ke * V[:, None, None, None, None]


def legacy_Ke(F, c10, c01, lam, G, V):
    """Element matrices (K,4,3,4,3) of the legacy kernel without forming the 4th-order tangent."""
    J = np.linalg.det(F)
    lnJ = np.log(J)
    ga = spatial_grads(F, G)
    ya = np.einsum("eiJ,eaJ->eai", F, G)
    C = np.einsum("eiJ,eiK->eJK", F, F)
    b = np.einsum("eiJ,ekJ->eik", F, F)
    I1 = np.einsum("eii->e", C)
    gg = np.einsum("eaJ,ebJ->eab", G, G)
    clog = -2 * c10 - 4 * c01 + lam * lnJ
    cs = lambda v: v[:, None, None, None, None]
    S_ab = 2 * c10[:, None, None] * gg
    has_mr = bool(np.any(c01 != 0))
    if has_mr:
        GCG = np.einsum("eaJ,eJL,ebL->eab", G, C, G)
        S_ab = S_ab + 2 * c01[:, None, None] * (I1[:, None, None] * gg - GCG)
    Ke = _ab_ik(S_ab, _I3)
    if has_mr:
        Ke -= cs(2 * c01) * _ab_ik(gg, b)
        Ke += cs(2 * c01) * (2 * _outer(ya, ya) - _outer_sw(ya, ya))
    Ke -= cs(clog) * _outer_sw(ga, ga)
    Ke += cs(lam) * _outer(ga, ga)
    return Ke * V[:, None, None, None, None]


def linear_Ke(lam, mu, G, V):
    """Small-strain element matrices V [lam G_ai G_bk + mu (d_ik G_a.G_b + G_bi G_ak)]  (K,4,3,4,3)."""
    gg = np.einsum("eaJ,ebJ->eab", G, G)
    Ke = lam[:, None, None, None, None] * _outer(G, G)
    Ke += mu[:, None, None, None, None] * (_ab_ik(gg, _I3) + _outer_sw(G, G))
    return Ke * V[:, None, None, None, None]


def volumetric_Ke(F, kappa, G, V):
    """Element matrices of kappa/2 (J-1)^2: kappa [J^2 g_a,i g_b,k + (J-1) J (g_a,i g_b,k - g_b,i g_a,k)]."""
    J = np.linalg.det(F)
    ga = spatial_grads(F, G)
    cs = lambda v: v[:, None, None, None, None]
    Ke = cs(kappa * (J**2 + (J - 1) * J)) * _outer(ga, ga) - cs(kappa * (J - 1) * J) * _outer_sw(ga, ga)
    return Ke * V[:, None, None, None, None]


def dcof_Ke(F, pbar, G, V):
    """Geometric pressure stiffness  pbar V J (g_a,i g_b,k - g_b,i g_a,k)  (K,4,3,4,3)."""
    J = np.linalg.det(F)
    ga = spatial_grads(F, G)
    c = (pbar * J * V)[:, None, None, None, None]
    return c * (_outer(ga, ga) - _outer_sw(ga, ga))


def volumetric_PA(F, kappa, tangent=True):
    """kappa/2 (J-1)^2 : P = kappa (J-1) J F^-T,  A = kappa [cof (x) cof + (J-1) d cof]."""
    J = np.linalg.det(F)
    cof, dcof = d_cofactor(F, J)
    P = (kappa * (J - 1.0))[:, None, None] * cof
    if not tangent:
        return P, None
    A = kappa[:, None, None, None, None] * (
        np.einsum("eiJ,ekL->eiJkL", cof, cof) + (J - 1.0)[:, None, None, None, None] * dcof
    )
    return P, A


# --------------------------------------------------------------------------------------------------
# small strain
# --------------------------------------------------------------------------------------------------
def small_strain(H):
    return 0.5 * (H + H.transpose(0, 2, 1))


def tangent_small_deviatoric(mu):
    """A_iJkL of W = mu |dev eps|^2: mu (d_ik d_JL + d_iL d_Jk) - 2/3 mu d_iJ d_kL."""
    return (
        mu[:, None, None, None, None]
        * (
            np.einsum("ik,JL->iJkL", _I3, _I3)
            + np.einsum("iL,Jk->iJkL", _I3, _I3)
            - (2.0 / 3.0) * np.einsum("iJ,kL->iJkL", _I3, _I3)
        )[None]
    )


# --------------------------------------------------------------------------------------------------
# growth
# --------------------------------------------------------------------------------------------------
def growth_wrap(fn, F, g, *args, tangent=True):
    """Apply ``fn(Fe, *args, tangent=...) -> (P_e, A_e)`` to Fe = F/g with the growth scaling."""
    Fe = F / g[:, None, None]
    P, A = fn(Fe, *args, tangent=tangent)
    g2 = (g * g)[:, None, None]
    P = g2 * P
    if A is not None:
        A = g[:, None, None, None, None] * A
    return P, A
