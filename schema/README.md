# parted-scene/1

Contract between the web app (writer) and the local reference engine `engine/` (reader).
JSON Schema: [parted-scene-1.schema.json](parted-scene-1.schema.json). Decisions: `docs/adr/0002-*`.

## Directory

```
<scene>/
  scene.json            # validated by the schema; lists every other file with sha256
  geometry.glb          # glTF 2.0 binary: skin meshes, node names = scene.json nodes[].name
  skin_<node>.png       # baked skin texture per node (sRGB, RGBA8, gutter-dilated)
  groom.bin             # hair curves (layout below)
  reference_web/        # optional: web renders at the scene cameras, for parity
    <camera>.png        #   hair visible, transparent background
    <camera>.nohair.png #   hair hidden, transparent background
```

## Conventions

- Units: scene units. `units.meters_per_unit` is `null` until the metric scale is estimated (Prompt 4).
- Axes: right-handed, +Y up, the face looks towards +Z (three.js convention). The engine converts to
  Blender (+Z up): `(x, y, z)_scene -> (x, -z, y)_blender`.
- Cameras: perspective, `fov_y_deg` is the vertical field of view, image `width x height`, square pixels,
  look-at from `position` to `target` with `up`.
- Bench yaw/pitch (informative): yaw 0 = frontal, positive yaw = camera towards the subject's right
  (right +90, left -90, back 180); positive pitch = camera above.
- Colour: textures are sRGB-encoded; all material colours in scene.json are linear Rec.709 unless the
  key ends in `_srgb`. Output transform `srgb-standard` = plain sRGB OETF, no tone curve.

## groom.bin (little-endian, no padding)

| Offset | Type | Field |
|---|---|---|
| 0 | 4 bytes ASCII | magic `PGRM` |
| 4 | u32 | version = 1 |
| 8 | u32 | curve_count C |
| 12 | u32 | point_count P |
| 16 | u32 | flags = 0 (reserved) |
| 20 | u32[C] | points per curve (each >= 2; sum = P) |
| ... | f32[3P] | positions x,y,z, scene units/axes, curve-major, root first |
| ... | f32[P] | radius per point, scene units |
| ... | f32[2C] | root UV per curve |
| ... | u32[C] | follicle seed per curve |

Total size = 20 + 4C + 12P + 4P + 8C + 4C bytes = 20 + 16C + 16P.

### Shared fixture

`fixtures/groom-small.bin` encodes exactly two curves; both the TS writer and the Python reader test it:

| Curve | Points (x, y, z) | Radius | Root UV | Seed |
|---|---|---|---|---|
| 0 | (0, 0, 0), (0, 0.1, 0), (0, 0.2, 0.05) | 0.004, 0.003, 0.001 | (0.25, 0.5) | 7 |
| 1 | (0.1, 0, 0), (0.1, 0.1, 0) | 0.002, 0.001 | (0.75, 0.5) | 42 |

C = 2, P = 5, size = 20 + 32 + 80 = 132 bytes.
