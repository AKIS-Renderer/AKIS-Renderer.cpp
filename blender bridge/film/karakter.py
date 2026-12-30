"""SON SİNYAL — karakterler ve efekt havuzları (kopru yardımcılarıyla)."""
import math, random
import bpy
import numpy as np
from mathutils import Vector, Matrix, Euler
import kopru as K


def bagla(ob, parent):
    """Kök henüz orijindeyken kurulan parçayı bağlılar (yerel koordinat geçerli)."""
    ob.parent = parent
    return ob


# ------------------------------------------------------------------ keşif robotu P-07
def rover_kur(M, ad="rover", diger=False):
    R = {"ad": ad}
    kok = K.bos(ad + "_kok"); R["kok"] = kok
    par = []
    if not diger:
        hull = K.kutu(ad + "_govde", (0.9, 1.5, 0.42), (0, 0.05, 0.62), M["pas"], 0.06); par.append(hull)
        ust = K.kutu(ad + "_ust", (0.7, 0.9, 0.22), (0, 0.1, 0.95), M["govde_acik"], 0.04); par.append(ust)
        tampon = K.kutu(ad + "_tampon", (0.8, 0.12, 0.2), (0, 0.85, 0.5), M["cop"], 0.03); par.append(tampon)
        for sx in (-1, 1):
            par.append(K.kutu(ad + "_pod%d" % sx, (0.14, 1.1, 0.3), (sx * 0.5, 0.05, 0.55), M["cop"], 0.03))
            par.append(K.kutu(ad + "_cap%d" % sx, (0.5, 0.08, 0.1), (sx * 0.3, -0.5, 1.0), M["govde"], 0.02))
        govde = K.birlestir(ad + "_gvd", par); K.uv_kup(govde, 2.0)
    else:
        govde = K.kutu(ad + "_gvd", (0.9, 1.5, 0.5), (0, 0.05, 0.66), M["pas"], 0.06)
    bagla(govde, kok)
    # tekerler: göbek boşluğu (yerel X = aks) + silindir
    R["tekerler"] = []
    for i, (x, y) in enumerate(((-0.72, -0.6), (0.72, -0.6), (-0.72, 0.0), (0.72, 0.0), (-0.72, 0.6), (0.72, 0.6))):
        if diger and i in (2, 3): continue
        g = K.bos(ad + "_tk%d" % i, (x, y, 0.33)); g.parent = kok
        sil = K.silindir(ad + "_tks%d" % i, 0.33, 0.24, (0, 0, 0), M["kiri"], 28); sil.rotation_euler = (0, math.pi / 2, 0); bagla(sil, g)
        kap = K.silindir(ad + "_tkk%d" % i, 0.17, 0.26, (0, 0, 0), M["govde_acik"], 16); kap.rotation_euler = (0, math.pi / 2, 0); bagla(kap, g)
        # salınım kolu
        kol = K.silindir(ad + "_tkl%d" % i, 0.05, 0.5, (x * 0.6, y, 0.55), M["govde"], 8); kol.rotation_euler = (0, math.pi / 2, 0); bagla(kol, kok)
        R["tekerler"].append(g)
    # boyun ve göz
    boyun = K.bos(ad + "_boyun", (0, 0.25, 1.06)); boyun.parent = kok; R["boyun"] = boyun
    nk = K.silindir(ad + "_boyun_s", 0.09, 0.3, (0, 0, 0.15), M["govde"], 12); bagla(nk, boyun)
    kafa = K.bos(ad + "_kafa", (0, 0, 0.32)); kafa.parent = boyun; R["kafa"] = kafa
    hd = K.kure(ad + "_kafa_s", 0.24, (0, 0, 0), M["govde"] if not diger else M["govde_acik"], 24); hd.scale = (1.0, 0.9, 0.95); bagla(hd, kafa)
    goz_m = K.duz_malzeme(ad + "_goz_m", (0.02, 0.03, 0.04), 0.08, 0.0, (0.25, 0.9, 1.0), 1.3) if not diger else K.duz_malzeme(ad + "_goz_m", (0.02, 0.03, 0.04), 0.08, 0.0, (0.25, 0.9, 1.0), 0.0)
    goz = K.kure(ad + "_goz", 0.14, (0, 0.17, 0.02), goz_m, 24); goz.scale = (1.0, 0.6, 1.0); bagla(goz, kafa)
    R["goz_m"] = goz_m; R["goz"] = goz
    kapak = K.kutu(ad + "_vizor", (0.5, 0.12, 0.08), (0, 0.12, 0.2), M["cop"], 0.02); bagla(kapak, kafa)
    # anten
    ant = K.bos(ad + "_anten", (-0.25, -0.5, 0.9)); ant.parent = kok; R["anten"] = ant
    as_ = K.silindir(ad + "_anten_s", 0.015, 0.75, (0, 0, 0.375), M["demir"], 6); bagla(as_, ant)
    uc_m = K.duz_malzeme(ad + "_anten_uc_m", (0.3, 0.02, 0.02), 0.3, 0.0, (1.0, 0.05, 0.02), 15.0)
    uc = K.kure(ad + "_anten_uc", 0.045, (0, 0, 0.76), uc_m, 12); bagla(uc, ant); R["anten_uc_m"] = uc_m
    # farlar
    for sx in (-1, 1):
        f = K.silindir(ad + "_far%d" % sx, 0.07, 0.05, (sx * 0.28, 0.9, 0.7), M["lamba"], 12); f.rotation_euler = (math.pi / 2, 0, 0); bagla(f, kok)
    far_isik = K.isik(ad + "_far_isik", 'SPOT', (0, 0.9, 0.7), 260, (1.0, 0.85, 0.6), 0.1, 38, 0.5, parent=kok)
    R["far_isik"] = far_isik
    if not diger:
        # kol: omuz -> dirsek -> pençe
        omuz = K.bos(ad + "_omuz", (0.3, 0.55, 0.8)); omuz.parent = kok; R["omuz"] = omuz
        sm = K.kure(ad + "_omuz_s", 0.1, (0, 0, 0), M["govde"], 12); bagla(sm, omuz)
        ua = K.silindir(ad + "_kol_u", 0.05, 0.5, (0, 0, 0.25), M["govde"], 10); bagla(ua, omuz)
        dirsek = K.bos(ad + "_dirsek", (0, 0, 0.5)); dirsek.parent = omuz; R["dirsek"] = dirsek
        ds = K.kure(ad + "_dirsek_s", 0.08, (0, 0, 0), M["govde"], 12); bagla(ds, dirsek)
        fa = K.silindir(ad + "_kol_o", 0.045, 0.45, (0, 0, 0.225), M["govde_acik"], 10); bagla(fa, dirsek)
        for sx in (-1, 1):
            pw = K.kutu(ad + "_pence%d" % sx, (0.03, 0.1, 0.2), (sx * 0.06, 0, 0.52), M["cop"], 0.01); bagla(pw, dirsek)
        # halat fırlatıcı (ön üst)
        R["halat_uci"] = K.bos(ad + "_halat_uci", (0, 0.6, 1.0)); R["halat_uci"].parent = kok
    return R


