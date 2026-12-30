# SPDX-License-Identifier: GPL-3.0-or-later
# AKIŞ — Blender sahnesini AKIŞ çekirdeğinin okuduğu USD'ye aktarır (Blender içinde, gömülü pxr ile).
#
#  * malzemeler düğüm ağacından GLSL'e çevrilir (akis/nodeglsl.py) ve akis:glsl olarak yazılır
#  * Blender parçacık saçı: kılavuzlar + parametreler + yüzey dağılımı (çocuk teller GPU'da üretilir)
#  * dünya düğüm ağacı GLSL'e, renk yönetimi (görünüm, pozlama, eğriler) 33^3 LUT'a pişirilir
#  * fark motoru: kare başına yalnızca değişen noktalar/dönüşümler/teller zaman örneği alır
#  * kameraya görünmez yayıcı mesh'ler yönlü dikdörtgen ışıklara (dağınık küçük olanlar küre ışığa) çevrilir
# kullanım: blender -b sahne.blend --python export_usd.py -- çıktı.usdz İLK_KARE SON_KARE
# (pakette .usdc ve dokular çıktı_usd/ klasörüne yazılır; 4 GB'ı aşan sahnelerde .usdc doğrudan kullanılır)
import faulthandler, math, os, re, sys, time, zlib
faulthandler.enable()
import bpy
import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdShade, UsdUtils, Vt

ENGINE = os.environ.get("AKIS_PY", "") or os.path.dirname(os.path.abspath(__file__))   # akis/ paketi bu klasörde
if ENGINE:
    sys.path.insert(0, ENGINE)
import akis.scene_data as SD   # malzeme düğüm değerlendirici (bizim Python motorumuz)

argv = sys.argv[sys.argv.index("--") + 1:]
OUT = os.path.abspath(argv[0])
FS, FE = int(argv[1]), int(argv[2])
WORK = os.path.splitext(OUT)[0] + "_usd"
os.makedirs(os.path.join(WORK, "textures"), exist_ok=True)
USDC = os.path.join(WORK, os.path.basename(os.path.splitext(OUT)[0]) + ".usdc")
T0 = time.time()

def log(*a):
    print("AKTAR %6.1fs" % (time.time() - T0), *a, flush=True)

sc = bpy.context.scene
# görünüm grafiği son subsurf'ü GPU'ya bırakmasın (yoksa mesh render grafiğinden farklı topolojide gelir)
try:
    bpy.context.preferences.system.use_gpu_subdivision = False
except Exception:
    pass
# kalite: render alt bölme düzeyleri; bellek: görünüm saç çocukları kapalı (çocuklar GPU'da), ana tel adımı = render
# teçhizat sürücüleri görünümde alt bölmeyi/değiştiricileri kısıyor: kaldır (değerler aşağıda render'a eşitlenir)
_drv = 0
for o in bpy.data.objects:
    ad = o.animation_data
    if not ad:
        continue
    for d in list(ad.drivers):
        dp = d.data_path
        if dp.startswith("modifiers[") and (dp.endswith(".levels") or dp.endswith(".show_viewport") or dp.endswith(".render_levels")):
            ad.drivers.remove(d); _drv += 1
for o in bpy.data.objects:
    for m in o.modifiers:
        if m.type == "SUBSURF":
            m.levels = m.render_levels
        if m.type != "PARTICLE_SYSTEM":
            m.show_viewport = m.show_render   # görünüm grafiği render ile aynı geometriyi versin
# Simplify: görünüm grafiği render ile aynı alt bölme/çocuk sınırını kullansın
if sc.render.use_simplify:
    sc.render.simplify_subdivision = sc.render.simplify_subdivision_render
    sc.render.simplify_child_particles = sc.render.simplify_child_particles_render
    log("simplify açık: görünüm = render", sc.render.simplify_subdivision_render)
log("görünüm sürücüsü kaldırıldı", _drv)
CHILD = {}
for ps in bpy.data.particles:
    CHILD[ps.name] = (ps.child_type, ps.rendered_child_count, ps.child_radius, ps.clump_factor)
    if ps.type == "HAIR" and ps.render_type == "PATH":
        ps.rendered_child_count = 0   # çocuklar GPU'da üretilir
        if hasattr(ps, "child_percent"):
            ps.child_percent = 0
        ps.display_step = ps.render_step

stage = Usd.Stage.CreateNew(USDC)
stage.SetStartTimeCode(FS); stage.SetEndTimeCode(FE)
stage.SetTimeCodesPerSecond(sc.render.fps)
UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
UsdGeom.SetStageMetersPerUnit(stage, 1.0)
root = UsdGeom.Xform.Define(stage, "/root")
stage.SetDefaultPrim(root.GetPrim())
UsdGeom.Scope.Define(stage, "/root/_mat")

_names = set()
def pname(n):
    s = re.sub(r"[^A-Za-z0-9_]", "_", n)
    if not s or s[0].isdigit():
        s = "_" + s
    b, k = s, 1
    while s in _names:
        s = "%s_%d" % (b, k); k += 1
    _names.add(s)
    return s

def gmat(m):   # Blender (sütun vektörü) -> USD (satır vektörü)
    return Gf.Matrix4d(*[m[c][r] for r in range(4) for c in range(4)])

# ---------------------------------------------------------------- dokular ve malzemeler
TEX = {}
def texture(img):
    if img is None:
        return None
    if img.name in TEX:
        return TEX[img.name]
    rel = None
    try:
        base = re.sub(r"[^A-Za-z0-9_.-]", "_", os.path.basename(img.filepath_raw or img.name)) or (img.name + ".png")
        ext = os.path.splitext(base)[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".exr", ".hdr"):
            base += ".png"; ext = ".png"
        dst = os.path.join(WORK, "textures", base)
        if img.packed_file is not None:
            open(dst, "wb").write(img.packed_file.data)
        else:
            src = bpy.path.abspath(img.filepath)
            if os.path.isfile(src):
                open(dst, "wb").write(open(src, "rb").read())
            elif img.has_data or img.size[0] > 0:
                img.save_render(dst)
            else:
                dst = None
        if dst:
            rel = "./textures/" + base
    except Exception as e:
        log("doku atlandı", img.name, e)
    TEX[img.name] = rel
    return rel

import akis.nodeeval as NE
def walk_nodes(nt, depth=0):
    for n in nt.nodes:
        yield n
        if n.type == "GROUP" and n.node_tree and depth < 4:
            yield from walk_nodes(n.node_tree, depth + 1)

def color_texture(mat):
    best = None
    for n in walk_nodes(mat.node_tree):
        if n.type == "TEX_IMAGE" and n.image is not None:
            nm = n.image.name.lower()
            if any(k in nm for k in ("bump", "normal", "nor", "disp", "spec", "rough", "mask", "wings")):
                continue
            if n.image.colorspace_settings.name != "sRGB":
                continue
            if "pattern" in nm:
                continue
            score = 3 if re.search(r"_col($|_|\.)", nm) or nm.endswith("col") else (2 if "col" in nm else 1)
            if best is None or score > best[0]:
                best = (score, n.image)
    return best[1] if best else None

def hair_color_ramp(mat):
    ramps, bsdf = [], []
    for n in walk_nodes(mat.node_tree):
        if n.type == "VALTORGB":
            ramps.append([tuple(e.color[:3]) for e in n.color_ramp.elements])
        elif n.type in ("BSDF_HAIR", "BSDF_DIFFUSE") and "Color" in n.inputs and not n.inputs["Color"].is_linked:
            bsdf.append(tuple(n.inputs["Color"].default_value[:3]))
    # renkli (gri olmayan) ve çok duraklı rampa öncelikli
    def chroma(r):
        return sum(max(c) - min(c) for c in r) / len(r)
    cand = [r for r in ramps if len(r) >= 2 and not (len(r) == 2 and r[0] in ((0, 0, 0), (1, 1, 1)) and r[1] in ((0, 0, 0), (1, 1, 1)))]
    if cand:
        r = max(cand, key=lambda r: (len(r) >= 3, chroma(r), len(r)))
        return tuple(sum(c[i] for c in r) / len(r) for i in range(3))
    if bsdf:
        return tuple(sum(c[i] for c in bsdf) / len(bsdf) for i in range(3))
    return None


def hair_color(mat):
    """Malzeme ağacındaki (gruplar dahil) Hair BSDF renklerinin ortalaması; melanin parametreli ise yaklaşık renk."""
    cols = []
    def walk(nt, depth=0):
        for n in nt.nodes:
            if n.type == "GROUP" and n.node_tree and depth < 4:
                walk(n.node_tree, depth + 1)
            elif n.type == "BSDF_HAIR":
                try:
                    c = NE.with_ctx(lambda: NE._c(NE.sock(n.inputs["Color"])), camera=0.0, dist=1.0)
                    cols.append(tuple(float(NE._scalar(x)) for x in c)[:3])
                except Exception:
                    cols.append(tuple(n.inputs["Color"].default_value)[:3])
            elif n.type == "BSDF_HAIR_PRINCIPLED":
                mode = getattr(n, "parametrization", "COLOR")
                if mode == "MELANIN":
                    mel = float(n.inputs["Melanin"].default_value); red = float(n.inputs["Melanin Redness"].default_value)
                    dark = math.exp(-4.0 * mel)
                    cols.append((0.95 * (dark + (1 - dark) * 0.18 * red), 0.8 * (dark + (1 - dark) * 0.08 * red), 0.6 * dark + 0.02))
                elif "Color" in n.inputs:
                    cols.append(tuple(n.inputs["Color"].default_value)[:3])
    if mat is not None and mat.node_tree:
        walk(mat.node_tree)
    if not cols:
        return None
    return tuple(sum(c[i] for c in cols) / len(cols) for i in range(3))

