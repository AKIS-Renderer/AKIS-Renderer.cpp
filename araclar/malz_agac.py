# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 hvkmjij — AKIŞ Renderer araçları
# Malzeme düğüm ağacını döker (düğümler, bağlanmamış girdiler, bağlantılar).
# kullanım: blender -b sahne.blend --python malz_agac.py -- MALZEME_ADI [MALZEME_ADI...]
import bpy, sys
a = sys.argv[sys.argv.index('--') + 1:]
for nm in a:
    m = bpy.data.materials.get(nm)
    if m is None:
        print("MA yok", nm, [x.name for x in bpy.data.materials][:40]); continue
    for n in m.node_tree.nodes:
        ins = {i.name: (tuple(round(x,3) for x in i.default_value) if hasattr(i.default_value, '__len__') else round(i.default_value,3)) for i in n.inputs if hasattr(i, 'default_value') and not i.is_linked and i.enabled}
        extra = getattr(n, 'parametrization', '') or getattr(n, 'attribute_name', '') or getattr(n, 'model', '')
        print("MN", nm, "|", n.bl_idname, n.name, extra, ins)
    for l in m.node_tree.links: print("ML", nm, "|", l.from_node.name, l.from_socket.name, "->", l.to_node.name, l.to_socket.name)
