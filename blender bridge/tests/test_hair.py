import sys, time, bpy, math, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(sys.argv[-1]))))
import akis_cpp
akis_cpp.register()
out = os.path.join(os.path.dirname(os.path.abspath(sys.argv[-1])), "out")
sc = bpy.context.scene
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
bpy.ops.mesh.primitive_plane_add(size=8)
bpy.ops.mesh.primitive_uv_sphere_add(radius=1, location=(0, 0, 1.3)); bpy.ops.object.shade_smooth(); head = bpy.context.object
sk = bpy.data.materials.new("Ten"); sk.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.8, 0.55, 0.45, 1); head.data.materials.append(sk)
# eski parçacık saçı: 1500 ana tel, 40 basit çocuk
ps_mod = head.modifiers.new("sac", 'PARTICLE_SYSTEM'); st = ps_mod.particle_system.settings
st.type = 'HAIR'; st.count = 1500; st.hair_length = 0.9; st.child_type = 'SIMPLE'; st.rendered_child_count = 40; st.child_radius = 0.08; st.clump_factor = 0.6
st.use_hair_bspline = False
hm = bpy.data.materials.new("Sac"); nt = hm.node_tree
for n in list(nt.nodes):
    if n.type == "BSDF_PRINCIPLED": nt.nodes.remove(n)
hb = nt.nodes.new("ShaderNodeBsdfHairPrincipled"); hb.parametrization = 'MELANIN'; hb.inputs["Melanin"].default_value = 0.55
nt.links.new(hb.outputs[0], next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs["Surface"])
head.data.materials.append(hm); st.material = 2
bpy.ops.object.light_add(type='SUN', rotation=(math.radians(50), 0, math.radians(-30))); bpy.context.object.data.energy = 3
bpy.ops.object.light_add(type='POINT', location=(-2, 3, 3)); bpy.context.object.data.energy = 600
bpy.ops.object.camera_add(location=(0, -5.5, 1.8), rotation=(math.radians(85), 0, 0)); sc.camera = bpy.context.object
sc.world = bpy.data.worlds.new("W"); sc.world.color = (0.35, 0.4, 0.5)
sc.render.engine = 'AKIS_CPP'; sc.render.resolution_x, sc.render.resolution_y = 800, 800; sc.render.resolution_percentage = 100
sc.view_settings.view_transform = "Standard"
sc.render.filepath = os.path.join(out, "sac_blender.png")
for k in range(2):
    t = time.time(); bpy.ops.render.render(write_still=True); print("SAC kare", k, "%.3f s" % (time.time() - t))
