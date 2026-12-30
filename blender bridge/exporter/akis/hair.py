"""AKIŞ saç / kürk (CC0)

Yaklaşım: "birkaçını hesapla, kalanını türet".
  * CPU yalnızca kılavuz (parent) saçları okur: Blender'ın deformasyonlu yol önbelleği (co_hair), yoksa
    hair_keys.co_object. Her kılavuz sabit K noktaya örneklenir; kök UV'si, generated koordinatı ve en yakın
    iki komşusu çıkarılır. Hepsi tek bir RGBA32F dokuya paketlenir.
  * Çocuk saçlar hiç CPU'ya uğramaz: vertex shader kılavuzlardan türetir (glsl.HAIR_VS).
  * LOD: şerit ekranda 1 pikselden inceyse saç sayısı azaltılır, kalanlar aynı oranda kalınlaştırılır
    (kaplanan alan korunur); böylece uzak kürk birkaç yüz bin yerine birkaç bin şeritle çizilir.
"""
import math
import numpy as np
import gpu
from mathutils import Vector
from mathutils.kdtree import KDTree

K_MAX = 13
# kareler arası saç önbelleği (yüzeye bağlı, topoloji değişmedikçe sabit veriler)
HAIR_CACHE = {}
_MAT_CACHE = {}
# render sırasında Blender'ın çocuk saç hesabı bastırılır (çocukları GPU üretir); gerçek sayılar burada saklanır
CHILD_SAVED = {}


def suppress_children(scene):
    """render_pre: PATH saç sistemlerinin render çocuk sayısını 0'a çek (Blender milyonlarca çocuk yolunu CPU'da
    hesaplayıp bellekte tutmasın). Asıl sayı CHILD_SAVED'de; render bitince restore_children geri koyar."""
    import bpy
    if scene.render.engine != 'AKIS' or not getattr(scene.akis, 'hair_gpu_children', True):
        return
    for p in bpy.data.particles:
        if p.type == 'HAIR' and p.render_type == 'PATH' and p.child_type != 'NONE' and p.rendered_child_count > 0 \
                and p.name not in CHILD_SAVED:
            CHILD_SAVED[p.name] = int(p.rendered_child_count)
            p.rendered_child_count = 0


def restore_children(*_a):
    import bpy
    for name, n in list(CHILD_SAVED.items()):
        p = bpy.data.particles.get(name)
        if p is not None:
            p.rendered_child_count = n
    CHILD_SAVED.clear()
KINK = {'NO': 0, 'CURL': 1, 'RADIAL': 2, 'WAVE': 3, 'BRAID': 4, 'SPIRAL': 5}


def _resample(pts, K):
    """(n, m, 3) yolları eşit parametreli K noktaya indir"""
    n, m, _ = pts.shape
    if m == K:
        return pts
    f = np.linspace(0.0, m - 1, K)
    k0 = np.minimum(np.floor(f).astype(int), m - 2)
    a = (f - k0)[None, :, None]
    return pts[:, k0] * (1 - a) + pts[:, k0 + 1] * a


def _read_paths(ob, ps, mod, render):
    p = ps.settings
    n = len(ps.particles)
    if n == 0:
        return None
    steps = 1 << int(p.render_step if render else p.display_step)
    m = steps + 1
    pts = np.zeros((n, m, 3), np.float32)
    co = ps.co_hair
    for i in range(n):
        row = pts[i]
        for k in range(m):
            row[k] = co(ob, particle_no=i, step=k)
    # yol önbelleği yoksa (sıfır döner) saç anahtarlarına dön
    import os as _os
    if _os.environ.get('AKIS_GDBG'):
        d = pts[:, -1] - pts[:, 0]
        print('HAIRPATH', ob.name, ps.name, 'steps', m, 'cache_ok', bool(np.abs(pts[:, -1]).any()), 'mean tip-root', np.round(d.mean(0), 4).tolist(),
              'len', float(np.median(np.linalg.norm(np.diff(pts, axis=1), axis=2).sum(1))),
              'dyn', bool(getattr(ps, 'use_hair_dynamics', False)), 'cloth', ps.point_cache.is_baked if getattr(ps, 'point_cache', None) else None)
    if not np.abs(pts[:, -1]).any() or not np.abs(pts[:, 1] - pts[:, 0]).any():
        nk = len(ps.particles[0].hair_keys)
        if nk < 2 or mod is None:
            return None
        pts = np.zeros((n, nk, 3), np.float32)
        mw = ob.matrix_world
        for i, par in enumerate(ps.particles):
            for k, hk in enumerate(par.hair_keys):
                pts[i, k] = mw @ hk.co_object(ob, mod, par)
    return pts


