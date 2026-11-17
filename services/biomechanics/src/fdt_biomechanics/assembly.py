"""Sparse assembly with a pre-computed sparsity pattern (built once per mesh / constraint set).

The pattern is built at the *node* level (``ndn`` unknowns per node: 3 displacements, optionally + pressure)
from the element connectivity, expanded to the dof level, and the free-free sub-pattern is extracted once.
Every later assembly is: ``bincount`` of the element matrices into the full-pattern data vector (index map
reused, no sorting, chunked so temporary memory stays bounded) followed by one gather ``data[sel]``.
"""
from __future__ import annotations

import numpy as np
import scipy.sparse as sp


class PatternAssembler:
    def __init__(self, tets: np.ndarray, n_nodes: int, ndn: int, free_mask: np.ndarray):
        """``tets`` (K,4) node ids, ``free_mask`` (n_nodes*ndn,) bool (True = unknown)."""
        self.tets = np.asarray(tets)
        K = len(self.tets)
        self.K, self.N, self.ndn = K, n_nodes, ndn
        nd = ndn
        self.nd_el = 4 * nd
        # element dofs (a-major, component-minor)
        self.dofs = (nd * self.tets[:, :, None] + np.arange(nd)[None, None, :]).reshape(K, 4 * nd)
        # node-level pattern
        rows = np.repeat(self.tets, 4, axis=1).ravel()
        cols = np.tile(self.tets, (1, 4)).ravel()
        G = sp.coo_matrix((np.ones(len(rows), dtype=np.int8), (rows, cols)), shape=(n_nodes, n_nodes)).tocsr()
        G.sum_duplicates()
        G.sort_indices()
        self.nptr = G.indptr.astype(np.int64)
        deg = np.diff(self.nptr)
        self.deg = deg
        rowid = np.repeat(np.arange(n_nodes), deg)
        nodekey = rowid.astype(np.int64) * n_nodes + G.indices
        # slot of every element node pair (K,4,4) in the node pattern
        key = (self.tets[:, :, None].astype(np.int64) * n_nodes + self.tets[:, None, :]).ravel()
        self.slot = np.searchsorted(nodekey, key).astype(np.int32).reshape(K, 4, 4)
        del key, nodekey, rowid
        # full dof pattern via kron; position of (node slot s of row-node a, comp i, comp k):
        #   nd^2 * nptr[a] + i * nd * deg[a] + nd * (s - nptr[a]) + k
        st = sp.kron(G, np.ones((nd, nd), dtype=np.int8), format="csr")
        st.sort_indices()
        self.nnz_full = st.nnz
        idx = sp.csr_matrix((np.arange(1, st.nnz + 1, dtype=np.int64), st.indices, st.indptr), shape=st.shape)
        free = np.flatnonzero(free_mask)
        sub = idx[free][:, free].tocsr()
        sub.sort_indices()
        self.sel = (sub.data - 1).astype(np.int64)
        self.ff_indices = sub.indices.astype(np.int32)
        self.ff_indptr = sub.indptr.astype(np.int32)
        self.nf = len(free)
        self.free = free
        self.free_index = -np.ones(n_nodes * nd, dtype=np.int64)
        self.free_index[free] = np.arange(len(free))
        self._tmp_offsets = np.arange(nd)

    # ---------------------------------------------------------------------------------------------
    def new_data(self) -> np.ndarray:
        return np.zeros(self.nnz_full)

    def add(self, data: np.ndarray, e0: int, e1: int, Ke: np.ndarray) -> None:
        """Accumulate element matrices ``Ke`` ((e1-e0), 4*ndn, 4*ndn) into ``data``."""
        nd = self.ndn
        ta = self.tets[e0:e1]  # (c,4)
        sl = self.slot[e0:e1].astype(np.int64)  # (c,4,4)
        base_a = self.nptr[ta]  # (c,4)
        q = sl - base_a[:, :, None]  # position within the row-node's neighbour list
        dga = self.deg[ta]  # (c,4)
        i = np.arange(nd)
        # pos[c,a,i,b,k]
        pos = (
            (nd * nd * base_a)[:, :, None, None, None]
            + (i[None, None, :, None, None] * nd * dga[:, :, None, None, None])
            + (nd * q)[:, :, None, :, None]
            + i[None, None, None, None, :]
        )
        pos = pos.ravel()
        lo, hi = int(pos.min()), int(pos.max()) + 1  # element blocks are spatially coherent: touch only the slab
        data[lo:hi] += np.bincount(pos - lo, weights=Ke.ravel(), minlength=hi - lo)

    def finish(self, data: np.ndarray) -> sp.csr_matrix:
        return sp.csr_matrix((data[self.sel], self.ff_indices, self.ff_indptr), shape=(self.nf, self.nf))

    def force(self, fe: np.ndarray, ndof_total: int) -> np.ndarray:
        return np.bincount(self.dofs.ravel(), weights=fe.ravel(), minlength=ndof_total)