def uv_mapping(mat, img):
    """Dokuyu besleyen Mapping düğümünün ölçek/ofseti (döşeme)."""
    if mat is None or not mat.node_tree or img is None:
        return None
    for n in mat.node_tree.nodes:
        if n.type == "TEX_IMAGE" and n.image == img:
            v = n.inputs.get("Vector")
            if v is not None and v.is_linked and v.links[0].from_node.type == "MAPPING":
                mp = v.links[0].from_node
                sc_ = mp.inputs["Scale"].default_value if "Scale" in mp.inputs else (1, 1, 1)
                lo = mp.inputs["Location"].default_value if "Location" in mp.inputs else (0, 0, 0)
                return (float(sc_[0]), float(sc_[1]), float(lo[0]), float(lo[1]))
    return None

import akis.nodeglsl as NG
import akis.blnodes as BN   # Blender uyumlu düğüm GLSL'i (GPL köprü)
NG.HAIR_PRINCIPLED = BN.principled_hair   # Principled Hair: Blender dönüşümleriyle motorun saç modeline
NG.RAMP_TABLE = BN.ramp_table             # B-spline / Cardinal renk rampaları: Blender'ın kendi değerlendirmesinden tablo
import struct as _st
def write_exr(path, rgb):
    """Sıkıştırmasız, 32 bit kayan noktalı tarama satırlı EXR (ham değerler; renk dönüşümü yok). rgb: (H, W, 3), üst satır önce"""
    H, W = rgb.shape[:2]
    def attr(name, typ, data):
        return name.encode() + b"\0" + typ.encode() + b"\0" + _st.pack("<i", len(data)) + data
    ch = b"".join(c.encode() + b"\0" + _st.pack("<iB3xii", 2, 0, 1, 1) for c in ("B", "G", "R")) + b"\0"
    box = _st.pack("<iiii", 0, 0, W - 1, H - 1)
    hdr = (b"\x76\x2f\x31\x01" + _st.pack("<i", 2) + attr("channels", "chlist", ch) + attr("compression", "compression", b"\0") +
           attr("dataWindow", "box2i", box) + attr("displayWindow", "box2i", box) + attr("lineOrder", "lineOrder", b"\0") +
           attr("pixelAspectRatio", "float", _st.pack("<f", 1.0)) + attr("screenWindowCenter", "v2f", _st.pack("<ff", 0, 0)) +
           attr("screenWindowWidth", "float", _st.pack("<f", 1.0)) + b"\0")
    line = 8 + W * 3 * 4
    base = len(hdr) + 8 * H
    with open(path, "wb") as f:
        f.write(hdr)
        f.write(np.arange(H, dtype=np.uint64).__mul__(line).__add__(base).astype("<u8").tobytes())
        data = np.ascontiguousarray(np.nan_to_num(rgb, nan=0.0, posinf=65504.0), np.float32)
        for y in range(H):
            f.write(_st.pack("<ii", y, W * 12))
            f.write(np.ascontiguousarray(data[y, :, ::-1].T).tobytes())   # kanal sırası B, G, R
GLSL = {}
# sahne-lineer renk uzayı adı (Blender sürümüne göre)
_cs_items = [i.identifier for i in bpy.types.ColorManagedInputColorspaceSettings.bl_rna.properties["name"].enum_items]
LINEAR_CS = next((c for c in ("Linear Rec.709", "Linear", "Linear CIE-XYZ D65") if c in _cs_items), "Non-Color")
def glsl_info(mat, hair=False):
    """Python motorunun düğüm derleyicisi: (src, params(n,4), images, attrs) ya da None"""
    if mat is None or not mat.node_tree:
        return None
    key = (mat.name, hair)
    if key in GLSL:
        return GLSL[key]
    r = None
    try:
        out = SD._output_node(mat.node_tree)
        if out is not None:
            r = NG.compile_material(mat, out, hair=hair)
            if r is not None:
                r["src"] = BN.blenderize(r["src"])   # Blender'la sayısal olarak aynı düğüm uygulamaları (köprü, GPL)
                r["pbuf"] = NG.param_buffer(r["params"], r["nparams"])
    except Exception as e:
        log("GLSL derlenemedi", mat.name, type(e).__name__, str(e)[:80])
        r = None
    GLSL[key] = r
    return r

def corner_attr(me, name, lv):
    """öznitelik -> köşe (loop) başına (nl, 4); POINT alanı köşeye açılır"""
    a = me.attributes.get(name)
    if a is None or a.domain not in {"POINT", "CORNER"}:
        return None
    dt = a.data_type
    if dt in {"FLOAT", "INT", "INT8", "BOOLEAN"}: key_, k = "value", 1
    elif dt in {"FLOAT_COLOR", "BYTE_COLOR"}: key_, k = "color", 4
    elif dt == "FLOAT_VECTOR": key_, k = "vector", 3
    elif dt == "FLOAT2": key_, k = "vector", 2
    else: return None
    n_ = len(a.data)
    buf = np.empty(n_ * k, np.float32)
    try:
        a.data.foreach_get(key_, buf)
    except Exception:
        return None
    buf = buf.reshape(n_, k).astype(np.float32)
    if a.domain == "POINT":
        buf = buf[lv]
    out = np.zeros((len(buf), 4), np.float32)
    out[:, :k] = buf
    return out

def make_view_lut():
    """Sahnenin renk yönetimi (görünüm + görünüş + pozlama + gamma + RGB eğrileri) -> 33^3 LUT (log2 alanında giriş).
    Girdi kendi EXR yazıcımızla dosyaya yazılıp yüklenir (bpy'de oluşturulan float görüntü yanlış çevriliyordu)."""
    N, lo, hi = 33, -12.0, 10.0
    v = np.array([0.0] + [2.0 ** (lo + (hi - lo) * i / (N - 2)) for i in range(N - 1)], np.float32)
    W, H = N * N, N
    px = np.zeros((H, W, 3), np.float32)
    for b in range(N):
        px[:, b * N:(b + 1) * N, 0] = v[None, :]
        px[:, b * N:(b + 1) * N, 1] = v[:, None]
        px[:, b * N:(b + 1) * N, 2] = v[b]
    dst = os.path.join(WORK, "textures", "view_lut.png")
    tmp = dst + ".giris.exr"
    write_exr(tmp, px[::-1])
    img = bpy.data.images.load(tmp)
    s_ = sc.render.image_settings
    old = (s_.file_format, s_.color_depth, s_.color_mode)
    s_.file_format, s_.color_depth, s_.color_mode = "PNG", "16", "RGB"
    img.save_render(dst, scene=sc)
    s_.file_format, s_.color_depth, s_.color_mode = old
    bpy.data.images.remove(img)
    os.remove(tmp)
    vs = sc.view_settings
    log("görünüm LUT: dönüşüm", vs.view_transform, "görünüş", vs.look, "pozlama", vs.exposure, "gamma", vs.gamma, "eğri", vs.use_curve_mapping)
    return "./textures/view_lut.png", lo, hi

MATS = {}
def material(mat, hair=False):
    key = (mat.name if mat else "__yok__") + ("#saç" if hair else "")
    if key in MATS:
        return MATS[key]
    path = "/root/_mat/" + pname(key)
    M = UsdShade.Material.Define(stage, path)
    sh = UsdShade.Shader.Define(stage, path + "/S")
    sh.CreateIdAttr("UsdPreviewSurface")
    try:
        d = SD.parse_material(mat)
    except Exception as e:
        log("malzeme yaklaşımı", key, e)
        d = SD._default_surface()
    b = d.get("base", (0.8, 0.8, 0.8, 1))
    img = d.get("tex")
    if hair:
        hc = hair_color_ramp(mat) if mat is not None and mat.node_tree else None
        if hc is None:
            hc = hair_color(mat)
        if hc is not None:
            b = (hc[0], hc[1], hc[2], 1.0)
        img = None   # tel başına doku yok: renk ana değerden
    if img is None and not hair and mat is not None and mat.node_tree:
        img = color_texture(mat)   # grup içindeki renk dokusu
        if img is not None:
            b = (1.0, 1.0, 1.0, 1.0)
    tf = texture(img) if img is not None and hasattr(img, "pixels") else None
    if tf:
        t = UsdShade.Shader.Define(stage, path + "/T")
        t.CreateIdAttr("UsdUVTexture")
        t.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(tf)
        t.CreateInput("sourceColorSpace", Sdf.ValueTypeNames.Token).Set("sRGB" if img.colorspace_settings.name == "sRGB" else "raw")
        mp = uv_mapping(mat, img)
        if mp and (abs(mp[0] - 1) > 1e-4 or abs(mp[1] - 1) > 1e-4 or abs(mp[2]) > 1e-4 or abs(mp[3]) > 1e-4):
            x2 = UsdShade.Shader.Define(stage, path + "/UV")
            x2.CreateIdAttr("UsdTransform2d")
            x2.CreateInput("scale", Sdf.ValueTypeNames.Float2).Set(Gf.Vec2f(mp[0], mp[1]))
            x2.CreateInput("translation", Sdf.ValueTypeNames.Float2).Set(Gf.Vec2f(mp[2], mp[3]))
            t.CreateInput("st", Sdf.ValueTypeNames.Float2).ConnectToSource(x2.ConnectableAPI(), "result")
        sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).ConnectToSource(t.ConnectableAPI(), "rgb")
    else:
        sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(float(b[0]), float(b[1]), float(b[2])))
    sh.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(float(d.get("rough", 0.5)))
    sh.CreateInput("metallic", Sdf.ValueTypeNames.Float).Set(float(d.get("metal", 0.0)))
    e = d.get("emit", (0, 0, 0))
    if max(e) > 0:
        sh.CreateInput("emissiveColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*map(float, e)))
    if d.get("trans", 0) > 0.01 and not hair:
        sh.CreateInput("ior", Sdf.ValueTypeNames.Float).Set(float(d.get("ior", 1.45)))
        sh.CreateInput("akis:transmission", Sdf.ValueTypeNames.Float).Set(float(d["trans"]))
    elif d.get("transp", 0) > 0.01:
        sh.CreateInput("opacity", Sdf.ValueTypeNames.Float).Set(float(1 - d["transp"]))
    # Python motorunun malzeme sınıfı (C++ render bölümü aynı kararı kullanır)
    M.GetPrim().CreateAttribute("akis:kind", Sdf.ValueTypeNames.String).Set(str(d.get("kind", "opaque")))
    M.GetPrim().CreateAttribute("akis:facing", Sdf.ValueTypeNames.Int).Set(int(d.get("facing", 0)))
    M.GetPrim().CreateAttribute("akis:sss", Sdf.ValueTypeNames.Float).Set(float(d.get("sss", 0.0)))
    M.GetPrim().CreateAttribute("akis:spec", Sdf.ValueTypeNames.Float).Set(float(d.get("spec", 0.5)))
    gi = glsl_info(mat, hair)
    if gi is not None:
        P = M.GetPrim()
        P.CreateAttribute("akis:glsl", Sdf.ValueTypeNames.String).Set(gi["src"])
        pb = np.ascontiguousarray(gi["pbuf"], np.float32)
        P.CreateAttribute("akis:glslParams", Sdf.ValueTypeNames.Float4Array).Set(Vt.Vec4fArray.FromNumpy(pb))
        files = []
        for im in gi["images"]:
            f_ = texture(im)
            files.append(Sdf.AssetPath(f_ or ""))
        P.CreateAttribute("akis:glslImages", Sdf.ValueTypeNames.AssetArray).Set(files)
        P.CreateAttribute("akis:glslImagesSrgb", Sdf.ValueTypeNames.IntArray).Set(Vt.IntArray([1 if im.colorspace_settings.name == "sRGB" else 0 for im in gi["images"]]))
        P.CreateAttribute("akis:glslAttrs", Sdf.ValueTypeNames.String).Set(";".join("%s,%d,%d" % a for a in gi["attrs"]))
        P.CreateAttribute("akis:glslHair", Sdf.ValueTypeNames.Bool).Set(bool(hair))
    M.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), "surface")
    MATS[key] = M
    return M