def _curve8(p):
    """Kümelenme eğrisi (açıksa) 8 noktada örneklenir; kapalıysa None"""
    if not getattr(p, 'use_clump_curve', False) or p.clump_curve is None:
        return None
    try:
        cm = p.clump_curve
        cm.initialize()
        cu = cm.curves[0]
        return [float(cm.evaluate(cu, i / 7.0)) for i in range(8)]
    except Exception:
        return None


def _read_children(ob, ps, render, parents, dump):
    """Teşhis: Blender'ın hesapladığı çocuk yolları (co_hair, çocuk indeksleri parent sayısından sonra gelir)"""
    p = ps.settings
    n = len(ps.particles)
    nc = len(ps.child_particles)
    m = (1 << int(p.render_step if render else p.display_step)) + 1
    # çocuk yolu ekstra adımlar içerebilir (kink_extra_steps); geçerli uzunluğu bul
    probe = [tuple(ps.co_hair(ob, particle_no=n, step=k)) for k in range(m * 8)]
    mm = m
    for k in range(m, m * 8):
        if probe[k] == (0.0, 0.0, 0.0):
            break
        mm = k + 1
    out = np.zeros((nc, mm, 3), np.float32)
    co = ps.co_hair
    for i in range(nc):
        row = out[i]
        for k in range(mm):
            row[k] = co(ob, particle_no=n + i, step=k)
    print('AKIŞ teşhis: %s gerçek çocuk %d x %d nokta' % (ps.name, nc, mm))
    if dump:
        np.savez(dump + '_%s.npz' % ps.name, children=out, parents=parents)
    return out


BLEND = {'MIX': 0, 'MULTIPLY': 1, 'ADD': 2, 'SUBTRACT': 3}
MASK_MAX = 512


def _surface_lookup(ob, roots):
    """Kılavuz köklerinin emitter üzerindeki yeri: (üçgen köşe indeksleri, köşe-döngü indeksleri, barycentric).
    Böylece istenen UV katmanı ve köşe grubu ağırlığı her kılavuz için aradeğerlenebilir."""
    from mathutils.bvhtree import BVHTree
    me = ob.data
    if not hasattr(me, 'loop_triangles'):
        return None
    me.calc_loop_triangles()
    nv, nt = len(me.vertices), len(me.loop_triangles)
    if nt == 0:
        return None
    co = np.empty(nv * 3, np.float32)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(ob.matrix_world, np.float32)
    wco = co @ M[:3, :3].T + M[:3, 3]
    tv = np.empty(nt * 3, np.int32)
    me.loop_triangles.foreach_get('vertices', tv)
    tv = tv.reshape(-1, 3)
    tl = np.empty(nt * 3, np.int32)
    me.loop_triangles.foreach_get('loops', tl)
    tl = tl.reshape(-1, 3)
    bvh = BVHTree.FromPolygons(wco.tolist(), tv.tolist(), all_triangles=True)
    tri = np.zeros(len(roots), np.int32)
    loc = np.array(roots, np.float32)
    for i, r in enumerate(roots):
        hit = bvh.find_nearest(Vector(r.tolist()))
        if hit[0] is not None:
            tri[i] = hit[2]
            loc[i] = hit[0]
    A, B, C = wco[tv[tri, 0]], wco[tv[tri, 1]], wco[tv[tri, 2]]
    v0, v1, v2 = B - A, C - A, loc - A
    d00 = (v0 * v0).sum(1); d01 = (v0 * v1).sum(1); d11 = (v1 * v1).sum(1)
    d20 = (v2 * v0).sum(1); d21 = (v2 * v1).sum(1)
    den = np.maximum(d00 * d11 - d01 * d01, 1e-20)
    bv = (d11 * d20 - d01 * d21) / den
    bw = (d00 * d21 - d01 * d20) / den
    bary = np.stack([1.0 - bv - bw, bv, bw], 1).astype(np.float32)
    return dict(me=me, tv=tv[tri], tl=tl[tri], bary=bary)


