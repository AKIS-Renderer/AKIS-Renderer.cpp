import bpy, math, os, sys
out = os.path.join(os.path.dirname(sys.argv[-1]), "out")
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
sc = bpy.context.scene
# doku (kod ile üretilmiş PNG)
img = bpy.data.images.new("dama", 128, 128)
px = []
for y in range(128):
    for x in range(128):
        c = 0.9 if ((x // 16) + (y // 16)) % 2 == 0 else 0.15
        px += [c, c * 0.8, 0.3, 1.0]
img.pixels = px
img.filepath_raw = os.path.join(out, "dama.png"); img.file_format = 'PNG'; img.save()
def mat(name, col, rough=0.5, metal=0.0, tex=None):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = col + (1,); b.inputs["Roughness"].default_value = rough; b.inputs["Metallic"].default_value = metal
    if tex:
        t = m.node_tree.nodes.new("ShaderNodeTexImage"); t.image = tex
        m.node_tree.links.new(t.outputs["Color"], b.inputs["Base Color"])
    return m
bpy.ops.mesh.primitive_plane_add(size=14); bpy.context.object.data.materials.append(mat("Zemin", (1, 1, 1), 0.6, tex=img))
# çok malzemeli küp (GeomSubset)
bpy.ops.mesh.primitive_cube_add(location=(-3, 0, 1)); cube = bpy.context.object
cube.data.materials.append(mat("Mavi", (0.1, 0.3, 0.9))); cube.data.materials.append(mat("Sari", (0.9, 0.8, 0.1), 0.3))
for i, p in enumerate(cube.data.polygons): p.material_index = i % 2
# büyük düzgün mesh (sıkıştırılmış diziler)
bpy.ops.mesh.primitive_uv_sphere_add(segments=256, ring_count=128, location=(0, 0, 1.2)); bpy.ops.object.shade_smooth()
s = bpy.context.object; s.data.materials.append(mat("Krom", (0.9, 0.9, 0.9), 0.08, 1.0))
s.keyframe_insert("location", frame=1); s.location.z = 2.0; s.keyframe_insert("location", frame=10)
# örnekleme: koleksiyon örnekleri
col = bpy.data.collections.new("Proto"); sc.collection.children.link(col)
bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=0.3); ico = bpy.context.object
for c in ico.users_collection: c.objects.unlink(ico)
col.objects.link(ico); ico.data.materials.append(mat("Kirmizi", (0.85, 0.1, 0.05), 0.4))
sc.view_layers[0].layer_collection.children["Proto"].exclude = True
for i in range(12):
    a = 2 * math.pi * i / 12
    e = bpy.data.objects.new("Ornek%d" % i, None); e.instance_type = 'COLLECTION'; e.instance_collection = col
    e.location = (math.cos(a) * 5, math.sin(a) * 5, 0.3); sc.collection.objects.link(e)
bpy.ops.object.light_add(type='SUN', rotation=(math.radians(45), 0, math.radians(20))); bpy.context.object.data.energy = 3
bpy.ops.object.light_add(type='AREA', location=(2, -3, 4)); bpy.context.object.data.energy = 400; bpy.context.object.data.size = 1.5
bpy.ops.object.camera_add(location=(9, -9, 6)); cam = bpy.context.object
t = cam.constraints.new('TRACK_TO'); t.target = s; sc.camera = cam
bpy.ops.object.select_all(action='DESELECT'); cam.select_set(True); bpy.context.view_layer.objects.active = cam
bpy.ops.constraint.apply(constraint=t.name, owner='OBJECT')
w = bpy.data.worlds.new("W"); sc.world = w; w.color = (0.3, 0.4, 0.6)
sc.frame_start, sc.frame_end = 1, 10
sc.frame_set(1)
for ext in ("usda", "usdz"):
    bpy.ops.wm.usd_export(filepath=os.path.join(out, "zengin." + ext), export_materials=True, use_instancing=True,
                          export_animation=True)