# ---------------------------------------------------------------- mesh
class MeshRec:
    pass
MESHES = {}

def mesh_arrays(me):
    nv, nl, npoly = len(me.vertices), len(me.loops), len(me.polygons)
    co = np.empty(nv * 3, np.float32); me.vertices.foreach_get("co", co)
    cnt = np.empty(npoly, np.int32); me.polygons.foreach_get("loop_total", cnt)
    idx = np.empty(nl, np.int32); me.loops.foreach_get("vertex_index", idx)
    nor = np.empty(nl * 3, np.float32); me.corner_normals.foreach_get("vector", nor)
    mi = np.empty(npoly, np.int32); me.polygons.foreach_get("material_index", mi)
    uv = None
    if me.uv_layers.active is not None:
        uv = np.empty(nl * 2, np.float32); me.uv_layers.active.uv.foreach_get("vector", uv)
    return co.reshape(-1, 3), cnt, idx, nor.reshape(-1, 3), mi, (uv.reshape(-1, 2) if uv is not None else None)

def write_mesh(rec, arrs, t, first):
    co, cnt, idx, nor, mi, uv = arrs
    g = rec.geo
    topo = zlib.crc32(cnt.tobytes(), zlib.crc32(idx.tobytes()))
    pc, nc = zlib.crc32(co.tobytes()), zlib.crc32(nor.tobytes())
    T = Usd.TimeCode.Default() if first else Usd.TimeCode(t)
    def put(attr_name, value, crc, mk):
        a = getattr(g, "Get%sAttr" % attr_name)()
        if first:
            a.Set(mk(value))
            rec.last[attr_name] = (crc, mk(value))
        elif rec.last[attr_name][0] != crc:
            if not a.GetNumTimeSamples():
                a.Set(rec.last[attr_name][1], Usd.TimeCode(FS))   # zaman örnekleri başlarsa ilk değer de örnek olur
            a.Set(mk(value), Usd.TimeCode(t))
            rec.last[attr_name] = (crc, None)
            rec.anim = True
    put("Points", co, pc, lambda v: Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(v)))
    put("Normals", nor, nc, lambda v: Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(v)))
    put("FaceVertexCounts", cnt, topo, lambda v: Vt.IntArray.FromNumpy(np.ascontiguousarray(v)))
    put("FaceVertexIndices", idx, topo, lambda v: Vt.IntArray.FromNumpy(np.ascontiguousarray(v)))
    def uv_set(T):
        if uv is None:
            return
        q = np.round(uv * 65536.0).astype(np.int64)
        keys = q[:, 0] * (1 << 32) + q[:, 1]
        _u, first_i, inv = np.unique(keys, return_index=True, return_inverse=True)
        pv = UsdGeom.PrimvarsAPI(g).GetPrimvar("st")
        if not pv:
            pv = UsdGeom.PrimvarsAPI(g).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.faceVarying)
        pv.Set(Vt.Vec2fArray.FromNumpy(np.ascontiguousarray(uv[first_i])), T)
        pv.SetIndices(Vt.IntArray.FromNumpy(inv.astype(np.int32)), T)
    if not first and rec.last.get("_topo") != topo:   # topoloji değişti: UV de bu kare için
        pv = UsdGeom.PrimvarsAPI(g).GetPrimvar("st")
        if pv and not pv.GetAttr().GetNumTimeSamples():
            pv.Set(pv.Get(Usd.TimeCode.Default()), Usd.TimeCode(FS))
            ia = pv.GetIndicesAttr()
            if ia:
                ia.Set(ia.Get(Usd.TimeCode.Default()), Usd.TimeCode(FS))
        uv_set(Usd.TimeCode(t))
    rec.last["_topo"] = topo
    if first:
        lo, hi = co.min(0), co.max(0)
        g.GetExtentAttr().Set(Vt.Vec3fArray([Gf.Vec3f(*map(float, lo)), Gf.Vec3f(*map(float, hi))]))
        if uv is not None:   # köşe başına UV, tekilleştirilmiş + indeksli
            q = np.round(uv * 65536.0).astype(np.int64)
            keys = q[:, 0] * (1 << 32) + q[:, 1]
            _u, first_i, inv = np.unique(keys, return_index=True, return_inverse=True)
            pv = UsdGeom.PrimvarsAPI(g).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.faceVarying)
            pv.Set(Vt.Vec2fArray.FromNumpy(np.ascontiguousarray(uv[first_i])))
            pv.SetIndices(Vt.IntArray.FromNumpy(inv.astype(np.int32)))

def bind_materials(geo, gpath, mi, slots):
    used = np.unique(mi)
    if len(used) == 1:
        k = int(used[0])
        UsdShade.MaterialBindingAPI.Apply(geo.GetPrim()).Bind(material(slots[k] if 0 <= k < len(slots) else None))
        return
    for k in used:
        sub = UsdGeom.Subset.Define(stage, gpath + "/m%d" % k)
        sub.CreateElementTypeAttr("face"); sub.CreateFamilyNameAttr("materialBind")
        sub.CreateIndicesAttr(Vt.IntArray.FromNumpy(np.nonzero(mi == k)[0].astype(np.int32)))
        UsdShade.MaterialBindingAPI.Apply(sub.GetPrim()).Bind(material(slots[int(k)] if 0 <= k < len(slots) else None))

def mesh_object(ob, mw, t, first_frame):
    key = ob.name
    try:
        me = ob.to_mesh()
    except RuntimeError:
        return
    if me is None or len(me.polygons) == 0:
        ob.to_mesh_clear(); return
    arrs = mesh_arrays(me)
    slots = [s.material for s in ob.material_slots]
    names = set()
    for m_ in slots:
        gi = glsl_info(m_)
        if gi:
            names.update(a[0] for a in gi["attrs"])
    lv = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", lv)
    attrs = {nm: corner_attr(me, nm, lv) for nm in names}
    attrs = {k: v for k, v in attrs.items() if v is not None}
    ob.to_mesh_clear()
    rec = MESHES.get(key)
    if rec is None:
        rec = MeshRec()
        p = "/root/" + pname(key)
        rec.xf = UsdGeom.Xform.Define(stage, p)
        rec.op = rec.xf.AddTransformOp()
        rec.op.Set(gmat(mw))
        rec.mlast = tuple(map(tuple, mw))
        rec.geo = UsdGeom.Mesh.Define(stage, p + "/geo")
        rec.geo.CreateSubdivisionSchemeAttr("none")
        rec.geo.CreateNormalsAttr()
        rec.geo.SetNormalsInterpolation(UsdGeom.Tokens.faceVarying)
        rec.geo.CreateDoubleSidedAttr(True)
        rec.last, rec.anim = {}, False
        write_mesh(rec, arrs, t, True)
        rec.attr_names = sorted(attrs)
        for nm, av in attrs.items():
            pv = UsdGeom.PrimvarsAPI(rec.geo).CreatePrimvar("akis:" + re.sub(r"[^A-Za-z0-9_]", "_", nm), Sdf.ValueTypeNames.Float4Array, UsdGeom.Tokens.faceVarying)
            pv.Set(Vt.Vec4fArray.FromNumpy(np.ascontiguousarray(av)))
            pv.GetAttr().SetCustomDataByKey("akis:name", nm)
        mi = arrs[4]
        used = np.unique(mi)
        if len(used) == 1:
            k = int(used[0])
            UsdShade.MaterialBindingAPI.Apply(rec.geo.GetPrim()).Bind(material(slots[k] if 0 <= k < len(slots) else None))
        else:
            for k in used:
                sub = UsdGeom.Subset.Define(stage, p + "/geo/m%d" % k)
                sub.CreateElementTypeAttr("face"); sub.CreateFamilyNameAttr("materialBind")
                sub.CreateIndicesAttr(Vt.IntArray.FromNumpy(np.nonzero(mi == k)[0].astype(np.int32)))
                UsdShade.MaterialBindingAPI.Apply(sub.GetPrim()).Bind(material(slots[int(k)] if 0 <= k < len(slots) else None))
        MESHES[key] = rec
        return
    topo_before = rec.last.get("_topo")
    write_mesh(rec, arrs, t, False)
    if rec.last.get("_topo") != topo_before:   # topoloji değişti: öznitelikler de bu kare için
        for nm, av in attrs.items():
            pv = UsdGeom.PrimvarsAPI(rec.geo).GetPrimvar("akis:" + re.sub(r"[^A-Za-z0-9_]", "_", nm))
            if pv:
                if not pv.GetAttr().GetNumTimeSamples():
                    pv.Set(pv.Get(Usd.TimeCode.Default()), Usd.TimeCode(FS))
                pv.Set(Vt.Vec4fArray.FromNumpy(np.ascontiguousarray(av)), Usd.TimeCode(t))
    m = tuple(map(tuple, mw))
    if m != rec.mlast:
        if not rec.op.GetAttr().GetNumTimeSamples():
            rec.op.Set(rec.op.Get(Usd.TimeCode.Default()), Usd.TimeCode(FS))
        rec.op.Set(gmat(mw), Usd.TimeCode(t))
        rec.mlast = m

