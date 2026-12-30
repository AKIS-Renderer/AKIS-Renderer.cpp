# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 hvkmjij — AKIŞ Renderer araçları
# Karşılaştırma: bir sahneyi Blender motorlarıyla render eder, sonra aynı kareyi AKIŞ için USD'ye aktarır.
# .blend dosyasına kaydetmez.
# kullanım: blender -b sahne.blend --python karsilastir.py -- ÇIKTI_KLASÖRÜ AD SAÇ(1/0) UZUN_KENAR CYCLES_ÖRNEK [KARE]
# çıktı: ÇIKTI/AD_sacli_cycles.png ... ve ÇIKTI/usd/AD_sacli.usdz; son satır "KARŞSONUÇ {json}" (süreler)
# ortam değişkenleri:
#   AKIS_MOTORLAR=CYCLES,EEVEE,WORKBENCH   render alınacak Blender motorları (varsayılan CYCLES,EEVEE)
#   AKIS_SADECE_AKTAR=1                     Blender motorlarıyla render alma, yalnız USD aktar
#   AKIS_AKTARMA=0                          USD aktarma
#   AKIS_SIMPLIFY=1                         ağır sahnelerde Cycles belleğe sığsın diye sadeleştirme
#   AKIS_EXPORTER=yol                       dışa aktarıcı (varsayılan: depodaki blender bridge/exporter/export_usd.py)
import bpy, sys, os, time, runpy, json
a = sys.argv[sys.argv.index('--') + 1:]
OUT, NAME, HAIR, LONG, SPP = a[0], a[1], a[2] == '1', int(a[3]), int(a[4])
if len(a) > 5:
    bpy.context.scene.frame_set(int(a[5]))
EXPORTER = os.environ.get("AKIS_EXPORTER", "") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "blender bridge", "exporter", "export_usd.py")
os.makedirs(OUT, exist_ok=True)
sc = bpy.context.scene
r = sc.render
w0, h0 = r.resolution_x * r.resolution_percentage / 100.0, r.resolution_y * r.resolution_percentage / 100.0
k = LONG / max(w0, h0)
W, H = int(round(w0 * k / 2) * 2), int(round(h0 * k / 2) * 2)
r.resolution_x, r.resolution_y, r.resolution_percentage = W, H, 100
r.use_stamp = False
r.use_compositing = False   # motor karşılaştırması: birleştiricinin renk düzeltmesi/parıltısı karşılaştırmaya girmez
r.image_settings.file_format = 'PNG'
if not HAIR:
    for o in bpy.data.objects:
        for m in o.modifiers:
            if m.type == 'PARTICLE_SYSTEM' and m.particle_system.settings.type == 'HAIR':
                m.show_render = False; m.show_viewport = False
        if o.type == 'CURVES':
            o.hide_render = True; o.hide_viewport = True
res = dict(name=NAME, hair=HAIR, w=W, h=H, frame=sc.frame_current)
tag = "%s_%s" % (NAME, "sacli" if HAIR else "sacsiz")
# Cycles (GPU)
try:
    cp = bpy.context.preferences.addons['cycles'].preferences
    cp.compute_device_type = 'CUDA'; cp.get_devices()
    for d in cp.devices: d.use = (d.type == 'CUDA')
except Exception as e:
    print("KARŞ cycles aygıtı:", e)
if os.environ.get('AKIS_SIMPLIFY'):   # ağır sahne : Cycles belleğe sığsın (önceki Cycles referansıyla aynı)
    r.use_simplify = True; r.simplify_subdivision_render = 6; r.simplify_child_particles_render = 0.5
MOT = () if os.environ.get('AKIS_SADECE_AKTAR') else tuple(x for x in os.environ.get('AKIS_MOTORLAR', 'CYCLES,EEVEE').split(',') if x)
for eng in MOT:
    if eng == 'CYCLES':
        r.engine = 'CYCLES'; sc.cycles.device = 'GPU'; sc.cycles.samples = SPP; sc.cycles.use_denoising = True
        sc.cycles.use_adaptive_sampling = True
    elif eng == 'WORKBENCH':
        r.engine = 'BLENDER_WORKBENCH'
    else:
        r.engine = 'BLENDER_EEVEE' if 'BLENDER_EEVEE' in {e.identifier for e in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items} else 'BLENDER_EEVEE_NEXT'
    r.filepath = os.path.join(OUT, "%s_%s.png" % (tag, eng.lower()))
    t = time.time()
    try:
        bpy.ops.render.render(write_still=True)
        res[eng.lower()] = round(time.time() - t, 2)
    except Exception as e:
        res[eng.lower()] = None; print("KARŞ render hatası", eng, e)
    print("KARŞ", tag, eng, res[eng.lower()], "s", flush=True)
# AKIŞ için USD (tek kare)
if os.environ.get('AKIS_AKTARMA') == '0':
    print("KARŞSONUÇ " + json.dumps(res), flush=True); sys.exit(0)
f = sc.frame_current
usd = os.path.join(OUT, "usd", tag + ".usdz")
os.makedirs(os.path.dirname(usd), exist_ok=True)
t = time.time()
sys.argv = [sys.argv[0], "--", usd, str(f), str(f)]
try:
    runpy.run_path(EXPORTER, run_name="__main__")
    res['export'] = round(time.time() - t, 2)
except SystemExit:
    res['export'] = round(time.time() - t, 2)
except Exception as e:
    import traceback; traceback.print_exc(); res['export'] = None
print("KARŞSONUÇ " + json.dumps(res), flush=True)