# ------------------------------------------------------------------ avcı yürüyücü
L1, L2 = 3.0, 3.2
KALCA = [(-1.5, -1.9), (1.5, -1.9), (-1.5, 1.9), (1.5, 1.9)]


def yuruyucu_kur(M, ad="avci"):
    W = {"ad": ad}
    kok = K.bos(ad + "_kok"); W["kok"] = kok
    par = []
    par.append(K.kutu(ad + "_govde", (2.4, 5.6, 1.7), (0, 0, 0), M["avci"], 0.15))
    par.append(K.kutu(ad + "_zirh", (2.1, 3.6, 0.5), (0, 0.2, 0.75), M["avci"], 0.08))
    par.append(K.kutu(ad + "_kafa", (1.6, 1.1, 1.0), (0, 2.95, -0.15), M["avci"], 0.1))
    for sx in (-1, 1):
        par.append(K.kutu(ad + "_kanat%d" % sx, (0.5, 1.6, 0.8), (sx * 1.3, 1.4, -0.2), M["avci"], 0.06))
    top_ = K.silindir(ad + "_top", 0.22, 2.6, (0.55, 3.3, -0.75), M["kiri"], 16); top_.rotation_euler = (math.pi / 2, 0, 0); par.append(top_)
    govde = K.birlestir(ad + "_gvd", par); K.uv_kup(govde, 3.0); bagla(govde, kok)
    goz_m = K.duz_malzeme(ad + "_goz_m", (0.05, 0.01, 0.01), 0.1, 0.0, (1.0, 0.08, 0.03), 0.0)
    goz = K.kutu(ad + "_goz", (1.2, 0.08, 0.2), (0, 3.52, 0.0), goz_m, 0.02); bagla(goz, kok); W["goz_m"] = goz_m
    namlu_m = K.duz_malzeme(ad + "_namlu_m", (0.1, 0.05, 0.02), 0.4, 0.0, (1.0, 0.5, 0.1), 0.0)
    namlu = K.kure(ad + "_namlu_uc", 0.16, (0.55, 4.6, -0.75), namlu_m, 12); bagla(namlu, kok); W["namlu_m"] = namlu_m
    goz_isik = K.isik(ad + "_goz_isik", 'SPOT', (0, 3.6, 0.0), 0, (1.0, 0.1, 0.05), 0.3, 30, 0.6, parent=kok)
    goz_isik.rotation_euler = (math.pi / 2, 0, 0); W["goz_isik"] = goz_isik
    # bacaklar: uyluk (kalçadan dizbe), kaval (dizden bileğe), ayak. Hedef/dönüşümler her karede dünyada hesaplanır (ebveyn yok).
    W["bacaklar"] = []
    for i, (hx, hy) in enumerate(KALCA):
        uyluk = K.silindir(ad + "_uyluk%d" % i, 0.26, L1, (0, 0, L1 * 0.5), M["avci"], 14)
        uyluk.scale = (1.0, 1.0, 1.0)
        kaval = K.silindir(ad + "_kaval%d" % i, 0.17, L2, (0, 0, L2 * 0.5), M["avci"], 12)
        diz = K.kure(ad + "_diz%d" % i, 0.42, (0, 0, 0), M["kiri"], 16)
        kalca_k = K.kure(ad + "_kalca%d" % i, 0.5, (0, 0, 0), M["kiri"], 16)
        ayak = K.kutu(ad + "_ayak%d" % i, (1.0, 1.4, 0.35), (0, 0, -0.17), M["kiri"], 0.05)
        # silindir ucu kalın: üst kısmı geniş (konik görünüm) için uyluğa hafif koni
        W["bacaklar"].append(dict(uyluk=uyluk, kaval=kaval, diz=diz, kalca=kalca_k, ayak=ayak, hip=(hx, hy, -0.4)))
    return W


