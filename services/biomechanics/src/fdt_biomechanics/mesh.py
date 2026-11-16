"""Voxel-conforming tetrahedral mesh generation from label volumes.

LIMITATION (stated plainly): the mesh produced here is a *voxel-conforming (staircase)* mesh.
Material boundaries and the outer surface follow the faces of the coarse resampling grid
(cell size ~ ``target_edge_mm``), not the smooth anatomical surface. Geometric error of the
boundary is therefore up to about half a cell diagonal. It is conforming (shared faces match),
positively oriented, and 6 tets per hexahedral cell (Kuhn/Freudenthal split with a single
consistent diagonal direction, which is conforming across cells).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from scipy import ndimage

from .quality import signed_volumes

# Kuhn / Freudenthal split of the unit cube. Corner id = dx + 2*dy + 4*dz.
_KUHN_PERMS = [(0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0)]


def _kuhn_tets() -> np.ndarray:
    tets = []
    for p in _KUHN_PERMS:
        c = np.zeros(3, dtype=int)
        path = [0]
        for ax in p:
            c = c.copy()
            c[ax] = 1
            path.append(int(c[0] + 2 * c[1] + 4 * c[2]))
        tets.append(path)
    return np.array(tets, dtype=int)  # (6,4), each from corner 0 to corner 7


_KUHN = _kuhn_tets()


@dataclass
class TetMesh:
    """Tetrahedral mesh in canonical LPS millimetres.

    nodes (N,3), tets (K,4) positively oriented, cell_label (K,) label of each tet.
    ``info`` carries generation statistics (cell size, dropped cells, ...).
    """

    nodes: np.ndarray
    tets: np.ndarray
    cell_label: np.ndarray
    info: dict = field(default_factory=dict)

    # ---- basic stats -------------------------------------------------------------------------
    @property
    def n_nodes(self) -> int:
        return len(self.nodes)

    @property
    def n_tets(self) -> int:
        return len(self.tets)

    def volumes(self) -> np.ndarray:
        return signed_volumes(self.nodes, self.tets)

    def edge_length_stats(self) -> dict:
        x = self.nodes[self.tets]
        pairs = [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)]
        el = np.stack([np.linalg.norm(x[:, a] - x[:, b], axis=1) for a, b in pairs], axis=1)
        return {"min": float(el.min()), "mean": float(el.mean()), "max": float(el.max())}

    @property
    def mean_edge_mm(self) -> float:
        return self.edge_length_stats()["mean"]

    # ---- topology ----------------------------------------------------------------------------
    def _all_faces(self):
        t = self.tets
        # faces opposite to vertex i, ordered so that the normal points outward for positive tets
        f = np.concatenate([t[:, [1, 2, 3]], t[:, [0, 3, 2]], t[:, [0, 1, 3]], t[:, [0, 2, 1]]], axis=0)
        owner = np.tile(np.arange(len(t)), 4)
        return f, owner

    def face_counts(self):
        """Return (unique sorted faces (F,3), count per face (F,))."""
        f, _ = self._all_faces()
        fs = np.sort(f, axis=1)
        uniq, counts = np.unique(fs, axis=0, return_counts=True)
        return uniq, counts

    def boundary_faces(self) -> np.ndarray:
        """Triangles (F,3) belonging to exactly one tet, with outward-pointing orientation."""
        f, _ = self._all_faces()
        fs = np.sort(f, axis=1)
        _, inv, counts = np.unique(fs, axis=0, return_inverse=True, return_counts=True)
        inv = inv.reshape(-1)
        return f[counts[inv] == 1]

    def boundary_nodes(self) -> np.ndarray:
        return np.unique(self.boundary_faces())

    def nodes_of_label(self, label: int) -> np.ndarray:
        """Sorted indices of nodes that belong to at least one tet with the given label."""
        return np.unique(self.tets[self.cell_label == label])

    def interface_nodes(self, label_a: int, label_b: int) -> np.ndarray:
        """Nodes shared by tets of both labels (the material interface)."""
        return np.intersect1d(self.nodes_of_label(label_a), self.nodes_of_label(label_b))

    def volume_by_label(self, nodes: Optional[np.ndarray] = None) -> dict:
        v = signed_volumes(self.nodes if nodes is None else nodes, self.tets)
        return {int(l): float(v[self.cell_label == l].sum()) for l in np.unique(self.cell_label)}

    def stats(self) -> dict:
        return {
            "n_nodes": int(self.n_nodes),
            "n_tets": int(self.n_tets),
            "labels": {int(l): int((self.cell_label == l).sum()) for l in np.unique(self.cell_label)},
            "edge_mm": self.edge_length_stats(),
            "volume_mm3": float(self.volumes().sum()),
            **{k: v for k, v in self.info.items() if isinstance(v, (int, float, str, bool, list, tuple, dict))},
        }


def _block_edges(n: int, spacing: float, target: float) -> np.ndarray:
    """Integer voxel boundaries (0..n) of coarse cells with physical size ~ target."""
    nc = max(1, int(round(n * spacing / target)))
    nc = min(nc, n)
    return np.unique(np.round(np.linspace(0, n, nc + 1)).astype(int))


def build_tet_mesh_from_labels(
    labels_zyx: np.ndarray,
    spacing,
    origin,
    direction,
    label_ids,
    target_edge_mm: float,
) -> TetMesh:
    """Build a voxel-conforming (staircase) tetrahedral mesh of the given labels.

    The label volume (indexed [z,y,x]) is resampled by majority vote onto a coarse regular grid whose
    cells are ~``target_edge_mm`` (block boundaries are integer voxel boundaries, so the coarse grid
    exactly tiles the volume). Cells whose majority label is in ``label_ids`` are kept (largest
    face-connected component only; the number of dropped cells is in ``mesh.info['n_dropped_cells']``)
    and each is split into 6 Kuhn tets. Node coordinates are mapped to LPS mm as
    ``origin + direction @ (spacing * index)`` where ``index`` is the continuous voxel index of the
    cell corner (voxel centres at integer indices, so cell faces lie at half-integers).
    """
    lab = np.asarray(labels_zyx)
    if lab.ndim != 3:
        raise ValueError("labels_zyx must be 3-D")
    spacing = np.asarray(spacing, dtype=float).reshape(3)  # (x,y,z)
    origin = np.asarray(origin, dtype=float).reshape(3)
    direction = np.asarray(direction, dtype=float).reshape(3, 3)
    label_ids = [int(l) for l in np.atleast_1d(label_ids)]
    if target_edge_mm <= 0:
        raise ValueError("target_edge_mm must be > 0")
    nz, ny, nx = lab.shape
    ez = _block_edges(nz, spacing[2], target_edge_mm)
    ey = _block_edges(ny, spacing[1], target_edge_mm)
    ex = _block_edges(nx, spacing[0], target_edge_mm)
    cz, cy, cx = len(ez) - 1, len(ey) - 1, len(ex) - 1

    present = np.unique(lab)
    counts = []
    for l in present:
        m = (lab == l).astype(np.int32)
        m = np.add.reduceat(m, ez[:-1], axis=0)
        m = np.add.reduceat(m, ey[:-1], axis=1)
        m = np.add.reduceat(m, ex[:-1], axis=2)
        counts.append(m)
    counts = np.stack(counts, axis=0)
    coarse = present[np.argmax(counts, axis=0)]  # majority label per coarse cell (ties -> lowest label)
    keep = np.isin(coarse, label_ids)
    if not keep.any():
        raise ValueError(f"no cell has a majority label in {label_ids}; labels present: {present.tolist()}")

    comp, ncomp = ndimage_label(keep)
    n_dropped = 0
    if ncomp > 1:
        sizes = np.bincount(comp.ravel())[1:]
        big = 1 + int(np.argmax(sizes))
        n_dropped = int(keep.sum() - sizes.max())
        keep = comp == big

    # node grid
    nid = -np.ones((cz + 1, cy + 1, cx + 1), dtype=np.int64)
    kz, ky, kx = np.nonzero(keep)
    corner_ids = []
    for c in range(8):
        dx, dy, dz = c & 1, (c >> 1) & 1, (c >> 2) & 1
        corner_ids.append((kz + dz, ky + dy, kx + dx))
    for ci in corner_ids:
        nid[ci] = 0
    used = np.argwhere(nid >= 0)
    nid[nid >= 0] = np.arange(len(used))
    cell_nodes = np.stack([nid[ci] for ci in corner_ids], axis=1)  # (C,8)

    idx_xyz = np.stack(
        [ex[used[:, 2]] - 0.5, ey[used[:, 1]] - 0.5, ez[used[:, 0]] - 0.5], axis=1
    )
    nodes = origin[None, :] + (idx_xyz * spacing[None, :]) @ direction.T

    tets = cell_nodes[:, _KUHN].reshape(-1, 4)  # (C*6,4)
    cell_label = np.repeat(coarse[keep], 6)
    # enforce positive orientation in physical space
    vol = signed_volumes(nodes, tets)
    neg = vol < 0
    tets[neg] = tets[neg][:, [0, 2, 1, 3]]
    info = {
        "grid_cells_zyx": [int(cz), int(cy), int(cx)],
        "cell_size_mm_xyz": [float(np.mean(np.diff(ex)) * spacing[0]), float(np.mean(np.diff(ey)) * spacing[1]),
                             float(np.mean(np.diff(ez)) * spacing[2])],
        "target_edge_mm": float(target_edge_mm),
        "n_cells": int(keep.sum()),
        "n_dropped_cells": n_dropped,
        "n_components_found": int(ncomp),
        "mesh_type": "voxel-conforming staircase (6-tet Kuhn split)",
    }
    return TetMesh(nodes=nodes, tets=tets, cell_label=cell_label, info=info)


def ndimage_label(mask):
    return ndimage.label(mask)  # default structure: 6-connectivity (face neighbours)
