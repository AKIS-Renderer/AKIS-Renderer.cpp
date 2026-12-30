import os
"""Önizleme: statik.blend içindeki sahneyi verilen kameralardan düşük çözünürlükte çizer.
kullanım: blender -b sahne.blend --python oner.py -- ÇIKTI_KLASÖRÜ ÇÖZÜNÜRLÜK YİNELEME [kare]
Kameralar: planlar.py içindeki ONER listesi [(ad, konum, hedef, lens, fstop, odak)]"""
import sys, os, time, math, importlib
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import akis_cpp
akis_cpp.register()
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import bpy
from mathutils import Vector
a = sys.argv[sys.argv.index("--") + 1:]
OUT, RES, IT = a[0], int(a[1]), int(a[2])
FRAME = int(a[3]) if len(a) > 3 else None
os.makedirs(OUT, exist_ok=True)
sc = bpy.context.scene
sc.render.engine = 'AKIS_CPP'; sc.akis_cpp.iterations = IT
W = RES; H = int(round(RES * 804 / 1920))
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = W, H, 100
sc.render.image_settings.file_format = 'PNG'
cam = sc.camera; cam.data.dof.use_dof = True
import planlar
importlib.reload(planlar)
if FRAME is not None:
    sc.frame_set(FRAME)
for (ad, konum, hedef, lens, fstop, odak) in planlar.ONER:
    cam.location = konum
    cam.rotation_euler = (Vector(hedef) - Vector(konum)).to_track_quat('-Z', 'Y').to_euler()
    cam.data.lens = lens; cam.data.dof.aperture_fstop = fstop
    cam.data.dof.focus_distance = odak if odak else (Vector(hedef) - Vector(konum)).length
    sc.render.filepath = os.path.join(OUT, ad + ".png")
    t = time.time(); bpy.ops.render.render(write_still=True)
    print("ÖNİZLEME", ad, "%.1f s" % (time.time() - t), flush=True)
print("TAMAM", flush=True)
