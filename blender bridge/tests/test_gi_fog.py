import sys, time, bpy, math, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(sys.argv[-1]))))
import akis_cpp
akis_cpp.register()
out = os.path.join(os.path.dirname(os.path.abspath(sys.argv[-1])), "out")
sc = bpy.context.scene
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
def mat(name, col, emit=0.0):
    m = bpy.data.materials.new(name)
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = col + (1,)
    if emit: b.inputs["Emission Color"].default_value = col + (1,); b.inputs["Emission Strength"].default_value = emit
    return m
# Cornell benzeri oda: renk taşmasını görmek için
bpy.ops.mesh.primitive_plane_add(size=6); bpy.context.object.data.materials.append(mat("Beyaz", (0.8, 0.8, 0.8)))
bpy.ops.mesh.primitive_plane_add(size=6, location=(-3, 0, 3), rotation=(0, math.radians(90), 0)); bpy.context.object.data.materials.append(mat("Kirmizi", (0.8, 0.05, 0.05)))
bpy.ops.mesh.primitive_plane_add(size=6, location=(3, 0, 3), rotation=(0, math.radians(90), 0)); bpy.context.object.data.materials.append(mat("Yesil", (0.05, 0.7, 0.1)))
bpy.ops.mesh.primitive_plane_add(size=6, location=(0, 3, 3), rotation=(math.radians(90), 0, 0)); bpy.context.object.data.materials[:] if False else bpy.context.object.data.materials.append(bpy.data.materials["Beyaz"])
bpy.ops.mesh.primitive_plane_add(size=6, location=(0, 0, 6)); bpy.context.object.data.materials.append(bpy.data.materials["Beyaz"])
bpy.ops.mesh.primitive_cube_add(size=1.6, location=(-1, 0.6, 0.8), rotation=(0, 0, 0.4)); bpy.context.object.data.materials.append(bpy.data.materials["Beyaz"])
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.5, location=(1.2, -0.6, 0.5)); bpy.ops.object.shade_smooth(); bpy.context.object.data.materials.append(mat("Isik", (1.0, 0.6, 0.25), 8.0))
bpy.ops.object.light_add(type='AREA', location=(0, 0, 5.9)); l = bpy.context.object; l.data.energy = 250; l.data.size = 1.5
bpy.ops.object.light_add(type='SPOT', location=(2.5, -2.5, 5), rotation=(math.radians(35), 0, math.radians(45))); sp = bpy.context.object; sp.data.energy = 900; sp.data.spot_size = math.radians(35)
# sis kutusu (Principled Volume)
bpy.ops.mesh.primitive_cube_add(size=1, location=(0.8, -1.2, 1.5), scale=(2.2, 1.6, 3)); fb = bpy.context.object
vm = bpy.data.materials.new("Sis"); nt = vm.node_tree
for n in list(nt.nodes):
    if n.type == "BSDF_PRINCIPLED": nt.nodes.remove(n)
pv = nt.nodes.new("ShaderNodeVolumePrincipled"); pv.inputs["Density"].default_value = 0.35; pv.inputs["Anisotropy"].default_value = 0.4
o = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"); nt.links.new(pv.outputs[0], o.inputs["Volume"])
fb.data.materials.append(vm)
bpy.ops.object.camera_add(location=(0, -10.5, 3), rotation=(math.radians(90), 0, 0)); sc.camera = bpy.context.object; bpy.context.object.data.lens = 32
sc.world = bpy.data.worlds.new("W"); sc.world.color = (0.02, 0.02, 0.03)
sc.render.engine = 'AKIS_CPP'
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 960, 720, 100
sc.view_settings.view_transform = "Standard"
for sf in (False, True):
    sc.akis_cpp.superfast = sf
    sc.render.filepath = os.path.join(out, "oda_%s.png" % ("superhizli" if sf else "yineleme"))
    t = time.time(); bpy.ops.render.render(write_still=True); print("süper hızlı" if sf else "yinelemeli", "%.3f s" % (time.time() - t))