# ---------------------------------------------------------------- saç (ana teller; çocuklar GPU'da)
HAIR = {}
def emitter_area(ob):
    me = ob.data
    a = np.empty(len(me.polygons), np.float32); me.polygons.foreach_get("area", a)
    s = ob.matrix_world.to_scale()
    return float(a.sum()) * abs(s.x * s.y)

import akis.hair as AH   # Python motorumuzun saç yardımcıları (kılavuz okuma, yüzey dağılımı, doku maskeleri)

def _f4(a):
    return Vt.Vec4fArray.FromNumpy(np.ascontiguousarray(np.asarray(a, np.float32).reshape(-1, 4)))

CURVES_OBJ = {}
def curves_object(ob, mw, t):
    """Blender Curves nesnesi (geometri düğümlü saç/kürk) -> BasisCurves; teller çekirdekte genel eğri olarak çizilir.
    Noktalar dünya uzayında, genişlik = 2 x yarıçap; zaman örneği yalnızca değişince yazılır."""
    cd = ob.data
    nc = len(cd.curves)
    if nc == 0:
        return
    npt = len(cd.points)
    pos = np.empty(npt * 3, np.float32)
    cd.attributes["position"].data.foreach_get("vector", pos)
    pos = pos.reshape(-1, 3)
    M = np.array(mw, np.float32)
    pos = np.ascontiguousarray(pos @ M[:3, :3].T + M[:3, 3])
    off = np.empty(nc + 1, np.int32)
    cd.curve_offset_data.foreach_get("value", off)
    cnt = np.diff(off).astype(np.int32)
    ra = cd.attributes.get("radius")
    rad = np.full(npt, 0.005, np.float32)
    if ra is not None and ra.domain == "POINT":
        ra.data.foreach_get("value", rad)
    sc_ = float(np.cbrt(abs(np.linalg.det(M[:3, :3])))) or 1.0
    wid = np.maximum(rad * 2.0 * sc_, 1e-5).astype(np.float32)
    crc = zlib.crc32(pos.tobytes())
    rec = CURVES_OBJ.get(ob.name)
    if rec is None:
        rec = MeshRec()
        UsdGeom.Scope.Define(stage, "/root/_egri")
        c = UsdGeom.BasisCurves.Define(stage, "/root/_egri/" + pname(ob.name))
        c.CreateTypeAttr("linear")
        c.CreateCurveVertexCountsAttr(Vt.IntArray.FromNumpy(cnt))
        c.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(pos))
        c.CreateWidthsAttr(Vt.FloatArray.FromNumpy(wid))
        c.SetWidthsInterpolation(UsdGeom.Tokens.vertex)
        su = cd.attributes.get("surface_uv_coordinate")
        if su is not None and su.domain == "CURVE" and su.data_type == "FLOAT2":
            uvs = np.empty(nc * 2, np.float32)
            su.data.foreach_get("vector", uvs)
            c.GetPrim().CreateAttribute("akis:rootUV", Sdf.ValueTypeNames.Float2Array).Set(Vt.Vec2fArray.FromNumpy(uvs.reshape(-1, 2)))
        mat = ob.material_slots[0].material if len(ob.material_slots) else None
        UsdShade.MaterialBindingAPI.Apply(c.GetPrim()).Bind(material(mat, hair=True))
        rec.c, rec.crc, rec.first = c, crc, pos
        CURVES_OBJ[ob.name] = rec
        log("eğri nesnesi", ob.name, "tel", nc, "nokta", npt)
    elif rec.crc != crc and len(pos) == len(rec.first if rec.first is not None else pos):
        a = rec.c.GetPointsAttr()
        if not a.GetNumTimeSamples():
            a.Set(Vt.Vec3fArray.FromNumpy(rec.first), Usd.TimeCode(FS))
        a.Set(Vt.Vec3fArray.FromNumpy(pos), Usd.TimeCode(t))
        rec.crc = crc

