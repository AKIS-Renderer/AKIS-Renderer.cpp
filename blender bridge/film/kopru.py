"""Köprü uyumlu malzeme/sahne yardımcıları (hem AKIŞ C++ eklentisi hem USD yolu aynı görsün)."""
import bpy, math, os
import numpy as np
from mathutils import Vector, Matrix, Euler

TEX = {}   # kısa ad -> bpy görüntüsü


def img(klasor, ad, srgb=True):
    key = ad
    if key in TEX:
        return TEX[key]
    im = bpy.data.images.load(os.path.join(klasor, ad + ".png"))
    im.colorspace_settings.name = "sRGB" if srgb else "Non-Color"
    im.pack()
    TEX[key] = im
    return im


def _tex(nt, im, uv, loc):
    n = nt.nodes.new("ShaderNodeTexImage"); n.image = im; n.location = loc
    nt.links.new(uv.outputs["UV"], n.inputs["Vector"])
    return n


def _sep(nt, src, loc):
    s = nt.nodes.new("ShaderNodeSeparateColor"); s.location = loc
    nt.links.new(src.outputs["Color"], s.inputs["Color"])
    return s


def malzeme(ad, klasor, on="", rm=None, nrm=None, renk=(1, 1, 1, 1), purlu=0.5, metal=0.0, yay=(0, 0, 0), yay_guc=0.0, alfa=1.0, parlak=0.5):
    """on: taban renk dokusu adı; rm: pürüzlülük(R)/metal(G) paketli doku; nrm: normal haritası."""
    m = bpy.data.materials.get(ad)
    if m:
        return m
    m = bpy.data.materials.new(ad); m.use_nodes = True
    nt = m.node_tree; b = nt.nodes["Principled BSDF"]; out = nt.nodes["Material Output"]
    uv = nt.nodes.new("ShaderNodeUVMap"); uv.location = (-1100, 0)
    b.inputs["Base Color"].default_value = renk
    b.inputs["Roughness"].default_value = purlu
    b.inputs["Metallic"].default_value = metal
    b.inputs["Specular IOR Level"].default_value = parlak
    if on:
        t = _tex(nt, img(klasor, on), uv, (-800, 300)); nt.links.new(t.outputs["Color"], b.inputs["Base Color"])
    if rm:
        t = _tex(nt, img(klasor, rm, False), uv, (-800, 0)); s = _sep(nt, t, (-500, 0))
        nt.links.new(s.outputs["Red"], b.inputs["Roughness"]); nt.links.new(s.outputs["Green"], b.inputs["Metallic"])
    if nrm:
        t = _tex(nt, img(klasor, nrm, False), uv, (-800, -300))
        nm = nt.nodes.new("ShaderNodeNormalMap"); nm.location = (-500, -300); nm.inputs["Strength"].default_value = 1.0
        nt.links.new(t.outputs["Color"], nm.inputs["Color"]); nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
    if yay_guc > 0:
        b.inputs["Emission Color"].default_value = (*yay, 1.0); b.inputs["Emission Strength"].default_value = yay_guc
    if alfa < 1.0:
        b.inputs["Alpha"].default_value = alfa
    m.diffuse_color = renk; m.roughness = purlu; m.metallic = metal
    return m


def duz_malzeme(ad, renk, purlu=0.5, metal=0.0, yay=(0, 0, 0), yay_guc=0.0, alfa=1.0, parlak=0.5):
    return malzeme(ad, "", renk=(*renk, 1.0) if len(renk) == 3 else renk, purlu=purlu, metal=metal, yay=yay, yay_guc=yay_guc, alfa=alfa, parlak=parlak)


