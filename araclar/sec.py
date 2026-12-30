# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 hvkmjij — AKIŞ Renderer araçları
# Kameradan seçilen ekran noktalarına ışın atar: isabet eden nesne, malzeme, uzaklık, kamera görünürlüğü.
# kullanım: blender -b sahne.blend --python sec.py -- KARE u,v u,v ...   (u,v: 0..1, sol üstten)
import bpy, sys
a = sys.argv[sys.argv.index('--') + 1:]
sc = bpy.context.scene; sc.frame_set(int(a[0]))
dg = bpy.context.evaluated_depsgraph_get()
cam = sc.camera.evaluated_get(dg); fr = cam.data.view_frame(scene=sc); M = cam.matrix_world
ortho = cam.data.type == 'ORTHO'
for uv in a[1:]:
    u, v = map(float, uv.split(','))
    tl, tr, br, bl = fr[3], fr[0], fr[1], fr[2]
    pc = tl + (tr - tl) * u + (bl - tl) * v
    if ortho:
        o = M @ pc; d = (M.to_3x3() @ __import__('mathutils').Vector((0, 0, -1))).normalized()
    else:
        o = M.translation.copy(); d = (M.to_3x3() @ pc).normalized()
    p = o.copy(); hits = []
    for _ in range(4):
        hit, loc, nrm, idx, ob, mw = sc.ray_cast(dg, p, d)
        if not hit: break
        mats = [s.material for s in ob.material_slots]
        mi = ob.data.polygons[idx].material_index if ob.type == 'MESH' and idx < len(ob.data.polygons) else 0
        m = mats[mi] if mi < len(mats) else None
        info = None
        if m:
            info = dict(blend=getattr(m, 'blend_method', None), surface_render_method=getattr(m, 'surface_render_method', None))
            if m.node_tree:
                info['düğüm'] = sorted({n.bl_idname.replace('ShaderNode', '') for n in m.node_tree.nodes})[:12]
        hits.append((ob.name, m.name if m else None, round((loc - o).length, 2), 'kam' if ob.visible_camera else 'KAMGİZLİ', info))
        p = loc + d * 1e-3
    print('SEC', uv, hits, flush=True)