def hair_systems(ob, mw, t):
    """Kılavuz teller (K noktaya örneklenmiş) + çocuk türetme verisi. Çocuklar GPU'da Python motorunun algoritmasıyla
    üretilir: aradeğer (yüzey dağılımı, ağırlıklı kılavuz şekli), kümelenme, kıvrım, pürüz, doku/köşe grubu etkileri."""
    for ps in ob.particle_systems:
        st = ps.settings
        if st.type != "HAIR" or st.render_type != "PATH" or len(ps.particles) == 0:
            continue
        mod = next((md for md in ob.modifiers if md.type == "PARTICLE_SYSTEM" and md.particle_system.name == ps.name), None)
        if mod is not None and not mod.show_render:
            continue   # render'da kapalı saç sistemi
        key = ob.name + "/" + ps.name
        raw = AH._read_paths(ob, ps, mod, True)
        if raw is None or len(raw) == 0:
            continue
        n = len(raw)
        K = int(min(AH.K_MAX, max(3, raw.shape[1])))
        pts = AH._resample(raw, K).astype(np.float32)
        flat = np.ascontiguousarray(pts.reshape(-1, 3))
        crc = zlib.crc32(flat.tobytes())
        rec = HAIR.get(key)
        if rec is None:
            rec = MeshRec()
            p = "/root/_sac/" + pname(key)
            UsdGeom.Scope.Define(stage, "/root/_sac")
            c = UsdGeom.BasisCurves.Define(stage, p)
            c.CreateTypeAttr("linear")
            c.CreateCurveVertexCountsAttr(Vt.IntArray([K] * n))
            c.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(flat))
            w = np.tile(np.linspace(st.root_radius, st.tip_radius, K, dtype=np.float32), n) * st.radius_scale * float(sum(abs(x) for x in mw.to_scale()) / 3.0)
            c.CreateWidthsAttr(Vt.FloatArray.FromNumpy(np.maximum(w, 1e-5).astype(np.float32)))
            c.SetWidthsInterpolation(UsdGeom.Tokens.vertex)
            prim = c.GetPrim()
            ctype, cnum, crad, cclump = CHILD.get(st.name, ("NONE", 0, 0.0, 0.0))
            # kök UV'si
            uv = np.zeros((n, 2), np.float32)
            if mod is not None and hasattr(ob.data, "uv_layers") and len(ob.data.uv_layers):
                for i in range(n):
                    try:
                        uv[i] = ps.particles[i].uv_on_emitter(mod)
                    except Exception:
                        break
            slots = AH._slots(st) if ctype != "NONE" else []
            look = None
            try:
                if slots or ps.vertex_group_density or ps.vertex_group_length or ps.vertex_group_clump:
                    look = AH._surface_lookup(ob, pts[:, 0])
            except Exception as e:
                log("saç kökü yüzeyde bulunamadı", key, e)
            suv = np.zeros((n, 4), np.float32)
            for k, sl in enumerate(slots):
                u2 = AH._uv_at(look, sl["uv"]) if look is not None else None
                suv[:, 2 * k:2 * k + 2] = u2 if u2 is not None else uv
            ones = np.ones(n, np.float32)
            def _vg(name):
                if look is None or not name:
                    return ones
                v = AH._vgroup_at(ob, look, name)
                return ones if v is None else v.astype(np.float32)
            vg_d, vg_l, vg_c = _vg(ps.vertex_group_density), _vg(ps.vertex_group_length), _vg(ps.vertex_group_clump)
            inv = ob.matrix_world.inverted_safe()
            bb = np.array([tuple(q) for q in ob.bound_box], np.float32)
            blo, bhi = bb.min(0), bb.max(0)
            Rm = np.array(inv.to_3x3(), np.float32)
            lroot = pts[:, 0] @ Rm.T + np.array(inv.translation, np.float32)
            gen = (lroot - blo) / np.maximum(bhi - blo, 1e-6)
            nb = np.zeros((n, 2), np.float32)
            if n >= 3:
                from mathutils import Vector
                from mathutils.kdtree import KDTree
                kd = KDTree(n)
                for i in range(n):
                    kd.insert(Vector(pts[i, 0].tolist()), i)
                kd.balance()
                for i in range(n):
                    ids = [r[1] for r in kd.find_n(Vector(pts[i, 0].tolist()), 3) if r[1] != i][:2]
                    while len(ids) < 2:
                        ids.append(i)
                    nb[i] = ids
            if ctype == "NONE" or cnum <= 0:
                mode, nch, count = 0, 1, n
            else:
                mode, nch, count = (1 if ctype == "SIMPLE" else 2), int(cnum), n * int(cnum)
            surf = surf_tv = None
            if mode == 2:
                try:
                    em = AH._emitter(ob, {})
                    r_ = AH._surface_children(ob, ps, em, pts[:, 0], slots) if em is not None else None
                    if r_ is not None:
                        surf, surf_tv = r_
                except Exception as e:
                    log("saç yüzey dağılımı kurulamadı", key, e)
                if surf is None:
                    mode = 3
            # kılavuz başına 5 satır: (uv, uzunluk, yoğunluk grubu) (generated, uzunluk grubu) (slot uv'leri) (kümelenme grubu) (komşular)
            g = np.zeros((n, 5, 4), np.float32)
            g[:, 0, 0:2] = uv; g[:, 0, 3] = vg_d
            g[:, 1, 0:3] = gen; g[:, 1, 3] = vg_l
            g[:, 2] = suv
            g[:, 3, 0] = vg_c
            g[:, 3, 1:4] = pts[:, 0]   # dinlenme kökü: yüzey dağılımı köklerini kılavuzların hareketiyle taşımak için
            g[:, 4, 0:2] = nb
            prim.CreateAttribute("akis:hairGuide", Sdf.ValueTypeNames.Float4Array).Set(_f4(g))
            if surf is not None:
                prim.CreateAttribute("akis:hairSurf", Sdf.ValueTypeNames.Float4Array).Set(_f4(surf))
            # deforme yayıcı: üçgen köşeleri yazılmaz (görünüm grafiğinde topoloji farklı olabilir);
            # kökler GPU'da yakın kılavuzların kök yer değiştirmesiyle taşınır
            rec.surf_tv = None
            cc = AH._curve8(st)
            kax = {"X": 0, "Y": 1, "Z": 2}.get(st.kink_axis, 2)
            kv = ob.matrix_world.to_3x3() @ mathutils_vec([1.0 if i == kax else 0.0 for i in range(3)])
            kv.normalize()
            extra = int(max(2, st.kink_extra_steps)) if (st.kink == "SPIRAL" and mode != 0) else 0
            # Blender saç uzunlukları nesne uzayındadır: nesne ölçeğiyle dünya birimine çevrilir (yarıçap, çocuk yarıçapı,
            # pürüz/kıvrım genlikleri ve gürültü boyutları); oranlar ve frekanslar birimsizdir
            sw = float(sum(abs(x) for x in mw.to_scale()) / 3.0) or 1.0
            U = [
                (n, K, nch, mode),
                (st.root_radius * st.radius_scale * sw, st.tip_radius * st.radius_scale * sw, st.shape, 0.0),
                (st.child_radius * sw, 1.0, 2.0 if cc else st.clump_factor, st.clump_shape),
                (st.roughness_1 * sw, st.roughness_1_size * sw, st.roughness_endpoint * sw, st.roughness_end_shape),
                (AH.KINK.get(st.kink, 0), st.kink_amplitude * sw, st.kink_frequency, 0.0),
                tuple((cc or [0.0] * 8)[:4]), tuple((cc or [0.0] * 8)[4:]),
                (st.child_parting_factor if mode in (2, 3) else 0.0, st.child_parting_min, st.child_parting_max, st.roughness_2 * sw),
                (st.roughness_2_size * sw, st.roughness_2_threshold, st.kink_flat, st.kink_amplitude_clump),
                (kv.x, kv.y, kv.z, st.kink_axis_random),
                (st.kink_shape, st.kink_amplitude_random, extra, (st.clump_noise_size * sw) if getattr(st, "use_clump_noise", False) else 0.0),   # w: topaklama gürültüsü
                (st.length_random, st.child_length, st.child_length_threshold, len(slots)),
            ]
            for k in range(2):
                d = slots[k] if k < len(slots) else None
                U.append((d["dens"], d["length"], d["kfreq"], d["blend"]) if d else (0.0, 0.0, 0.0, 1.0))
                U.append((d["kamp"], d["clump"], d["rough"], d["default"]) if d else (0.0, 0.0, 0.0, 1.0))
            U.append((0.0, len(surf) if surf is not None else 0, count, 0.0))
            prim.CreateAttribute("akis:hairU", Sdf.ValueTypeNames.Float4Array).Set(_f4(U))
            gscale = 1.0 / np.maximum(bhi - blo, 1e-6)
            genm = np.diag([gscale[0], gscale[1], gscale[2], 1.0]).astype(np.float32)
            genm[:3, 3] = -blo * gscale
            genm = genm @ np.array(inv, np.float32)
            prim.CreateAttribute("akis:hairGenM", Sdf.ValueTypeNames.Float4Array).Set(_f4(genm))   # satır düzeni
            for k, sl in enumerate(slots):
                nmk = "mask_%s_%d.exr" % (re.sub(r"[^A-Za-z0-9_]", "_", key), k)
                write_exr(os.path.join(WORK, "textures", nmk), np.repeat(sl["mask"][::-1, :, None], 3, 2))   # Blender alt satırdan
                prim.CreateAttribute("akis:hairMask%d" % k, Sdf.ValueTypeNames.Asset).Set("./textures/" + nmk)
            mat = ob.material_slots[st.material - 1].material if 0 < st.material <= len(ob.material_slots) else None
            # malzemenin okuduğu emitter öznitelikleri (köşe rengi vb.): her kılavuzun kökünde örneklenir (Blender saça kökteki değeri verir)
            gi_ = glsl_info(mat, hair=True)
            if gi_ and gi_.get("attrs"):
                try:
                    lk = look if look is not None else AH._surface_lookup(ob, pts[:, 0])
                    ha = np.full((n, 8), 0.25, np.float32)
                    for (anm, anc, aoff) in gi_["attrs"]:
                        v_ = AH._attr_at(lk, anm, anc) if lk is not None else None
                        if v_ is not None:
                            ha[:, aoff:aoff + anc] = v_
                    prim.CreateAttribute("akis:hairAttr", Sdf.ValueTypeNames.Float4Array).Set(_f4(ha.reshape(n, 2, 4)))
                except Exception as e:
                    log("saç öznitelikleri örneklenemedi", key, e)
            UsdShade.MaterialBindingAPI.Apply(prim).Bind(material(mat, hair=True))
            rec.c, rec.crc, rec.first = c, crc, flat
            HAIR[key] = rec
            log("saç", key, "kılavuz", n, "K", K, "kip", mode, "çocuk", nch, "yüzey üçgeni", 0 if surf is None else len(surf), "slot", len(slots))
        elif rec.crc != crc:
            a = rec.c.GetPointsAttr()
            if not a.GetNumTimeSamples():
                a.Set(Vt.Vec3fArray.FromNumpy(rec.first), Usd.TimeCode(FS))
            a.Set(Vt.Vec3fArray.FromNumpy(flat), Usd.TimeCode(t))
            rec.crc, rec.first = crc, None
        if rec.surf_tv is not None:   # deforme olan yayıcı: dağılım üçgenlerinin köşeleri
            me = ob.data
            nv = len(me.vertices)
            co = np.empty(nv * 3, np.float32); me.vertices.foreach_get("co", co)
            M = np.array(ob.matrix_world, np.float32)
            wco = co.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]
            tv = rec.surf_tv
            if tv.max() < nv:
                sp = np.ascontiguousarray(wco[tv].reshape(-1, 3))
                sc_ = zlib.crc32(sp.tobytes())
                if sc_ != rec.surf_crc:
                    rec.surf_attr.Set(Vt.Vec3fArray.FromNumpy(sp), Usd.TimeCode(t))
                    rec.surf_crc = sc_

def mathutils_vec(v):
    import mathutils
    return mathutils.Vector(v)

# ---------------------------------------------------------------- ışık, kamera, dünya
LIGHTS = {}
def _light_intensity(d):
    """Blender ışık gücü -> UsdLux şiddeti (tip başına; köprünün light() ile aynı dönüşümler)."""
    k = d.energy * (2.0 ** getattr(d, "exposure", 0.0))
    if d.type == 'SUN':
        return k
    if d.type in {"POINT", "SPOT"}:
        r = max(d.shadow_soft_size, 1e-3)
        return (k / (4 * math.pi)) / (math.pi * r * r)
    sx = d.size; sy = d.size_y if d.shape in {"RECTANGLE", "ELLIPSE"} else d.size
    return (k / math.pi) / max(sx * sy, 1e-6)

def light(ob, mw, t):
    d = ob.data
    rec = LIGHTS.get(ob.name)
    if rec is None:
        p = "/root/_isik_" + pname(ob.name)
        k = _light_intensity(d)
        if d.type == "SUN":
            L = UsdLux.DistantLight.Define(stage, p); L.CreateIntensityAttr(k); L.CreateAngleAttr(math.degrees(d.angle))
        elif d.type in {"POINT", "SPOT"}:
            r = max(d.shadow_soft_size, 1e-3)
            L = UsdLux.SphereLight.Define(stage, p); L.CreateRadiusAttr(r); L.CreateIntensityAttr(k)
            if d.type == "SPOT":
                sp = UsdLux.ShapingAPI.Apply(L.GetPrim())
                sp.CreateShapingConeAngleAttr(math.degrees(d.spot_size * 0.5)); sp.CreateShapingConeSoftnessAttr(d.spot_blend)
        else:
            sx = d.size; sy = d.size_y if d.shape in {"RECTANGLE", "ELLIPSE"} else d.size
            L = UsdLux.RectLight.Define(stage, p); L.CreateWidthAttr(sx); L.CreateHeightAttr(sy); L.CreateIntensityAttr(k)
        L.CreateColorAttr(Gf.Vec3f(*d.color))
        light_vis(L, ob, getattr(d, "diffuse_factor", 1.0), getattr(d, "specular_factor", 1.0))
        rec = MeshRec(); rec.op = UsdGeom.Xformable(L.GetPrim()).AddTransformOp(); rec.op.Set(gmat(mw)); rec.m = tuple(map(tuple, mw))
        rec.L, rec.k, rec.col = L, k, tuple(d.color)
        LIGHTS[ob.name] = rec
        return
    # hareketli ışık: güç ve renk değişirse zaman örneği (animasyonlu flaşlar, sönen gözler)
    k, col = _light_intensity(d), tuple(d.color)
    if abs(k - rec.k) > 1e-6 * max(1.0, abs(k)) or max(abs(a - b) for a, b in zip(col, rec.col)) > 1e-4:
        T = Usd.TimeCode(t)
        ia, ca = rec.L.GetIntensityAttr(), rec.L.GetColorAttr()
        for a, prev in ((ia, rec.k), (ca, Gf.Vec3f(*rec.col))):
            if not a.GetNumTimeSamples():
                a.Set(prev, Usd.TimeCode(FS))
        ia.Set(k, T); ca.Set(Gf.Vec3f(*col), T)
        rec.k, rec.col = k, col
    if tuple(map(tuple, mw)) != rec.m:
        if not rec.op.GetAttr().GetNumTimeSamples():
            rec.op.Set(rec.op.Get(Usd.TimeCode.Default()), Usd.TimeCode(FS))
        rec.op.Set(gmat(mw), Usd.TimeCode(t)); rec.m = tuple(map(tuple, mw))

