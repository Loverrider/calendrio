"""White furnace tests: energy conservation of the diffuse reference and of the Principled Hair (Chiang) material."""

import math

import numpy as np
from scene_factory import camera_spec

from parted_engine import build, render
from parted_engine import groom as groom_mod


def furnace_scene(spp, cam):
    sc = build.reset_blender()
    build.configure_cycles(sc, spp=spp, seed=0, max_bounces=64, diffuse_bounces=64, glossy_bounces=64,
                           transmission_bounces=64)
    render.select_device(sc, "cpu")
    sc.world = build.make_uniform_world((1.0, 1.0, 1.0), 1.0)
    return sc, build.make_camera("cam", cam)


def test_furnace_diffuse_white_sphere_is_1(tmp_path):
    import bmesh
    import bpy

    sc, cam_obj = furnace_scene(64, camera_spec(position=(0, 0, 5), fov_y_deg=30, width=64, height=64))
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=64, v_segments=32, radius=1.0)
    mesh = bpy.data.meshes.new("s")
    bm.to_mesh(mesh)
    bm.free()
    for poly in mesh.polygons:
        poly.use_smooth = True
    mat = bpy.data.materials.new("white")
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    diffuse = nt.nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = (1, 1, 1, 1)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(diffuse.outputs["BSDF"], out.inputs["Surface"])
    mesh.materials.append(mat)
    sc.collection.objects.link(bpy.data.objects.new("s", mesh))

    rgba = render.render_current(sc, cam_obj, 64, 64, tmp_path / "f.exr")
    covered = rgba[..., 3] > 0.99
    assert covered.sum() > 500
    mean = float(rgba[covered][:, :3].mean())
    print(f"\nfurnace diffuse sphere: mean over {int(covered.sum())} px = {mean:.5f}")
    assert abs(mean - 1.0) < 0.02


def dense_hair_patch() -> groom_mod.Groom:
    """Two staggered layers of thick vertical fibres: every pixel of the central region is covered."""
    curves, radius = [], 0.01
    for layer, (z, x0) in enumerate(((0.0, -0.36), (0.008, -0.354))):
        for i in range(60):
            x = x0 + 0.012 * i
            curves.append([(x, y, z) for y in np.linspace(-0.3, 0.3, 8)])
    pos = np.array(curves, dtype=np.float32).reshape(-1, 3)
    n = len(curves)
    return groom_mod.Groom(
        counts=np.full(n, 8, dtype=np.uint32), positions=pos,
        radius=np.full(len(pos), radius, dtype=np.float32), root_uv=np.zeros((n, 2), dtype=np.float32),
        seed=np.arange(n, dtype=np.uint32),
    )


def hair_furnace_mean(tmp_path, eumelanin, pheomelanin):
    sc, cam_obj = furnace_scene(
        128, camera_spec(position=(0, 0, 3), fov_y_deg=8, width=48, height=48, near=0.1, far=20)
    )
    obj = build.make_hair_object(dense_hair_patch())
    obj.data.materials.append(build.make_hair_material("hair", {
        "parametrization": "melanin", "eumelanin": eumelanin, "pheomelanin": pheomelanin,
        "roughness_longitudinal": 0.3, "roughness_azimuthal": 0.3, "ior": 1.55, "cuticle_tilt_deg": 2.0,
    }))
    rgba = render.render_current(sc, cam_obj, 48, 48, tmp_path / "h.exr")
    covered = rgba[..., 3] > 0.99
    assert covered.sum() > 0.9 * 48 * 48, "the hair patch must cover the view"
    return rgba[covered][:, :3], int(covered.sum())


def test_furnace_principled_hair_without_absorption_conserves_energy(tmp_path):
    rgb, n = hair_furnace_mean(tmp_path, 0.0, 0.0)
    mean = float(rgb.mean())
    print(f"\nfurnace hair (melanin 0): mean over {n} hair px = {mean:.5f} "
          f"(min px {rgb.min():.3f}, max px {rgb.max():.3f})")
    assert math.isfinite(mean)
    assert abs(mean - 1.0) < 0.05


def test_furnace_detects_absorption(tmp_path):
    """Negative control: with strong melanin the same test must report a clear energy loss."""
    rgb, _ = hair_furnace_mean(tmp_path, 2.0, 0.5)
    mean = float(rgb.mean())
    print(f"\nfurnace hair (eumelanin 2.0, pheomelanin 0.5): mean = {mean:.5f}")
    assert mean < 0.8
