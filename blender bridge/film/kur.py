import os
"""SON SİNYAL — sahne kurucu (Blender 5.2, köprü uyumlu). Her şey yordamsal.
kullanım: blender -b --python kur.py -- [ÇIKTI.blend] [statik]"""
import sys, os, math, random, time
T0 = time.time()
def T(ad): print("SÜRE %-12s %6.1f s" % (ad, time.time() - T0), flush=True)
import bpy, bmesh
import numpy as np
from mathutils import Vector, Matrix, Euler, Quaternion

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kopru as K
D = os.path.join(HERE, "dokular")
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
CIKTI = argv[0] if argv else os.path.join(HERE, "son_sinyal.blend")
STATIK = "statik" in argv
FPS = 24
random.seed(11); rng = np.random.default_rng(11)

sc = bpy.context.scene
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
for m in list(bpy.data.materials): bpy.data.materials.remove(m)
for im in list(bpy.data.images):
    if im.users == 0: bpy.data.images.remove(im)
sc.render.fps = FPS; sc.frame_start = 1; sc.frame_end = 7200
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 1920, 804, 100
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import akis_cpp
try:
    akis_cpp.register()
except Exception: pass
sc.render.engine = 'AKIS_CPP'
sc.akis_cpp.iterations = 32; sc.akis_cpp.superfast = False
sc.view_settings.view_transform = 'AgX'; sc.view_settings.look = 'AgX - Punchy'; sc.view_settings.exposure = 0.7
sc.render.film_transparent = False

# ------------------------------------------------------------------ malzemeler
M = {}
M["kum"] = K.malzeme("kum", D, "kum_c", "kum_rm", "kum_n")
M["zemin"] = K.malzeme("zemin", D, "zemin_c", "zemin_rm", "zemin_n")
M["kaya"] = K.malzeme("kaya", D, "kaya_c", "kaya_rm", "kaya_n")
M["pas"] = K.malzeme("pas", D, "pas_c", "pas_rm", "pas_n")
M["govde"] = K.malzeme("govde", D, "govde_c", "govde_rm", "govde_n")
M["govde_acik"] = K.malzeme("govde_acik", D, "govde_acik_c", "govde_acik_rm", "govde_acik_n")
M["avci"] = K.malzeme("avci", D, "avci_c", "avci_rm", "avci_n")
M["cop"] = K.malzeme("cop", D, "cop_c", "cop_rm", "cop_n")
M["beton"] = K.malzeme("beton", D, "beton_c", "beton_rm", "beton_n")
M["beton_koyu"] = K.malzeme("beton_koyu", D, "beton_koyu_c", "beton_koyu_rm", "beton_koyu_n")
M["cephe"] = K.malzeme("cephe", D, "cephe_c", "cephe_rm", "cephe_n")
M["cephe_koyu"] = K.malzeme("cephe_koyu", D, "cephe_koyu_c", "cephe_koyu_rm", "cephe_koyu_n")
M["goz"] = K.duz_malzeme("goz", (0.02, 0.03, 0.04), 0.08, 0.0, (0.25, 0.9, 1.0), 4.0)
M["goz_kirmizi"] = K.duz_malzeme("goz_kirmizi", (0.05, 0.01, 0.01), 0.1, 0.0, (1.0, 0.08, 0.03), 6.0)
M["cekirdek"] = K.duz_malzeme("cekirdek", (0.1, 0.9, 1.0), 0.15, 0.0, (0.2, 0.95, 1.0), 5.0)
M["lamba"] = K.duz_malzeme("lamba", (0.9, 0.85, 0.7), 0.2, 0.0, (1.0, 0.85, 0.55), 8.0)
M["mermi"] = K.duz_malzeme("mermi", (1.0, 0.6, 0.2), 0.3, 0.0, (1.0, 0.55, 0.15), 15.0)
M["ates"] = K.duz_malzeme("ates", (1.0, 0.4, 0.1), 0.5, 0.0, (1.0, 0.45, 0.1), 5.0)
M["isik_kirmizi"] = K.duz_malzeme("isik_kirmizi", (0.3, 0.02, 0.02), 0.3, 0.0, (1.0, 0.05, 0.02), 15.0)
M["kablo"] = K.duz_malzeme("kablo", (0.05, 0.05, 0.05), 0.6, 0.0)
M["siyah"] = K.duz_malzeme("siyah", (0.0, 0.0, 0.0), 0.9, 0.0)
M["baslik"] = K.duz_malzeme("baslik", (0.0, 0.0, 0.0), 0.5, 0.0, (1.0, 0.82, 0.55), 3.0)
M["demir"] = K.duz_malzeme("demir", (0.25, 0.26, 0.28), 0.45, 0.9)
M["kiri"] = K.malzeme("kiri", D, "cop_c", "cop_rm", "cop_n")
T("malzeme")

