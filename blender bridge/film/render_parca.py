import os
"""Tam render: verilen kare aralığını köprüden (AKIŞ C++) PNG olarak yazar.
kullanım: blender -b sahne.blend --python render_parca.py -- KARE_KLASÖRÜ İLK_KARE SON_KARE [YİNELEME]"""
import sys, os, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import akis_cpp
akis_cpp.register()
import bpy
a = sys.argv[sys.argv.index("--") + 1:]
OUT, F0, F1 = a[0], int(a[1]), int(a[2])
IT = int(a[3]) if len(a) > 3 else 24
SUPER = len(a) > 4 and a[4] == "superfast"
os.makedirs(OUT, exist_ok=True)
sc = bpy.context.scene
sc.render.engine = 'AKIS_CPP'
sc.akis_cpp.iterations = IT; sc.akis_cpp.superfast = SUPER; sc.akis_cpp.denoiser = 'NATIVE' if not SUPER else 'AUTO'
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 1920, 804, 100
sc.render.image_settings.file_format = 'PNG'; sc.render.image_settings.color_mode = 'RGB'; sc.render.image_settings.compression = 30
t0 = time.time()
for f in range(F0, F1 + 1):
    p = os.path.join(OUT, "k%05d.png" % f)
    if os.path.exists(p) and os.path.getsize(p) > 1000:
        continue
    sc.frame_set(f)
    sc.render.filepath = p
    bpy.ops.render.render(write_still=True)
    if (f - F0) % 10 == 0:
        print("İLERLEME %d/%d  %.2f s/kare" % (f - F0 + 1, F1 - F0 + 1, (time.time() - t0) / max(1, f - F0 + 1)), flush=True)
print("PARCA TAMAM %d-%d ortalama %.2f s/kare" % (F0, F1, (time.time() - t0) / (F1 - F0 + 1)), flush=True)
