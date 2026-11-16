import json
import struct

import numpy as np
import trimesh

from fdt_ingestion.synthetic import Geometry


def load_glb(path):
    return trimesh.load(str(path), file_type="glb", process=False)


def glb_json(path):
    data = open(path, "rb").read()
    n = struct.unpack("<I", data[12:16])[0]
    return json.loads(data[20:20 + n])


def sphere_mask(shape_zyx, geom: Geometry, center, radius):
    nz, ny, nx = shape_zyx
    zz, yy, xx = np.meshgrid(np.arange(nz), np.arange(ny), np.arange(nx), indexing="ij")
    ijk = np.stack([xx, yy, zz], -1).reshape(-1, 3)
    w = geom.index_to_world(ijk)
    return (np.linalg.norm(w - np.asarray(center), axis=1) <= radius).reshape(shape_zyx)


def codes(issues, sev=None):
    return [i.code for i in issues if sev is None or i.severity.value == sev]