def toz_malzeme(ad, renk=(0.62, 0.48, 0.32)):
    m = K.duz_malzeme(ad, renk, 0.95, 0.0, parlak=0.1)
    nt = m.node_tree; v = nt.nodes.new("ShaderNodeTexNoise"); v.inputs["Scale"].default_value = 8; v.inputs["Detail"].default_value = 3
    b = nt.nodes["Principled BSDF"]; v.location = (-500, 0)
    return m


# ------------------------------------------------------------------ dünya, ışık
dome = K.gok_kubbe(D, K.GOK_DONME)
sun = K.gunes(K.GUNES_AZ, 9.0, enerji=12.0, renk=(1.0, 0.66, 0.40), aci=1.2)
dolgu = K.gunes(K.GUNES_AZ + 150, 38.0, enerji=3.6, renk=(0.6, 0.7, 1.0), aci=8.0, ad="dolgu"); dolgu.data.use_shadow = False
sun_disk = K.gunes_diski(K.GUNES_AZ, 9.0)
w = bpy.data.worlds.new("dunya"); sc.world = w; w.use_nodes = True; nt = w.node_tree
env = nt.nodes.new("ShaderNodeTexEnvironment"); env.image = K.img(D, "gokyuzu")
nt.links.new(env.outputs["Color"], nt.nodes["Background"].inputs["Color"]); nt.nodes["Background"].inputs["Strength"].default_value = 2.3
# alçak toz pusuna katmanları (yerden 0-25 m), kamera yükseldikçe dağılır
K.fog_kutu("pus_1", (-40, 0, 14), (1000, 600, 28), 0.00035, (0.95, 0.78, 0.6), 0.55, mat_ad="pus1")
K.fog_kutu("pus_2", (-40, 0, 5), (1000, 600, 10), 0.0005, (0.97, 0.8, 0.62), 0.55, mat_ad="pus2")

# ------------------------------------------------------------------ arazi
arazi = K.arazi_mesh("arazi", -520, 520, -320, 320, 2.5, M["kum"], M["zemin"], delik=(-130, -82, -16, 16))
# yol koridoru: ince şerit (ana araziden aynı bölge silinir)
koridor = K.arazi_mesh("koridor", -320, 420, -60, 60, 1.0, M["kum"], M["zemin"], delik=(-130, -82, -16, 16))
# ana araziden koridoru ve kanyonu çıkar
import numpy as _np
cs = _np.zeros(len(arazi.data.polygons) * 3); arazi.data.polygons.foreach_get("center", cs); cs = cs.reshape(-1, 3)
rm = ~(((cs[:, 0] > -320) & (cs[:, 0] < 420) & (_np.abs(cs[:, 1]) < 60)))
bmesh_rm = __import__("bmesh"); bm = bmesh_rm.new(); bm.from_mesh(arazi.data); bm.verts.ensure_lookup_table()
del_f = [f for f, k in zip(bm.faces, rm) if not k]; bmesh_rm.ops.delete(bm, geom=del_f, context="FACES"); bm.to_mesh(arazi.data); bm.free(); arazi.data.update()
arazi_k = K.arazi_mesh("arazi_kanyon", -130, -82, -16, 16, 0.5, M["kum"], M["kaya"])
c = np.array([p.center for p in arazi_k.data.polygons])
mi = (np.abs(c[:, 0] - (-98)) < 4.0).astype(np.int32) + 0
c2 = c.copy(); Hc = K.H(c2[:, 0], c2[:, 1])
mi = ((Hc < -0.8) | (np.abs(c2[:, 1]) > 11)).astype(np.int32)
arazi_k.data.polygons.foreach_set("material_index", mi)
T("arazi")

