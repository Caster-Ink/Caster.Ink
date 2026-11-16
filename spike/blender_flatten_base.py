"""Blender (headless) edit for the website demo's Blender round trip: flatten the bottom of a shape so it stands.

    "C:\\Program Files\\Blender Foundation\\Blender 5.2\\blender.exe" -b --factory-startup ^
        --python spike\\blender_flatten_base.py -- IN.glb OUT.glb [--percent 6]

Every vertex in the lowest PERCENT of the shape's height (default 6) is moved up onto one flat, level plane at
that height. Nothing else changes: no vertices are added or removed, and nothing above the plane moves.
The file goes in and out as GLB, the format Caster.Ink's "Save shape (GLB)" writes and "Import edited shape" reads.
Blender converts glTF's Y-up to its own Z-up on import and back on export.
"""
import sys

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
if len(argv) < 2:
    sys.exit("usage: blender -b --python blender_flatten_base.py -- IN.glb OUT.glb [--percent 6]")
src, dst = argv[0], argv[1]
percent = float(argv[argv.index("--percent") + 1]) if "--percent" in argv else 6.0

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
if not meshes:
    sys.exit(f"no mesh in {src}")

heights = [(o.matrix_world @ v.co).z for o in meshes for v in o.data.vertices]
low, high = min(heights), max(heights)
cut = low + (high - low) * percent / 100.0

moved = 0
for o in meshes:
    to_world, to_local = o.matrix_world, o.matrix_world.inverted()
    for v in o.data.vertices:
        w = to_world @ v.co
        if w.z < cut:
            w.z = cut
            v.co = to_local @ w
            moved += 1
    o.data.update()

# Shape only, like Caster.Ink's own shape export: with normals, Blender splits every vertex per face corner
# (302k -> 1.68M vertices, 10.9 MB -> 47.5 MB on the W2 cactus). Caster.Ink computes its own normals.
bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB", export_normals=False, export_texcoords=False)
total = len(heights)
print(f"[flatten_base] {src} -> {dst}: moved {moved} of {total} vertices ({100 * moved / total:.1f} %) "
      f"up to {percent:g} % of the height; height {high - low:.4f} -> {high - cut:.4f}")
