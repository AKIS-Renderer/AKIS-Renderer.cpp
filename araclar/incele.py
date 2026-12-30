# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 hvkmjij — AKIŞ Renderer araçları
# Sahne özeti: motor, çözünürlük, kareler, kamera, saç/eğri/hacim sayısı.
# kullanım: blender -b sahne.blend --python incele.py
import bpy, sys
sc = bpy.context.scene
ps = sum(1 for o in bpy.data.objects for m in o.modifiers if m.type == 'PARTICLE_SYSTEM' and m.particle_system.settings.type == 'HAIR')
cv = sum(1 for o in bpy.data.objects if o.type == 'CURVES')
gn_hair = sum(1 for o in bpy.data.objects for m in o.modifiers if m.type == 'NODES' and o.type == 'CURVES')
vol = sum(1 for o in bpy.data.objects if o.type == 'VOLUME')
r = sc.render
print("İNCELE", bpy.data.filepath.split('/')[-1], "| motor", r.engine, "| çöz", r.resolution_x, r.resolution_y, r.resolution_percentage,
      "| kare", sc.frame_current, sc.frame_start, sc.frame_end, "| kamera", sc.camera.name if sc.camera else None,
      "| nesne", len(bpy.data.objects), "| parçacık saçı", ps, "| Curves", cv, "| hacim", vol,
      "| view", sc.view_settings.view_transform, "| sahneler", [s.name for s in bpy.data.scenes], flush=True)