# kayalar (kanyon kenarları, çöl)
kayalar = []
def kaya_olustur(ad, konum, boy, mal, tohum):
    bm = bmesh.new(); bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1.0)
    r = np.random.default_rng(tohum)
    for v in bm.verts:
        v.co *= 0.75 + 0.5 * r.random()
        v.co.x *= boy[0]; v.co.y *= boy[1]; v.co.z *= boy[2]
    me = bpy.data.meshes.new(ad); bm.to_mesh(me); bm.free(); me.update()
    ob = bpy.data.objects.new(ad, me); sc.collection.objects.link(ob); ob.location = konum
    me.materials.append(mal)
    co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co)
    lv = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", lv)
    uvl = me.uv_layers.new(name="UVMap"); uvl.data.foreach_set("uv", (co.reshape(-1, 3)[lv, :2] / 6.0).ravel().astype(np.float32))
    for p in me.polygons: p.use_smooth = True
    return ob

for i in range(46):
    x = random.uniform(-480, 20); y = random.choice([-1, 1]) * random.uniform(14, 60)
    s = random.uniform(0.8, 2.8)
    kayalar.append(kaya_olustur("kaya_%02d" % i, (x, y, float(K.H(x, y)) - s * 0.35), (s, s * random.uniform(0.7, 1.3), s * 0.7), M["kaya"], i))
for i in range(26):
    x = random.uniform(-126, -86); y = random.choice([-1, 1]) * random.uniform(11.5, 13.5)
    s = random.uniform(1.0, 2.2)
    kayalar.append(kaya_olustur("kyk_%02d" % i, (x, y, float(K.H(x, y)) - s * 0.3), (s, s, s * 0.8), M["kaya"], 100 + i))
kayalar = K.birlestir("kayalar", kayalar); K.uv_kup(kayalar, 6.0)
# kanyondaki sığınma kayası (rover arkasına saklanır) ve yıkılacak kaya sütunu
saklak = kaya_olustur("saklakaya", (-104.5, -9.5, float(K.H(-104.5, -9.5)) + 1.2), (2.6, 2.0, 2.8), M["kaya"], 7); K.uv_kup(saklak, 4.0)
sutun = kaya_olustur("kayasutun", (-111, 9.0, float(K.H(-111, 9.0)) + 4.5), (1.8, 1.8, 5.5), M["kaya"], 8); K.uv_kup(sutun, 4.0)
T("kayalar")

# ------------------------------------------------------------------ enkaz (çölde gömülü nakliyeci)
def enkaz():
    par = []
    gov = K.kutu("enk_gov", (3.2, 9.5, 3.0), (0, 0, 0), M["govde"], 0.12); gov.rotation_euler = (0.12, 0.0, 0.25); par.append(gov)
    kabin = K.kutu("enk_kabin", (3.0, 2.6, 2.4), (0, 3.4, 2.3), M["cop"], 0.1); kabin.rotation_euler = (0.12, 0.0, 0.25); par.append(kabin)
    for k in range(6):
        w_ = K.silindir("enk_tk%d" % k, 0.8, 0.6, (-1.6 if k % 2 else 1.6, -3.5 + k * 1.4, -1.1), M["kiri"], 20); par.append(w_)
    for k in range(5):
        pl = K.kutu("enk_pl%d" % k, (2.2, 1.6, 0.15), (random.uniform(-1.5, 1.5), random.uniform(-3, 3), 1.7 + random.uniform(0, 0.6)), M["cop"], 0.03)
        pl.rotation_euler = (random.uniform(-0.4, 0.4), random.uniform(-0.3, 0.3), random.uniform(0, 3)); par.append(pl)
    ob = K.birlestir("enkaz", par); K.uv_kup(ob, 4.0)
    ob.location = (-205.5, 18.0, float(K.H(-205.5, 18.0)) + 0.2); ob.rotation_euler = (0, 0, math.radians(-60))
    return ob
enk = enkaz()
# çekirdek yuvası (enkazın yanında, açık bir panel içinde)
cek_yuva = K.kutu("cekirdek_yuva", (0.9, 0.9, 0.7), (-206.8, 16.4, float(K.H(-206.8, 16.4)) + 0.35), M["cop"], 0.05)
cek_leviz = K.kutu("cekirdek_leviz", (1.6, 1.4, 0.12), (-206.8, 16.4, float(K.H(-206.8, 16.4)) + 0.06), M["cop"], 0.02)
cekirdek = K.kure("cekirdek", 0.26, (-206.8, 16.4, float(K.H(-206.8, 16.4)) + 1.0), M["cekirdek"], 32)
cekirdek.scale = (1.0, 1.0, 1.35)
cek_isik = K.isik("cekirdek_isik", 'POINT', (-206.8, 16.4, float(K.H(-206.8, 16.4)) + 1.1), 180, (0.2, 0.9, 1.0), 0.25)
cek_halka = K.silindir("cekirdek_halka", 0.42, 0.1, (-206.8, 16.4, float(K.H(-206.8, 16.4)) + 0.95), M["demir"], 32)
T("enkaz")