def _uv_at(look, name):
    me = look['me']
    if not len(me.uv_layers):
        return None
    lay = me.uv_layers.get(name) if name else None
    if lay is None:
        lay = me.uv_layers.active
    nl = len(me.loops)
    uv = np.empty(nl * 2, np.float32)
    lay.data.foreach_get('uv', uv)
    uv = uv.reshape(-1, 2)
    return (uv[look['tl']] * look['bary'][:, :, None]).sum(1)


def _attr_at(look, name, nc):
    """emitter özniteliğini (renk/vektör/sayı; köşe ya da köşe-döngü alanı) kılavuz köklerinde aradeğerler -> (n, nc)"""
    me = look['me']
    a = me.attributes.get(name)
    if a is None or a.domain not in {'POINT', 'CORNER'}:
        return None
    dt = a.data_type
    if dt in {'FLOAT_COLOR', 'BYTE_COLOR'}: key, k = 'color', 4
    elif dt in {'FLOAT_VECTOR'}: key, k = 'vector', 3
    elif dt in {'FLOAT2'}: key, k = 'vector', 2
    elif dt in {'FLOAT', 'INT', 'INT8', 'BOOLEAN'}: key, k = 'value', 1
    else:
        return None
    v = np.empty(len(a.data) * k, np.float32)
    a.data.foreach_get(key, v)
    v = v.reshape(-1, k)
    idx = look['tv'] if a.domain == 'POINT' else look['tl']
    r = (v[idx] * look['bary'][:, :, None]).sum(1)
    out = np.full((len(r), nc), 0.0, np.float32)
    out[:, :min(nc, k)] = r[:, :min(nc, k)]
    return out


def _vgroup_at(ob, look, name):
    if not name or name not in ob.vertex_groups:
        return None
    gi = ob.vertex_groups[name].index
    me = look['me']
    w = np.zeros(len(me.vertices), np.float32)
    for v in me.vertices:
        for g in v.groups:
            if g.group == gi:
                w[v.index] = g.weight
                break
    return (w[look['tv']] * look['bary']).sum(1)


def _bake_mask(tex):
    """Parçacık dokusu -> yoğunluk değeri maskesi (Blender doku 'intensity' + renk rampası), en fazla MASK_MAX px"""
    import bpy
    img = getattr(tex, 'image', None)
    if img is None or img.size[0] == 0:
        return None
    w, h = img.size
    tmp = img.copy()
    try:
        sc = min(1.0, MASK_MAX / max(w, h))
        if sc < 1.0:
            tmp.scale(max(1, int(w * sc)), max(1, int(h * sc)))
        W, H = tmp.size
        a = np.empty(W * H * 4, np.float32)
        tmp.pixels.foreach_get(a)
    finally:
        bpy.data.images.remove(tmp)
    a = a.reshape(H, W, 4)
    rgb = a[..., :3]
    if getattr(tex, 'use_calculate_alpha', False):
        v = rgb.max(-1)
    elif getattr(tex, 'use_alpha', True) and a[..., 3].min() < 0.999:
        v = a[..., 3]
    else:
        v = rgb.mean(-1)
    br, ct = float(getattr(tex, 'intensity', 1.0)), float(getattr(tex, 'contrast', 1.0))
    if br != 1.0 or ct != 1.0:
        v = np.clip((v - 0.5) * ct + br - 0.5, 0.0, None)
    if getattr(tex, 'use_color_ramp', False):
        lut = np.array([tex.color_ramp.evaluate(i / 255.0)[3] for i in range(256)], np.float32)
        v = lut[np.clip((v * 255.0 + 0.5).astype(int), 0, 255)]
    return np.ascontiguousarray(v.astype(np.float32))


def _slots(p):
    """Görüntü dokulu parçacık doku slotları (en fazla 2): etki faktörleri + harmanlama"""
    out = []
    for ts in p.texture_slots:
        if ts is None or ts.texture is None or getattr(ts.texture, 'type', '') != 'IMAGE':
            continue
        if ts.texture_coords != 'UV':
            continue
        f = dict(dens=ts.density_factor if ts.use_map_density else 0.0,
                 length=ts.length_factor if ts.use_map_length else 0.0,
                 kfreq=ts.kink_freq_factor if ts.use_map_kink_freq else 0.0,
                 kamp=ts.kink_amp_factor if ts.use_map_kink_amp else 0.0,
                 clump=ts.clump_factor if ts.use_map_clump else 0.0,
                 rough=ts.rough_factor if ts.use_map_rough else 0.0)
        if not any(f.values()):
            continue
        mask = _bake_mask(ts.texture)
        if mask is None:
            continue
        f.update(blend=BLEND.get(ts.blend_type, 0), default=float(ts.default_value), uv=ts.uv_layer, mask=mask)
        out.append(f)
        if len(out) == 2:
            break
    return out



