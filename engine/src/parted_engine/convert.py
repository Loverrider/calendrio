"""Pure-numpy conversions between parted-scene/1 conventions and Blender conventions (no bpy import).

Scene: right-handed, +Y up, the face looks towards +Z. Blender: right-handed, +Z up, -Y forward.
The conversion (x, y, z)_scene -> (x, -z, y)_blender is a proper rotation (determinant +1).
"""

from __future__ import annotations

import math

import numpy as np

# Rotation matrix M such that v_blender = M @ v_scene.
SCENE_TO_BLENDER = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])

# three.js (r155+, physically based units) lights vs Cycles, see engine/README.md:
#  - three.js diffuse output = albedo * E / pi with E = intensity * colour (directional: times cos).
#  - Cycles Sun strength S gives a white diffuse surface the radiance S * cos / pi (measured, see tests),
#    so the Sun strength equals the three.js intensity.
SUN_STRENGTH_PER_INTENSITY = 1.0
# Hemisphere: irradiance E(n) = lerp(ground, sky, 0.5 + 0.5 n.up) * intensity. A Cycles environment with
# radiance L(d) = E(d) / pi is an exact match for Lambertian surfaces (irradiance of a cosine-linear
# environment is pi * L(n)), so the world colours are multiplied by intensity / pi.
HEMISPHERE_RADIANCE_PER_INTENSITY = 1.0 / math.pi


def scene_to_blender(v) -> np.ndarray:
    """Convert a point/direction (or an (N, 3) array) from scene axes to Blender axes."""
    a = np.asarray(v, dtype=np.float64)
    return a @ SCENE_TO_BLENDER.T


def blender_to_scene(v) -> np.ndarray:
    a = np.asarray(v, dtype=np.float64)
    return a @ SCENE_TO_BLENDER


def _unit(v: np.ndarray, what: str) -> np.ndarray:
    n = float(np.linalg.norm(v))
    if not math.isfinite(n) or n < 1e-12:
        raise ValueError(f"{what}: zero-length or non-finite vector")
    return v / n


def camera_matrix_blender(position, target, up) -> np.ndarray:
    """4x4 camera-to-world matrix in Blender axes for a scene look-at camera.

    Blender cameras look down their local -Z with local +Y up and +X to the image right.
    """
    pos = scene_to_blender(position)
    f = _unit(scene_to_blender(target) - pos, "camera forward (target - position)")
    u = scene_to_blender(up)
    r = np.cross(f, u)
    if float(np.linalg.norm(r)) < 1e-9 * max(1.0, float(np.linalg.norm(u))):
        raise ValueError("camera up vector is parallel to the view direction")
    r = _unit(r, "camera right")
    true_up = np.cross(r, f)
    m = np.eye(4)
    m[:3, 0] = r
    m[:3, 1] = true_up
    m[:3, 2] = -f
    m[:3, 3] = pos
    return m


def sun_matrix_blender(direction_to_light) -> np.ndarray:
    """4x4 matrix for a Sun lamp whose light travels along local -Z, from a scene direction_to_light."""
    z = _unit(scene_to_blender(direction_to_light), "direction_to_light")
    helper = np.array([0.0, 0.0, 1.0]) if abs(z[2]) < 0.99 else np.array([1.0, 0.0, 0.0])
    x = _unit(np.cross(helper, z), "sun x axis")
    y = np.cross(z, x)
    m = np.eye(4)
    m[:3, 0], m[:3, 1], m[:3, 2] = x, y, z
    return m


def fov_y_rad(fov_y_deg: float) -> float:
    """Vertical field of view in radians (Blender camera: sensor_fit VERTICAL, angle_y)."""
    return math.radians(fov_y_deg)


def hex_to_srgb(h: str) -> np.ndarray:
    """'#rrggbb' -> float sRGB triple in [0, 1]."""
    if len(h) != 7 or h[0] != "#":
        raise ValueError(f"bad colour {h!r}")
    return np.array([int(h[i : i + 2], 16) for i in (1, 3, 5)], dtype=np.float64) / 255.0