# ------------------------------------------------------------------ hurda alanı
def hurda_alani():
    par = []
    for i in range(60):
        x = random.uniform(-62, -24); y = random.uniform(-30, 22)
        if -52 < x < -40 and -14 < y < -4: continue
        s = random.uniform(0.5, 2.2)
        b = K.kutu("hd_%d" % i, (s * random.uniform(0.6, 1.4), s, s * random.uniform(0.3, 0.9)), (x, y, float(K.H(x, y)) + s * 0.25), random.choice([M["pas"], M["govde"], M["cop"], M["kiri"]]), 0.04)
        b.rotation_euler = (random.uniform(-0.5, 0.5), random.uniform(-0.5, 0.5), random.uniform(0, 6.3)); par.append(b)
    ob = K.birlestir("hurdalar", par); K.uv_kup(ob, 3.0)
    return ob
hurda = hurda_alani()
# rover'ın saklandığı büyük enkaz (hurda alanında)
def buyuk_enkaz():
    par = []
    g = K.kutu("be_gov", (4.0, 11.0, 3.4), (0, 0, 0), M["pas"], 0.12); par.append(g)
    k = K.kutu("be_kab", (3.8, 3.0, 2.8), (0, 3.8, 2.9), M["govde"], 0.1); par.append(k)
    for q in range(5):
        p = K.kutu("be_pl%d" % q, (3.0, 2.0, 0.2), (random.uniform(-1, 1), random.uniform(-4, 4), 2.4), M["cop"], 0.03)
        p.rotation_euler = (random.uniform(-0.5, 0.5), random.uniform(-0.4, 0.4), random.uniform(0, 3)); par.append(p)
    ob = K.birlestir("buyuk_enkaz", par); K.uv_kup(ob, 4.0)
    ob.location = (-47.5, -12.5, float(K.H(-47.5, -12.5)) + 1.3); ob.rotation_euler = (0.08, 0.0, math.radians(100))
    return ob
benk = buyuk_enkaz()
# hurda alanındaki vinir iskelesi (rover'ın halatla kaçtığı)
gis = []
for sx, sy in ((-60, -2), (-60, -16)):
    gis.append(K.silindir("gis_d", 0.35, 14, (sx, sy, float(K.H(sx, sy)) + 7), M["kiri"], 12))
gis.append(K.kutu("gis_kiriş", (0.5, 15.0, 0.5), (-60, -9, float(K.H(-60, -9)) + 14.0), M["kiri"], 0.03))
gis.append(K.kutu("gis_kiriş2", (0.4, 15.0, 0.4), (-60, -9, float(K.H(-60, -9)) + 12.0), M["kiri"], 0.03))
for q in range(5):
    gis.append(K.kutu("gis_cap%d" % q, (0.3, 0.3, 2.4), (-60, -15.5 + q * 3.2, float(K.H(-60, -9)) + 13.0), M["kiri"], 0.02))
gisakelesi = K.birlestir("gisele", gis); K.uv_kup(gisakelesi, 3.0)
T("hurda")

# ------------------------------------------------------------------ kent
def bina(ad, x, y, w, d, h, mal, tohum):
    r = np.random.default_rng(tohum); par = []
    z0 = 0.0
    par.append(K.kutu(ad + "_a", (w, d, h * 0.55), (0, 0, z0 + h * 0.275), mal, 0.0))
    if r.random() < 0.85:
        par.append(K.kutu(ad + "_b", (w * r.uniform(0.55, 0.9), d * r.uniform(0.55, 0.9), h * 0.3), (r.uniform(-0.2, 0.2) * w, r.uniform(-0.2, 0.2) * d, z0 + h * 0.55 + h * 0.15), mal, 0.0))
    if r.random() < 0.5:
        par.append(K.kutu(ad + "_c", (w * r.uniform(0.3, 0.6), d * r.uniform(0.3, 0.6), h * 0.18), (r.uniform(-0.3, 0.3) * w, r.uniform(-0.3, 0.3) * d, z0 + h * 0.85 + h * 0.09), mal, 0.0))
    ob = K.birlestir(ad, par); ob.location = (x, y, 0); return ob