def light_vis(L, ob, kd=1.0, ks=1.0):
    """Cycles ışın görünürlüğü / ışık çarpanları -> UsdLux inputs:diffuse / inputs:specular.
    Parlak (glossy) ışınlara görünmeyen ışık parlak kapanışları (yansıma, saç BSDF'si) aydınlatmaz."""
    kd = kd * float(getattr(ob, "visible_diffuse", True)); ks = ks * float(getattr(ob, "visible_glossy", True))
    if kd != 1.0:
        L.CreateDiffuseAttr(float(kd))
    if ks != 1.0:
        L.CreateSpecularAttr(float(ks))

VLIGHTS = {}
MESH_LIGHT_K = 6   # eğri yayıcı başına en çok yönlü dikdörtgen ışık
def mesh_light(ob, mw, t):
    """Kameraya görünmez ışık yayan mesh (ışık düzeneği kartları): Python motorundaki gibi eşdeğer küre ışığa çevrilir.
    Lambert yayıcı: akı = pi L A; nokta eşdeğeri I = L A / 4 -> yarıçap r = sqrt(A / 4 pi), yüzey parlaklığı = L"""
    me = ob.data
    if not hasattr(me, "polygons") or not len(me.polygons):
        return False
    rec = VLIGHTS.get(ob.name)
    if rec is None:
        col = np.zeros(3); area = 0.0
        M3 = np.array(mw.to_3x3(), np.float64)
        co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3) @ M3.T
        mi = np.empty(len(me.polygons), np.int32); me.polygons.foreach_get("material_index", mi)
        me.calc_loop_triangles()
        tv = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get("vertices", tv); tv = tv.reshape(-1, 3)
        tp = np.empty(len(me.loop_triangles), np.int32); me.loop_triangles.foreach_get("polygon_index", tp)
        ta = 0.5 * np.linalg.norm(np.cross(co[tv[:, 1]] - co[tv[:, 0]], co[tv[:, 2]] - co[tv[:, 0]]), axis=1)
        slots = [sl.material for sl in ob.material_slots]
        for k, m in enumerate(slots):
            if m is None:
                continue
            d = SD.parse_material(m)
            if d.get("kind") != "opaque" or max(d["emit"]) <= 0.05:
                continue
            a = float(ta[mi[tp] == k].sum())
            col += np.array(d["emit"]) * a; area += a
        if area <= 0 or (col / 4.0).max() < 0.5:
            VLIGHTS[ob.name] = False
            return False
        L = col / area
        p = "/root/_isik_m_" + pname(ob.name)
        # yayıcı yüzey yönlü dikdörtgen ışıklara bölünür: üçgenler normallerine göre en çok MESH_LIGHT_K kümeye ayrılır,
        # her küme kendi merkezinden, kendi normali yönünde (kameraya bakan taraf; Cycles mesh yayıcısı iki yüzden yayar)
        # ve kendi alanı kadar ışık verir. Normalleri dağınık küçük kapalı yayıcılar (ampul vb.) eşdeğer küre olarak kalır.
        co_l = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co_l); co_l = co_l.reshape(-1, 3)
        em = np.zeros(len(tp), bool)
        for k, m in enumerate(slots):
            if m is not None:
                dm = SD.parse_material(m)
                if dm.get("kind") == "opaque" and max(dm["emit"]) > 0.05:
                    em |= mi[tp] == k
        T = tv[em]
        nl = np.cross(co_l[T[:, 1]] - co_l[T[:, 0]], co_l[T[:, 2]] - co_l[T[:, 0]])
        al = np.linalg.norm(nl, axis=1) * 0.5
        nu = nl / np.maximum(al[:, None] * 2.0, 1e-12)
        cen = co_l[T].mean(1)
        planar = al.sum() > 0 and np.linalg.norm((nu * al[:, None]).sum(0)) / al.sum() > 0.95
        r_sph = math.sqrt(area / (4 * math.pi))
        rec = MeshRec(); rec.local = None; rec.ops = []
        cam_l = np.array(mw.inverted() @ sc.camera.matrix_world.translation) if sc.camera else None
        if planar or r_sph > 1.0:
            K = 1 if planar else min(MESH_LIGHT_K, len(T))
            # küresel k-ortalama (alan ağırlıklı); başlangıç: en uzak normaller
            cs = [nu[int(np.argmax(al))]]
            while len(cs) < K:
                d_ = np.min(np.stack([1.0 - nu @ c_ for c_ in cs]), 0) * al
                cs.append(nu[int(np.argmax(d_))])
            cs = np.array(cs)
            for _ in range(12):
                lab = np.argmax(nu @ cs.T, 1)
                for j in range(K):
                    w_ = (nu[lab == j] * al[lab == j, None]).sum(0)
                    if np.linalg.norm(w_) > 0:
                        cs[j] = w_ / np.linalg.norm(w_)
            lab = np.argmax(nu @ cs.T, 1)
            import mathutils
            for j in range(K):
                sel = lab == j
                aj = float(al[sel].sum())
                if aj <= 0:
                    continue
                n_l = (nu[sel] * al[sel, None]).sum(0); n_l /= max(np.linalg.norm(n_l), 1e-12)
                ctr = (cen[sel] * al[sel, None]).sum(0) / aj
                if cam_l is not None and np.dot(cam_l - ctr, n_l) < 0:
                    n_l = -n_l
                q = co_l[np.unique(T[sel])] - ctr; q -= np.outer(q @ n_l, n_l)
                ev = np.linalg.eigh(q.T @ q)[1]; u_l = ev[:, 2]; v_l = np.cross(n_l, u_l)
                wq, hq = float(np.ptp(q @ u_l)) or 1e-3, float(np.ptp(q @ v_l)) or 1e-3
                sc_ = math.sqrt(aj / (wq * hq))   # dikdörtgen alanı = kümenin gerçek alanı (eğrilik/üçgen boşluğu)
                lt = UsdLux.RectLight.Define(stage, p + ("_%d" % j if K > 1 else ""))
                lt.CreateWidthAttr(wq * sc_); lt.CreateHeightAttr(hq * sc_)
                lt.CreateIntensityAttr(float(L.max())); lt.CreateColorAttr(Gf.Vec3f(*(L / L.max()).tolist()))
                light_vis(lt, ob)
                B = mathutils.Matrix(((u_l[0], v_l[0], -n_l[0], ctr[0]), (u_l[1], v_l[1], -n_l[1], ctr[1]), (u_l[2], v_l[2], -n_l[2], ctr[2]), (0, 0, 0, 1)))
                o_ = UsdGeom.Xformable(lt.GetPrim()).AddTransformOp()
                rec.ops.append((o_, B))
            rec.local = True
            log("mesh ışığı", ob.name, "%d yönlü dikdörtgen" % len(rec.ops), "alan %.1f" % area, "L", np.round(L, 2).tolist())
            VLIGHTS[ob.name] = rec
            rec.m = None
            lt = None
        else:
            lt = UsdLux.SphereLight.Define(stage, p)
            lt.CreateRadiusAttr(float(r_sph))
            lt.CreateIntensityAttr(float(L.max()))
            lt.CreateColorAttr(Gf.Vec3f(*(L / L.max()).tolist()))
            light_vis(lt, ob)
        if lt is not None:
            rec.op = UsdGeom.Xformable(lt.GetPrim()).AddTransformOp(); rec.m = None
            log("mesh ışığı (küre)", ob.name, "alan %.3f" % area, "L", np.round(L, 2).tolist())
        VLIGHTS[ob.name] = rec
    if rec is False:
        return False
    import mathutils
    if getattr(rec, "local", None):   # yönlü kart ışıkları: nesne dönüşümü x her kümenin yerel çerçevesi
        key = tuple(np.round(np.array(mw).ravel(), 6))
        for (o_, B) in rec.ops:
            m_ = mw @ B
            if rec.m is None:
                o_.Set(gmat(m_))
            elif key != rec.m:
                if not o_.GetAttr().GetNumTimeSamples():
                    o_.Set(o_.Get(Usd.TimeCode.Default()), Usd.TimeCode(FS))
                o_.Set(gmat(m_), Usd.TimeCode(t))
        rec.m = key
        return True
    if True:
        bb = np.array([tuple(mw @ mathutils_vec(q)) for q in ob.bound_box])
        c = (bb.min(0) + bb.max(0)) * 0.5
        m = mathutils.Matrix.Translation(mathutils.Vector(c.tolist()))
        key = tuple(np.round(c, 6))
    if rec.m is None:
        rec.op.Set(gmat(m))
    elif key != rec.m:
        if not rec.op.GetAttr().GetNumTimeSamples():
            rec.op.Set(rec.op.Get(Usd.TimeCode.Default()), Usd.TimeCode(FS))
        rec.op.Set(gmat(m), Usd.TimeCode(t))
    rec.m = key
    return True

