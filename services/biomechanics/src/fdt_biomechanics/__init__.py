"""fdt_biomechanics - static finite-deformation FEM on tetrahedra (numpy in, numpy out).

Nothing here is clinically validated. See each module's docstring for limitations.
"""
from .interpolate import interpolate_displacement, locate_points
from .materials import (
    IMPLEMENTED_MODELS,
    NOT_IMPLEMENTED,
    Material,
    MaterialModel,
    literature_bone,
    literature_soft_tissue,
)
from .mesh import TetMesh, build_tet_mesh_from_labels
from .quality import MeshQualityReport, check_mesh_quality, signed_volumes
from .solver import SolveResult, SolverOptions, solve_static

# Features that are deliberately NOT implemented (never stubbed):
FEATURES = {
    "linear_elasticity": True,
    "neo_hookean": True,
    "mooney_rivlin": True,
    "ogden": "NOT_IMPLEMENTED",
    "viscoelastic": "NOT_IMPLEMENTED",
    "poroelastic": "NOT_IMPLEMENTED",
    "self_contact_detection": "NOT_IMPLEMENTED",
    "contact_resolution": "NOT_IMPLEMENTED",
    "mixed_formulation_incompressible": "NOT_IMPLEMENTED",
}

__version__ = "0.1.0"