SURF_STRIDE = 11


def _emitter(ob, cache):
    """Emitter'ın dünya uzayındaki üçgenleri (nesne başına bir kez)"""
    e = cache.get(ob.name)
    if e is not None:
        return e
    me = ob.data
    if not hasattr(me, 'loop_triangles'):
        cache[ob.name] = None
        return None
    me.calc_loop_triangles()
    nv, nt = len(me.vertices), len(me.loop_triangles)
    if nt == 0:
        cache[ob.name] = None
        return None
    co = np.empty(nv * 3, np.float32)
    me.vertices.foreach_get('co', co)
    M = np.array(ob.matrix_world, np.float32)
    wco = co.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]
    tv = np.empty(nt * 3, np.int32)
    me.loop_triangles.foreach_get('vertices', tv)
    tl = np.empty(nt * 3, np.int32)
    me.loop_triangles.foreach_get('loops', tl)
    tv, tl = tv.reshape(-1, 3), tl.reshape(-1, 3)
    A, B, C = wco[tv[:, 0]], wco[tv[:, 1]], wco[tv[:, 2]]
    area = 0.5 * np.linalg.norm(np.cross(B - A, C - A), axis=1)
    e = dict(me=me, wco=wco, tv=tv, tl=tl, area=area)
    cache[ob.name] = e
    return e


def _vgroup_verts(ob, me, name):
    if not name or name not in ob.vertex_groups:
        return None
    gi = ob.vertex_groups[name].index
    w = np.zeros(len(me.vertices), np.float32)
    for v in me.vertices:
        for g in v.groups:
            if g.group == gi:
                w[v.index] = g.weight
                break
    return w


def _uv_corners(me, name):
    if not len(me.uv_layers):
        return None
    lay = me.uv_layers.get(name) if name else None
    if lay is None:
        lay = me.uv_layers.active
    uv = np.empty(len(me.loops) * 2, np.float32)
    lay.data.foreach_get('uv', uv)
    return uv.reshape(-1, 2)


def _surface_children(ob, ps, emit, roots, slots):
    """Aradeğer çocuklarının yüzey dağılımı (Blender gibi): alanla (ve yoğunluk grubuyla) ağırlıklı üçgen seçimi.
    Üçgen başına: köşeler, kümülatif olasılık, merkeze en yakın 3 kılavuz, köşe UV'leri ve grup ağırlıkları."""
    me, wco, tv, tl = emit['me'], emit['wco'], emit['tv'], emit['tl']
    wgt = emit['area'].copy()
    vgd = _vgroup_verts(ob, me, ps.vertex_group_density)
    vgl = _vgroup_verts(ob, me, ps.vertex_group_length)
    vgc = _vgroup_verts(ob, me, ps.vertex_group_clump)
    if vgd is not None:
        wgt *= vgd[tv].mean(1)
    sel = np.nonzero(wgt > 0)[0]
    if len(sel) == 0 or len(roots) < 3:
        return None
    # en fazla ~200 bin üçgen (çok yoğun emitter'larda ağırlığa göre seyreltilir)
    if len(sel) > 200000:
        sel = sel[np.argsort(-wgt[sel])[:200000]]
    T = len(sel)
    tvs, tls = tv[sel], tl[sel]
    cdf = np.cumsum(wgt[sel].astype(np.float64))
    cdf = (cdf / cdf[-1]).astype(np.float32)
    ctr = wco[tvs].mean(1)
    kd = KDTree(len(roots))
    for i, r in enumerate(roots):
        kd.insert(Vector(r.tolist()), i)
    kd.balance()
    par = np.zeros((T, 3), np.float32)
    for i in range(T):
        res = kd.find_n(Vector(ctr[i].tolist()), 3)
        ids = [r[1] for r in res]
        while len(ids) < 3:
            ids.append(ids[-1] if ids else 0)
        par[i] = ids
    d = np.zeros((T, SURF_STRIDE, 4), np.float32)
    d[:, 0, :3] = wco[tvs[:, 0]]; d[:, 0, 3] = cdf
    d[:, 1, :3] = wco[tvs[:, 1]]; d[:, 1, 3] = par[:, 0]
    d[:, 2, :3] = wco[tvs[:, 2]]; d[:, 2, 3] = par[:, 1]
    uvm = _uv_corners(me, None)
    if uvm is not None:
        d[:, 3, 0:2] = uvm[tls[:, 0]]; d[:, 3, 2:4] = uvm[tls[:, 1]]; d[:, 4, 0:2] = uvm[tls[:, 2]]
    d[:, 4, 2] = par[:, 2]
    for k, sl in enumerate(slots[:2]):
        u = _uv_corners(me, sl['uv'])
        if u is None:
            continue
        c0, c1, c2 = u[tls[:, 0]], u[tls[:, 1]], u[tls[:, 2]]
        if k == 0:
            d[:, 5, 0:2] = c0; d[:, 5, 2:4] = c1; d[:, 6, 0:2] = c2
        else:
            d[:, 6, 2:4] = c0; d[:, 7, 0:2] = c1; d[:, 7, 2:4] = c2
    one = np.ones(len(me.vertices), np.float32)
    d[:, 8, :3] = (vgd if vgd is not None else one)[tvs]
    d[:, 9, :3] = (vgl if vgl is not None else one)[tvs]
    d[:, 10, :3] = (vgc if vgc is not None else one)[tvs]
    return d, tvs


