"""Build a Blender (bpy) scene from a validated parted-scene/1 scene, from factory settings.

Everything here needs the `bpy` module. Pure conversions live in convert.py.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import bpy
import mathutils
import numpy as np

from . import convert
from . import groom as groom_mod
from .scene import GEOMETRY_FILE, Scene


class BuildError(RuntimeError):
    pass


# --------------------------------------------------------------------------------------- scene setup


def reset_blender() -> bpy.types.Scene:
    """Empty factory-settings Blender with Cycles and the shared colour management (Standard, no look)."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    vs = sc.view_settings
    vs.view_transform = "Standard"
    vs.look = "None"
    vs.exposure = 0.0
    vs.gamma = 1.0
    vs.use_curve_mapping = False
    sc.display_settings.display_device = "sRGB"
    sc.render.dither_intensity = 0.0
    sc.render.film_transparent = True
    return sc


def configure_cycles(
    sc: bpy.types.Scene,
    *,
    spp: int,
    seed: int = 0,
    denoise: bool = False,
    max_bounces: int = 32,
    diffuse_bounces: int = 4,
    glossy_bounces: int = 8,
    transmission_bounces: int = 32,
) -> None:
    """Deterministic Cycles settings: fixed seed, no adaptive sampling, no time limit."""
    cy = sc.cycles
    cy.samples = int(spp)
    cy.seed = int(seed)
    cy.use_animated_seed = False
    cy.use_adaptive_sampling = False
    cy.time_limit = 0.0
    cy.sampling_pattern = "TABULATED_SOBOL"
    cy.use_denoising = bool(denoise)
    if denoise:
        cy.denoiser = "OPENIMAGEDENOISE"
    cy.max_bounces = max_bounces
    cy.diffuse_bounces = diffuse_bounces
    cy.glossy_bounces = glossy_bounces
    cy.transmission_bounces = transmission_bounces
    cy.transparent_max_bounces = 8
    cy.volume_bounces = 0
    sc.cycles_curves.shape = "THICK_LINEAR"
    sc.render.resolution_percentage = 100
    sc.render.pixel_aspect_x = 1.0
    sc.render.pixel_aspect_y = 1.0


# --------------------------------------------------------------------------------------- cameras


def make_camera(name: str, cam: dict) -> bpy.types.Object:
    data = bpy.data.cameras.new(name)
    data.type = "PERSP"
    data.sensor_fit = "VERTICAL"
    data.sensor_height = 24.0
    # Vertical field of view fov_y: focal length = (sensor_height / 2) / tan(fov_y / 2).
    data.lens = 12.0 / math.tan(convert.fov_y_rad(cam["fov_y_deg"]) / 2.0)
    data.clip_start = float(cam["near"])
    data.clip_end = float(cam["far"])
    data.shift_x = data.shift_y = 0.0
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.matrix_world = mathutils.Matrix(convert.camera_matrix_blender(cam["position"], cam["target"], cam["up"]).tolist())
    return obj


# --------------------------------------------------------------------------------------- materials


def _new_material(name: str) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True
    mat.node_tree.nodes.clear()
    return mat


