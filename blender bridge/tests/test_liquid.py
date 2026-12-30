import sys, time, bpy, math, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(sys.argv[-1]))))
import akis_cpp
akis_cpp.register()
out = os.path.join(os.path.dirname(os.path.abspath(sys.argv[-1])), "out")
sc = bpy.context.scene
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
img = bpy.data.images.new("dama", 64, 64)
img.pixels = [v for y in range(64) for x in range(64) for v in ((0.9, 0.85, 0.7, 1) if ((x // 8) + (y // 8)) % 2 == 0 else (0.1, 0.12, 0.2, 1))]
fl = bpy.data.materials.new("Zemin"); b = fl.node_tree.nodes["Principled BSDF"]
t = fl.node_tree.nodes.new("ShaderNodeTexImage"); t.image = img; fl.node_tree.links.new(t.outputs[0], b.inputs["Base Color"])
bpy.ops.mesh.primitive_plane_add(size=10); bpy.context.object.data.materials.append(fl)
# bardak (cam) + içinde sıvı (soğurmalı)
bpy.ops.mesh.primitive_cylinder_add(radius=0.8, depth=2.0, location=(0, 0, 1.0), vertices=64); bpy.ops.object.shade_smooth()
g = bpy.data.materials.new("Cam"); gb = g.node_tree.nodes["Principled BSDF"]; gb.inputs["Transmission Weight"].default_value = 1; gb.inputs["Roughness"].default_value = 0.0; gb.inputs["IOR"].default_value = 1.5
bpy.context.object.data.materials.append(g)
bpy.ops.mesh.primitive_cylinder_add(radius=0.72, depth=1.3, location=(0, 0, 0.7), vertices=64); bpy.ops.object.shade_smooth()
w = bpy.data.materials.new("Sivi"); nt = w.node_tree; wb = nt.nodes["Principled BSDF"]
wb.inputs["Transmission Weight"].default_value = 1; wb.inputs["Roughness"].default_value = 0.02; wb.inputs["IOR"].default_value = 1.33
va = nt.nodes.new("ShaderNodeVolumeAbsorption"); va.inputs["Color"].default_value = (0.9, 0.35, 0.1, 1); va.inputs["Density"].default_value = 1.5
nt.links.new(va.outputs[0], next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs["Volume"])
bpy.context.object.data.materials.append(w)
bpy.ops.object.light_add(type='SUN', rotation=(math.radians(40), 0, math.radians(30))); bpy.context.object.data.energy = 3
bpy.ops.object.camera_add(location=(0, -4.6, 2.2), rotation=(math.radians(72), 0, 0)); sc.camera = bpy.context.object
sc.world = bpy.data.worlds.new("W"); sc.world.color = (0.4, 0.45, 0.55)
sc.render.engine = 'AKIS_CPP'; sc.render.resolution_x, sc.render.resolution_y = 800, 700; sc.render.resolution_percentage = 100
sc.view_settings.view_transform = "Standard"
sc.render.filepath = os.path.join(out, "sivi_blender.png")
t0 = time.time(); bpy.ops.render.render(write_still=True); print("SIVI %.3f s" % (time.time() - t0))
