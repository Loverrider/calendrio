"""Monte-Carlo material-parameter ensemble around a genioplasty simulation."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from fdt_biomechanics import Material, SolverOptions, literature_bone, literature_soft_tissue
from fdt_biomechanics.materials import SOFT_TISSUE_E_KPA, SOFT_TISSUE_NU

from .genioplasty import DEFAULT_DOMAIN_MARGIN_MM, GenioplastyPlan, prepare_genioplasty, solve_prepared

DEFAULT_E_CV = 0.5  # coefficient of variation of the log-normal Young's modulus
DEFAULT_NU_RANGE = (0.35, 0.45)  # uniform; upper bound = solver Poisson cap (P1 volumetric locking)


@dataclass
class EnsembleResult:
    n_samples: int
    seed: int
    model: str
    mean_displacement: np.ndarray  # (P,3), over converged samples
    std_magnitude: np.ndarray  # (P,) std of |u|
    p5_magnitude: np.ndarray
    p95_magnitude: np.ndarray
    converged: np.ndarray  # (n,) bool
    sampled_params: list
    inside_mask: np.ndarray
    e_cv: float
    nu_range: tuple
    warnings: list = field(default_factory=list)

    @property
    def n_converged(self) -> int:
        return int(self.converged.sum())

    @property
    def max_std_mm(self) -> float:
        return float(self.std_magnitude.max()) if len(self.std_magnitude) else 0.0

    def to_dict(self) -> dict:
        return {
            "n_samples": self.n_samples, "n_converged": self.n_converged, "seed": self.seed, "model": self.model,
            "max_std_mm": self.max_std_mm, "e_cv": self.e_cv, "nu_range": list(self.nu_range),
            "sampled_params": self.sampled_params, "warnings": list(self.warnings),
        }


def run_material_ensemble(
    labels_zyx, geometry, bone_label, soft_label, plan: GenioplastyPlan, surface_points, n_samples: int = 20,
    seed: int = 0, model: str = "neo_hookean", options: SolverOptions | None = None, target_edge_mm: float = 4.0,
    e_median_kpa: float = SOFT_TISSUE_E_KPA, e_cv: float = DEFAULT_E_CV, nu_range=DEFAULT_NU_RANGE,
    domain_margin_mm=DEFAULT_DOMAIN_MARGIN_MM, problem=None, progress=None,
) -> EnsembleResult:
    """Sample the soft-tissue material and re-solve on one shared mesh (sequentially).

    * E ~ log-normal with median ``e_median_kpa`` and coefficient of variation ``e_cv`` (default 0.5).
    * nu ~ uniform ``nu_range`` (default 0.35-0.45).
    IMPORTANT: with displacement-driven (bone-prescribed) boundary conditions and ONE homogeneous soft
    material, E scales stress only; the displacement is (to first order, exactly for the linear model)
    independent of E. The ensemble spread is therefore driven by nu (and, for the nonlinear model, weakly
    by nothing else). This is a limitation of the model, not a guarantee of low uncertainty: geometry, the
    bonded-tissue assumption, mesh and structural heterogeneity are NOT sampled.

    ``domain_margin_mm`` is forwarded to :func:`prepare_genioplasty` (computational-domain crop). ``problem`` may be
    an already prepared problem (then ``domain_margin_mm`` is ignored and no new mesh is built). ``progress`` is
    called as ``progress(i, n_samples)`` before each sample; an exception raised there aborts the ensemble
    (used for cooperative cancellation).
    """
    if n_samples < 1:
        raise ValueError("n_samples must be >= 1")
    rng = np.random.default_rng(seed)
    sigma = np.sqrt(np.log(1.0 + e_cv**2))
    E = rng.lognormal(mean=np.log(e_median_kpa), sigma=sigma, size=n_samples)
    nu = rng.uniform(nu_range[0], nu_range[1], size=n_samples)
    if problem is None:
        problem = prepare_genioplasty(labels_zyx, geometry, bone_label, soft_label, plan, target_edge_mm,
                                      domain_margin_mm)
    pts = np.asarray(surface_points, float).reshape(-1, 3)
    mags, disps, conv, params = [], [], np.zeros(n_samples, bool), []
    inside = None
    for i in range(n_samples):
        if progress is not None:
            progress(i, n_samples)
        if model == "mooney_rivlin":
            mu = E[i] / (2 * (1 + nu[i]))
            soft = Material(model, {"c10_kpa": 0.8 * mu / 2, "c01_kpa": 0.2 * mu / 2, "poisson_ratio": nu[i]}, "LITERATURE",
                            "Monte-Carlo sample around generic literature values; not validated")
        else:
            soft = Material(model, {"young_modulus_kpa": E[i], "poisson_ratio": nu[i]}, "LITERATURE",
                            "Monte-Carlo sample around generic literature values; not validated")
        r = solve_prepared(problem, {"bone": literature_bone(), "soft": soft}, options, pts)
        conv[i] = r.valid
        params.append({"young_modulus_kpa": float(E[i]), "poisson_ratio": float(nu[i]), "converged": bool(r.valid)})
        if inside is None:
            inside = r.inside_mask
        if r.valid:
            disps.append(r.displacement_at_points)
            mags.append(np.linalg.norm(r.displacement_at_points, axis=1))
    warns = ["Not clinically validated: ensemble spread covers material parameters only (E log-normal, nu uniform)."]
    if not conv.all():
        warns.append(f"{int((~conv).sum())} of {n_samples} samples did not converge/valid and are excluded")
    if not disps:
        raise RuntimeError("no ensemble sample converged")
    D = np.stack(disps)
    M = np.stack(mags)
    return EnsembleResult(
        n_samples=n_samples, seed=seed, model=model, mean_displacement=D.mean(axis=0), std_magnitude=M.std(axis=0),
        p5_magnitude=np.percentile(M, 5, axis=0), p95_magnitude=np.percentile(M, 95, axis=0), converged=conv,
        sampled_params=params, inside_mask=inside, e_cv=e_cv, nu_range=tuple(nu_range), warnings=warns,
    )