def make_skin_material(name: str, texture_path: Path) -> bpy.types.Material:
    """photo_emission: the sRGB baked texture as emission, strength 1, seen by camera rays only.

    Other ray types see a black absorber, so the skin keeps occluding light but never lights the hair:
    the photo colours already contain the photo lighting.
    """
    mat = _new_material(name)
    nt = mat.node_tree
    tex = nt.nodes.new("ShaderNodeTexImage")
    img = bpy.data.images.load(str(texture_path), check_existing=False)
    img.colorspace_settings.name = "sRGB"
    img.alpha_mode = "CHANNEL_PACKED"
    tex.image = img
    tex.interpolation = "Linear"
    tex.extension = "REPEAT"  # skin UVs go up to u = 1.5 (schema notes)
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Strength"].default_value = 1.0
    nt.links.new(tex.outputs["Color"], emit.inputs["Color"])
    black = nt.nodes.new("ShaderNodeEmission")
    black.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
    black.inputs["Strength"].default_value = 0.0
    path = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(path.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(black.outputs["Emission"], mix.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix.inputs[2])
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat


def make_hair_material(name: str, hair: dict) -> bpy.types.Material:
    """Principled Hair BSDF (Chiang) from scene.json materials.hair."""
    mat = _new_material(name)
    nt = mat.node_tree
    bsdf = nt.nodes.new("ShaderNodeBsdfHairPrincipled")
    bsdf.model = "CHIANG"
    if hair["parametrization"] == "color":
        bsdf.parametrization = "COLOR"
        bsdf.inputs["Color"].default_value = (*hair["color_linear"], 1.0)
    else:
        bsdf.parametrization = "MELANIN"
        melanin, redness = convert.melanin_to_cycles(hair["eumelanin"], hair["pheomelanin"])
        bsdf.inputs["Melanin"].default_value = melanin
        bsdf.inputs["Melanin Redness"].default_value = redness
        bsdf.inputs["Tint"].default_value = (1.0, 1.0, 1.0, 1.0)
        bsdf.inputs["Random Color"].default_value = 0.0
    bsdf.inputs["Roughness"].default_value = hair["roughness_longitudinal"]
    bsdf.inputs["Radial Roughness"].default_value = hair["roughness_azimuthal"]
    bsdf.inputs["IOR"].default_value = hair["ior"]
    bsdf.inputs["Offset"].default_value = math.radians(hair["cuticle_tilt_deg"])
    bsdf.inputs["Coat"].default_value = 0.0
    bsdf.inputs["Random Roughness"].default_value = 0.0
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


# --------------------------------------------------------------------------------------- hair


def make_hair_object(groom: groom_mod.Groom, name: str = "hair",
                     segments: int = convert.HAIR_SEGMENTS_DEFAULT) -> bpy.types.Object:
    """Blender hair curves in Blender axes.

    The groom holds Catmull-Rom control points; they are tessellated on the CPU exactly like the web shader
    (convert.tessellate_catmull_rom) into poly curves of `segments + 1` points with per-point radius.
    """
    pos, radius = convert.tessellate_catmull_rom(groom.counts, groom.positions, groom.radius, segments)
    hc = bpy.data.hair_curves.new(name)
    hc.add_curves([segments + 1] * groom.curve_count)
    hc.set_types(type="POLY")
    hc.attributes["position"].data.foreach_set("vector", convert.scene_to_blender(pos).astype(np.float32).ravel())
    attr = hc.attributes.get("radius") or hc.attributes.new("radius", "FLOAT", "POINT")
    attr.data.foreach_set("value", radius)
    obj = bpy.data.objects.new(name, hc)
    bpy.context.scene.collection.objects.link(obj)
    return obj


# --------------------------------------------------------------------------------------- lights


def make_hemisphere_world(
    sky_linear: np.ndarray, ground_linear: np.ndarray, name: str = "world"
) -> bpy.types.World:
    """World radiance = lerp(ground, sky, 0.5 + 0.5 * dir.up). Colours are already scaled (radiance)."""
    world = bpy.data.worlds.new(name)
    if world.node_tree is None:
        world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    coord = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(coord.outputs["Generated"], sep.inputs["Vector"])
    weight = nt.nodes.new("ShaderNodeMath")
    weight.operation = "MULTIPLY_ADD"
    weight.use_clamp = True
    nt.links.new(sep.outputs["Z"], weight.inputs[0])
    weight.inputs[1].default_value = 0.5
    weight.inputs[2].default_value = 0.5
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.blend_type = "MIX"
    nt.links.new(weight.outputs["Value"], mix.inputs[0])
    mix.inputs[6].default_value = (*[float(x) for x in ground_linear], 1.0)
    mix.inputs[7].default_value = (*[float(x) for x in sky_linear], 1.0)
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = 1.0
    nt.links.new(mix.outputs[2], bg.inputs["Color"])
    out = nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    return world


def make_uniform_world(rgb=(1.0, 1.0, 1.0), strength: float = 1.0, name: str = "world") -> bpy.types.World:
    world = bpy.data.worlds.new(name)
    if world.node_tree is None:
        world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (*rgb, 1.0)
    bg.inputs["Strength"].default_value = strength
    out = nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    return world


def make_sun(name: str, color_linear, strength: float, direction_to_light) -> bpy.types.Object:
    light = bpy.data.lights.new(name, "SUN")
    light.color = [float(x) for x in color_linear]
    light.energy = float(strength)
    light.angle = 0.0
    obj = bpy.data.objects.new(name, light)
    bpy.context.scene.collection.objects.link(obj)
    obj.matrix_world = mathutils.Matrix(convert.sun_matrix_blender(direction_to_light).tolist())
    return obj


def build_lights(lights: list[dict]) -> None:
    sky = np.zeros(3)
    ground = np.zeros(3)
    n_hemi = 0
    for i, light in enumerate(lights):
        if light["type"] == "hemisphere":
            k = light["intensity"] * convert.HEMISPHERE_RADIANCE_PER_INTENSITY
            sky += convert.hex_to_linear(light["sky_color_srgb"]) * k
            ground += convert.hex_to_linear(light["ground_color_srgb"]) * k
            n_hemi += 1
        else:  # directional
            make_sun(
                f"sun{i}",
                convert.hex_to_linear(light["color_srgb"]),
                light["intensity"] * convert.SUN_STRENGTH_PER_INTENSITY,
                light["direction_to_light"],
            )
    # Sum of lerps with the same weight = lerp of the sums, so all hemispheres share one world.
    world = make_hemisphere_world(sky, ground) if n_hemi else make_uniform_world((0.0, 0.0, 0.0), 0.0)
    bpy.context.scene.world = world


# --------------------------------------------------------------------------------------- whole scene


@dataclass
class BuiltScene:
    bpy_scene: bpy.types.Scene
    cameras: dict[str, bpy.types.Object]
    skin_objects: dict[str, bpy.types.Object]
    hair: bpy.types.Object | None
    notes: list[str] = field(default_factory=list)


def import_skin(scene: Scene) -> dict[str, bpy.types.Object]:
    """Import geometry.glb with the bundled glTF importer and give every node its photo_emission material."""
    glb = scene.path(GEOMETRY_FILE)
    before = set(bpy.data.objects)
    try:
        result = bpy.ops.import_scene.gltf(filepath=str(glb))
    except Exception as exc:  # RuntimeError from the operator
        raise BuildError(f"glTF import failed for {glb}: {exc}") from exc
    if "FINISHED" not in result:
        raise BuildError(f"glTF import did not finish: {result}")
    imported = {o.name: o for o in bpy.data.objects if o not in before and o.type == "MESH"}
    skin: dict[str, bpy.types.Object] = {}
    for node in scene.data["nodes"]:
        obj = imported.get(node["name"])
        if obj is None:
            raise BuildError(f"geometry.glb has no mesh node {node['name']!r}; found {sorted(imported)}")
        obj.data.materials.clear()
        obj.data.materials.append(make_skin_material(f"skin_{node['name']}", scene.path(node["texture"])))
        skin[node["name"]] = obj
    extra = sorted(set(imported) - set(skin))
    for name in extra:  # meshes the scene does not describe are not rendered
        imported[name].hide_render = True
    return skin


def build_scene(scene: Scene, *, hair: bool = True, transparent: bool = True) -> BuiltScene:
    sc = reset_blender()
    sc.render.film_transparent = transparent
    skin = import_skin(scene)
    cams = {c["name"]: make_camera(c["name"], c) for c in scene.cameras}
    hair_obj = None
    if scene.data["hair"]["curve_count"] > 0:
        g = groom_mod.read_groom(scene.path(scene.data["hair"]["groom_file"]))
        hair_obj = make_hair_object(g, segments=convert.hair_segments(scene.data["hair"].get("detail")))
        hair_obj.data.materials.append(make_hair_material("hair", scene.data["materials"]["hair"]))
        hair_obj.hide_render = not hair
    build_lights(scene.data["lights"])
    return BuiltScene(sc, cams, skin, hair_obj)