def collect(depsgraph, render, parse_material):
    """Görünür PATH saç sistemlerini toplar"""
    out = []
    ecache = {}
    for ob in depsgraph.objects:
        pss = getattr(ob, 'particle_systems', None)
        if not pss:
            continue
        for ps in pss:
            p = ps.settings
            if p.type != 'HAIR' or p.render_type != 'PATH':
                continue
            mod = None
            for md in ob.modifiers:
                if md.type == 'PARTICLE_SYSTEM' and md.particle_system.name == ps.name:
                    mod = md
                    break
            if mod is not None and not (mod.show_render if render else mod.show_viewport):
                continue
            try:
                from .renderer import _tr
                _tr('  saç oku %s/%s' % (ob.name, ps.name))
                pts = _read_paths(ob, ps, mod, render)
                _tr('  saç okundu')
            except Exception as e:
                print('AKIŞ: saç okunamadı (%s/%s): %s' % (ob.name, ps.name, e))
                pts = None
            if pts is None or len(pts) == 0:
                continue
            import os as _os
            _true = _os.environ.get('AKIS_HAIR_TRUE', '')
            if _true and (ps.name in _true.split(',') or _true == '*') and len(ps.child_particles):
                # teşhis: Blender'ın kendi çocuk yollarını oku ve kılavuz gibi çiz
                pts = _read_children(ob, ps, render, pts, _os.environ.get('AKIS_HAIR_DUMP'))
                p_force_parents = True
            else:
                p_force_parents = False
            n = len(pts)
            K = int(min(K_MAX, max(3, pts.shape[1])))
            pts = _resample(pts, K).astype(np.float32)
            seg = np.linalg.norm(np.diff(pts, axis=1), axis=2)
            length = seg.sum(1)
            ok = length > 1e-6
            if not ok.any():
                continue
            pts, length = pts[ok], length[ok]
            n = len(pts)
            # fark hesabı: emitter topolojisi ve kılavuz sayısı değişmediyse yüzeye bağlı her şey önceki kareden
            ck = (ob.name, ps.name, n, len(ob.data.vertices), len(getattr(ob.data, 'loops', ())), p.child_type,
                  int(CHILD_SAVED.get(p.name, p.rendered_child_count) if render else p.child_percent))
            hc = HAIR_CACHE.get(ck) if render else None
            if hc is None:
                # kök UV'si ve generated koordinatı (çocuklar kökten renk/doku alır)
                uv = np.zeros((n, 2), np.float32)
                has_uv = hasattr(ob.data, 'uv_layers') and len(ob.data.uv_layers) > 0
                if mod is not None and has_uv:
                    idx = np.nonzero(ok)[0]
                    parts = ps.particles
                    for j, i in enumerate(idx):
                        try:
                            uv[j] = parts[int(i)].uv_on_emitter(mod)
                        except Exception:
                            break
                # emitter üzerindeki yer: doku slotlarının UV'leri ve köşe grubu ağırlıkları için
                slots = _slots(p) if p.child_type != 'NONE' else []
                look = None
                try:
                    if slots or ps.vertex_group_density or ps.vertex_group_length or ps.vertex_group_clump:
                        look = _surface_lookup(ob, pts[:, 0])
                except Exception as e:
                    print('AKIŞ: saç kökü yüzeyde bulunamadı (%s): %s' % (ps.name, e))
                suv = np.zeros((n, 4), np.float32)
                for k, sl in enumerate(slots):
                    u2 = _uv_at(look, sl['uv']) if look is not None else None
                    suv[:, 2 * k:2 * k + 2] = u2 if u2 is not None else uv
                ones = np.ones(n, np.float32)
                def _vg(name):
                    if look is None or not name:
                        return ones
                    v = _vgroup_at(ob, look, name)
                    return ones if v is None else v.astype(np.float32)
                vg_d, vg_l, vg_c = _vg(ps.vertex_group_density), _vg(ps.vertex_group_length), _vg(ps.vertex_group_clump)
                if _os.environ.get('AKIS_GDBG'):
                    for k, sl in enumerate(slots):
                        m = sl['mask']; H, W = m.shape
                        uu = suv[:, 2 * k:2 * k + 2]
                        xs = np.clip((uu[:, 0] % 1.0) * W, 0, W - 1).astype(int); ys = np.clip((uu[:, 1] % 1.0) * H, 0, H - 1).astype(int)
                        vv = m[ys, xs]
                        print('HAIRSLOT', ps.name, k, 'uvlayer', repr(sl['uv']), 'look', look is not None, 'mask mean %.3f' % m.mean(), 'at roots mean %.3f' % vv.mean(),
                              '>=0.998: %.3f' % (vv >= 0.998).mean(), 'uv range', np.round(uu.min(0), 3).tolist(), np.round(uu.max(0), 3).tolist(),
                              {kk: sl[kk] for kk in ('dens', 'length', 'kfreq', 'blend', 'default')})
                    print('HAIRVG', ps.name, 'd %.3f l %.3f c %.3f' % (vg_d.mean(), vg_l.mean(), vg_c.mean()))
            inv = ob.matrix_world.inverted_safe()
            bb = np.array([tuple(c) for c in ob.bound_box], np.float32)
            blo, bhi = bb.min(0), bb.max(0)
            R = np.array(inv.to_3x3(), np.float32)
            tloc = np.array(inv.translation, np.float32)
            lroot = pts[:, 0] @ R.T + tloc
            gen = (lroot - blo) / np.maximum(bhi - blo, 1e-6)
            if hc is None:
                surf_tv = None
                # komşular (aradeğer çocukları için kılavuz üçgenleri)
                nb = np.zeros((n, 2), np.float32)
                if n >= 3:
                    kd = KDTree(n)
                    for i in range(n):
                        kd.insert(Vector(pts[i, 0].tolist()), i)
                    kd.balance()
                    for i in range(n):
                        res = kd.find_n(Vector(pts[i, 0].tolist()), 3)
                        ids = [r[1] for r in res if r[1] != i][:2]
                        while len(ids) < 2:
                            ids.append(i)
                        nb[i] = ids
                ctype = p.child_type
                if _os.environ.get('AKIS_HAIR_PARENTS') or p_force_parents:
                    ctype = 'NONE'
                if ctype == 'NONE':
                    mode, nch, count = 0, 1, n
                else:
                    nch = int(CHILD_SAVED.get(p.name, p.rendered_child_count) if render else p.child_percent)
                    if nch <= 0:
                        mode, nch, count = 0, 1, n
                    else:
                        mode = 1 if ctype == 'SIMPLE' else 2
                        count = n * nch
                _tr('  saç dağılım')
                surf = None
                if mode == 2 and not _os.environ.get('AKIS_HAIR_OLDDIST'):
                    try:
                        em = _emitter(ob, ecache)
                        if em is not None:
                            r_ = _surface_children(ob, ps, em, pts[:, 0], slots)
                            surf, surf_tv = r_ if r_ is not None else (None, None)
                    except Exception as e:
                        print('AKIŞ: saç yüzey dağılımı kurulamadı (%s): %s' % (ps.name, e))
                        surf = None
                    if surf is None:
                        mode = 3   # eski yol: kılavuz üçgenleri içinde
                hc = dict(uv=uv, slots=slots, suv=suv, vg_d=vg_d, vg_l=vg_l, vg_c=vg_c, nb=nb, mode=mode, nch=nch, count=count,
                          surf=surf, surf_tv=surf_tv)
                if render:
                    HAIR_CACHE[ck] = hc
            else:
                uv, slots, suv, vg_d, vg_l, vg_c, nb = hc['uv'], hc['slots'], hc['suv'], hc['vg_d'], hc['vg_l'], hc['vg_c'], hc['nb']
                mode, nch, count, surf = hc['mode'], hc['nch'], hc['count'], hc['surf']
                if surf is not None and hc['surf_tv'] is not None:
                    # yalnız seçili üçgenlerin köşe konumları tazelenir (deformasyon)
                    nv_ = len(ob.data.vertices)
                    co_ = np.empty(nv_ * 3, np.float32)
                    ob.data.vertices.foreach_get('co', co_)
                    M_ = np.array(ob.matrix_world, np.float32)
                    w_ = co_.reshape(-1, 3) @ M_[:3, :3].T + M_[:3, 3]
                    tv_ = hc['surf_tv']
                    surf[:, 0, :3] = w_[tv_[:, 0]]; surf[:, 1, :3] = w_[tv_[:, 1]]; surf[:, 2, :3] = w_[tv_[:, 2]]
            inv4 = np.array(ob.matrix_world.inverted_safe(), np.float32)
            gscale = 1.0 / np.maximum(bhi - blo, 1e-6)
            genm = np.diag([gscale[0], gscale[1], gscale[2], 1.0]).astype(np.float32)
            genm[:3, 3] = -blo * gscale
            genm = genm @ inv4
            mat = None
            slot = p.material
            if 0 < slot <= len(ob.material_slots):
                mat = ob.material_slots[slot - 1].material
            lo = pts.reshape(-1, 3).min(0)
            hi = pts.reshape(-1, 3).max(0)
            pad = float(max(p.child_radius if mode == 1 else 0.0, p.kink_amplitude, p.roughness_1, p.roughness_endpoint) + 1e-3)
            rs = p.radius_scale
            out.append(dict(
                key='H:%s:%s' % (ob.name, ps.name), name=ps.name, P=n, K=K, mode=mode, nch=nch, count=count,
                pts=pts, uv=uv, gen=gen.astype(np.float32), nb=nb, length=length.astype(np.float32),
                root=float(p.root_radius * rs), tip=float(p.tip_radius * rs), shape=float(p.shape),
                child_radius=float(p.child_radius), child_length=1.0,
                clump=float(p.clump_factor), clump_shape=float(p.clump_shape), clump_curve=_curve8(p),
                rough=float(p.roughness_1), rough_size=float(p.roughness_1_size),
                rough_end=float(p.roughness_endpoint), rough_end_shape=float(p.roughness_end_shape),
                rough2=float(p.roughness_2), rough2_size=float(p.roughness_2_size), rough2_thres=float(p.roughness_2_threshold),
                parting=float(p.child_parting_factor) if mode in (2, 3) else 0.0,
                parting_min=float(p.child_parting_min), parting_max=float(p.child_parting_max),
                kink=KINK.get(p.kink, 0), kink_amp=float(p.kink_amplitude), kink_freq=float(p.kink_frequency),
                kink_shape=float(p.kink_shape), kink_flat=float(p.kink_flat), kink_amp_clump=float(p.kink_amplitude_clump),
                kink_amp_random=float(p.kink_amplitude_random), kink_axis_random=float(p.kink_axis_random),
                kink_axis=tuple((ob.matrix_world.to_3x3() @ Vector([1.0 if i == {'X': 0, 'Y': 1, 'Z': 2}.get(p.kink_axis, 2) else 0.0 for i in range(3)])).normalized()),
                extra=int(max(2, p.kink_extra_steps)) if (p.kink == 'SPIRAL' and mode != 0) else 0,
                slots=slots, suv=suv, vg_d=vg_d, vg_l=vg_l, vg_c=vg_c,
                surf=surf, genm=genm,
                randlen=float(p.length_random), clen=float(p.child_length), clen_thres=float(p.child_length_threshold),
                mat=parse_material(mat),
                matrix=np.array(ob.matrix_world, np.float32),
                fl=(bool(getattr(ob, 'visible_camera', True)), bool(getattr(ob, 'visible_shadow', True))),
                box=(lo - pad, hi + pad)))
            if ps.name in _os.environ.get('AKIS_HAIR_NOROUGH', '').split(','):
                out[-1].update(rough=0.0, rough2=0.0, rough_end=0.0)
    return out