def uv_olcek(ob, s, duzlem="xy"):
    """Nesnenin UV'lerini s ile çarpar (dokunun tekrar sıklığı). duzlem: 'xy' nesnenin yerel koordinatından planar UV üretir."""
    me = ob.data
    if duzlem:
        co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
        lv = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", lv)
        ax = {"xy": (0, 1), "xz": (0, 2), "yz": (1, 2)}[duzlem]
        uv = co[lv][:, ax] * s
        uvl = me.uv_layers.active or me.uv_layers.new(name="UVMap")
        uvl.data.foreach_set("uv", uv.reshape(-1).astype(np.float32))
    else:
        uvl = me.uv_layers.active
        uv = np.empty(len(uvl.data) * 2, np.float32); uvl.data.foreach_get("uv", uv)
        uvl.data.foreach_set("uv", (uv.reshape(-1, 2) * s).reshape(-1).astype(np.float32))


def kutu(ad, boy, konum, mal, bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=konum)
    ob = bpy.context.object; ob.name = ad; ob.scale = boy
    if bevel > 0:
        md = ob.modifiers.new("b", "BEVEL"); md.width = bevel; md.segments = 2
        md.limit_method = 'ANGLE'
    if mal is not None:
        ob.data.materials.append(mal)
    return ob


def silindir(ad, r, h, konum, mal, n=24):
    bpy.ops.mesh.primitive_cylinder_add(vertices=n, radius=r, depth=h, location=konum)
    ob = bpy.context.object; ob.name = ad; ob.data.materials.append(mal)
    bpy.ops.object.shade_smooth()
    return ob


def kure(ad, r, konum, mal, n=24):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=n, ring_count=n // 2, radius=r, location=konum)
    ob = bpy.context.object; ob.name = ad; ob.data.materials.append(mal)
    bpy.ops.object.shade_smooth()
    return ob


# ------------------------------------------------------------------ gökyüzü, güneş, sis
import bmesh
GOK_R = 3000.0
GUNES_AZ = 105.0            # güneş azimuthu (dünya, +Y'den +X'e derece)
GOK_DONME = math.radians(GUNES_AZ - 133.2)   # kubbe dönüşümsüzken doku güneşi az 133.2°'de


def yon(az_der, el_der):
    """az: +Y'den +X'e derece, el: yükselti derece -> birim vektör."""
    a, e = math.radians(az_der), math.radians(el_der)
    return Vector((math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e)))


def gok_kubbe(klasor, donme=0.0):
    bm = bmesh.new(); bm.loops.layers.uv.new("UVMap"); bmesh.ops.create_uvsphere(bm, u_segments=96, v_segments=48, radius=GOK_R, calc_uvs=True)
    # yüzeyler dışa bakar; motor çift taraflı çizer (içinden bakılır)
    me = bpy.data.meshes.new("kubbe"); bm.to_mesh(me); bm.free()
    # UV'leri kendimiz hesaplayız: u = 0.5 - atan2(y,x)/2π, v = 0.5 + asin(z)/π (zenit v=1)
    co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3) / GOK_R
    lv = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", lv)
    d = co[lv]
    u = 0.5 - np.arctan2(d[:, 1], d[:, 0]) / (2 * np.pi)
    v = 0.5 + np.arcsin(np.clip(d[:, 2], -1, 1)) / np.pi
    # sarma dikişi: çokgende u 0/1 sınırını aşıyorsa küçük olanlara +1 ekle (doku tekrarlı)
    lp = np.empty(len(me.loops), np.int32); me.loops.foreach_get("polygon_index", lp) if hasattr(me.loops[0], "polygon_index") else None
    cnt = np.empty(len(me.polygons), np.int32); me.polygons.foreach_get("loop_total", cnt)
    starts = np.concatenate([[0], np.cumsum(cnt)[:-1]])
    for st, n in zip(starts, cnt):
        uu = u[st:st + n]
        if uu.max() - uu.min() > 0.5:
            u[st:st + n] = uu + (uu < 0.5)
    uvl = me.uv_layers[0] if len(me.uv_layers) else me.uv_layers.new(name="UVMap")
    uvl.data.foreach_set("uv", np.stack([u, v], 1).reshape(-1).astype(np.float32))
    ob = bpy.data.objects.new("kubbe", me); bpy.context.scene.collection.objects.link(ob)
    ob.rotation_euler = (0, 0, donme); ob.visible_shadow = False
    m = bpy.data.materials.new("gok"); m.use_nodes = True; nt = m.node_tree; b = nt.nodes["Principled BSDF"]
    uvn = nt.nodes.new("ShaderNodeUVMap"); t = nt.nodes.new("ShaderNodeTexImage"); t.image = img(klasor, "gokyuzu")
    nt.links.new(uvn.outputs[0], t.inputs["Vector"]); nt.links.new(t.outputs["Color"], b.inputs["Emission Color"])
    b.inputs["Emission Strength"].default_value = 1.0; b.inputs["Base Color"].default_value = (0, 0, 0, 1)
    m.diffuse_color = (0, 0, 0, 1); me.materials.append(m)
    return ob


