# SPDX-License-Identifier: GPL-3.0-or-later
# Köprü kipleri: yinelemeli (32), süper hızlı (yerel süzgeç), süper hızlı + Blender Denoise düğümü
import sys, time, os, math, bpy
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import akis_cpp
akis_cpp.register()
sc = bpy.context.scene
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
bpy.ops.mesh.primitive_plane_add(size=12)
bpy.ops.mesh.primitive_uv_sphere_add(location=(0, 0, 1), segments=64, ring_count=32); bpy.ops.object.shade_smooth()
s = bpy.context.object
m = bpy.data.materials.new("Altin"); m.use_nodes = True
b = m.node_tree.nodes["Principled BSDF"]; b.inputs["Base Color"].default_value = (1, 0.7, 0.3, 1); b.inputs["Metallic"].default_value = 1; b.inputs["Roughness"].default_value = 0.2
s.data.materials.append(m)
bpy.ops.mesh.primitive_cube_add(location=(-2.2, 0.5, 0.7), size=1.4)
m2 = bpy.data.materials.new("Kirmizi"); m2.use_nodes = True
m2.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.8, 0.1, 0.05, 1)
bpy.context.object.data.materials.append(m2)
bpy.ops.object.light_add(type='SUN', rotation=(math.radians(40), 0, math.radians(30))); bpy.context.object.data.energy = 3; bpy.context.object.data.angle = math.radians(3)
bpy.ops.object.light_add(type='POINT', location=(2, -2, 2.5)); bpy.context.object.data.energy = 300; bpy.context.object.data.color = (0.5, 0.7, 1)
bpy.ops.object.camera_add(location=(6, -6, 4)); cam = bpy.context.object
cam.constraints.new('TRACK_TO').target = s
sc.camera = cam
w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.4, 0.5, 0.7, 1)
sc.render.engine = 'AKIS_CPP'
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 960, 540, 100
out = os.path.join(HERE, "tests", "out")
for name, sf, dn, it in (("yineleme32", False, "NONE", 32), ("superhizli", True, "AUTO", 1), ("superhizli_blender", True, "BLENDER", 1)):
    st = sc.akis_cpp
    st.superfast, st.denoiser, st.iterations = sf, dn, it
    sc.render.filepath = os.path.join(out, "kip_%s.png" % name)
    t = time.time()
    bpy.ops.render.render(write_still=True)
    tree = getattr(sc, "compositing_node_group", None)
    print("KİP", name, "%.2f s" % (time.time() - t), "birleştirici:", tree.name if tree else "-", flush=True)