def pack(systems):
    """Tüm sistemleri tek RGBA32F dokuya yazar; her sisteme ofsetlerini ekler"""
    parts = []
    off = 0
    for s in systems:
        n, K = s['P'], s['K']
        a = np.zeros((n * K, 4), np.float32)
        a[:, :3] = s['pts'].reshape(-1, 3)
        # kılavuz başına 4 ek: (uv, uzunluk, yoğunluk grubu) (generated, uzunluk grubu) (slot0 uv, slot1 uv) (kümelenme grubu)
        e = np.zeros((n * 4, 4), np.float32)
        e[0::4, 0:2] = s['uv']
        e[0::4, 2] = s['length']
        e[0::4, 3] = s.get('vg_d', 1.0)
        e[1::4, 0:3] = s['gen']
        e[1::4, 3] = s.get('vg_l', 1.0)
        e[2::4] = s.get('suv', 0.0)
        e[3::4, 0] = s.get('vg_c', 1.0)
        b = np.zeros((n, 4), np.float32)
        b[:, 0:2] = s['nb']
        s['off'] = (off, off + n * K, off + n * K + n * 4)
        off += n * K + n * 4 + n
        parts += [a, e, b]
        sf = s.get('surf')
        s['surf_off'] = (off, len(sf) if sf is not None else 0)
        if sf is not None:
            parts.append(sf.reshape(-1, 4))
            off += len(sf) * SURF_STRIDE
        s['masks'] = []
        for sl in s.get('slots', []):
            m = sl['mask']
            H, W = m.shape
            t = gpu.types.GPUTexture((W, H), format='R32F', data=gpu.types.Buffer('FLOAT', m.size, m.ravel()))
            t.filter_mode(True)
            s['masks'].append(t)
    if not parts:
        return None
    data = np.concatenate(parts)
    hgt = (len(data) + 4095) // 4096
    buf = np.zeros((hgt * 4096, 4), np.float32)
    buf[:len(data)] = data
    t = gpu.types.GPUTexture((4096, hgt), format='RGBA32F', data=gpu.types.Buffer('FLOAT', buf.size, buf.ravel()))
    t.filter_mode(False)
    return t