def gunes(az, el, enerji=9.0, renk=(1.0, 0.62, 0.36), aci=1.5, ad="gunes"):
    d = bpy.data.lights.new(ad, 'SUN'); d.energy = enerji; d.color = renk; d.angle = math.radians(aci)
    ob = bpy.data.objects.new(ad, d); bpy.context.scene.collection.objects.link(ob)
    ob.rotation_euler = yon(az, el).to_track_quat('Z', 'Y').to_euler()
    return ob


def gunes_diski(az, el, cap=1.3, guc=14.0, renk=(1.0, 0.86, 0.62)):
    """Gökyüzünde görünen parlak güneş diski (kubbe üzerinde)."""
    d = yon(az, el) * (GOK_R * 0.8)
    ob = kure("gunes_disgi", GOK_R * 0.8 * math.tan(math.radians(cap * 0.5)), d, duz_malzeme("gunes_disgi", renk, 1.0, 0.0, renk, guc))
    ob.visible_shadow = False
    return ob


def fog_kutu(ad, merkez, boy, yogunluk=0.004, renk=(0.95, 0.8, 0.65), g=0.3, mat_ad=None):
    ob = kutu(ad, boy, merkez, None)
    m = bpy.data.materials.new(mat_ad or ad); m.use_nodes = True; nt = m.node_tree
    out = nt.nodes["Material Output"]
    for l in list(out.inputs["Surface"].links): nt.links.remove(l)
    v = nt.nodes.new("ShaderNodeVolumePrincipled"); v.name = "hacim"
    v.inputs["Density"].default_value = yogunluk; v.inputs["Color"].default_value = (*renk, 1); v.inputs["Anisotropy"].default_value = g
    nt.links.new(v.outputs[0], out.inputs["Volume"]); ob.data.materials.append(m)
    return ob


def bak(ob, hedef, yukari=(0, 0, 1)):
    """Nesnenin -Z eksenini hedefe döndürür (kamera/ışık)."""
    d = Vector(hedef) - ob.location
    ob.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
    return ob


def kamera(ad="kamera", lens=35.0):
    cam = bpy.data.cameras.new(ad); cam.lens = lens; cam.clip_start = 0.05; cam.clip_end = 20000
    co = bpy.data.objects.new(ad, cam); bpy.context.scene.collection.objects.link(co)
    bpy.context.scene.camera = co
    return co


