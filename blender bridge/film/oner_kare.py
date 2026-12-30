import os
"""Belirli kareleri köprüden (AKIŞ C++) çizer.
kullanım: blender -b sahne.blend --python oner_kare.py -- ÇIKTI_KLASÖRÜ GENİŞLİK YİNELEME kare1 kare2 ..."""
import sys, os, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import akis_cpp
akis_cpp.register()
import bpy
a = sys.argv[sys.argv.index("--") + 1:]
OUT, RES, IT = a[0], int(a[1]), int(a[2]); frames = [int(x) for x in a[3:]]
os.makedirs(OUT, exist_ok=True)
sc = bpy.context.scene
sc.render.engine = 'AKIS_CPP'; sc.akis_cpp.iterations = IT
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = RES, int(round(RES * 804 / 1920)), 100
sc.render.image_settings.file_format = 'PNG'
toplam = 0.0
for f in frames:
    sc.frame_set(f)
    sc.render.filepath = os.path.join(OUT, "k%05d.png" % f)
    t = time.time(); bpy.ops.render.render(write_still=True); dt = time.time() - t; toplam += dt
    print("KARE %d %.2f s" % (f, dt), flush=True)
print("ORTALAMA %.2f s  TAMAM" % (toplam / len(frames)), flush=True)