_STRIPS = {}


def strip_batch(K, shader_fmt=None):
    """K noktalı şerit için örneklenmiş çizimde kullanılan küçük köşe dizisi (2K köşe, TRI_STRIP)"""
    b = _STRIPS.get(K)
    if b is not None:
        return b
    fmt = gpu.types.GPUVertFormat()
    fmt.attr_add(id='pos', comp_type='F32', len=3, fetch_mode='FLOAT')
    fmt.attr_add(id='nor', comp_type='F32', len=3, fetch_mode='FLOAT')
    fmt.attr_add(id='uv', comp_type='F32', len=2, fetch_mode='FLOAT')
    P = np.zeros((2 * K, 3), np.float32)
    P[:, 0] = np.repeat(np.arange(K), 2)
    P[:, 1] = np.tile([0.0, 1.0], K)
    vb = gpu.types.GPUVertBuf(fmt, 2 * K)
    vb.attr_fill('pos', P)
    vb.attr_fill('nor', np.zeros((2 * K, 3), np.float32))
    vb.attr_fill('uv', np.zeros((2 * K, 2), np.float32))
    fmt2 = gpu.types.GPUVertFormat()
    for nm in ('va', 'vb', 'vc'):
        fmt2.attr_add(id=nm, comp_type='F32', len=4, fetch_mode='FLOAT')
    vb2 = gpu.types.GPUVertBuf(fmt2, 2 * K)
    z = np.zeros((2 * K, 4), np.float32)
    for nm in ('va', 'vb', 'vc'):
        vb2.attr_fill(nm, z)
    bt = gpu.types.GPUBatch(type='TRI_STRIP', buf=vb)
    bt.vertbuf_add(vb2)
    b = (bt, vb, vb2)
    _STRIPS[K] = b
    return b


def lod(s, cam, focal):
    """Ekrandaki şerit kalınlığına göre çizilecek saç oranı ve kalınlık çarpanı"""
    lo, hi = s['box']
    c = (lo + hi) * 0.5
    dist = max(float(np.linalg.norm(c - np.asarray(cam, np.float32))) - 0.5 * float(np.linalg.norm(hi - lo)), 0.05)
    px = max(s['root'], 1e-6) * focal / dist
    keep = float(min(1.0, max(px / 1.0, 0.0)))
    keep = max(keep, min(1.0, 2000.0 / max(s['count'], 1)))
    n = max(1, int(math.ceil(s['count'] * keep)))
    return n, s['count'] / n
