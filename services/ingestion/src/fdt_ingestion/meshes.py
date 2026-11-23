"""Surface / tet meshes via trimesh (GLB/glTF/OBJ/PLY/STL) and meshio (VTK/VTU/VTP/MSH)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np

from .context import Ctx, Item, json_safe
from .sniff import sha256_file
from .loaded import LoadedMesh
from .synthetic_detect import truthy
from .volumes import _parse_error

_FMT = {"glb": "GLTF", "gltf": "GLTF", "obj": "OBJ", "ply": "PLY", "stl": "STL", "vtk": "VTK", "vtu": "VTK",
        "vtp": "VTK", "msh": "MSH"}
_SCALE = {"mm": 1.0, "cm": 10.0, "m": 1000.0}


def _load_trimesh(path: Path, fmt_key: str) -> list[tuple[str, np.ndarray, np.ndarray, dict]]:
    import trimesh

    ft = {"glb": "glb", "gltf": "gltf", "obj": "obj", "ply": "ply", "stl": "stl"}[fmt_key]
    obj = trimesh.load(str(path), file_type=ft, process=False)
    out = []
    if isinstance(obj, trimesh.Scene):
        for node in obj.graph.nodes_geometry:
            T, gname = obj.graph[node]
            g = obj.geometry[gname]
            if not isinstance(g, trimesh.Trimesh):
                continue
            v = np.asarray(g.vertices, dtype=np.float64)
            v = trimesh.transformations.transform_points(v, T)
            out.append((str(node), v, np.asarray(g.faces, dtype=np.int64), {}))
    elif isinstance(obj, trimesh.Trimesh):
        v = np.asarray(obj.vertices, dtype=np.float64)
        f = np.asarray(obj.faces, dtype=np.int64)
        if fmt_key == "stl" and len(v):  # triangle soup: merge identical vertices (lossless)
            import trimesh.grouping as grp

            uniq, inv = np.unique(np.round(v, 9), axis=0, return_inverse=True)
            first = np.zeros(len(uniq), dtype=np.int64)
            first[inv[::-1].ravel()] = np.arange(len(v))[::-1]
            v = v[first]
            f = inv.ravel()[f]
        pdata = {}
        try:
            for k, a in (obj.vertex_attributes or {}).items():
                pdata[k] = np.asarray(a)
        except Exception:
            pass
        out.append(("", v, f, pdata))
    else:
        raise ValueError(f"unsupported trimesh object {type(obj).__name__}")
    return out


def _load_meshio(path: Path, fmt_key: str):
    import meshio

    if fmt_key == "vtp":
        from .vtp import read_vtp

        return read_vtp(path)

    ftype = {"vtk": "vtk", "vtu": "vtu", "vtp": "vtu", "msh": "gmsh"}[fmt_key]
    m = meshio.read(str(path), file_format=ftype)
    tris, tets = [], []
    tri_idx, tet_idx = [], []
    skipped = set()
    for bi, cb in enumerate(m.cells):
        if cb.type == "triangle":
            tris.append(np.asarray(cb.data, dtype=np.int64))
            tri_idx.append(bi)
        elif cb.type == "tetra":
            tets.append(np.asarray(cb.data, dtype=np.int64))
            tet_idx.append(bi)
        else:
            skipped.add(cb.type)
    faces = np.concatenate(tris) if tris else None
    cells = np.concatenate(tets) if tets else None
    cdata: dict = {}
    for name, blocks in (m.cell_data or {}).items():
        for label, idx in (("triangle", tri_idx), ("tetra", tet_idx)):
            if idx:
                try:
                    cdata.setdefault(label, {})[name] = np.concatenate([np.asarray(blocks[i]) for i in idx])
                except Exception:
                    pass
    pdata = {k: np.asarray(v) for k, v in (m.point_data or {}).items()}
    return np.asarray(m.points, dtype=np.float64)[:, :3], faces, cells, pdata, cdata, skipped


def ingest_mesh_file(ctx: Ctx, item: Item, fmt_key: str) -> None:
    path = item.path
    sha = sha256_file(path)
    size = path.stat().st_size
    fmt = _FMT[fmt_key]
    try:
        if fmt_key in ("glb", "gltf", "obj", "ply", "stl"):
            geoms = _load_trimesh(path, fmt_key)
            parts = [(n, v, f, None, pd, {}, set()) for n, v, f, pd in geoms]
        else:
            v, f, t, pd, cd, skipped = _load_meshio(path, fmt_key)
            parts = [("", v, f, t, pd, cd, skipped)]
    except Exception as e:
        _parse_error(ctx, item, fmt, sha, size, e)
        return
    if not parts:
        rec = ctx.add_source(filename=item.display, format=fmt, sha256=sha, size_bytes=size, kind="METADATA",
                             warnings=["no triangle geometry found"])
        ctx.issue("ERROR", "EMPTY_GEOMETRY", f"{item.base}: no mesh geometry found", rec.id)
        return
    multi = len(parts) > 1
    for name, verts, faces, tets, pdata, cdata, skipped in parts:
        _register_mesh(ctx, item, fmt, sha, size, name, multi, verts, faces, tets, pdata, cdata, skipped)


def _register_mesh(ctx, item, fmt, sha, size, name, multi, verts, faces, tets, pdata, cdata, skipped):
    disp = f"{item.display}#{name}" if (multi and name) else item.display
    entry = ctx.sidecar_lookup("files", item.display, geom=name or None) or {}
    frame = str(entry.get("frame", "")).upper() or None
    unit = str(entry.get("unit", "")).lower() or None
    warnings: list[str] = []
    pending: list[tuple[str, str, str]] = []
    if frame not in (None, "LPS", "RAS"):
        pending.append(("WARNING", "SIDECAR_INVALID", f"unknown frame '{frame}' in sidecar ignored"))
        frame = None
    if unit not in (None, "mm", "m", "cm"):
        pending.append(("WARNING", "SIDECAR_INVALID", f"unknown unit '{unit}' in sidecar ignored"))
        unit = None
    kind = "SURFACE_MESH"
    fatal = None
    verts = np.asarray(verts, dtype=np.float64).reshape(-1, 3) if verts is not None and np.size(verts) else np.zeros((0, 3))
    has_tet = tets is not None and len(tets) > 0
    has_face = faces is not None and len(faces) > 0
    if has_tet:
        kind = "TET_MESH"
    if len(verts) == 0 or not (has_face or has_tet):
        fatal = ("EMPTY_GEOMETRY", "mesh has no vertices or no faces/cells")
    elif not np.all(np.isfinite(verts)):
        fatal = ("NONFINITE_COORDINATES", "mesh contains NaN/Inf coordinates")
    else:
        nv = len(verts)
        for arr, label in ((faces if has_face else None, "face"), (tets if has_tet else None, "tet")):
            if arr is not None and (arr.min() < 0 or arr.max() >= nv):
                fatal = ("INDEX_OUT_OF_RANGE", f"{label} indices reference vertices outside [0,{nv})")
    meta: dict = {}
    if fatal is None:
        degenerate = 0
        if has_face:
            f = faces
            rep = (f[:, 0] == f[:, 1]) | (f[:, 1] == f[:, 2]) | (f[:, 0] == f[:, 2])
            a = verts[f[:, 1]] - verts[f[:, 0]]
            b = verts[f[:, 2]] - verts[f[:, 0]]
            area2 = np.linalg.norm(np.cross(a, b), axis=1)
            degenerate = int(np.count_nonzero(rep | (area2 < 1e-12)))
        if unit in ("m", "cm"):
            scale = _SCALE[unit]
            verts = verts * scale
            meta["unit_converted_from"] = unit
            meta["scale_to_mm"] = scale
        else:
            scale = 1.0
        ext = verts.max(0) - verts.min(0)
        meta.update({"n_vertices": int(len(verts)), "n_faces": int(len(faces)) if has_face else 0,
                     "n_tets": int(len(tets)) if has_tet else 0, "degenerate_faces": degenerate,
                     "bbox_min": verts.min(0).tolist(), "bbox_max": verts.max(0).tolist(),
                     "point_data_keys": sorted(pdata), "cell_data_keys": {k: sorted(v) for k, v in cdata.items()}})
        if skipped:
            pending.append(("WARNING", "UNSUPPORTED_CELL_TYPES", f"cell types ignored: {sorted(skipped)}"))
        if degenerate:
            pending.append(("WARNING", "DEGENERATE_FACES", f"{degenerate} degenerate face(s)"))
        if unit is None:
            emax = float(ext.max())
            if 0.1 <= emax <= 0.4:
                pending.append(("WARNING", "MESH_UNIT_SUSPECT",
                                f"largest bbox extent is {emax:.3g}: looks like metres, but coordinates were NOT rescaled"))
            elif 10 <= emax <= 40:
                pending.append(("WARNING", "MESH_UNIT_SUSPECT",
                                f"largest bbox extent is {emax:.3g}: looks like centimetres, but coordinates were NOT rescaled"))
            pending.append(("WARNING", "MESH_UNIT_ASSUMED", "unit not declared; assuming millimetres"))
        if frame is None:
            pending.append(("WARNING", "MESH_FRAME_ASSUMED", "frame not declared; assuming LPS"))
    meta["sidecar"] = json_safe(entry) if entry else None
    rec = ctx.add_source(filename=disp, format=fmt, sha256=sha, size_bytes=size,
                         kind=kind if fatal is None else "METADATA", metadata=json_safe(meta),
                         frame_declared=frame, unit_declared=unit,
                         warnings=[m for s, _c, m in pending if s == "WARNING"] + ([fatal[1]] if fatal else []),
                         synthetic_evidence=[f"sidecar entry for {disp} declares synthetic data"]
                         if truthy(entry.get("synthetic")) else [])
    if fatal:
        ctx.issue("ERROR", fatal[0], f"{disp}: {fatal[1]}", rec.id)
        return
    for sev, code, msg in pending:
        ctx.issue(sev, code, f"{disp}: {msg}", rec.id)
    ctx.result.meshes[rec.id] = LoadedMesh(
        vertices=verts, faces=faces if has_face else None, cells_tet=tets if has_tet else None,
        point_data=pdata, cell_data=cdata, name=name or Path(item.display).stem, declared=dict(entry),
        unit_scale_applied=scale, source_id=rec.id)