CAM = None
def camera(t):
    global CAM
    cam = sc.camera
    c = cam.data
    r = sc.render
    aspect = (r.resolution_x * r.pixel_aspect_x) / max(r.resolution_y * r.pixel_aspect_y, 1e-6)
    if c.sensor_fit == "VERTICAL":
        fov_y = 2 * math.atan(c.sensor_height * 0.5 / c.lens)
    elif c.sensor_fit == "HORIZONTAL" or aspect >= 1.0:
        fov_y = 2 * math.atan(math.tan(math.atan(c.sensor_width * 0.5 / c.lens)) / aspect)
    else:
        fov_y = 2 * math.atan(c.sensor_width * 0.5 / c.lens)
    vap = 2 * c.lens * math.tan(fov_y * 0.5)
    if CAM is None:
        CAM = UsdGeom.Camera.Define(stage, "/root/_kamera")
        CAM.CreateClippingRangeAttr(Gf.Vec2f(c.clip_start, c.clip_end))
        CAM.CreateProjectionAttr("orthographic" if c.type == "ORTHO" else "perspective")
        CAM.op = CAM.AddTransformOp()
    T = Usd.TimeCode(t)
    CAM.op.Set(gmat(cam.matrix_world), T)
    CAM.GetFocalLengthAttr().Set(c.lens / 100.0, T)            # mm -> sahne biriminin onda biri (m)
    if c.type == "ORTHO":
        # ortografik: açıklık = görüntü düzleminin boyu (sahne biriminin onda biri); ortho_scale sığdırılan kenarın boyudur
        fit_w = c.sensor_fit == "HORIZONTAL" or (c.sensor_fit == "AUTO" and aspect >= 1.0)
        hgt = c.ortho_scale / aspect if fit_w else c.ortho_scale
        CAM.GetVerticalApertureAttr().Set(hgt * 10.0, T)
        CAM.GetHorizontalApertureAttr().Set(hgt * aspect * 10.0, T)
    else:
        CAM.GetVerticalApertureAttr().Set(vap / 100.0, T)
        CAM.GetHorizontalApertureAttr().Set(vap * aspect / 100.0, T)
    if c.dof.use_dof:
        fd = (c.dof.focus_object.matrix_world.translation - cam.matrix_world.translation).length if c.dof.focus_object else c.dof.focus_distance
        CAM.GetFStopAttr().Set(c.dof.aperture_fstop, T)
        CAM.GetFocusDistanceAttr().Set(fd, T)

def world():
    """Dünya: Light Path karışımında ışıklandırma dalı; Gamma (EXR'e uygulanır) ve Mapping Z dönüşü desteklenir."""
    import mathutils
    w = sc.world
    if w is None:
        return
    col, k, tex, rotz = tuple(w.color)[:3], 1.0, None, 0.0
    if w.use_nodes and w.node_tree:
        out = next((n for n in w.node_tree.nodes if n.type == "OUTPUT_WORLD" and n.is_active_output), None)
        bg = None
        if out is not None and out.inputs["Surface"].is_linked:
            n = out.inputs["Surface"].links[0].from_node
            if n.type == "MIX_SHADER":   # 1. giriş: kamera dışı ışınlar (aydınlatma), 2.: kamera
                for sk in (n.inputs[1], n.inputs[2]):
                    if sk.is_linked and sk.links[0].from_node.type == "BACKGROUND":
                        bg = sk.links[0].from_node; break
            elif n.type == "BACKGROUND":
                bg = n
        if bg is not None:
            if not bg.inputs["Strength"].is_linked:
                k = float(bg.inputs["Strength"].default_value)
            cs = bg.inputs["Color"]
            gamma, node = 1.0, cs.links[0].from_node if cs.is_linked else None
            if node is not None and node.type == "GAMMA":
                gamma = float(node.inputs["Gamma"].default_value)
                node = node.inputs["Color"].links[0].from_node if node.inputs["Color"].is_linked else None
            if node is not None and node.type == "TEX_ENVIRONMENT" and node.image is not None:
                img = node.image
                v = node.inputs.get("Vector")
                if v is not None and v.is_linked and v.links[0].from_node.type == "MAPPING":
                    mpn = v.links[0].from_node
                    rotz = float(mpn.inputs["Rotation"].default_value[2])
                    if mpn.vector_type == "TEXTURE":
                        rotz = -rotz
                if abs(gamma - 1.0) > 1e-3:   # gamma'yı pikselle birlikte yeni EXR'e göm
                    px = np.empty(img.size[0] * img.size[1] * 4, np.float32); img.pixels.foreach_get(px)
                    px = px.reshape(-1, 4); px[:, :3] = np.power(np.maximum(px[:, :3], 0), gamma)
                    dst = os.path.join(WORK, "textures", "env_gamma.exr")
                    write_exr(dst, px[:, :3].reshape(img.size[1], img.size[0], 3)[::-1])
                    tex = "./textures/env_gamma.exr"
                else:
                    tex = texture(img)
                col = (1.0, 1.0, 1.0)
            elif not cs.is_linked:
                col = tuple(cs.default_value)[:3]
    D = UsdLux.DomeLight.Define(stage, "/root/_dunya")
    D.CreateColorAttr(Gf.Vec3f(*map(float, col))); D.CreateIntensityAttr(k)
    if tex:
        D.CreateTextureFileAttr(tex)
    # kamera dalı (Light Path: Is Camera Ray -> 2. giriş): görünen arka plan kendi gücü ve gamma'sıyla
    try:
        out = next((n for n in w.node_tree.nodes if n.type == "OUTPUT_WORLD" and n.is_active_output), None)
        mx = out.inputs["Surface"].links[0].from_node if out is not None and out.inputs["Surface"].is_linked else None
        if mx is not None and mx.type == "MIX_SHADER" and mx.inputs[0].is_linked and mx.inputs[0].links[0].from_socket.name == "Is Camera Ray" and mx.inputs[2].is_linked:
            bgc = mx.inputs[2].links[0].from_node
            if bgc.type == "BACKGROUND":
                kc = float(bgc.inputs["Strength"].default_value)
                node = bgc.inputs["Color"].links[0].from_node if bgc.inputs["Color"].is_linked else None
                gm = 1.0
                if node is not None and node.type == "GAMMA":
                    gm = float(node.inputs["Gamma"].default_value)
                    node = node.inputs["Color"].links[0].from_node if node.inputs["Color"].is_linked else None
                if node is not None and node.type == "TEX_ENVIRONMENT" and node.image is not None:
                    img = node.image
                    px = np.empty(img.size[0] * img.size[1] * 4, np.float32); img.pixels.foreach_get(px)
                    px = px.reshape(-1, 4); px[:, :3] = np.power(np.maximum(px[:, :3], 0), gm)
                    dst = os.path.join(WORK, "textures", "env_camera.exr")
                    write_exr(dst, px[:, :3].reshape(img.size[1], img.size[0], 3)[::-1])
                    P = D.GetPrim()
                    P.CreateAttribute("akis:bgTexture", Sdf.ValueTypeNames.Asset).Set("./textures/env_camera.exr")
                    P.CreateAttribute("akis:bgIntensity", Sdf.ValueTypeNames.Float).Set(kc)
                    log("dünya kamera dalı: güç", kc, "gamma", gm)
    except Exception as e:
        log("kamera dalı atlandı", e)
    # AKIŞ eş-dikdörtgen eşlemesi (Y-yukarı) <- Blender (Z-yukarı) + Mapping dönüşü
    A = mathutils.Matrix(((0, 0, -1, 0), (-1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 0, 1)))   # d'' = (-b.y, b.z, -b.x)
    M = mathutils.Matrix.Rotation(-rotz, 4, "Z") @ A
    UsdGeom.Xformable(D.GetPrim()).AddTransformOp().Set(gmat(M))
    log("dünya: doku", tex, "güç", k, "gamma uygulandı" if tex and "gamma" in tex else "", "dönüş", round(math.degrees(rotz), 1))

# ---------------------------------------------------------------- koleksiyon/parçacık örnekleri -> PointInstancer
INST = {}
def quat_from_mats(R):   # (N,3,3) -> (N,4) w,x,y,z (vektörel)
    t = R[:, 0, 0] + R[:, 1, 1] + R[:, 2, 2]
    q = np.zeros((len(R), 4), np.float64)
    m = t > 0
    s = np.sqrt(np.maximum(t[m] + 1.0, 1e-12)) * 2
    q[m, 0] = 0.25 * s; q[m, 1] = (R[m, 2, 1] - R[m, 1, 2]) / s; q[m, 2] = (R[m, 0, 2] - R[m, 2, 0]) / s; q[m, 3] = (R[m, 1, 0] - R[m, 0, 1]) / s
    for ax in range(3):
        a, b, c = ax, (ax + 1) % 3, (ax + 2) % 3
        mm = (~m) & (R[:, a, a] >= R[:, b, b]) & (R[:, a, a] >= R[:, c, c])
        m = m | mm
        s = np.sqrt(np.maximum(1.0 + R[mm, a, a] - R[mm, b, b] - R[mm, c, c], 1e-12)) * 2
        q[mm, 0] = (R[mm, c, b] - R[mm, b, c]) / s
        q[mm, 1 + a] = 0.25 * s
        q[mm, 1 + b] = (R[mm, b, a] + R[mm, a, b]) / s
        q[mm, 1 + c] = (R[mm, c, a] + R[mm, a, c]) / s
    return q / np.linalg.norm(q, axis=1, keepdims=True)