bin_ = []
n = 0
for x in range(12, 312, 18):
    for sy in (-1, 1):
        for row, yy in enumerate((22, 44, 70, 100)):
            if random.random() < 0.18: continue
            if abs(x - 124) < 16 and sy < 0 and row == 0: continue        # eğik kule yeri
            if abs(x - K.FENER[0]) < 40 and abs(sy * yy - K.FENER[1]) < 40: continue
            w = random.uniform(9, 15); d = random.uniform(9, 15); h = random.uniform(12, 48) * (1.0 if row else 1.2)
            bin_.append(bina("bina_%03d" % n, x + random.uniform(-3, 3), sy * yy + random.uniform(-3, 3), w, d, h, M["cephe"] if random.random() < 0.7 else M["cephe_koyu"], n)); n += 1
sehir = K.birlestir("sehir", bin_); K.uv_kup(sehir, 12.0)
# moloz yığınları ve kırık duvarlar
mol = []
for i in range(90):
    x = random.uniform(8, 330); y = random.choice([-1, 1]) * random.uniform(10, 120)
    s = random.uniform(1.2, 4.5)
    mol.append(kaya_olustur("mlz_%d" % i, (x, y, s * 0.15), (s, s * random.uniform(0.6, 1.4), s * 0.45), M["beton"], 300 + i))
for i in range(40):
    x = random.uniform(10, 320); y = random.uniform(-10, 10)
    s = random.uniform(0.4, 1.2)
    mol.append(kaya_olustur("mlz2_%d" % i, (x, y, s * 0.1), (s, s, s * 0.5), M["beton_koyu"], 500 + i))
moloz = K.birlestir("moloz", mol); K.uv_kup(moloz, 6.0)
# ana cadde üzerinde devrilmiş taşıt / bloklar (kamera önü engeller)
cadde = []
for i, (x, y, a) in enumerate(((40, -6, 20), (75, 7, -35), (165, -8, 60), (210, 5, 10), (250, -7, 80))):
    b = K.kutu("cde_%d" % i, (2.2, 5.5, 1.6), (x, y, 0.8), M["govde"], 0.1); b.rotation_euler = (0, 0, math.radians(a)); cadde.append(b)
    b2 = K.kutu("cdek_%d" % i, (2.0, 2.0, 1.5), (x, y, 2.3), M["cop"], 0.08); b2.rotation_euler = (0, 0, math.radians(a)); cadde.append(b2)
caddetas = K.birlestir("caddetasitlari", cadde); K.uv_kup(caddetas, 3.0)
T("sehir")

# ------------------------------------------------------------------ eğik kule (tuzak)
KULE = (124.0, -16.0)
kule_kok = K.bos("kule_kok", (KULE[0], KULE[1] - 6.0, 0.0))       # pivot: -y kenarı, zemin
kule_gov = K.kutu("kule_govde", (12.0, 12.0, 52.0), (0, 6.0, 8.0 + 26.0), M["cephe_koyu"], 0.0)
kule_tepe = K.kutu("kule_tepe", (7, 7, 6), (0, 6.0, 8.0 + 55.0), M["beton"], 0.0)
kule_cati = K.kutu("kule_cati", (9, 9, 1.0), (0, 6.0, 8.0 + 52.5), M["beton_koyu"], 0.0)
for o in (kule_gov, kule_tepe, kule_cati): o.location = (o.location.x + KULE[0], o.location.y + KULE[1] - 6.0, o.location.z)
kule = K.birlestir("kule", [kule_gov, kule_tepe, kule_cati]); K.uv_kup(kule, 12.0)
K.cocuk(kule, kule_kok)                                 # pivot etrafında döner, konum korunur
kolonlar = []
for i, (dx, dy) in enumerate(((-5.2, 1.2), (5.2, 1.2), (-5.2, 10.8), (5.2, 10.8))):
    c = K.silindir("kolon_%d" % i, 0.9, 8.5, (KULE[0] + dx, KULE[1] - 6 + dy, 4.25), M["beton"], 16); kolonlar.append(c)
