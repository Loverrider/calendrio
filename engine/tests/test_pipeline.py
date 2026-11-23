"""End-to-end checks of the render pipeline: colours, lights, hair, determinism, CLI outputs, device fallback."""

import json
import math

import numpy as np
import pytest
from PIL import Image
from scene_factory import camera_spec, make_scene, sphere_spec, two_curve_groom

from parted_engine import build, cli, convert, render
from parted_engine.scene import load_scene


def test_texture_colour_survives_to_the_png(tmp_path):
    colour = (128, 64, 200)
    root = make_scene(tmp_path / "s", [sphere_spec("head", color=colour)], [camera_spec(width=64, height=48)])
    assert cli.main(["render", str(root), "--spp", "8", "--device", "cpu", "--out", str(tmp_path / "o")]) == 0
    png = np.asarray(Image.open(tmp_path / "o" / "front.png"))
    assert png.shape == (48, 64, 4)
    assert png[24, 32, 3] == 255 and png[0, 0, 3] == 0
    assert np.abs(png[24, 32, :3].astype(int) - colour).max() <= 1
    exr = render.read_exr(tmp_path / "o" / "front.exr")
    np.testing.assert_allclose(exr[24, 32, :3], convert.srgb_to_linear(np.array(colour) / 255.0), atol=2e-3)


def test_cli_render_outputs_and_render_json(tmp_path):
    root = make_scene(tmp_path / "s", [sphere_spec("head")],
                      [camera_spec("front", width=64, height=48), camera_spec("side", (5, 0, 0), width=48, height=64)])
    out = tmp_path / "o"
    assert cli.main(["render", str(root), "--camera", "all", "--spp", "4", "--seed", "3", "--device", "cpu",
                     "--denoise", "--out", str(out)]) == 0
    for cam in ("front", "side"):
        for suffix in (".exr", ".denoised.exr", ".png"):
            assert (out / f"{cam}{suffix}").is_file()
    info = json.loads((out / "render.json").read_text())
    assert info["device"] == {"kind": "CPU", "name": None}
    assert info["spp"] == 4 and info["seed"] == 3 and info["denoise"] is True
    assert info["bpy_version"].startswith("5.")
    assert set(info["cameras"]) == {"front", "side"} and info["cameras"]["side"]["height"] == 64
    assert info["cameras"]["front"]["seconds"] > 0
    assert info["scene_files_sha256"]["geometry.glb"] == load_scene(root).file_hashes["geometry.glb"]
    assert render.read_exr(out / "side.exr").shape == (64, 48, 4)


def test_cli_errors(tmp_path, capsys):
    root = make_scene(tmp_path / "s", [sphere_spec("head")], [camera_spec(width=32, height=32)])
    assert cli.main(["render", str(root), "--camera", "nope", "--out", str(tmp_path / "o")]) == 1
    assert "no camera named" in capsys.readouterr().err
    assert cli.main(["validate", str(tmp_path / "missing")]) == 1


def test_gpu_device_selection_and_cpu_fallback(tmp_path, capsys):
    import bpy

    sc = build.reset_blender()
    cpu = render.select_device(sc, "cpu")
    assert cpu.kind == "CPU" and sc.cycles.device == "CPU"
    auto = render.select_device(sc, "auto")
    print(f"\nauto device: {auto}")
    assert auto.kind in ("OPTIX", "CUDA", "CPU")
    if auto.kind != "CPU":
        assert auto.name and sc.cycles.device == "GPU"
        prefs = bpy.context.preferences.addons["cycles"].preferences
        assert [d.type for d in prefs.devices if d.use] == [auto.kind]
    else:
        with pytest.raises(render.DeviceError):
            render.select_device(sc, "gpu")


def test_render_is_deterministic_on_cpu(tmp_path):
    root = make_scene(tmp_path / "s", [sphere_spec("head", color=(200, 120, 90))],
                      [camera_spec(width=48, height=48)],
                      lights=[{"type": "hemisphere", "sky_color_srgb": "#ffffff", "ground_color_srgb": "#202020",
                               "intensity": 3.0}])
    scene = load_scene(root)
    a = render.Session(scene, device="cpu", seed=5).render("front", spp=16).rgba
    b = render.Session(scene, device="cpu", seed=5).render("front", spp=16).rgba
    c = render.Session(scene, device="cpu", seed=6).render("front", spp=16).rgba
    assert np.array_equal(a, b)
    assert a.shape == (48, 48, 4) and a[..., 3].max() == 1.0
    assert np.isfinite(a).all()
    assert c.shape == a.shape  # different seed is allowed to differ (hair noise), never to crash