def flush_instances(groups, t, first_frame):
    for proto_name, (proto, mats) in groups.items():
        M = np.asarray(mats, np.float64)          # (N,4,4) Blender satır/sütun: m[r][c]
        pos = M[:, :3, 3].astype(np.float32)
        S = np.linalg.norm(M[:, :3, :3], axis=1)  # sütun normları
        R = M[:, :3, :3] / np.maximum(S[:, None, :], 1e-12)
        q = quat_from_mats(R).astype(np.float32)
        crc = zlib.crc32(M.astype(np.float32).tobytes())
        rec = INST.get(proto_name)
        if rec is None:
            rec = MeshRec()
            p = "/root/_ornek/" + pname(proto_name)
            UsdGeom.Scope.Define(stage, "/root/_ornek")
            pi = UsdGeom.PointInstancer.Define(stage, p)
            proto_path = p + "/Protos/" + pname("P_" + proto_name)
            UsdGeom.Scope.Define(stage, p + "/Protos")
            UsdGeom.Xform.Define(stage, proto_path)
            if proto is not None:
                write_proto(proto, proto_path)
            pi.CreatePrototypesRel().SetTargets([Sdf.Path(proto_path)])
            rec.pi, rec.crc, rec.n = pi, crc, len(M)
            rec.pi.CreateProtoIndicesAttr(Vt.IntArray(len(M), 0))
            rec.pi.CreatePositionsAttr(Vt.Vec3fArray.FromNumpy(pos))
            rec.pi.CreateOrientationsAttr(Vt.QuathArray([Gf.Quath(float(a[0]), float(a[1]), float(a[2]), float(a[3])) for a in q]))
            rec.pi.CreateScalesAttr(Vt.Vec3fArray.FromNumpy(S.astype(np.float32)))
            rec.first = (pos, q, S)
            INST[proto_name] = rec
        elif rec.crc != crc:   # hareketli örnekler (rüzgar vb.): zaman örneği
            T = Usd.TimeCode(t)
            for nm, val in (("Positions", pos), ("Scales", S.astype(np.float32))):
                a = getattr(rec.pi, "Get%sAttr" % nm)()
                if not a.GetNumTimeSamples() and rec.first is not None:
                    a.Set(a.Get(Usd.TimeCode.Default()), Usd.TimeCode(FS))
                a.Set(Vt.Vec3fArray.FromNumpy(val), T)
            a = rec.pi.GetOrientationsAttr()
            if not a.GetNumTimeSamples():
                a.Set(a.Get(Usd.TimeCode.Default()), Usd.TimeCode(FS))
            a.Set(Vt.QuathArray([Gf.Quath(float(x[0]), float(x[1]), float(x[2]), float(x[3])) for x in q]), T)
            if len(M) != rec.n:
                rec.pi.GetProtoIndicesAttr().Set(Vt.IntArray(len(M), 0), T)
                rec.n = len(M)
            rec.crc, rec.first = crc, None

def write_proto(proto, path):
    arrs, slots, attrs = proto
    rec = MeshRec()
    rec.geo = UsdGeom.Mesh.Define(stage, path + "/geo")
    rec.geo.CreateSubdivisionSchemeAttr("none")
    rec.geo.CreateNormalsAttr(); rec.geo.SetNormalsInterpolation(UsdGeom.Tokens.faceVarying)
    rec.last, rec.anim = {}, False
    write_mesh(rec, arrs, FS, True)
    for nm, av in attrs.items():
        pv = UsdGeom.PrimvarsAPI(rec.geo).CreatePrimvar("akis:" + re.sub(r"[^A-Za-z0-9_]", "_", nm), Sdf.ValueTypeNames.Float4Array, UsdGeom.Tokens.faceVarying)
        pv.Set(Vt.Vec4fArray.FromNumpy(np.ascontiguousarray(av)))
        pv.GetAttr().SetCustomDataByKey("akis:name", nm)
    bind_materials(rec.geo, path + "/geo", arrs[4], slots)

# ---------------------------------------------------------------- kareler: render bağımlılık grafiği (sahte motor)
MOVING = set()   # önceki karede deforme olan / yer değiştiren nesneler (örnek yayıcıları için)
def export_frame(dg, f):
    first = f == FS
    groups = {}
    for inst in dg.object_instances:
        ob = inst.object
        if inst.is_instance:
            if not first:   # statik yayıcının örnekleri değişmez: yeniden toplama
                par = inst.parent
                if par is None or par.name not in MOVING:
                    continue
            if ob.type == "MESH":
                g = groups.get(ob.name)
                if g is None:   # prototip verisi şimdi kopyalanır: yineleme sonrası örnek nesnesi geçersizdir
                    proto = None
                    if ob.name not in INST:
                        try:
                            me = ob.to_mesh()
                            if me is not None and len(me.polygons):
                                sl_ = [sl.material for sl in ob.material_slots]
                                nm_ = set()
                                for m_ in sl_:
                                    gi = glsl_info(m_)
                                    if gi:
                                        nm_.update(a[0] for a in gi["attrs"])
                                lv_ = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", lv_)
                                at_ = {k: v for k, v in ((n2, corner_attr(me, n2, lv_)) for n2 in nm_) if v is not None}
                                proto = (mesh_arrays(me), sl_, at_)
                        except RuntimeError:
                            pass
                        ob.to_mesh_clear()
                    g = groups[ob.name] = (proto, [])
                m = inst.matrix_world
                g[1].append([[m[r][c] for c in range(4)] for r in range(4)])
            continue
        if ob.type == "LIGHT":
            light(ob, inst.matrix_world, f)
        elif ob.type == "CURVES":
            if ob.visible_camera:
                curves_object(ob, inst.matrix_world, f)
        elif ob.type in {"MESH", "CURVE", "SURFACE", "META", "FONT"}:
            if not ob.visible_camera:
                # kameraya görünmez yayıcı: ışığa çevrilir (Python motoru gibi), mesh yazılmaz
                if ob.type == "MESH":
                    mesh_light(ob, inst.matrix_world, f)
                continue
            if inst.show_self:
                mesh_object(ob, inst.matrix_world, f, first)
            if ob.type == "MESH":
                hair_systems(ob, inst.matrix_world, f)
    flush_instances(groups, f, first)
    MOVING.clear()
    for k, r in MESHES.items():
        if r.anim or r.op.GetAttr().GetNumTimeSamples():
            MOVING.add(k)
    camera(f)
    anim = sum(1 for r in MESHES.values() if r.anim)
    log("kare", f, "mesh", len(MESHES), "deforme", anim, "saç", len(HAIR), "örnek grubu", len(INST),
        "örnek", sum(len(v[1]) for v in groups.values()), "doku", len([v for v in TEX.values() if v]),
        "RSS %.1f GB" % (int(open("/proc/self/statm").read().split()[1]) * 4096 / 1e9))

class AkisExport(bpy.types.RenderEngine):
    bl_idname = "AKIS_EXPORT"
    bl_label = "AKIŞ aktarım"
    def render(self, depsgraph):
        try:
            export_frame(depsgraph, depsgraph.scene.frame_current)
        except Exception:
            import traceback; traceback.print_exc()
            os._exit(3)
bpy.utils.register_class(AkisExport)
sc.render.engine = "AKIS_EXPORT"
sc.render.resolution_percentage = 1   # sonuç tamponu küçük (yalnızca grafik için)
world()
rootp = root.GetPrim()
rootp.CreateAttribute("akis:glslLib", Sdf.ValueTypeNames.String).Set(NG.LIB + NG.GLOBALS + NG.CLEMIT)
# dünya düğüm ağacı -> GLSL (Python motorunun compile_world'ü): aydınlatma dalı pişirilir, kamera dalı arka plan
try:
    _w = sc.world
    _wo = SD._output_node(_w.node_tree) if (_w is not None and _w.node_tree) else None
    _wr = NG.compile_world(_w, _wo) if _wo is not None else None
    if _wr is not None:
        _wr["src"] = BN.blenderize(_wr["src"])
        rootp.CreateAttribute("akis:worldGlsl", Sdf.ValueTypeNames.String).Set(_wr["src"])
        _pb = np.ascontiguousarray(NG.param_buffer(_wr["params"], _wr["nparams"]), np.float32)
        rootp.CreateAttribute("akis:worldParams", Sdf.ValueTypeNames.Float4Array).Set(Vt.Vec4fArray.FromNumpy(_pb))
        rootp.CreateAttribute("akis:worldImages", Sdf.ValueTypeNames.AssetArray).Set([Sdf.AssetPath(texture(im) or "") for im in _wr["images"]])
        rootp.CreateAttribute("akis:worldImagesSrgb", Sdf.ValueTypeNames.IntArray).Set(Vt.IntArray([1 if im.colorspace_settings.name == "sRGB" else 0 for im in _wr["images"]]))
        _wd = SD.world_data(_w)
        rootp.CreateAttribute("akis:worldColor", Sdf.ValueTypeNames.Float3).Set(Gf.Vec3f(*[float(x) for x in _wd["color"][:3]]))
        rootp.CreateAttribute("akis:worldFog", Sdf.ValueTypeNames.Float).Set(float(_wd.get("fog", 0.0)))
        log("dünya GLSL", len(_wr["src"]), "karakter,", len(_wr["images"]), "görüntü")
except Exception as e:
    log("dünya GLSL yazılamadı", e)
vs_ = sc.view_settings
rootp.CreateAttribute("akis:viewTransform", Sdf.ValueTypeNames.String).Set(vs_.view_transform)
rootp.CreateAttribute("akis:viewExposure", Sdf.ValueTypeNames.Float).Set(float(vs_.exposure))
rootp.CreateAttribute("akis:viewGamma", Sdf.ValueTypeNames.Float).Set(float(vs_.gamma))
rootp.CreateAttribute("akis:viewLook", Sdf.ValueTypeNames.String).Set(vs_.look)
try:
    lut, lo_, hi_ = make_view_lut()
    rootp.CreateAttribute("akis:viewLut", Sdf.ValueTypeNames.Asset).Set(lut)
    rootp.CreateAttribute("akis:viewLutRange", Sdf.ValueTypeNames.Float2).Set(Gf.Vec2f(lo_, hi_))
except Exception as e:
    log("LUT üretilemedi", e)
# 1. kare render grafiğiyle (tam sahne + koleksiyon örnekleri); sonrakiler hafif görünüm grafiğiyle:
# değişen tek şey deformasyon/dönüşüm/kamera/saç ana telleri (alt bölme düzeyi render'a eşitlendi). Bellek kare sayısıyla büyümez.
sc.frame_set(FS)
bpy.ops.render.render(write_still=False)
for f in range(FS + 1, FE + 1):
    sc.frame_set(f)
    export_frame(bpy.context.evaluated_depsgraph_get(), f)
stage.GetRootLayer().Save()
log("usdc %.1f MB" % (os.path.getsize(USDC) / 1e6))
ok = UsdUtils.CreateNewUsdzPackage(Sdf.AssetPath(USDC), OUT)
log("usdz", "tamam" if ok else "BAŞARISIZ", "%.1f MB" % (os.path.getsize(OUT) / 1e6 if os.path.exists(OUT) else 0))