kolon_kirik = [K.kutu("kolon_kr%d" % i, (1.6, 1.6, 1.2), (KULE[0] + dx, KULE[1] - 6 + dy, 0.6), M["beton"], 0.05) for i, (dx, dy) in enumerate(((-5.2, 1.2), (5.2, 1.2)))]
T("kule")

# ------------------------------------------------------------------ fener kulesi
FX, FY = K.FENER; FZ = float(K.H(FX, FY))
fener_par = []
for k in range(10):
    z0 = k * 3.6; r0 = 2.6 - 0.18 * k
    fener_par.append(K.silindir("fn_halka%d" % k, r0, 0.35, (0, 0, z0), M["demir"], 24))
    for j in range(4):
        a = j * math.pi / 2 + k * 0.3
        fener_par.append(K.silindir("fn_bacak%d_%d" % (k, j), 0.12, 3.6, (math.cos(a) * (r0 - 0.35), math.sin(a) * (r0 - 0.35), z0 + 1.8), M["kiri"], 8))
fener_par.append(K.kutu("fn_taban", (4.5, 4.5, 1.2), (0, 0, 0.6), M["beton_koyu"], 0.05))
fener_par.append(K.kutu("fn_yuva", (1.2, 1.2, 1.0), (0, 2.6, 1.7), M["cop"], 0.05))
fener_par.append(K.silindir("fn_tepe", 0.9, 2.2, (0, 0, 37.5), M["demir"], 24))
fener = K.birlestir("fener", fener_par); K.uv_kup(fener, 4.0); fener.location = (FX, FY, FZ)
fn_yuva = K.kutu("fener_yuva", (0.7, 0.7, 0.7), (FX, FY + 2.6, FZ + 2.1), M["demir"], 0.03)
fn_yuva.rotation_euler = (0, 0, math.radians(-90))
fn_goz = K.kure("fener_goz", 0.55, (FX, FY, FZ + 38.6), M["goz"].copy(), 24)
fn_goz.data.materials[0] = K.duz_malzeme("fener_goz_m", (0.05, 0.06, 0.07), 0.2, 0.0, (0.3, 0.95, 1.0), 0.0)
fn_isin = K.silindir("fener_isin", 0.7, 170, (FX, FY, FZ + 38 + 85), K.duz_malzeme("isin", (0.2, 0.9, 1.0), 0.5, 0.0, (0.3, 0.95, 1.0), 2.5, alfa=1.0), 24)
fn_isin.visible_shadow = False; K.gizle(fn_isin)
fn_isik = K.isik("fener_isik", 'POINT', (FX, FY, FZ + 38.6), 0, (0.3, 0.95, 1.0), 0.6)
T("fener")

# ------------------------------------------------------------------ diğer keşif robotları (son sahne)
DIGER = [(300, 95), (285, 20), (355, 100), (250, 70), (215, -40), (190, 60), (380, 30), (160, 95), (90, 60), (310, 130), (120, -50), (60, 80)]
diger_gozler = []
T("diger")

import karakter as KR
rover = KR.rover_kur(M, "rover")
avci = KR.yuruyucu_kur(M, "avci")
rover["iz"] = KR.iz_hacmi("rover_toz", rover["kok"], (0, -1.7, 0.9), (2.4, 4.2, 1.8))
avci["iz"] = KR.iz_hacmi("avci_toz", avci["kok"], (0, -4.5, 2.6), (5.5, 11, 5))
diger = [KR.rover_kur(M, "diger%d" % i, diger=True) for i in range(len(DIGER))]
toz = []; enk = KR.enkaz_havuzu(24, M["beton"]); enk2 = KR.enkaz_havuzu(16, M["kiri"]); [K.gizle(o) for o in enk + enk2]
hacimler = KR.hacim_havuzu(["bulut_a", "bulut_b", "bulut_c"])
mermi = KR.mermi_havuzu(6); patlama = KR.patlama_havuzu(6)
harpu = K.silindir("zıpkın", 0.05, 1.0, (0, 0, -100), M["demir"], 8); harpu.visible_shadow = False; K.gizle(harpu)
kamera = K.kamera("kamera", 35.0); kamera.data.dof.use_dof = True
print("ÇEVRE bitti", len(bpy.data.objects), "nesne", flush=True)

