"""fdt_planning - surgical procedure models on top of fdt_biomechanics.

Only genioplasty is implemented; other families are registered with ``implemented=False``.
Nothing here is clinically validated.
"""
from .ensemble import EnsembleResult, run_material_ensemble
from .genioplasty import (
    DEFAULT_DOMAIN_MARGIN_MM, DefaultPlan, compute_domain_crop, estimate_free_dofs, GenioplastyPlan, GenioplastyProcedure, GenioplastyProblem, ProcedureResult,
    default_genioplasty_plan, default_materials, prepare_genioplasty, simulate_genioplasty, solve_prepared,
)
from .procedures import (
    DATA_STATUS, NOT_VALIDATED_WARNING, Procedure, VolumeGeometry, as_geometry, get_procedure, list_procedures,
    register_procedure,
)

__version__ = "0.1.0"
