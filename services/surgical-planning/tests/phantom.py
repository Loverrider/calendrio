"""Synthetic phantom: soft-tissue ellipsoid containing a bone block with a protruding chin.
LPS: anterior = -y, superior = +z. 1 mm isotropic voxels, grid 96^3, origin (-32,-32,-32)."""
import numpy as np
from fdt_planning import VolumeGeometry

BONE, SOFT = 2, 1


AXES = (32.0, 44.0, 36.0)  # ellipsoid semi-axes (x, y, z) mm


def make_phantom(n=96, spacing=1.0):
    origin = np.array([-n / 2] * 3, float) * spacing
    g = np.arange(n) * spacing
    z, y, x = np.meshgrid(origin[2] + g, origin[1] + g, origin[0] + g, indexing="ij")
    lab = np.zeros((n, n, n), np.uint8)
    ell = (x / AXES[0]) ** 2 + (y / AXES[1]) ** 2 + (z / AXES[2]) ** 2 <= 1
    lab[ell] = SOFT
    block = (np.abs(x) <= 8) & (np.abs(y) <= 6) & (z >= -12) & (z <= 4)
    chin = (np.abs(x) <= 8) & (y >= -14) & (y <= -6) & (z >= -12) & (z <= -2)
    lab[(block | chin) & ell] = BONE
    geo = VolumeGeometry((spacing,) * 3, tuple(origin), np.eye(3))
    return lab, geo