# ------------------------------------------------------------------ efekt havuzları
def toz_havuzu(n, mal_renk=(0.62, 0.48, 0.32)):
    out = []
    for i in range(n):
        bm = __import__("bmesh").new()
        r = np.random.default_rng(500 + i)
        for k in range(6):
            bmesh = __import__("bmesh")
            bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.45 + 0.25 * r.random(),
                                       matrix=Matrix.Translation((r.uniform(-0.6, 0.6), r.uniform(-0.6, 0.6), r.uniform(-0.2, 0.7) * (k == 0))))
        me = bpy.data.meshes.new("toz_%d" % i); bm.to_mesh(me); bm.free()
        ob = bpy.data.objects.new("toz_%d" % i, me); bpy.context.scene.collection.objects.link(ob)
        me.materials.append(K.duz_malzeme("toz_m%d" % i, mal_renk, 0.95, 0.0, parlak=0.1))
        for p in me.polygons: p.use_smooth = True
        K.gizle(ob); ob.visible_shadow = False
        out.append(ob)
    return out


def enkaz_havuzu(n, mal):
    out = []
    for i in range(n):
        s = random.uniform(0.2, 0.6)
        ob = K.kutu("enk_%d" % i, (s, s * random.uniform(0.5, 1.5), s * 0.6), (0, 0, -50), mal, 0.02)
        out.append(ob)
    return out


def mermi_havuzu(n):
    out = []
    for i in range(n):
        s = K.kure("mermi_%d" % i, 0.28, (0, 0, -100), __import__("kopru").duz_malzeme("mermi_m%d" % i, (1.0, 0.6, 0.2), 0.3, 0.0, (1.0, 0.55, 0.15), 15.0), 16)
        s.visible_shadow = False; K.gizle(s)
        l = K.isik("mermi_isik_%d" % i, 'POINT', (0, 0, -100), 0, (1.0, 0.6, 0.2), 0.3)
        out.append((s, l))
    return out


def patlama_havuzu(n):
    out = []
    for i in range(n):
        s = K.kure("patlama_%d" % i, 1.0, (0, 0, -100), __import__("kopru").duz_malzeme("patlama_m%d" % i, (1.0, 0.4, 0.1), 0.5, 0.0, (1.0, 0.45, 0.1), 5.0), 20)
        s.visible_shadow = False; K.gizle(s)
        l = K.isik("patlama_isik_%d" % i, 'POINT', (0, 0, -100), 0, (1.0, 0.6, 0.25), 0.8)
        out.append((s, l))
    return out


def hacim_havuzu(adlar):
    """Olay bulutları için bağımsız malzemeli sis kutuları (başta gizli)."""
    out = []
    for ad in adlar:
        ob = K.fog_kutu(ad, (0, 0, 0), (1, 1, 1), 0.0, (0.9, 0.74, 0.58), 0.45, mat_ad=ad + "_m")
        K.gizle(ob); out.append(ob)
    return out


def iz_hacmi(ad, kok, merkez, boy):
    """Karaktere bağlı iz bulutu (yerel konum), yoğunluk 0'dan başlar."""
    ob = K.fog_kutu(ad, merkez, boy, 0.0, (0.9, 0.74, 0.58), 0.45, mat_ad=ad + "_m")
    ob.parent = kok
    return ob