def test_hair_is_rendered_and_no_hair_hides_it(tmp_path):
    from parted_engine import groom as groom_mod

    # A fat curve well outside the sphere, seen from the front.
    groom = groom_mod.Groom(
        counts=np.array([4], dtype=np.uint32),
        positions=np.array([[0.0, -0.6, 1.5], [0.0, -0.2, 1.5], [0.0, 0.2, 1.5], [0.0, 0.6, 1.5]], dtype=np.float32),
        radius=np.full(4, 0.08, dtype=np.float32), root_uv=np.zeros((1, 2), dtype=np.float32),
        seed=np.zeros(1, dtype=np.uint32),
    )
    root = make_scene(tmp_path / "s", [sphere_spec("head", radius=0.3)],
                      [camera_spec(position=(2, 0, 5), width=128, height=96)], groom=groom)
    session = render.Session(load_scene(root), device="cpu")
    bare = session.render("front", spp=8, hair=False).rgba[..., 3] > 0.5
    full = session.render("front", spp=8, hair=True).rgba[..., 3] > 0.5
    assert full.sum() > bare.sum() + 100
    assert (bare & ~full).sum() == 0


def test_hemisphere_world_gradient_up_and_down(tmp_path):
    """Looking straight up sees the sky colour, straight down the ground colour, both times intensity / pi."""
    sky, ground, intensity = "#ff8040", "#204080", 2.0
    lights = [{"type": "hemisphere", "sky_color_srgb": sky, "ground_color_srgb": ground, "intensity": intensity}]
    cams = [
        camera_spec("up", (0, 0, 0), (0, 1, 0), (0, 0, -1), 10, 16, 16),
        camera_spec("down", (0, 0, 0), (0, -1, 0), (0, 0, -1), 10, 16, 16),
        camera_spec("side", (0, 0, 0), (0, 0, -1), (0, 1, 0), 10, 16, 16),
    ]
    far_groom = two_curve_groom()
    far_groom.positions += np.array([0, 0, 30], dtype=np.float32)  # keep the hair out of the camera rays
    root = make_scene(tmp_path / "s", [sphere_spec("head", (0, 0, 20), 1.0)], cams, groom=far_groom, lights=lights)
    session = render.Session(load_scene(root), device="cpu", transparent=False)
    k = intensity / math.pi
    want_sky, want_ground = convert.hex_to_linear(sky) * k, convert.hex_to_linear(ground) * k
    got_up = session.render("up", spp=4).rgba[8, 8, :3]
    got_down = session.render("down", spp=4).rgba[8, 8, :3]
    got_side = session.render("side", spp=4).rgba[8, 8, :3]
    print(f"\nhemisphere up {got_up} (want {want_sky}); down {got_down} (want {want_ground}); side {got_side}")
    np.testing.assert_allclose(got_up, want_sky, rtol=0.02)
    np.testing.assert_allclose(got_down, want_ground, rtol=0.02)
    np.testing.assert_allclose(got_side, (want_sky + want_ground) / 2, rtol=0.03)


@pytest.mark.parametrize("direction", [(0, 1, 0), (0, 1, 1), (1, 1, 0), (-1, 2, 1)])
def test_sun_strength_and_direction_mapping(tmp_path, direction):
    """A white diffuse floor (normal +Y) lit by a directional light: radiance = intensity * cos / pi."""
    import bmesh
    import bpy

    sc = build.reset_blender()
    build.configure_cycles(sc, spp=8)
    render.select_device(sc, "cpu")
    sc.world = build.make_uniform_world((0, 0, 0), 0.0)
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=10.0)
    mesh = bpy.data.meshes.new("floor")
    bm.to_mesh(mesh)
    bm.free()
    mat = bpy.data.materials.new("white")
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    d = nt.nodes.new("ShaderNodeBsdfDiffuse")
    d.inputs["Color"].default_value = (1, 1, 1, 1)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(d.outputs["BSDF"], out.inputs["Surface"])
    mesh.materials.append(mat)
    sc.collection.objects.link(bpy.data.objects.new("floor", mesh))  # grid lies in Blender XY = scene XZ plane
    intensity = 3.0
    build.make_sun("sun", (1, 1, 1), intensity * convert.SUN_STRENGTH_PER_INTENSITY, direction)
    cam = build.make_camera("c", camera_spec(position=(0, 4, 0), up=(0, 0, -1), fov_y_deg=20, width=16, height=16))
    rgba = render.render_current(sc, cam, 16, 16, tmp_path / "s.exr")
    cos = max(direction[1] / np.linalg.norm(direction), 0.0)
    got = float(rgba[8, 8, :3].mean())
    print(f"\nsun {direction}: got {got:.5f}, want {intensity * cos / math.pi:.5f}")
    assert got == pytest.approx(intensity * cos / math.pi, rel=0.02)
