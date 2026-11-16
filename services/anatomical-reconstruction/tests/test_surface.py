import numpy as np
import pytest
import trimesh

from fdt_ingestion.synthetic import Geometry, rotation_direction
from fdt_reconstruction import extract_surface, signed_volume, tet_boundary
from fdt_ingestion.synthetic import make_tet_cube

from recon_helpers import sphere_mask

R = 20.0

CASES = {
    "isotropic": Geometry((1.0, 1.0, 1.0), (-30.3, -29.1, -31.7), np.eye(3)),
    "anisotropic": Geometry((0.7, 0.9, 2.0), (-31.0, -28.0, -33.0), np.eye(3)),
    "rotated": Geometry((1.0, 1.0, 1.0), (-35.0, -20.0, -28.0), rotation_direction(30, 15, -20)),
    "rotated_anisotropic": Geometry((0.8, 1.1, 2.2), (-30.0, -25.0, -30.0), rotation_direction(-25, 10, 35)),
}


@pytest.mark.parametrize("name", list(CASES))
def test_sphere_accuracy(name):
    geom = CASES[name]
    shape = (60, 70, 80)
    # world centre of the sphere: a point well inside the grid
    center = geom.index_to_world(np.array([38.3, 33.9, 27.4]))
    mask = sphere_mask(shape, geom, center, R)
    assert mask.sum() > 1000
    v, f = extract_surface(mask, geom.spacing, geom.origin, geom.direction)
    vox = float(np.mean(geom.spacing))
    radii = np.linalg.norm(v - center, axis=1)
    assert abs(radii.mean() - R) < 0.5 * vox, (radii.mean(), vox)
    m = trimesh.Trimesh(v, f, process=False)
    assert m.is_watertight
    assert np.linalg.norm(m.center_mass - center) < 0.25 * vox, np.linalg.norm(m.center_mass - center)
    vol_true = 4 / 3 * np.pi * R**3
    assert abs(m.volume - vol_true) / vol_true < 0.03
    # outward winding: positive signed volume, face normals point away from the centre
    assert signed_volume(v, f) > 0
    fn = m.face_normals
    out = np.einsum("ij,ij->i", fn, m.triangles_center - center)
    assert (out > 0).mean() > 0.99


def test_left_handed_direction_still_outward():
    geom = Geometry((1.0, 1.0, 1.0), (-30.0, -30.0, -30.0), np.diag([-1.0, 1.0, 1.0]))
    shape = (60, 60, 60)
    center = geom.index_to_world(np.array([30.0, 30.0, 30.0]))
    mask = sphere_mask(shape, geom, center, 15.0)
    v, f = extract_surface(mask, geom.spacing, geom.origin, geom.direction)
    assert signed_volume(v, f) > 0
    assert np.linalg.norm(trimesh.Trimesh(v, f, process=False).center_mass - center) < 0.25


def test_structure_touching_border_is_closed():
    geom = Geometry((1.0, 1.0, 1.0), (0, 0, 0), np.eye(3))
    mask = np.zeros((20, 20, 20), bool)
    mask[:, 5:15, 5:15] = True  # touches z borders
    v, f = extract_surface(mask, geom.spacing, geom.origin, geom.direction)
    assert trimesh.Trimesh(v, f, process=False).is_watertight


def test_empty_mask():
    v, f = extract_surface(np.zeros((5, 5, 5), bool), (1, 1, 1), (0, 0, 0), np.eye(3))
    assert len(v) == 0 and len(f) == 0


def test_tet_boundary_outward():
    nodes, tets = make_tet_cube(10.0, 3)
    v, f = tet_boundary(nodes, tets)
    m = trimesh.Trimesh(v, f, process=False)
    assert m.is_watertight and m.volume == pytest.approx(1000.0, rel=1e-9)