# ------------------------------------------------------------------ gürültü, arazi
def smooth(a, b, x):
    t = np.clip((np.asarray(x, dtype=np.float64) - a) / (b - a), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def vnoise(x, y, seed=0.0):
    """Değer gürültüsü [-1,1], vektörel."""
    x = np.asarray(x, np.float64); y = np.asarray(y, np.float64)
    xi, yi = np.floor(x), np.floor(y); xf, yf = x - xi, y - yi
    u, v = xf * xf * (3 - 2 * xf), yf * yf * (3 - 2 * yf)
    def h(a, b):
        return np.modf(np.sin(a * 127.1 + b * 311.7 + seed * 74.7) * 43758.5453)[0]
    a = h(xi, yi) * (1 - u) + h(xi + 1, yi) * u
    b = h(xi, yi + 1) * (1 - u) + h(xi + 1, yi + 1) * u
    return (a * (1 - v) + b * v) * 2 - 1


KANYON = (-128.0, -84.0, 14.0)      # x0, x1, yarı genişlik
CUKUR = (-101.0, -95.0)             # çukur (uçurum) x aralığı
FENER = (330.0, 60.0)


def H(x, y):
    """Arazi yüksekliği (m)."""
    x = np.asarray(x, np.float64); y = np.asarray(y, np.float64)
    d = 3.2 * vnoise(x / 95, y / 95, 1) + 1.4 * vnoise(x / 27 + 7, y / 27 + 3, 2) + 0.35 * vnoise(x / 9, y / 9, 3)
    d = d + 2.6 * np.sin(x * 0.045 + y * 0.02 + 2.2 * vnoise(x / 130, y / 130, 4))
    d = d * (1 - smooth(0, 50, x))                                   # kent düzlüğü
    # kanyon duvarları
    wx = smooth(KANYON[0] - 12, KANYON[0] + 6, x) * smooth(KANYON[1] + 12, KANYON[1] - 6, x)
    d = d + 42 * smooth(KANYON[2], KANYON[2] + 9, np.abs(y)) * wx * (0.85 + 0.3 * vnoise(x / 14, y / 14, 5))
    # uçurum
    cx = smooth(CUKUR[0] - 1.5, CUKUR[0] + 0.5, x) * smooth(CUKUR[1] + 1.5, CUKUR[1] - 0.5, x) * smooth(KANYON[2] + 1, KANYON[2] - 1, np.abs(y))
    d = d - 14 * cx
    # fener tepesi
    d = d + 26 * np.exp(-(((x - FENER[0]) / 55) ** 2 + ((y - FENER[1]) / 50) ** 2))
    return d


def Hn(x, y):
    """Arazi normali."""
    e = 0.6
    dx = (H(x + e, y) - H(x - e, y)) / (2 * e); dy = (H(x, y + e) - H(x, y - e)) / (2 * e)
    n = np.stack([-dx, -dy, np.ones_like(dx)], -1)
    return n / np.linalg.norm(n, axis=-1, keepdims=True)


def arazi_mesh(ad, x0, x1, y0, y1, adim, mal_kum, mal_zemin, delik=None):
    xs = np.arange(x0, x1 + adim * 0.5, adim); ys = np.arange(y0, y1 + adim * 0.5, adim)
    X, Y = np.meshgrid(xs, ys); Z = H(X, Y)
    nx, ny = len(xs), len(ys)
    co = np.stack([X.ravel(), Y.ravel(), Z.ravel()], 1)
    i = np.arange(nx * ny).reshape(ny, nx)
    quads = np.stack([i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, 1:].ravel(), i[1:, :-1].ravel()], 1)
    c = co[quads].mean(1)
    keep = np.ones(len(quads), bool)
    if delik is not None:
        keep &= ~((c[:, 0] > delik[0]) & (c[:, 0] < delik[1]) & (c[:, 1] > delik[2]) & (c[:, 1] < delik[3]))
    quads = quads[keep]; c = c[keep]
    me = bpy.data.meshes.new(ad)
    me.vertices.add(len(co)); me.vertices.foreach_set("co", co.ravel())
    nf = len(quads)
    me.loops.add(nf * 4); me.loops.foreach_set("vertex_index", quads.ravel())
    me.polygons.add(nf); me.polygons.foreach_set("loop_start", np.arange(0, nf * 4, 4))
    me.polygons.foreach_set("loop_total", np.full(nf, 4)); me.update(calc_edges=True)
    me.materials.append(mal_kum); me.materials.append(mal_zemin)
    mi = (c[:, 0] > 8).astype(np.int32)                    # kent zemini
    me.polygons.foreach_set("material_index", mi)
    uvl = me.uv_layers.new(name="UVMap")
    uv = co[quads][:, :, :2] / 6.0                      # köşe başına planar UV, 6 m'de bir doku tekrarı
    uvl.data.foreach_set("uv", uv.reshape(-1).astype(np.float32))
    for p in me.polygons: p.use_smooth = True
    ob = bpy.data.objects.new(ad, me); bpy.context.scene.collection.objects.link(ob)
    return ob


