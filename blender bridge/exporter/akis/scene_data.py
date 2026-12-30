# AKIŞ - Blender sahnesinden motorun ihtiyaç duyduğu verilerin çıkarılması
import math
import numpy as np
import bpy
from mathutils import Matrix, Vector
from . import nodeeval as NE

FAKE_FOG = []
GEO_DEP = {'TEX_COORD', 'NEW_GEOMETRY', 'ATTRIBUTE', 'VERTEX_COLOR', 'TEX_NOISE', 'UVMAP'}

GEOM_TYPES = {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META', 'CURVES'}


# ------------------------------------------------------------------ malzemeler

def _inp(node, *names):
    for n in names:
        s = node.inputs.get(n)
        if s is not None:
            return s
    return None


def _val(node, names, default):
    s = _inp(node, *names) if isinstance(names, tuple) else _inp(node, names)
    if s is None:
        return default
    v = NE.sock(s)
    if isinstance(default, tuple):
        c = NE._c(v)
        return (c[0], c[1], c[2], 1.0)
    return NE._f(v)


def _num(v):
    return v if isinstance(v, np.ndarray) and v.ndim > 0 else float(v)


def _S(v):
    return NE._scalar(v)


def _dv(s):
    v = s.default_value
    try:
        return tuple(v)
    except TypeError:
        return v


def _color_tex(node, names):
    s = _inp(node, *names)
    if s is None or not s.is_linked:
        return None
    n = s.links[0].from_node
    for _ in range(4):
        if n.type == 'TEX_IMAGE' and n.image is not None:
            return n.image
        # renk düzeltme düğümleri vb. içinden geçmeyi dene
        nxt = None
        for i in n.inputs:
            if i.is_linked and i.type in {'RGBA', 'VECTOR'}:
                nxt = i.links[0].from_node
                break
        if nxt is None:
            return None
        n = nxt
    return None


def _default_surface():
    return dict(base=(0.8, 0.8, 0.8, 1.0), rough=0.5, metal=0.0, trans=0.0, ior=1.45,
                emit=(0.0, 0.0, 0.0), tex=None, spec=1.0, transp=0.0, facing=0)


def _mix(a, b, f):
    out = {}
    for k in a:
        va, vb = a[k], b[k]
        if k == 'tex':
            out[k] = va or vb
        elif k == 'rough':
            # BSDF karışımında pürüzlülük doğrusal karışmaz: log uzayında karıştır (parlak bileşen baskın kalır)
            out[k] = np.exp(np.log(np.maximum(va, 0.02)) * (1 - f) + np.log(np.maximum(vb, 0.02)) * f)
        elif k == 'facing':
            out[k] = max(va, vb)
        elif isinstance(va, tuple):
            out[k] = tuple(x * (1 - f) + y * f for x, y in zip(va, vb))
        else:
            out[k] = va * (1 - f) + vb * f
    return out


def _eval_surface(node, depth=0):
    m = _default_surface()
    if node is None or depth > 8:
        return m
    t = node.type
    if t == 'BSDF_PRINCIPLED':
        c = _val(node, ('Base Color',), (0.8, 0.8, 0.8, 1.0))
        m['base'] = (c[0], c[1], c[2], _S(_val(node, ('Alpha',), 1.0)))
        m['tex'] = _color_tex(node, ('Base Color',))
        m['rough'] = _num(_val(node, ('Roughness',), 0.5))
        m['metal'] = _num(_val(node, ('Metallic',), 0.0))
        m['trans'] = _num(_val(node, ('Transmission Weight', 'Transmission'), 0.0))
        m['ior'] = _num(_val(node, ('IOR',), 1.45))
        ec = _val(node, ('Emission Color', 'Emission'), (0, 0, 0, 1))
        es = _num(_val(node, ('Emission Strength',), 1.0))
        m['emit'] = (ec[0] * es, ec[1] * es, ec[2] * es)
        m['spec'] = _num(_val(node, ('Specular IOR Level',), 0.5)) * 2.0
    elif t in {'BSDF_DIFFUSE', 'BSDF_OREN_NAYAR'}:
        c = _val(node, ('Color',), (0.8, 0.8, 0.8, 1))
        m['base'] = (c[0], c[1], c[2], 1.0)
        m['tex'] = _color_tex(node, ('Color',))
        m['rough'] = 1.0
        m['spec'] = 0.0
    elif t in {'BSDF_GLOSSY', 'BSDF_ANISOTROPIC', 'BSDF_METALLIC'}:
        c = _val(node, ('Color', 'Base Color'), (0.8, 0.8, 0.8, 1))
        m['base'] = (c[0], c[1], c[2], 1.0)
        m['rough'] = _num(_val(node, ('Roughness',), 0.2))
        m['metal'] = 1.0
    elif t in {'BSDF_GLASS', 'BSDF_REFRACTION'}:
        c = _val(node, ('Color',), (1, 1, 1, 1))
        m['base'] = (c[0], c[1], c[2], 1.0)
        m['rough'] = _num(_val(node, ('Roughness',), 0.0))
        m['ior'] = _num(_val(node, ('IOR',), 1.45))
        m['trans'] = 1.0
    elif t == 'EMISSION':
        c = _val(node, ('Color',), (1, 1, 1, 1))
        s = _num(_val(node, ('Strength',), 1.0))
        m['base'] = (0.0, 0.0, 0.0, 1.0)
        m['emit'] = (c[0] * s, c[1] * s, c[2] * s)
        m['spec'] = 0.0
        up = NE.upstream_types(_inp(node, 'Strength'))
        if ('NEW_GEOMETRY', 'Incoming') in up or ('NEW_GEOMETRY', 'Normal') in up and 'VECT_MATH' in up:
            m['facing'] = 1
        elif ('LAYER_WEIGHT', 'Facing') in up or 'FRESNEL' in up:
            m['facing'] = 2
    elif t == 'BSDF_TRANSPARENT':
        c = _val(node, ('Color',), (1, 1, 1, 1))
        m['base'] = (c[0], c[1], c[2], 1.0)
        m['transp'] = 1.0
        m['rough'] = 0.0
        m['spec'] = 0.0
    elif t == 'MIX_SHADER':
        f = node.inputs[0]
        up = NE.upstream_types(f)
        if NE.CTX.get('geo') is not None:
            fac = np.clip(NE.with_ctx(lambda: NE._f(NE.sock(f)), camera=0.0), 0.0, 1.0)
        elif 'LIGHT_PATH' in up or 'CAMERA' in up:
            # kamera ışınına özel hile (ör. sahte mesafe sisi): ışık hesabında 0 kabul edilir
            f10 = NE.with_ctx(lambda: NE._f(NE.sock(f)), camera=1.0, dist=10.0)
            f100 = NE.with_ctx(lambda: NE._f(NE.sock(f)), camera=1.0, dist=100.0)
            i2 = node.inputs[2]
            if 'CAMERA' in up and i2.is_linked and i2.links[0].from_node.type == 'EMISSION' and 0 < f10 < f100 < 1:
                en = i2.links[0].from_node
                col = _val(en, ('Color',), (0, 0, 0, 1))
                st = _num(_val(en, ('Strength',), 1.0))
                FAKE_FOG.append(((col[0] * st, col[1] * st, col[2] * st), -math.log(max(1 - f10, 1e-6)) / 10.0))
            # yalnız 'Is Camera Ray' gibi ışın türü seçimi (mesafe yok): görünen yüzey kamera dalıdır
            def _top(i):
                sk = node.inputs[i]
                return sk.links[0].from_node.type if sk.is_linked else None
            vis_trick = ('CAMERA' not in up and 'BSDF_TRANSPARENT' in (_top(1), _top(2))
                         and bool((NE.upstream_types(node.inputs[1]) | NE.upstream_types(node.inputs[2])) & {'BSDF_REFRACTION', 'BSDF_GLASS'}))
            fac = NE.with_ctx(lambda: NE._f(NE.sock(f)), camera=1.0 if vis_trick else 0.0)
        else:
            fac = float(np.clip(_S(NE._f(NE.sock(f))), 0.0, 1.0))
        a = _eval_surface(node.inputs[1].links[0].from_node if node.inputs[1].is_linked else None, depth + 1)
        b = _eval_surface(node.inputs[2].links[0].from_node if node.inputs[2].is_linked else None, depth + 1)
        if not node.inputs[1].is_linked:
            return b
        if not node.inputs[2].is_linked:
            return a
        return _mix(a, b, fac)
    elif t == 'ADD_SHADER':
        a = _eval_surface(node.inputs[0].links[0].from_node if node.inputs[0].is_linked else None, depth + 1)
        b = _eval_surface(node.inputs[1].links[0].from_node if node.inputs[1].is_linked else None, depth + 1)
        r = _mix(a, b, 0.5)
        r['emit'] = tuple(x + y for x, y in zip(a['emit'], b['emit']))
        r['transp'] = min(1.0, a['transp'] + b['transp'])
        # saydam + emisyon: rengi saydam bileşenden al
        r['transp'] = np.minimum(1.0, a['transp'] + b['transp'])
        if _S(a['transp']) > 0.5 and _S(b['transp']) < 0.5 and max(_S(b['base'][:3])) == 0.0:
            r['base'] = a['base']
        elif _S(b['transp']) > 0.5 and _S(a['transp']) < 0.5 and max(_S(a['base'][:3])) == 0.0:
            r['base'] = b['base']
        return r
    elif t == 'GROUP':
        # grubun içindeki çıktıya bağlı ilk shader'ı izle
        tree = node.node_tree
        if tree:
            for n in tree.nodes:
                if n.type == 'GROUP_OUTPUT':
                    for i in n.inputs:
                        if i.is_linked and i.type == 'SHADER':
                            return _eval_surface(i.links[0].from_node, depth + 1)
    return m


def _eval_volume(node):
    v = dict(color=(0.8, 0.8, 0.8), density=1.0, absorb=(0.0, 0.0, 0.0), emit=(0.0, 0.0, 0.0), aniso=0.0)
    if node is None:
        return None
    t = node.type
    if t == 'PRINCIPLED_VOLUME':
        c = _val(node, ('Color',), (0.5, 0.5, 0.5, 1))
        v['color'] = tuple(c[:3])
        v['density'] = _num(_val(node, ('Density',), 1.0))
        a = _val(node, ('Absorption Color',), (0, 0, 0, 1))
        v['absorb'] = tuple(a[:3])
        es = _num(_val(node, ('Emission Strength',), 0.0))
        ec = _val(node, ('Emission Color',), (1, 1, 1, 1))
        bb = _num(_val(node, ('Blackbody Intensity',), 0.0))
        v['emit'] = (ec[0] * es, ec[1] * es, ec[2] * es)
        if bb > 0:
            temp = _num(_val(node, ('Temperature',), 1000.0))
            k = min(max((temp - 800.0) / 4000.0, 0.0), 1.0)
            v['emit'] = tuple(e + bb * x for e, x in zip(v['emit'], (1.0, 0.25 + 0.6 * k, 0.05 + 0.9 * k * k)))
        v['aniso'] = _num(_val(node, ('Anisotropy',), 0.0))
    elif t == 'VOLUME_SCATTER':
        c = _val(node, ('Color',), (0.8, 0.8, 0.8, 1))
        v['color'] = tuple(c[:3])
        v['density'] = _num(_val(node, ('Density',), 1.0))
        v['aniso'] = _num(_val(node, ('Anisotropy',), 0.0))
    elif t == 'VOLUME_ABSORPTION':
        c = _val(node, ('Color',), (0.8, 0.8, 0.8, 1))
        v['color'] = (0.0, 0.0, 0.0)
        v['absorb'] = tuple(1.0 - x for x in c[:3])
        v['density'] = _num(_val(node, ('Density',), 1.0))
    elif t == 'EMISSION':
        c = _val(node, ('Color',), (1, 1, 1, 1))
        s = _num(_val(node, ('Strength',), 1.0))
        v['color'] = (0.0, 0.0, 0.0)
        v['emit'] = (c[0] * s, c[1] * s, c[2] * s)
        v['density'] = 0.0001
    else:
        return None
    return v


def _output_node(tree):
    if tree is None:
        return None
    outs = [n for n in tree.nodes if n.type in {'OUTPUT_MATERIAL', 'OUTPUT_WORLD'}]
    for n in outs:
        if getattr(n, 'is_active_output', False) and getattr(n, 'target', 'ALL') in {'ALL', 'EEVEE', 'CYCLES'}:
            return n
    return outs[0] if outs else None


def parse_material(mat):
    """dict döndürür: kind ('opaque' | 'liquid' | 'volume'), yüzey ve hacim parametreleri"""
    if mat is None:
        d = _default_surface()
        d['kind'] = 'opaque'
        return d
    surf, vol = None, None
    surf_linked = False
    surf_node = None
    geodep = False
    if mat.use_nodes and mat.node_tree:
        out = _output_node(mat.node_tree)
        if out:
            s = out.inputs.get('Surface')
            if s and s.is_linked:
                surf_linked = True
                surf_node = s.links[0].from_node
                surf = _eval_surface(surf_node)
                geodep = bool(NE.upstream_types(s) & GEO_DEP)
            vs = out.inputs.get('Volume')
            if vs and vs.is_linked:
                vol = _eval_volume(vs.links[0].from_node)
    if surf is None:
        surf = _default_surface()
        if not (mat.use_nodes and mat.node_tree):
            c = mat.diffuse_color
            surf['base'] = (c[0], c[1], c[2], c[3])
            surf['rough'] = mat.roughness
            surf['metal'] = mat.metallic
    d = {k: (_S(v) if k not in ('tex', 'facing') else v) for k, v in surf.items()}
    d['_node'] = surf_node
    d['_out'] = _output_node(mat.node_tree) if (mat.use_nodes and mat.node_tree) else None
    d['_mat'] = mat
    d['geodep'] = geodep
    d['attr_names'] = set()
    if surf_node is not None:
        def _collect(nt, depth=0):
            for n in nt.nodes:
                if n.type in {'ATTRIBUTE', 'VERTEX_COLOR'}:
                    nm = getattr(n, 'attribute_name', '') or getattr(n, 'layer_name', '')
                    if nm:
                        d['attr_names'].add(nm)
                elif n.type == 'UVMAP' and n.uv_map:
                    d['attr_names'].add(n.uv_map)      # adlandırılmış UV haritası: köşe özniteliği olarak okunur
                elif n.type == 'GROUP' and n.node_tree and depth < 4:
                    _collect(n.node_tree, depth + 1)
        _collect(mat.node_tree)
    d['vol'] = vol
    d['noise'] = float(getattr(mat, 'akis_vol_noise', 0.0))
    d['edge'] = float(getattr(mat, 'akis_vol_edge', 0.15))
    if vol is not None and (not surf_linked or d['base'][3] < 0.5 or d['transp'] > 0.9):
        d['kind'] = 'volume'
    elif d['transp'] >= 0.5:
        d['kind'] = 'thin'
    elif d['trans'] >= 0.5:
        d['kind'] = 'liquid'
    else:
        d['kind'] = 'opaque'
    return d


# ------------------------------------------------------------------ geometri

class MeshGeo:
    __slots__ = ('pos', 'nor', 'uv', 'ranges', 'tri_world_cache', 'local_tris', 'tri_mat', 'vidx', 'vco', 'vno',
                 'attrs', 'vuv', 'bbox', 'sig', 'indexed', 'tris', 'vranges', 'topo', 'lv', 'lt3')

    def __init__(self):
        self.pos = self.nor = self.uv = None
        self.ranges = []  # (slot_index, start_vertex, count_vertex)
        self.local_tris = None
        self.tri_mat = None


def read_attrs(me, attr_names, lv, nv, cntv, lt3=None):
    """Öznitelikler köşe (vertex) başına; CORNER alanlı olanlar lt3 verilirse ayrıca çıktı köşesi başına '@ad' anahtarıyla
    (UV haritaları dikişlerde adalar karışmasın diye ortalanmadan)"""
    out = {}
    for nm in attr_names:
        a = me.attributes.get(nm)
        if a is None or a.domain not in {'POINT', 'CORNER'}:
            continue
        try:
            if a.data_type in {'FLOAT', 'INT', 'INT8', 'BOOLEAN'}:
                key_ = 'value'; k = 1
            elif a.data_type in {'FLOAT_COLOR', 'BYTE_COLOR'}:
                key_ = 'color'; k = 4
            elif a.data_type == 'FLOAT_VECTOR':
                key_ = 'vector'; k = 3
            elif a.data_type == 'FLOAT2':
                key_ = 'vector'; k = 2
            else:
                continue
            n_ = len(a.data)
            buf = np.empty(n_ * k, np.float32)
            a.data.foreach_get(key_, buf)
            buf = buf.reshape(n_, k)
            if k == 2:
                buf = np.concatenate([buf, np.zeros((n_, 1), np.float32)], 1); k = 3
            if a.domain == 'CORNER' and lt3 is not None:
                out['@' + nm] = np.ascontiguousarray(buf[lt3, :3].astype(np.float32))
            if a.domain == 'CORNER':
                buf = np.stack([np.bincount(lv, weights=buf[:, j], minlength=nv) / cntv for j in range(k)], 1)
            out[nm] = buf[:, 0].astype(np.float32) if k == 1 else buf[:, :3].astype(np.float32)
        except Exception:
            pass
    return out


def update_mesh(old, ob, attr_names):
    """Fark hesabı: topoloji aynıysa yalnızca konum, normal ve öznitelikleri tazele (üçgenler, UV, indeksler önbellekten)"""
    me = ob.data
    if ob.type != 'MESH' or me is None or old is None or old.topo is None:
        return None
    if (len(me.vertices), len(me.loops), len(me.polygons)) != old.topo[:3]:
        return None
    nv = old.topo[0]
    co = np.empty(nv * 3, np.float32)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    vn = np.empty(nv * 3, np.float32)
    me.vertices.foreach_get('normal', vn)
    vn = vn.reshape(-1, 3)
    g = MeshGeo()
    for k in MeshGeo.__slots__:
        if hasattr(old, k):
            setattr(g, k, getattr(old, k))
    g.vco = co
    g.vno = vn
    g.bbox = (co.min(axis=0), co.max(axis=0))
    if old.indexed:
        g.pos = co
        g.nor = vn
    else:
        g.pos = np.ascontiguousarray(co[old.lv[old.lt3]])
        cn = np.empty(old.topo[1] * 3, np.float32)
        try:
            me.corner_normals.foreach_get('vector', cn)
        except AttributeError:
            return None
        g.nor = np.ascontiguousarray(cn.reshape(-1, 3)[old.lt3])
    if attr_names:
        cntv = np.maximum(np.bincount(old.lv, minlength=nv), 1)
        g.attrs = read_attrs(me, attr_names, old.lv, nv, cntv, None if old.indexed else old.lt3)
    return g


def mesh_signature(ob):
    """Ucuz değişim imzası (fark hesabı): köşe/köşe-döngü sayısı + seyrek örneklenmiş köşe konumları.
    Değerlendirilmiş nesnenin .data'sı modifiye edilmiş mesh'tir; to_mesh() kopyası gerekmez."""
    if ob.type != 'MESH' or ob.data is None:
        return None
    me = ob.data
    nv = len(me.vertices)
    if nv == 0:
        return (0,)
    idx = sorted(set([0, nv - 1] + [int(nv * k / 13) for k in range(1, 13)]))
    v = me.vertices
    pts = tuple(round(c, 6) for i in idx for c in v[i].co)
    return (me.name, nv, len(me.loops), len(me.polygons), pts)


def extract_mesh(obj_eval, attr_names=()):
    # MESH nesnelerinde değerlendirilmiş veri doğrudan okunur (to_mesh kopyası yok); diğer türlerde to_mesh
    direct = obj_eval.type == 'MESH' and obj_eval.data is not None
    try:
        me = obj_eval.data if direct else obj_eval.to_mesh()
    except RuntimeError:
        return None
    if me is None:
        return None
    try:
        me.calc_loop_triangles()
        nt = len(me.loop_triangles)
        if nt == 0:
            return None
        lt = np.empty(nt * 3, np.int32)
        me.loop_triangles.foreach_get('loops', lt)
        mi = np.empty(nt, np.int32)
        me.loop_triangles.foreach_get('material_index', mi)
        nl = len(me.loops)
        lv = np.empty(nl, np.int32)
        me.loops.foreach_get('vertex_index', lv)
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3)
        def corner_normals():
            cn = np.empty(nl * 3, np.float32)
            try:
                me.corner_normals.foreach_get('vector', cn)
            except AttributeError:
                me.calc_normals_split()
                me.loops.foreach_get('normal', cn)
            return cn.reshape(-1, 3)
        uvl = None
        for u in me.uv_layers:
            if u.active_render:
                uvl = u
        uvl = uvl or me.uv_layers.active
        if uvl is not None:
            uvs = np.empty(nl * 2, np.float32)
            try:
                uvl.uv.foreach_get('vector', uvs)
            except AttributeError:
                uvl.data.foreach_get('uv', uvs)
            uvs = uvs.reshape(-1, 2)
        else:
            uvs = np.zeros((nl, 2), np.float32)
        order = np.argsort(mi, kind='stable')
        mi_s = mi[order]
        lt3 = lt.reshape(-1, 3)[order].reshape(-1)
        g = MeshGeo()
        g.sig = None
        g.tri_mat = mi_s
        g.vco = co
        vn = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get('normal', vn)
        g.vno = vn.reshape(-1, 3)
        g.bbox = (co.min(axis=0), co.max(axis=0))
        nv = len(me.vertices)
        cntv = np.maximum(np.bincount(lv, minlength=nv), 1)
        g.vuv = np.stack([np.bincount(lv, weights=uvs[:, 0], minlength=nv) / cntv,
                          np.bincount(lv, weights=uvs[:, 1], minlength=nv) / cntv, np.zeros(nv)], 1).astype(np.float32)
        # indeksli yol: tek malzeme + tamamen yumuşak gölgeleme + UV dikişi yok -> köşe başına çoğaltma gerekmez
        indexed = bool(mi.min() == mi.max())
        if indexed:
            ps = np.empty(len(me.polygons), bool)
            me.polygons.foreach_get('use_smooth', ps)
            indexed = bool(ps.all()) and not getattr(me, 'has_custom_normals', False)
        if indexed:
            se = me.attributes.get('sharp_edge')
            if se is not None and se.domain == 'EDGE':
                sb = np.empty(len(se.data), bool)
                se.data.foreach_get('value', sb)
                indexed = not sb.any()
        if indexed and uvl is not None:
            indexed = float(np.abs(uvs - g.vuv[lv, :2]).max()) < 1e-4
        if indexed and any((me.attributes.get(nm) is not None and me.attributes.get(nm).domain == 'CORNER') for nm in attr_names):
            indexed = False   # köşe öznitelikleri (adlandırılmış UV'ler) dikişlerde bölünmeli
        g.indexed = indexed
        g.lv = lv
        g.lt3 = lt3
        g.topo = (len(me.vertices), nl, len(me.polygons), nt)
        if indexed:
            g.pos = np.ascontiguousarray(co)
            g.nor = np.ascontiguousarray(g.vno)
            g.uv = np.ascontiguousarray(g.vuv[:, :2])
            g.tris = np.ascontiguousarray(lv[lt3].astype(np.int32))
            g.vidx = np.arange(nv, dtype=np.int32)
        else:
            g.pos = np.ascontiguousarray(co[lv[lt3]])
            g.nor = np.ascontiguousarray(corner_normals()[lt3])
            g.uv = np.ascontiguousarray(uvs[lt3])
            g.tris = np.arange(len(lt3), dtype=np.int32)
            g.vidx = np.ascontiguousarray(lv[lt3])
        g.attrs = read_attrs(me, attr_names, lv, nv, cntv, None if indexed else lt3)
        uniq, starts, counts = np.unique(mi_s, return_index=True, return_counts=True)
        g.ranges = [(int(u), int(s) * 3, int(c) * 3) for u, s, c in zip(uniq, starts, counts)]
        g.vranges = [(g.ranges[0][0], 0, len(g.pos))] if g.indexed else list(g.ranges)
        return g
    finally:
        if not direct:
            obj_eval.to_mesh_clear()


