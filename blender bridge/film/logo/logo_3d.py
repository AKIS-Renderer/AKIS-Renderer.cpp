import os
"""AKIŞ logosunu 2B (akis_logo.svg) tasarımının 3B kopyası olarak kurar ve köprüden çizer (1920x1080).
Koordinatlar SVG pikselleri: X = x*S, Z = (210 - y)*S (210 = işaretin dikey ortası)."""
import sys, math, bpy
from mathutils import Vector
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")); import akis_cpp; akis_cpp.register()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); import kopru as K
sc = bpy.context.scene
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
S = 1.0 / 150.0
KENAR = 0.07                 # dış marj: çerçeve genişliğinin %7'i (sol = sağ, üst = alt)


def emis(ad, renk, guc): return K.duz_malzeme(ad, (0, 0, 0), 0.4, 0.0, renk, guc)


def P(x, y): return ((x + 60) * S, 0.0, (210 - (y + 40)) * S)      # SVG'deki translate(60,40)


def serit(ad, segs, cap, mat):
    """segs: [(başlangıç, kontrol, bitiş), ...] ikinci derece Bezier parçaları; cap: SVG stroke yarıçapı (px)."""
    cu = bpy.data.curves.new(ad, 'CURVE'); cu.dimensions = '3D'; cu.bevel_depth = cap * S; cu.bevel_resolution = 6; cu.fill_mode = 'FULL'
    sp = cu.splines.new('POLY'); n = 40 * len(segs); sp.points.add(n - 1)
    for k, (p0, p1, p2) in enumerate(segs):
        for i in range(40):
            t = i / 40.0
            q = (1 - t) ** 2 * Vector(P(*p0)) + 2 * (1 - t) * t * Vector(P(*p1)) + t * t * Vector(P(*p2))
            sp.points[k * 40 + i].co = (q.x, q.y, q.z, 1.0)
    ob = bpy.data.objects.new(ad, cu); sc.collection.objects.link(ob); cu.materials.append(mat); return ob


def metin(ad, yazi, px, mal, font, sol=None, orta_y=None):
    t = K.metin(ad, yazi, px * S, mal, kaldir=0.012, font=font); t.rotation_euler = (math.radians(90), 0, 0); t.location = (0, 0, 0)
    metin.nesneler.append((t, sol, orta_y)); return t
metin.nesneler = []


m1 = emis("m1", (0.25, 0.85, 1.0), 3.0); m2 = emis("m2", (0.55, 0.42, 1.0), 2.6); m3 = emis("m3", (1.0, 0.68, 0.25), 2.6)
mb = emis("mb", (0.9, 0.5, 1.0), 2.4); mt = emis("mt", (1.0, 0.98, 0.95), 14.0)
my = emis("my", (0.95, 0.94, 0.92), 3.2); mr = emis("mr", (0.56, 0.64, 0.72), 2.4); ma = emis("ma", (0.36, 0.42, 0.49), 1.6)
# işaret: SVG'deki dört yol
serit("a1", [((20, 320), (70, 160), (160, 20)), ((160, 20), (250, 160), (300, 320))], 13, m1)
serit("a2", [((70, 320), (110, 190), (160, 90)), ((160, 90), (210, 190), (250, 320))], 8, m2)
serit("a3", [((115, 320), (140, 230), (160, 170)), ((160, 170), (180, 230), (205, 320))], 4.5, m3)
serit("ab", [((92, 232), (160, 196), (228, 232))], 9, mb)
K.kure("tepe", 12 * S, P(220, 60), mt, 24)
# yazı: soldan hizalı, dikeyde blok olarak işaretin ortasına (SVG değerlerinden kaydırılmış)
FB = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"; FR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
metin("akis", "AKIŞ", 150, my, FB, sol=440, orta_y=170)
for i, h in enumerate("RENDERER"): metin("r%d" % i, h, 52, mr, FR, orta_y=285)   # x konumları aşağıda harf genişliğine göre atanır

# eğri + yazı nesnelerini gerçek ağa dönüştür (köprü eğri nesnelerini doğru değerlendirmiyor)
dg = bpy.context.evaluated_depsgraph_get()


def cerceve(ob):
    """dünyadaki sınırlayıcı kutu (x0, x1, z0, z1)"""
    ev = ob.evaluated_get(dg); pts = [ev.matrix_world @ Vector(c) for c in ev.bound_box]
    return min(p.x for p in pts), max(p.x for p in pts), min(p.z for p in pts), max(p.z for p in pts)


dg.update(); x = 446 * S
for (t, sol, oy) in metin.nesneler:
    x0, x1, z0, z1 = cerceve(t)
    if sol is None:
        t.location = (x - x0, 0, (210 - oy) * S - (z0 + z1) / 2); x += (x1 - x0) + 18 * S
    else:
        t.location = (sol * S - x0, 0, (210 - oy) * S - (z0 + z1) / 2)
dg.update()
for ob in [o for o in bpy.data.objects if o.type in ('CURVE', 'FONT')]:
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    if len(me.materials) == 0: me.materials.append(ob.data.materials[0])
    mo = bpy.data.objects.new(ob.name + "_m", me); sc.collection.objects.link(mo); mo.matrix_world = ob.matrix_world.copy()
    bpy.data.objects.remove(ob)

# dış marjlar eşit: içerik kutusunu ölç, kamerayı dik açıdan simetrik çerçeveleyecek kadar uzaklaştır
dg.update()
kut = [cerceve(o) for o in bpy.data.objects if o.name.endswith("_m") or o.name == "tepe"]
x0, x1 = min(k[0] for k in kut), max(k[1] for k in kut); z0, z1 = min(k[2] for k in kut), max(k[3] for k in kut)
cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
cam = K.kamera("kamera", 85.0); D = ((x1 - x0) / 2 / (1 - 2 * KENAR)) * 85.0 / 18.0
cam.location = (cx, -D, cz); K.bak(cam, (cx, 0, cz)); cam.data.dof.use_dof = False
print("içerik: x %.2f..%.2f z %.2f..%.2f  kamera mesafesi %.2f" % (x0, x1, z0, z1, D))

# zemin: koyu metal, yansıtıcı (işaretin tabanının hemen altında)
K.kutu("zemin", (400, 400, 0.2), (0, 0, z0 - 0.12), K.duz_malzeme("zemin", (0.010, 0.012, 0.018), 0.7, 0.0, parlak=0.12))
K.isik("dolgu", 'AREA', (cx, -4, 4), 80, (0.5, 0.6, 1.0)); bpy.data.lights["dolgu"].size = 3
K.fog_kutu("pus", (cx, -40, cz), (400, 400, 60.0), 0.012, (0.7, 0.75, 0.9), 0.5)
w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True; w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.004, 0.005, 0.008, 1)
sc.render.engine = 'AKIS_CPP'; sc.akis_cpp.iterations = 48; sc.akis_cpp.denoiser = 'NATIVE'
sc.render.resolution_x, sc.render.resolution_y = 1920, 1080; sc.view_settings.view_transform = 'AgX'; sc.view_settings.look = 'AgX - Punchy'; sc.view_settings.exposure = 0.5
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(os.path.dirname(os.path.abspath(__file__)), "akis_logo_3d.blend"))
sc.render.filepath = os.path.join(os.path.dirname(os.path.abspath(__file__)), "akis_logo_3d.png"); bpy.ops.render.render(write_still=True); print("TAMAM", flush=True)