def birlestir(ad, objs):
    """Nesneleri tek mesh'e birleştirir (ilki hedef)."""
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs: o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join(); ob = bpy.context.object; ob.name = ad
    return ob


def uv_kup(ob, boyut=12.0):
    bpy.ops.object.select_all(action='DESELECT'); ob.select_set(True); bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.cube_project(cube_size=boyut, correct_aspect=True)
    bpy.ops.object.mode_set(mode='OBJECT')


def metin(ad, yazi, boyut=1.0, mal=None, kaldir=0.0, font="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
    cu = bpy.data.curves.new(ad, 'FONT'); cu.body = yazi; cu.size = boyut; cu.extrude = kaldir; cu.align_x = 'CENTER'; cu.align_y = 'CENTER'
    try: cu.font = bpy.data.fonts.load(font)
    except Exception: pass
    ob = bpy.data.objects.new(ad, cu); bpy.context.scene.collection.objects.link(ob)
    if mal: cu.materials.append(mal)
    return ob


def isik(ad, tip, konum, enerji=100, renk=(1, 1, 1), r=0.2, spot=45, karisim=0.3, parent=None):
    d = bpy.data.lights.new(ad, tip); d.energy = enerji; d.color = renk; d.shadow_soft_size = r
    if tip == 'SPOT': d.spot_size = math.radians(spot); d.spot_blend = karisim
    ob = bpy.data.objects.new(ad, d); bpy.context.scene.collection.objects.link(ob)
    ob.location = konum
    if parent: ob.parent = parent
    return ob


def bos(ad, konum=(0, 0, 0), parent=None):
    e = bpy.data.objects.new(ad, None); e.empty_display_size = 0.3; bpy.context.scene.collection.objects.link(e)
    e.location = konum
    if parent: e.parent = parent
    return e


def cocuk(ob, parent):
    """ob'u parent'a bağlar; dünya dönüşümü korunur."""
    mw = ob.matrix_world.copy(); ob.parent = parent; ob.matrix_world = mw
    return ob


def gizle(*obs):
    """Nesneleri kare dışına çıkar: ölçek 0 bozuk üçgen üretir, bu yüzden yeraltında nokta boyutunda."""
    for o in obs:
        o.location = (0.0, 0.0, -400.0); o.scale = (0.001, 0.001, 0.001)
    return obs[0] if len(obs) == 1 else obs


def fcurves_of(action):
    """Eylemin tüm F-eğrileri (Blender 4: action.fcurves, Blender 5+: katmanlar/kanal torbaları)."""
    if action is None:
        return []
    if hasattr(action, "fcurves"):
        return list(action.fcurves)
    out = []
    for layer in action.layers:
        for strip in layer.strips:
            for cb in strip.channelbags:
                out += list(cb.fcurves)
    return out


def dogrusal_yap(*owners):
    """Verilen (animasyon_verili) sahiplerin tüm anahtarlarını doğrusal interpolasyona çevirir."""
    n = 0
    for ad in owners:
        if ad is None or ad.action is None:
            continue
        for fc in fcurves_of(ad.action):
            for kp in fc.keyframe_points:
                kp.interpolation = 'LINEAR'; n += 1
    return n