# ------------------------------------------------------------------ ışıklar ve dünya

def light_data(obj, mat_world):
    L = obj.data
    exposure = getattr(L, 'exposure', 0.0)
    col = Vector(L.color) * (L.energy * (2.0 ** exposure))
    # ışık düğüm ağacı (Cycles): Emission rengi x gücü (genellikle Light Falloff üzerinden) çarpan olarak uygulanır
    smooth_val = 0.0
    if getattr(L, 'use_nodes', False) and L.node_tree:
        outs = [n for n in L.node_tree.nodes if n.type == 'OUTPUT_LIGHT' and getattr(n, 'is_active_output', True)]
        if outs and outs[0].inputs['Surface'].is_linked:
            em = outs[0].inputs['Surface'].links[0].from_node
            if em.type == 'EMISSION':
                ss = em.inputs['Strength']
                if ss.is_linked and ss.links[0].from_node.type == 'LIGHT_FALLOFF':
                    smooth_val = NE._scalar(NE._f(NE.sock(ss.links[0].from_node.inputs.get('Smooth'))))
                c = NE.with_ctx(lambda: NE._c(NE.sock(em.inputs['Color'])), camera=0.0, dist=1.0)
                k = NE.with_ctx(lambda: NE._f(NE.sock(em.inputs['Strength'])), camera=0.0, dist=1.0)
                c = NE._scalar(c); k = NE._scalar(k)
                col = Vector((col[0] * c[0] * k, col[1] * c[1] * k, col[2] * c[2] * k))
    pos = mat_world.translation.copy()
    fwd = (mat_world.to_3x3() @ Vector((0, 0, -1))).normalized()
    t = L.type
    d = dict(type=t, pos=pos, dir=fwd, radius=0.0, cos_outer=-1.0, blend=0.0,
             shadow=bool(getattr(L, 'use_shadow', True)), spec=float(getattr(L, 'specular_factor', 1.0)),
             matrix=mat_world.copy(), angle=0.0, spot_size=math.pi, smooth=float(smooth_val))
    # Cycles ışın görünürlüğü: glossy kapalıysa parlama yok; max_bounces=0 ise dolaylı ışığa katkı yok
    if not getattr(obj, 'visible_glossy', True):
        d['spec'] = 0.0
    cyc = getattr(L, 'cycles', None)
    d['gi'] = 0.0 if (cyc is not None and getattr(cyc, 'max_bounces', 1) == 0) or not getattr(obj, 'visible_diffuse', True) else 1.0
    d['diffuse'] = 1.0 if getattr(obj, 'visible_diffuse', True) else 0.0
    if t == 'POINT':
        d['col'] = col / (4.0 * math.pi)
        d['radius'] = L.shadow_soft_size
    elif t == 'SPOT':
        d['col'] = col / (4.0 * math.pi)
        d['radius'] = L.shadow_soft_size
        d['cos_outer'] = math.cos(L.spot_size * 0.5)
        d['blend'] = (1.0 - d['cos_outer']) * L.spot_blend
        d['spot_size'] = L.spot_size
    elif t == 'SUN':
        d['col'] = Vector(L.color) * (L.energy * (2.0 ** exposure))
        d['angle'] = L.angle
        d['radius'] = math.tan(L.angle * 0.5)
    elif t == 'AREA':
        d['col'] = col / math.pi
        sx = L.size
        sy = L.size_y if L.shape in {'RECTANGLE', 'ELLIPSE'} else L.size
        sc = mat_world.to_scale()
        d['radius'] = 0.5 * math.sqrt(abs(sx * sc.x * sy * sc.y))
        m3 = mat_world.to_3x3()
        d['ax'] = tuple(m3 @ Vector((sx * 0.5, 0, 0)))
        d['ay'] = tuple(m3 @ Vector((0, sy * 0.5, 0)))
        d['spot_size'] = math.radians(150.0)
    d['power'] = float(max(d['col'])) if t != 'SUN' else float(max(d['col'])) * 30.0
    return d


