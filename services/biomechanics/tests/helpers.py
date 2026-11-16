import numpy as np
from fdt_biomechanics import build_tet_mesh_from_labels


def box_mesh(n=(4, 4, 4), size=(1.0, 1.0, 1.0)):
    """Box [0,size] meshed with n=(nx,ny,nz) cells (cell edge = size/n)."""
    nx, ny, nz = n
    sp = (size[0] / nx, size[1] / ny, size[2] / nz)
    lab = np.ones((nz, ny, nx), dtype=np.uint8)
    # voxel centres at 0.5*spacing so that the box starts at 0
    origin = (0.5 * sp[0], 0.5 * sp[1], 0.5 * sp[2])
    return build_tet_mesh_from_labels(lab, sp, origin, np.eye(3), [1], min(sp))


def face_nodes(mesh, axis, value, tol=1e-9):
    return np.flatnonzero(np.abs(mesh.nodes[:, axis] - value) < tol)