def srgb_to_linear(c) -> np.ndarray:
    c = np.asarray(c, dtype=np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(c) -> np.ndarray:
    c = np.clip(np.asarray(c, dtype=np.float64), 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1.0 / 2.4) - 0.055)


def hex_to_linear(h: str) -> np.ndarray:
    return srgb_to_linear(hex_to_srgb(h))


def melanin_to_cycles(eumelanin: float, pheomelanin: float) -> tuple[float, float]:
    """(eumelanin, pheomelanin) -> Cycles Principled Hair (Melanin, Melanin Redness).

    Cycles computes total = -ln(1 - Melanin), eumelanin = total * (1 - Redness), pheomelanin = total * Redness,
    so the mapping below is the exact inverse. Melanin saturates below 1.
    """
    total = eumelanin + pheomelanin
    if total <= 0.0:
        return 0.0, 0.0
    return min(1.0 - math.exp(-total), 1.0), pheomelanin / total


# --------------------------------------------------------------------------------------- hair tessellation

# apps/web/src/parted/fibreGroom.ts renderBudget().final.segments: 21 on the "low" profile, 32 otherwise.
HAIR_SEGMENTS_LOW = 21
HAIR_SEGMENTS_DEFAULT = 32


def hair_segments(detail: str | None) -> int:
    """Segments per strand the web GPU draws for a groom generated with the given `hair.detail` profile."""
    return HAIR_SEGMENTS_LOW if detail == "low" else HAIR_SEGMENTS_DEFAULT


def tessellate_catmull_rom(counts, positions, radius, segments: int) -> tuple[np.ndarray, np.ndarray]:
    """Replicate the web vertex shader (fibreMaterial.ts) on the CPU.

    Every strand of n control points is a uniform Catmull-Rom spline (tension 0.5, Hermite tangents
    0.5 * (next - previous)) with reflected ghost points (2a - b before the first, 2b - a after the last).
    The shader draws `segments` equal steps of t in [0, n - 1] (not per span); position uses the cubic,
    radius is linearly interpolated between the two knots of the span.

    Returns ((C * (segments + 1), 3) float32 positions, (C * (segments + 1),) float32 radii), curve-major.
    """
    counts = np.asarray(counts, dtype=np.int64)
    positions = np.asarray(positions, dtype=np.float64).reshape(-1, 3)
    radius = np.asarray(radius, dtype=np.float64).reshape(-1)
    c = counts.shape[0]
    out_p = np.empty((c, segments + 1, 3))
    out_r = np.empty((c, segments + 1))
    offsets = np.concatenate([[0], np.cumsum(counts)[:-1]]) if c else np.zeros(0, dtype=np.int64)
    for n in np.unique(counts):
        idx = np.nonzero(counts == n)[0]
        gather = offsets[idx][:, None] + np.arange(n)[None, :]
        pts, rad = positions[gather], radius[gather]  # (K, n, 3), (K, n)
        t = np.minimum(np.arange(segments + 1) / segments, 1.0) * (n - 1)
        i = np.floor(t).astype(np.int64)  # shader: int(t)
        f = (t - i)[None, :, None]
        last = i >= n - 1
        a = pts[:, i]
        b = pts[:, np.minimum(i + 1, n - 1)]
        before = np.where((i == 0)[None, :, None], 2.0 * a - b, pts[:, np.maximum(i - 1, 0)])
        after = np.where((i + 2 >= n)[None, :, None], 2.0 * b - a, pts[:, np.minimum(i + 2, n - 1)])
        m0, m1 = 0.5 * (b - before), 0.5 * (after - a)
        cc = 2.0 * (a - b) + m0 + m1
        q = 3.0 * (b - a) - 2.0 * m0 - m1
        p = ((cc * f + q) * f + m0) * f + a
        p[:, last] = a[:, last]
        ra, rb = rad[:, i], rad[:, np.minimum(i + 1, n - 1)]
        out_p[idx] = p
        out_r[idx] = ra + (rb - ra) * (t - i)[None, :]
    return out_p.reshape(-1, 3).astype(np.float32), out_r.reshape(-1).astype(np.float32)
