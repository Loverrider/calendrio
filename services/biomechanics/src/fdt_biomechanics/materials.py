"""Constitutive models and material definitions (kPa / mm units throughout).

Implemented: linear elasticity (small strain), compressible Neo-Hookean, Mooney-Rivlin (with a
volumetric term) and the N-term Ogden model (principal-stretch formulation, isochoric-volumetric split).
NOT implemented (and never faked): viscoelastic, poroelastic. They exist in ``MaterialModel`` as
NOT_IMPLEMENTED so callers can discover them; using them raises ``NotImplementedError``.

Energies
--------
Neo-Hookean:  W = mu/2 (I1 - 3 - 2 ln J) + lam/2 (ln J)^2
Mooney-Rivlin (compressible, stress-free reference):
              W = c10 (I1 - 3 - 2 ln J) + c01 (I2 - 3 - 4 ln J) + lam/2 (ln J)^2
              with I2 = 1/2 (I1^2 - tr(C^2)); small-strain shear modulus mu = 2 (c10 + c01).
              (Neo-Hookean is the special case c10 = mu/2, c01 = 0.)
The volumetric term lam/2 (ln J)^2 acts as the volumetric penalty; lam = 2 mu nu / (1 - 2 nu).

Ogden (isochoric-volumetric split, used by both formulations; N terms):
              W = sum_p mu_p/alpha_p (lb1^alpha_p + lb2^alpha_p + lb3^alpha_p - 3) + kappa/2 (J - 1)^2,
              lb_i = J^(-1/3) lambda_i,  small-strain shear modulus mu = 1/2 sum_p mu_p alpha_p,
              kappa = 2 mu (1 + nu) / (3 (1 - 2 nu)).
In the isochoric-volumetric split models (Ogden, and every model under ``formulation='mixed'``) the
volumetric energy is kappa/2 (J-1)^2 (not lam/2 (ln J)^2): both agree at small strain.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

import numpy as np


class MaterialModel(str, Enum):
    LINEAR = "linear"
    NEO_HOOKEAN = "neo_hookean"
    MOONEY_RIVLIN = "mooney_rivlin"
    OGDEN = "ogden"
    VISCOELASTIC = "viscoelastic"  # NOT_IMPLEMENTED
    POROELASTIC = "poroelastic"  # NOT_IMPLEMENTED


IMPLEMENTED_MODELS = (
    MaterialModel.LINEAR, MaterialModel.NEO_HOOKEAN, MaterialModel.MOONEY_RIVLIN, MaterialModel.OGDEN
)
NOT_IMPLEMENTED = tuple(m for m in MaterialModel if m not in IMPLEMENTED_MODELS)


class OgdenParametersRequired(NotImplementedError, ValueError):
    """``Material('ogden', {})`` without terms: the Ogden model is implemented but has no default
    parameters (none are literature-defensible); give ``mu1_kpa``, ``alpha1`` [, ``mu2_kpa``, ``alpha2`` ...]
    and ``poisson_ratio`` (see ``Material.ogden``). Subclass of NotImplementedError for backward
    compatibility with callers that treat a parameter-less 'ogden' as unavailable."""


@dataclass
class Material:
    """Material definition.

    params (kPa):
      linear / neo_hookean : ``young_modulus_kpa``, ``poisson_ratio``
      mooney_rivlin        : ``c10_kpa``, ``c01_kpa``, ``poisson_ratio``
      ogden                : ``mu1_kpa``, ``alpha1`` [, ``mu2_kpa``, ``alpha2``, ...], ``poisson_ratio``
    """

    model: str
    params: dict
    basis: str = "LITERATURE"
    reference: str = ""
    patient_specific: bool = False

    def __post_init__(self):
        m = self.model.value if isinstance(self.model, MaterialModel) else str(self.model)
        try:
            mm = MaterialModel(m)
        except ValueError:
            raise ValueError(f"unknown material model {m!r}; valid: {[x.value for x in MaterialModel]}") from None
        if mm in NOT_IMPLEMENTED:
            raise NotImplementedError(
                f"material model {mm.value!r} is NOT_IMPLEMENTED in fdt_biomechanics "
                "(only linear, neo_hookean, mooney_rivlin and ogden are available); it is deliberately not faked."
            )
        if mm is MaterialModel.OGDEN and "mu1_kpa" not in self.params:
            raise OgdenParametersRequired(
                "ogden material needs explicit terms mu1_kpa, alpha1 [, mu2_kpa, alpha2, ...] and poisson_ratio "
                "(no default parameters are provided); use Material.ogden(mus, alphas, nu)"
            )
        self.model = mm.value
        self.params = {k: float(v) for k, v in self.params.items()}
        need = {
            "linear": ("young_modulus_kpa", "poisson_ratio"),
            "neo_hookean": ("young_modulus_kpa", "poisson_ratio"),
            "mooney_rivlin": ("c10_kpa", "c01_kpa", "poisson_ratio"),
            "ogden": ("mu1_kpa", "alpha1", "poisson_ratio"),
        }[self.model]
        missing = [k for k in need if k not in self.params]
        if missing:
            raise ValueError(f"material {self.model} needs params {need}; missing {missing}")
        nu = self.params["poisson_ratio"]
        if not (-1.0 < nu < 0.5):
            raise ValueError(f"poisson_ratio must be in (-1, 0.5), got {nu}")
        if self.model == "ogden":
            n = self.n_ogden_terms()
            for k in range(1, n + 1):
                if f"alpha{k}" not in self.params or f"mu{k}_kpa" not in self.params:
                    raise ValueError(f"ogden term {k}: need both mu{k}_kpa and alpha{k}")
                if self.params[f"alpha{k}"] == 0:
                    raise ValueError(f"ogden alpha{k} must be non-zero")
            if self.shear_modulus() <= 0:
                raise ValueError("ogden requires a positive small-strain shear modulus 1/2 sum mu_p alpha_p")
        elif self.model == "mooney_rivlin":
            if self.params["c10_kpa"] + self.params["c01_kpa"] <= 0:
                raise ValueError("mooney_rivlin requires c10 + c01 > 0")
        elif self.params["young_modulus_kpa"] <= 0:
            raise ValueError("young_modulus_kpa must be > 0")

    @property
    def poisson_ratio(self) -> float:
        return self.params["poisson_ratio"]

    def with_poisson_cap(self, nu_max: float) -> "Material":
        if self.poisson_ratio <= nu_max:
            return self
        p = dict(self.params)
        p["poisson_ratio"] = nu_max
        return Material(self.model, p, self.basis, self.reference, self.patient_specific)

    def n_ogden_terms(self) -> int:
        n = 0
        while f"mu{n + 1}_kpa" in self.params:
            n += 1
        return n

    def ogden_terms(self) -> tuple:
        """((mu_p [kPa]), (alpha_p)) of the Ogden terms; neo-Hookean / Mooney-Rivlin map to
        (mu, 2) and (2 c10, 2), (-2 c01, -2) (exact: I2bar = sum lb_i^-2 on the isochoric part)."""
        if self.model == "ogden":
            n = self.n_ogden_terms()
            return (tuple(self.params[f"mu{k}_kpa"] for k in range(1, n + 1)),
                    tuple(self.params[f"alpha{k}"] for k in range(1, n + 1)))
        if self.model == "mooney_rivlin":
            c10, c01 = self.params["c10_kpa"], self.params["c01_kpa"]
            return ((2 * c10, -2 * c01), (2.0, -2.0))
        mu = self.shear_modulus()
        return ((mu,), (2.0,))

    @classmethod
    def ogden(cls, mus, alphas, poisson_ratio: float, basis: str = "LITERATURE", reference: str = "",
              patient_specific: bool = False) -> "Material":
        mus, alphas = list(np.atleast_1d(mus)), list(np.atleast_1d(alphas))
        if len(mus) != len(alphas) or not mus:
            raise ValueError("ogden: mus and alphas must be non-empty and of equal length")
        p = {"poisson_ratio": float(poisson_ratio)}
        for k, (m, a) in enumerate(zip(mus, alphas), 1):
            p[f"mu{k}_kpa"], p[f"alpha{k}"] = float(m), float(a)
        return cls("ogden", p, basis, reference, patient_specific)

    def bulk_modulus(self) -> float:
        mu, lam = self.lame()
        return lam + 2.0 * mu / 3.0

    def shear_modulus(self) -> float:
        if self.model == "ogden":
            n = self.n_ogden_terms()
            return 0.5 * sum(self.params[f"mu{k}_kpa"] * self.params[f"alpha{k}"] for k in range(1, n + 1))
        if self.model == "mooney_rivlin":
            return 2.0 * (self.params["c10_kpa"] + self.params["c01_kpa"])
        E, nu = self.params["young_modulus_kpa"], self.params["poisson_ratio"]
        return E / (2.0 * (1.0 + nu))

    def lame(self) -> tuple[float, float]:
        """(mu, lambda) in kPa."""
        mu = self.shear_modulus()
        nu = self.params["poisson_ratio"]
        return mu, 2.0 * mu * nu / (1.0 - 2.0 * nu)

    def mr_constants(self) -> tuple[float, float, float]:
        """(c10, c01, lambda) of the generalized kernel (linear/NH map to c10 = mu/2, c01 = 0)."""
        mu, lam = self.lame()
        if self.model == "ogden":
            raise ValueError("mr_constants is not defined for the ogden model (use ogden_terms)")
        if self.model == "mooney_rivlin":
            return self.params["c10_kpa"], self.params["c01_kpa"], lam
        return 0.5 * mu, 0.0, lam

    def to_dict(self) -> dict:
        return {
            "model": self.model,
            "params": dict(self.params),
            "basis": self.basis,
            "reference": self.reference,
            "patient_specific": bool(self.patient_specific),
        }


# --------------------------------------------------------------------------------------------------
# Literature defaults
# --------------------------------------------------------------------------------------------------
SOFT_TISSUE_E_KPA = 30.0
SOFT_TISSUE_NU = 0.45
BONE_E_KPA = 1.5e7  # 15 GPa
BONE_NU = 0.30


def literature_soft_tissue(model: str = "neo_hookean") -> Material:
    """Facial soft tissue lumped as ONE homogeneous material (skin+fat+muscle).

    GENERIC LITERATURE-RANGE ASSUMPTION: E = 30 kPa, nu = 0.45, chosen inside the 3-100 kPa range
    used for homogeneous soft-tissue models in published maxillofacial / facial-surgery finite-element
    prediction studies (and in-vivo indentation/suction measurements of facial tissue, which span
    roughly 1 kPa (fat) to a few hundred kPa (skin)). It is NOT patient-specific, NOT measured on this
    patient and NOT validated. nu is kept <= 0.45 because linear P1 tets lock volumetrically as
    nu -> 0.5. For Mooney-Rivlin, c10 = 0.8 mu/2 and c01 = 0.2 mu/2 with mu = E / (2 (1 + nu)) (an assumed split).
    With displacement-driven boundary conditions and one homogeneous soft material, the predicted
    displacement field is (to first order) independent of E and depends on nu and geometry.
    """
    ref = (
        "Generic literature-range assumption (homogeneous facial soft tissue FE studies, E~3-100 kPa, "
        "nu 0.40-0.49); not patient-specific, not validated"
    )
    model = model.value if isinstance(model, MaterialModel) else model
    if model in ("linear", "neo_hookean"):
        return Material(model, {"young_modulus_kpa": SOFT_TISSUE_E_KPA, "poisson_ratio": SOFT_TISSUE_NU}, "LITERATURE", ref)
    if model == "mooney_rivlin":
        mu = SOFT_TISSUE_E_KPA / (2 * (1 + SOFT_TISSUE_NU))
        return Material(
            model, {"c10_kpa": 0.8 * mu / 2, "c01_kpa": 0.2 * mu / 2, "poisson_ratio": SOFT_TISSUE_NU}, "LITERATURE", ref
        )
    return Material(model, {})  # raises NotImplementedError / ValueError for unsupported models


def literature_bone(model: str = "linear") -> Material:
    """Cortical-like bone (E = 15 GPa, nu = 0.30). Generic literature value, not patient-specific,
    not validated. In ``fdt_planning`` all bone nodes are prescribed (rigid), so this value only
    labels the layer; it does not influence the soft-tissue solution."""
    ref = "Generic literature value for cortical bone (~10-20 GPa); not patient-specific, not validated"
    model = model.value if isinstance(model, MaterialModel) else model
    if model in ("linear", "neo_hookean"):
        return Material(model, {"young_modulus_kpa": BONE_E_KPA, "poisson_ratio": BONE_NU}, "LITERATURE", ref)
    raise NotImplementedError(f"bone model {model!r} not available (linear / neo_hookean only)")
