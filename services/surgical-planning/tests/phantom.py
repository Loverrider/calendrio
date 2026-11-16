"""Synthetic phantom: a soft-tissue ellipsoid ("face") around a bone block with a protruding chin.

LPS: anterior = -y, superior = +z. 1 mm isotropic voxels, grid 104^3, origin (-52,-52,-52).
Bone = block x[-18,18] y[-22,22] z[-8,18] plus a chin x[-8,8] y[-32,-14] z[-26,-6]
(chin front face at y=-32). Soft ellipsoid semi-axes (34, 48, 40) mm.
"""
import numpy as np
from fdt_planning import VolumeGeometry

BONE, SOFT = 2, 1
AXES = np.array([34.0, 48.0, 40.0])


def make_phantom(n=104, spacing=1.0):
    origin = np.array([-n / 2] * 3, float) * spacing
    g = np.arange(n) * spacing
    z, y, x = np.meshgrid(origin[2] + g, origin[1] + g, origin[0] + g, indexing="ij")
    lab = np.zeros((n, n, n), np.uint8)
    ell = (x / AXES[0]) ** 2 + (y / AXES[1]) ** 2 + (z / AXES[2]) ** 2 <= 1
    lab[ell] = SOFT
    block = (np.abs(x) <= 18) & (np.abs(y) <= 22) & (z >= -8) & (z <= 18)
    chin = (np.abs(x) <= 8) & (y >= -32) & (y <= -14) & (z >= -26) & (z <= -6)
    lab[(block | chin) & ell] = BONE
    geo = VolumeGeometry((spacing,) * 3, tuple(origin), np.eye(3))
    return lab, geo


def skin_point(direction):
    """Point on the soft ellipsoid surface along a direction from the origin."""
    d = np.asarray(direction, float)
    return d / np.sqrt(((d / AXES) ** 2).sum())