def world_data(world):
    w = dict(color=(0.05, 0.05, 0.05), zenith=None, env=None, strength=1.0, rot=0.0, fog=0.0)
    if world is None:
        return w
    if not world.node_tree:
        w['color'] = tuple(world.color)
        return w
    out = _output_node(world.node_tree)
    if out is None:
        return w
    s = out.inputs.get('Surface')
    if s and s.is_linked:
        n = s.links[0].from_node
        if n.type == 'BACKGROUND':
            ci = n.inputs.get('Color')
            env = None
            if ci.is_linked:
                src = ci.links[0].from_node
                if src.type in {'TEX_ENVIRONMENT', 'TEX_IMAGE'} and src.image is not None:
                    env = src
                elif src.type == 'TEX_SKY':
                    w['color'] = (0.35, 0.55, 0.95)
            def ev(z):
                c = NE.with_ctx(lambda: NE._c(NE.sock(ci)), z=z, dot=0.0, camera=1.0)
                st = NE.with_ctx(lambda: NE._f(NE.sock(n.inputs.get('Strength'))), z=z, dot=0.0, camera=1.0)
                return tuple(x * st for x in c), st
            if env is not None:
                st = _num(_val(n, ('Strength',), 1.0))
                w['env'] = env.image
                w['strength'] = st
                vec = env.inputs.get('Vector')
                if vec and vec.is_linked and vec.links[0].from_node.type == 'MAPPING':
                    r = vec.links[0].from_node.inputs.get('Rotation')
                    if r is not None:
                        w['rot'] = float(r.default_value[2])
            elif not (ci.is_linked and ci.links[0].from_node.type == 'TEX_SKY'):
                hor, st = ev(0.0)
                zen, _ = ev(1.0)
                w['color'] = hor
                w['zenith'] = zen
                w['strength'] = st
    v = out.inputs.get('Volume')
    if v and v.is_linked:
        vol = _eval_volume(v.links[0].from_node)
        if vol:
            w['fog'] = vol['density'] * 0.5
    return w