if STATIK:
    rover["kok"].location = (-222.0, 12.0, float(K.H(-222, 12))); rover["kok"].rotation_euler = (0, 0, math.radians(-70))
    avci["kok"].location = (-212.0, 4.0, float(K.H(-212, 4)) + 5.2); avci["kok"].rotation_euler = (0, 0, math.radians(-80))
    for i, (x, y) in enumerate(DIGER):
        diger[i]["kok"].location = (x, y, float(K.H(x, y))); diger[i]["kok"].rotation_euler = (0, 0, random.uniform(0, 6.3))
    bpy.ops.wm.save_as_mainfile(filepath=CIKTI); print("KAYDET", CIKTI, flush=True); sys.exit(0)

# ------------------------------------------------------------------ animasyon + kamera
import anim, kamera as KM
sahne = dict(enk=enk + enk2, sutun=sutun, kolonlar=kolonlar, kolon_kirik=kolon_kirik, harpu=harpu, kule_kok=kule_kok,
             cekirdek=cekirdek, cek_isik=cek_isik, fn_isin=fn_isin, fn_goz_m=fn_goz.data.materials[0], fn_isik=fn_isik,
             olay_dosya=os.path.join(HERE, "olaylar.json"))
R, W, olay = anim.hepsi(rover, avci, diger, dict(toz=toz, enk=enk + enk2, mermi=mermi, patlama=patlama, hacim=hacimler), sahne, DIGER)
print("ANİMASYON bitti", len(olay), "olay", flush=True)
KM.kamera_yaz(kamera, R, W)
print("KAMERA bitti", flush=True)

# başlık yazısı: açılış planının görüş doğrultusunda
KM.self_t[0], KM.self_t[1] = 72, 480; d0 = KM.PLANLAR[0][2](72, R, W); yon_ = (d0["look"] - d0["pos"]).normalized()
baslik = K.metin("baslik", "SON SİNYAL", 2.6, M["baslik"], kaldir=0.02); baslik.location = d0["pos"] + yon_ * 45.0 + Vector((0, 0, 3.2))
baslik.rotation_euler = (-yon_).to_track_quat('Z', 'Y').to_euler(); baslik.visible_shadow = False
# (alt başlık kaldırıldı: küçük yazı köprüde bozuk triangüle ediliyordu)
for f, v in ((1, 0.0), (150, 0.0), (240, 2.6), (400, 2.6), (440, 0.0), (7200, 0.0)):
    b_ = M["baslik"].node_tree.nodes["Principled BSDF"].inputs["Emission Strength"]; b_.default_value = v; b_.keyframe_insert("default_value", frame=f)

# jenerik: kara kutu içinde kayan yazı
kutu_kara = K.kutu("jenerik_kutu", (60, 60, 40), (0, 20, 1000), M["siyah"]); kutu_kara.visible_shadow = False
satirlar = ["SON SİNYAL", "", "", "P-07", "", "AVCI", "", "", "yönetim · senaryo · görüntü yönetimi", "ZCode", "",
            "sahne ve animasyon", "Blender 5.2 · yordamsal kurulum", "", "render", "AKIŞ Renderer · AKIŞ C++ Blender köprüsü", "",
            "dokular", "numpy · tamamen yordamsal", "", "müzik ve ses tasarımı", "numpy sentezi", "",
            "çekirdek katkısı", "emisyon dokusu desteği (GBUF_FS)", "", "hiçbir hazır model, doku ya da ses kullanılmadı", "",
            "", "teşekkürler", "izlediğiniz için", "", "", "", "SON"]
M["jenerik_m"] = K.duz_malzeme("jenerik_m", (0.0, 0.0, 0.0), 0.5, 0.0, (1.0, 0.86, 0.62), 5.0)
met = K.metin("jenerik", "\n".join(satirlar), 0.38, M["jenerik_m"], kaldir=0.01, font="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
met.rotation_euler = (math.pi / 2, 0, 0); met.visible_shadow = False
met.location = (0, 18.0, 985.0); met.keyframe_insert("location", frame=6240)
met.location = (0, 18.0, 1018.0); met.keyframe_insert("location", frame=7150)
K.dogrusal_yap(met.animation_data)

bpy.ops.wm.save_as_mainfile(filepath=CIKTI); print("KAYDET", CIKTI, flush=True)