# ------------------------------------------------------------------ sahne toplama

class SceneSnapshot:
    def __init__(self):
        self.draws = []      # (key, geo, matrix(4x4 np), [mats by slot])
        self.lights = []
        self.volumes = []
        self.world = None
        self.bounds_min = None
        self.bounds_max = None


def _mat_np(m):
    return np.array(m, dtype=np.float32)


import os as _os_mod
_TRACE = bool(_os_mod.environ.get('AKIS_TRACE'))


def _rss():
    try:
        for ln in open('/proc/self/status'):
            if ln.startswith('VmRSS'):
                return int(ln.split()[1]) // 1024
    except Exception:
        return 0
    return 0


def collect(depsgraph, geo_cache, dirty_keys=None):
    """Bağımlılık grafiğinden çizim listesi oluşturur. geo_cache: key -> MeshGeo"""
    snap = SceneSnapshot()
    scene = depsgraph.scene
    FAKE_FOG.clear()
    snap.world = world_data(scene.world)
    mat_cache = {}
    bmin = np.array([1e30] * 3)
    bmax = np.array([-1e30] * 3)
    used = set()
    boxes = []
    groups = {}      # örnek grupları: anahtar -> dict(geo, mats, fl, mlist)
    _ri = _rss() if _TRACE else 0
    prev_inst = geo_cache.get('__inst__') or {}
    new_inst = {}
    for inst in depsgraph.object_instances:
        ob = inst.object
        if not inst.is_instance and not inst.show_self:
            continue
        if inst.is_instance and ob.type in GEOM_TYPES:
            gk = 'I:' + ob.name
            grp = groups.get(gk)
            if grp is not None:
                if grp['reuse']:
                    # fark hesabı: grup önceki karedekiyle aynı (ilk matris eşleşti) -> yalnız say, ortada bir kez doğrula
                    c_ = grp['n']
                    grp['n'] = c_ + 1
                    if c_ == grp['chk']:
                        m_ = np.array(inst.matrix_world, np.float32)
                        pm = grp['prev']['Ms']
                        if c_ >= len(pm) or not np.allclose(m_, pm[c_], atol=1e-6):
                            grp['reuse'] = False
                            grp['mlist'] = list(pm[:min(c_, len(pm))]) + [m_]
                    continue
                # aynı geometrinin yeni örneği: yalnızca matris (hızlı yol)
                grp['mlist'].append(np.array(inst.matrix_world, np.float32))
                continue
        mw = inst.matrix_world.copy()
        if ob.type == 'LIGHT':
            if len(snap.lights) < 64:
                snap.lights.append(light_data(ob, mw))
            continue
        if ob.type not in GEOM_TYPES:
            continue
        key = ob.name if not inst.is_instance else ('I:' + ob.name)
        mats = []
        for slot in ob.material_slots:
            m = slot.material
            if m is None:
                mats.append(parse_material(None))
                continue
            if m.name not in mat_cache:
                mat_cache[m.name] = parse_material(m)
            mats.append(mat_cache[m.name])
        if not mats:
            mats = [parse_material(None)]
        # tamamen hacim malzemeli nesne -> hacim ilkeli
        if all(mm['kind'] == 'volume' for mm in mats):
            v = mats[0]
            bb = [Vector(c) for c in ob.bound_box]
            lo = Vector((min(c.x for c in bb), min(c.y for c in bb), min(c.z for c in bb)))
            hi = Vector((max(c.x for c in bb), max(c.y for c in bb), max(c.z for c in bb)))
            ctr = (lo + hi) * 0.5
            half = (hi - lo) * 0.5
            half = Vector((max(half.x, 1e-3), max(half.y, 1e-3), max(half.z, 1e-3)))
            M = mw @ Matrix.Translation(ctr) @ Matrix.Diagonal((half.x, half.y, half.z, 1.0))
            nverts = len(ob.data.vertices) if ob.type == 'MESH' and ob.data else 8
            snap.volumes.append(dict(inv=M.inverted_safe(), shape=0 if nverts <= 8 else 1, vol=v['vol'],
                                     noise=v['noise'], edge=v['edge']))
            continue
        geo = geo_cache.get(key)
        anames = set()
        for mm in mats:
            anames |= mm.get('attr_names', set())
        gsig = mesh_signature(ob)
        if (geo is None or (dirty_keys is not None and key in dirty_keys) or gsig is None or geo.sig != gsig
                or not anames.issubset(geo.attrs.keys())):
            upd = None
            if geo is not None and gsig is not None and anames.issubset(geo.attrs.keys()) and not (dirty_keys is not None and key in dirty_keys and gsig == geo.sig):
                upd = update_mesh(geo, ob, anames)
            _r0 = _rss() if _TRACE else 0
            geo = upd if upd is not None else extract_mesh(ob, anames)
            if _TRACE:
                _r1 = _rss()
                if _r1 - _r0 > 60:
                    import os as _o
                    _o.write(2, ('MEMJUMP %s +%dMB (%s, n=%s, upd=%s)\n' % (key, _r1 - _r0, ob.type, len(geo.pos) if geo is not None else 0, upd is not None)).encode())
            if geo is not None:
                geo.sig = gsig
            geo_cache[key] = geo
        used.add(key)
        if geo is None:
            continue
        M = _mat_np(mw)
        fl = (bool(getattr(ob, 'visible_camera', True)), bool(getattr(ob, 'visible_shadow', True)),
              bool(getattr(ob, 'visible_diffuse', True)))
        if inst.is_instance:
            pv = prev_inst.get(key)
            if pv is not None and pv['geo'] is geo and np.allclose(M, pv['Ms'][0], atol=1e-6):
                groups[key] = dict(geo=geo, mats=mats, fl=fl, mlist=None, reuse=True, n=1, chk=max(1, len(pv['Ms']) // 2), prev=pv)
            else:
                groups[key] = dict(geo=geo, mats=mats, fl=fl, mlist=[M], reuse=False)
            continue
        snap.draws.append((key, geo, M, mats, fl))
        # dünya uzayı AABB (köşe kutusu üzerinden; görünüm kırpma için de kullanılır)
        lo, hi = geo.bbox
        corners = np.array([[x, y, z, 1.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        wc = (M @ corners.T).T[:, :3]
        boxes.append((wc.min(axis=0), wc.max(axis=0)))
        if all(mm['kind'] in ('thin', 'volume') for mm in mats) or not (fl[1] or fl[2]):
            continue
        bmin = np.minimum(bmin, wc.min(axis=0))
        bmax = np.maximum(bmax, wc.max(axis=0))
    if _TRACE:
        _os_mod.write(2, ('MEMLOOP instance döngüsü sonrası +%dMB\n' % (_rss() - _ri)).encode())
    # örnek gruplarını tek çizime dönüştür (GPU instancing); kutular toplu (vektörel) hesaplanır
    snap.inst = {}
    for key, grp in groups.items():
        geo, mats, fl = grp['geo'], grp['mats'], grp['fl']
        pv = grp.get('prev')
        if grp.get('reuse') and grp['n'] == len(pv['Ms']):
            Ms, glo, ghi = pv['Ms'], pv['glo'], pv['ghi']          # değişmemiş grup: matrisler ve kutu önceki kareden
        else:
            if grp.get('reuse'):
                # sayı değişti: bu kare önceki matrislerle (kırpılmış/uzatılmış) çizilir, sonraki kare tam hesaplanır
                pm = pv['Ms']
                Ms = pm[:grp['n']] if grp['n'] <= len(pm) else np.concatenate([pm, np.repeat(pm[-1:], grp['n'] - len(pm), 0)])
            else:
                Ms = np.stack(grp['mlist']).astype(np.float32)
            lo, hi = geo.bbox
            corners = np.array([[x, y, z, 1.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])], np.float32)
            wc = np.einsum('nij,kj->nki', Ms, corners)[..., :3]
            glo = wc.min(axis=(0, 1)); ghi = wc.max(axis=(0, 1))
        if not (grp.get('reuse') and grp['n'] != len(pv['Ms'])):
            new_inst[key] = dict(geo=geo, Ms=Ms, glo=glo, ghi=ghi)
        if len(Ms) == 1:
            snap.draws.append((key, geo, Ms[0], mats, fl))
        else:
            snap.inst[len(snap.draws)] = Ms
            snap.draws.append((key, geo, np.eye(4, dtype=np.float32), mats, fl))
        boxes.append((glo, ghi))
        if not (all(mm['kind'] in ('thin', 'volume') for mm in mats) or not (fl[1] or fl[2])):
            bmin = np.minimum(bmin, glo)
            bmax = np.maximum(bmax, ghi)
    for k in list(geo_cache.keys()):
        if k not in used and k != '__inst__':
            del geo_cache[k]
    geo_cache['__inst__'] = new_inst
    if bmin[0] > bmax[0]:
        bmin = np.array([-5.0, -5.0, -1.0])
        bmax = np.array([5.0, 5.0, 5.0])
    for v in snap.volumes:
        M = v['inv'].inverted_safe()
        for c in ((-1, -1, -1), (1, 1, 1), (-1, 1, -1), (1, -1, 1)):
            p = M @ Vector(c)
            bmin = np.minimum(bmin, np.array(p))
            bmax = np.maximum(bmax, np.array(p))
    snap.boxes = np.array(boxes, np.float32).reshape(-1, 2, 3)
    snap.fake_fog = None
    if FAKE_FOG:
        cols = np.array([c for c, d in FAKE_FOG]); dens = np.array([d for c, d in FAKE_FOG])
        snap.fake_fog = (tuple(np.median(cols, axis=0)), float(np.median(dens)))
    snap.bounds_min = bmin
    snap.bounds_max = bmax
    return snap


def vertex_material_arrays(geo, M, mats, bounds=None, skip_compiled=False):
    """Köşe (corner) başına vA=(taban rengi, pürüzlülük), vB=(emisyon, metalik) dizileri"""
    n = len(geo.pos)
    vA = np.empty((n, 4), np.float32)
    vB = np.empty((n, 4), np.float32)
    vC = np.zeros((n, 4), np.float32)
    M = np.asarray(M, np.float32)
    for slot, start, count in geo.vranges:
        m = mats[min(slot, len(mats) - 1)]
        sl = slice(start, start + count)
        vA[sl] = (*m['base'][:3], m['rough'])
        vB[sl] = (*m['emit'], m['metal'])
        vC[sl, 0] = min(m['spec'], 4.0)
        if not m.get('geodep') or m.get('_node') is None or m['kind'] == 'volume':
            continue
        if skip_compiled and m.get('_glsl'):
            continue
        vid = geo.vidx[sl]
        uv_, inv = np.unique(vid, return_inverse=True)
        co = geo.vco[uv_]
        wpos = co @ M[:3, :3].T + M[:3, 3]
        sub = None
        if bounds is not None and m.get('_glsl'):
            # görüntü GPU'da piksel başına hesaplanıyor: CPU değerlendirmesi yalnızca ışık ızgarası (vokseller) için
            inb = np.all((wpos >= bounds[0]) & (wpos <= bounds[1]), axis=1)
            if not inb.any():
                continue
            if not inb.all():
                sub = np.nonzero(inb)[0]
                uv_ = uv_[sub]
                co = co[sub]
                wpos = wpos[sub]
        nor = geo.vno[uv_]
        wn = nor @ M[:3, :3].T
        wn /= np.maximum(np.linalg.norm(wn, axis=1, keepdims=True), 1e-9)
        lo, hi = geo.bbox
        gen = (co - lo) / np.maximum(hi - lo, 1e-6)
        ctx = dict(obj=co, pos=wpos, nor=wn, gen=gen, uv=geo.vuv[uv_],
                   attrs={k: v[uv_] for k, v in (geo.attrs or {}).items()})
        try:
            r = NE.with_ctx(lambda: _eval_surface(m['_node']), geo=ctx)
        except Exception as e:
            print('AKIŞ köşe değerlendirme hatası:', e)
            continue
        K = len(uv_)

        def arr(v):
            a = np.asarray(v, np.float32)
            return np.broadcast_to(a, (K,)) if a.ndim == 0 else a
        b = r['base']
        vals_a = np.stack([arr(b[0]), arr(b[1]), arr(b[2]), arr(r['rough'])], 1)
        e = r['emit']
        vals_b = np.stack([arr(e[0]), arr(e[1]), arr(e[2]), arr(r['metal'])], 1)
        if sub is not None:
            lut = -np.ones(int(inv.max()) + 1 if len(inv) else 1, np.int64)
            lut[sub] = np.arange(len(sub))
            k = lut[inv]
            ok = k >= 0
            ra = vA[sl]; rb = vB[sl]; rc = vC[sl]
            ra[ok] = vals_a[k[ok]]; rb[ok] = vals_b[k[ok]]
            rc[ok, 0] = np.minimum(arr(r['spec']), 4.0)[k[ok]]
            vA[sl] = ra; vB[sl] = rb; vC[sl] = rc
        else:
            vA[sl] = vals_a[inv]
            vB[sl] = vals_b[inv]
            vC[sl, 0] = np.minimum(arr(r['spec']), 4.0)[inv]
    np.nan_to_num(vA, copy=False)
    np.nan_to_num(vB, copy=False)
    np.clip(vA, 0.0, 1e4, out=vA)
    np.clip(vB, 0.0, 1e5, out=vB)
    np.nan_to_num(vC, copy=False)
    return vA, vB, vC


def bake_world(world, w=512, h=256):
    """Dünya düğüm ağacını eşdikdörtgen (equirect) panoramaya pişirir: üst yarı keskin, alt yarı bulanık.
    Döndürür: (2h, w, 4) float32 veya None"""
    if world is None or not world.node_tree:
        return None
    out = _output_node(world.node_tree)
    if out is None:
        return None
    s = out.inputs.get('Surface')
    if not (s and s.is_linked) or s.links[0].from_node.type != 'BACKGROUND':
        return None
    bg = s.links[0].from_node
    ci = bg.inputs.get('Color')
    if not ci.is_linked:
        return None
    src = ci.links[0].from_node
    if src.type in {'TEX_ENVIRONMENT', 'TEX_IMAGE', 'TEX_SKY'}:
        return None
    if not (NE.upstream_types(ci) & {'TEX_COORD', 'NEW_GEOMETRY', 'TEX_NOISE'}):
        return None
    u = (np.arange(w) + 0.5) / w
    v = (np.arange(h) + 0.5) / h
    U, Vv = np.meshgrid(u, v)
    phi = (0.5 - U) * 2 * np.pi
    th = (Vv - 0.5) * np.pi
    d = np.stack([np.cos(th) * np.cos(phi), np.cos(th) * np.sin(phi), np.sin(th)], -1).reshape(-1, 3).astype(np.float32)
    ctx = dict(obj=d, pos=d * 1000.0, nor=d, gen=d, uv=d, attrs={})
    try:
        col = NE.with_ctx(lambda: NE._c(NE.sock(ci)), geo=ctx, camera=1.0)
        st = NE.with_ctx(lambda: NE._f(NE.sock(bg.inputs.get('Strength'))), geo=ctx, camera=1.0)
    except Exception as e:
        print('AKIŞ dünya pişirme hatası:', e)
        return None
    n = len(d)
    img = np.ones((n, 4), np.float32)
    for k in range(3):
        img[:, k] = np.broadcast_to(np.asarray(col[k], np.float32) * np.asarray(st, np.float32), (n,))
    img = np.nan_to_num(np.clip(img, 0, 1e4)).reshape(h, w, 4)
    # bulanık kopya: küçült + kutu bulanıklığı (yaygın ortam ışığı ve pürüzlü yansımalar için)
    small = img.reshape(h // 8, 8, w // 8, 8, 4).mean(axis=(1, 3))
    for _ in range(3):
        small = (small + np.roll(small, 1, 1) + np.roll(small, -1, 1)) / 3.0
        small = (small + np.concatenate([small[:1], small[:-1]]) + np.concatenate([small[1:], small[-1:]])) / 3.0
    blur = np.repeat(np.repeat(small, 8, axis=0), 8, axis=1)
    return np.concatenate([blur, img], axis=0)
