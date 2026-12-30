# AKIŞ - GPU boru hattı
import math
import time
import numpy as np
import bpy
import gpu
from mathutils import Matrix, Vector

from . import glsl as G
from . import scene_data
from . import nodeglsl as NG
from .voxelize import voxelize
from . import hair as HAIR

F3 = 'FLOAT_3D'
F2 = 'FLOAT_2D'

# ------------------------------------------------------------------ UBO düzeni

_UBO_FIELDS = [
    ('viewProj', 16, 1), ('invViewProj', 16, 1),
    ('camPos', 4, 1), ('res', 4, 1), ('frame', 4, 1), ('gOrigin', 4, 1), ('gDim', 4, 1), ('gi', 4, 1),
    ('sky', 4, 1), ('skyParam', 4, 1), ('fog', 4, 1), ('fogColor', 4, 1), ('fogNoise', 4, 1), ('misc', 4, 1),
    ('counts', 4, 1), ('shadowInfo', 4, 1),
    ('Lpos', 4, 16), ('Lcol', 4, 16), ('Ldir', 4, 16), ('Lpar', 4, 16),
    ('Smat', 16, 32), ('Srect', 4, 32), ('Spar', 4, 32),
    ('Vinv', 16, 8), ('Vcol', 4, 8), ('Vabs', 4, 8), ('Vemit', 4, 8), ('Vpar', 4, 8),
    ('skyZen', 4, 1), ('dfog', 4, 1), ('dfg', 4, 128), ('skyVis', 4, 1), ('Lext', 4, 16), ('aoP', 4, 1), ('Lax', 4, 16), ('Lay', 4, 16),
]
_UBO_OFF = {}
_o = 0
for _n, _s, _c in _UBO_FIELDS:
    _UBO_OFF[_n] = (_o, _s, _c)
    _o += _s * _c
UBO_SIZE = _o


_DFG = None


def dfg_table(n=64):
    """Yansıma ön-integrali: GGX dağılımı + yükseklik ilişkili Smith görünürlüğü, Schlick Fresnel'e göre
    A (f0 katsayısı) ve B (sabit) terimleri. Deterministik ızgara üzerinde önem örneklemesi ile hesaplanır."""
    global _DFG
    if _DFG is not None:
        return _DFG
    out = np.zeros((16, 16, 2), np.float32)
    u = (np.arange(n) + 0.5) / n
    U1, U2 = np.meshgrid(u, u)
    U1 = U1.ravel(); U2 = U2.ravel()
    for yi in range(16):
        rough = max(yi / 15.0, 0.02)
        a = rough * rough; a2 = a * a
        ct = np.sqrt((1 - U1) / (1 + (a2 - 1) * U1)); st = np.sqrt(1 - ct * ct); ph = 2 * np.pi * U2
        H = np.stack([st * np.cos(ph), st * np.sin(ph), ct], 1)
        for xi in range(16):
            nv = max(xi / 15.0, 0.01)
            Vv = np.array([np.sqrt(1 - nv * nv), 0.0, nv])
            vh = H @ Vv
            nl = 2 * vh * H[:, 2] - nv
            ok = (nl > 0) & (vh > 0)
            gv = nl * np.sqrt(nv * nv * (1 - a2) + a2); gl = nv * np.sqrt(nl * nl * (1 - a2) + a2)
            vis = 0.5 / np.maximum(gv + gl, 1e-9)
            w = np.where(ok, vis * 4 * nl * vh / np.maximum(H[:, 2], 1e-9), 0.0)
            fc = (1 - np.clip(vh, 0, 1)) ** 5
            out[yi, xi, 0] = np.mean(w * (1 - fc))
            out[yi, xi, 1] = np.mean(w * fc)
    _DFG = out.reshape(-1)  # (y*16+x)*2
    return _DFG


class UBO:
    def __init__(self):
        self.data = np.zeros(UBO_SIZE, np.float32)
        off = _UBO_OFF['dfg'][0]
        self.data[off:off + 512] = dfg_table()
        self.buf = None

    def set(self, name, value, index=0):
        off, size, cnt = _UBO_OFF[name]
        if size == 16:
            v = np.array(value, np.float32).reshape(4, 4).T.ravel()  # sütun-öncelikli
        else:
            v = np.zeros(4, np.float32)
            vv = np.array(value, np.float32).ravel()
            v[:len(vv)] = vv
        o = off + index * size
        self.data[o:o + size] = v

    def upload(self):
        b = gpu.types.Buffer('FLOAT', UBO_SIZE, self.data.tolist())
        if self.buf is None:
            self.buf = gpu.types.GPUUniformBuf(b)
        else:
            self.buf.update(b)
        return self.buf


# ------------------------------------------------------------------ shader fabrikası

_SHADERS = {}


def _compute(name, body, includes, samplers=(), images=(), push=(), local=(8, 8, 1), matp=0):
    if name in _SHADERS:
        return _SHADERS[name]
    ci = gpu.types.GPUShaderCreateInfo()
    ci.typedef_source(G.UBO_STRUCT + ('struct MatP { vec4 p[%d]; };\n' % matp if matp else ''))
    ci.uniform_buf(0, 'AkisData', 'ak')
    if matp:
        ci.uniform_buf(1, 'MatP', 'mp')
    for i, (n, t) in enumerate(samplers):
        ci.sampler(i, t, n)
    for i, (n, f, t, q) in enumerate(images):
        ci.image(i, f, t, n, qualifiers=q)
    for t, n in push:
        ci.push_constant(t, n)
    ci.local_group_size(*local)
    ci.compute_source(''.join(includes) + body)
    try:
        sh = gpu.shader.create_from_info(ci)
    except Exception as e:
        raise RuntimeError('AKIŞ shader derleme hatası (%s): %s' % (name, e))
    _SHADERS[name] = sh
    return sh


VOX_IMAGES = ['vT0', 'vT1', 'vT2', 'vT3', 'vT4', 'vT5', 'vL0', 'vL1']


def _raster(name, vs, fs, outs, push, iface_on=True, sampler=True, matp=0, mtex=0, vox=False, hair=False):
    if name in _SHADERS:
        return _SHADERS[name]
    ci = gpu.types.GPUShaderCreateInfo()
    ci.typedef_source(G.UBO_STRUCT + ('struct MatP { vec4 p[%d]; };\n' % matp if matp else ''))
    ci.uniform_buf(0, 'AkisData', 'ak')
    if matp:
        ci.uniform_buf(1, 'MatP', 'mp')
    ci.vertex_in(0, 'VEC3', 'pos')
    ci.vertex_in(1, 'VEC3', 'nor')
    ci.vertex_in(2, 'VEC2', 'uv')
    if iface_on:
        ci.vertex_in(3, 'VEC4', 'va')
        ci.vertex_in(4, 'VEC4', 'vb')
        ci.vertex_in(5, 'VEC4', 'vc')
        iface = gpu.types.GPUStageInterfaceInfo('akis_iface_' + name)
        iface.smooth('VEC3', 'wpos')
        iface.smooth('VEC3', 'wnor')
        iface.smooth('VEC2', 'vuv')
        iface.smooth('VEC4', 'vA')
        iface.smooth('VEC4', 'vB')
        iface.smooth('VEC4', 'vC')
        iface.smooth('VEC3', 'lpos')
        iface.smooth('VEC3', 'lnor')
        ci.vertex_out(iface)
    for t, n in push:
        ci.push_constant(t, n)
    if sampler:
        ci.sampler(0, F2, 'baseTex')
    for k in range(mtex):
        ci.sampler(1 + k, F2, 'mtex%d' % k)
    if vox:
        for k, nm in enumerate(VOX_IMAGES):
            ci.image(k, 'R32UI', 'UINT_3D', nm, qualifiers={'READ', 'WRITE'})
    for i in range(outs):
        ci.fragment_out(i, 'VEC4', 'out%d' % i)
    ci.sampler(10, F2, 'instTex')
    ci.sampler(11, F2, 'instIdx')
    if hair:
        ci.sampler(12, F2, 'hairTex')
        ci.sampler(13, F2, 'hMap0')
        ci.sampler(14, F2, 'hMap1')
    ci.vertex_source(G.INST_FN + vs)
    ci.fragment_source(fs)
    try:
        sh = gpu.shader.create_from_info(ci)
    except Exception as e:
        raise RuntimeError('AKIŞ shader derleme hatası (%s): %s' % (name, e))
    _SHADERS[name] = sh
    return sh


def _suf(sh, n, v):
    try:
        sh.uniform_float(n, v)
    except ValueError:
        pass


def _sus(sh, n, t):
    try:
        sh.uniform_sampler(n, t)
    except ValueError:
        pass


def _sub(sh, n, u):
    try:
        sh.uniform_block(n, u)
    except ValueError:
        pass


GB_PUSH = [('MAT4', 'model'), ('VEC4', 'mBase'), ('VEC4', 'mPar'), ('VEC4', 'mEmit'), ('FLOAT', 'mode')]
HAIR_U = [('VEC4', 'hA'), ('VEC4', 'hB'), ('VEC4', 'hC'), ('VEC4', 'hD'), ('VEC4', 'hE'), ('VEC4', 'hF'), ('VEC4', 'hG'),
          ('VEC4', 'hH'), ('VEC4', 'hI'), ('VEC4', 'hJ'), ('VEC4', 'hK'), ('VEC4', 'hL'),
          ('VEC4', 'hM'), ('VEC4', 'hN'), ('VEC4', 'hP'), ('VEC4', 'hS0a'), ('VEC4', 'hS0b'), ('VEC4', 'hS1a'), ('VEC4', 'hS1b'),
          ('VEC4', 'hQ'), ('MAT4', 'hGM'), ('VEC4', 'hO')]
HAIR_PUSH = GB_PUSH + HAIR_U


def hair_material_shader(res):
    np_ = ((res['nparams'] + 7) // 8) * 8
    name = 'hmat_%s_%d' % (res['sig'], np_)
    if name in _BAD:
        return None
    try:
        fs = NG.GLOBALS + NG.LIB + NG.CLEMIT + res['src'] + NG.HAIR_SURFACE_FS
        return _raster(name, G.HAIR_VS_GBUF, fs, 4, HAIR_PUSH, matp=np_, mtex=len(res['images']), hair=True)
    except Exception as e:
        _BAD.add(name)
        print('AKIŞ: saç malzemesi derlenemedi, düz renge dönülüyor:', str(e)[:300])
        return None
_BAD = set()


VOX_PUSH = GB_PUSH + [('FLOAT', 'mode2'), ('FLOAT', 'useUni')]


def frustum_mask(boxes, VP):
    """AABB'ler (N,2,3) için kırpma düzlemi testi; VP sütun-vektör çarpımı (clip = VP @ p)"""
    if len(boxes) == 0:
        return np.zeros(0, bool)
    m = np.array(VP, np.float64)
    pl = np.stack([m[3] + m[0], m[3] - m[0], m[3] + m[1], m[3] - m[1], m[3] + m[2], m[3] - m[2]])
    n = pl[:, :3]
    p = np.where(n[None, :, :] > 0, boxes[:, None, 1, :], boxes[:, None, 0, :])
    return ((p * n[None]).sum(-1) + pl[None, :, 3] >= 0).all(1)


def vox_shader(res):
    """malzemenin vokselleme varyantı (None -> temel varyant)"""
    if res is None:
        name = 'vox_basic'
        fs = G.VOX_WRITE + G.VOX_FS_BASIC
        np_, mt = 0, 0
    else:
        np_ = ((res['nparams'] + 7) // 8) * 8
        name = 'vox_%s_%d' % (res['sig'], np_)
        fs = NG.GLOBALS + NG.LIB + NG.CLEMIT + res['src'] + G.VOX_WRITE + NG.VOX_FS
        mt = len(res['images'])
    if name in _BAD:
        return None
    try:
        return _raster(name, G.VOX_VS, fs, 1, VOX_PUSH, matp=np_, mtex=mt, vox=True)
    except Exception as e:
        _BAD.add(name)
        print('AKIŞ: vokselleme shader\'ı derlenemedi:', e)
        return None


def _os_env(k):
    import os
    return os.environ.get(k)


def _tr(msg):
    """AKIS_TRACE açıkken tamponsuz iz (süreç öldürülse de kalır)"""
    if _os_env('AKIS_TRACE'):
        import os, time as _t
        rss = 0
        try:
            for ln in open('/proc/self/status'):
                if ln.startswith('VmRSS'):
                    rss = int(ln.split()[1]) // 1024
        except Exception:
            pass
        os.write(2, ('TRACE %.2f rss=%dM %s\n' % (_t.time() % 10000, rss, msg)).encode())


def _gpu_finish():
    """GPU kuyruğunu boşalt: ağır hazırlık aşamalarından sonra (sürücü uzun kuyruğu sessizce düşürebiliyor)"""
    try:
        tx = _gpu_finish.__dict__.get('tx')
        if tx is None:
            tx = gpu.types.GPUTexture((1, 1), format='RGBA16F')
            _gpu_finish.tx = tx
            _gpu_finish.fb = gpu.types.GPUFrameBuffer(color_slots=(tx,))
        with _gpu_finish.fb.bind():
            _gpu_finish.fb.read_color(0, 0, 1, 1, 4, 0, 'FLOAT')
    except Exception:
        pass


def _gpu_probe(tag):
    """hata ayıklama: GPU hâlâ komut işliyor mu (temizle -> oku)"""
    if not _os_env('AKIS_GDBG'):
        return
    import time as _t
    t = _t.time()
    tx = gpu.types.GPUTexture((4, 4), format='RGBA16F')
    fb = gpu.types.GPUFrameBuffer(color_slots=(tx,))
    with fb.bind():
        fb.clear(color=(0.25, 0.5, 0.75, 1.0))
    v = np.asarray(tx.read(), dtype=np.float32).reshape(-1, 4)[0]
    print('PROBE', tag, 'OK' if abs(v[1] - 0.5) < 1e-3 else 'FAIL %s' % v.tolist(), '%.2fs' % (_t.time() - t))


def material_shader(res):
    np_ = ((res['nparams'] + 7) // 8) * 8
    name = 'mat_%s_%d' % (res['sig'], np_)
    if name in _BAD:
        return None, np_
    try:
        fs = NG.GLOBALS + NG.LIB + NG.CLEMIT + res['src'] + NG.SURFACE_FS
        return _raster(name, G.GBUF_VS, fs, 4, GB_PUSH, matp=np_, mtex=len(res['images'])), np_
    except Exception as e:
        _BAD.add(name)
        print('AKIŞ: malzeme derlenemedi, köşe başına yola dönülüyor:', e)
        import os as _o
        dd = _o.environ.get('AKIS_DUMP')
        if dd:
            try:
                open(_o.path.join(dd, name + '.glsl'), 'w').write(fs)
            except Exception:
                pass
        return None, np_


def world_shaders(res):
    np_ = ((res['nparams'] + 7) // 8) * 8
    key = '%s_%d' % (res['sig'], np_)
    if key in _BAD:
        return None
    C, S, L, B, K, T = G.COMMON, G.SKY, G.LIGHTS, G.BRDF, G.CONE, G.TRANS
    wsrc = NG.GLOBALS + NG.LIB + NG.CLEMIT + res['src'] + NG.WORLD_SKYBG
    mt = [('mtex%d' % k, F2) for k in range(len(res['images']))]
    try:
        light = _compute('light_' + key, G.LIGHT_PASS, [C, S, wsrc, L, B, K, T],
                         [('gA', F2), ('gN', F2), ('gE', F2), ('gP', F2)] + RAD + [('envTex', F2), ('shadowAtlas', F2)] + TR + mt,
                         [('colorOut', 'RGBA16F', F2, W), ('specOut', 'RGBA16F', F2, W), ('specW', 'RGBA16F', F2, W)], matp=np_)
        bake = _compute('wbake_' + key, G.WORLD_BAKE, [C, wsrc], mt, [('envOut', 'RGBA16F', F2, W)], matp=np_)
        return dict(light=light, bake=bake, np=np_)
    except Exception as e:
        _BAD.add(key)
        print('AKIŞ: dünya derlenemedi, pişirme yoluna dönülüyor:', e)
        return None


RAD = [('rad%d' % i, F3) for i in range(5)]
TR = [('trans%d' % i, F3) for i in range(4)]
W = {'WRITE'}
RW = {'READ', 'WRITE'}


def shaders():
    C, M, S, L, B, K, T = G.COMMON, G.MEDIUM, G.SKY, G.LIGHTS, G.BRDF, G.CONE, G.TRANS
    d = {}
    d['gbuf'] = _raster('gbuf', G.GBUF_VS, G.GBUF_FS, 4,
                        [('MAT4', 'model'), ('VEC4', 'mBase'), ('VEC4', 'mPar'), ('VEC4', 'mEmit'), ('FLOAT', 'mode')])
    d['shadow'] = _raster('shadow', G.SHADOW_VS, G.SHADOW_FS, 1, [('MAT4', 'model'), ('MAT4', 'lightVP')],
                          iface_on=False, sampler=False)
    d['hgbuf'] = _raster('hgbuf', G.HAIR_VS_GBUF, G.HAIR_BASIC_FS, 4, HAIR_PUSH, hair=True)
    d['hshadow'] = _raster('hshadow', G.HAIR_VS_SHADOW, G.SHADOW_FS, 1, [('MAT4', 'model'), ('MAT4', 'lightVP')] + HAIR_U,
                           iface_on=False, sampler=False, hair=True)
    d['medium'] = _compute('medium', G.MEDIUM_BUILD, [C, M], [('liqTex', F3)],
                           [('medOut', 'RGBA16F', F3, W)], local=(4, 4, 4))
    d['trans'] = _compute('trans', G.TRANS_BUILD, [C, L], [('medTex', F3), ('shadowAtlas', F2)],
                          [('transOut', 'RGBA16F', F3, W)], [('INT', 'lightIdx')], local=(4, 4, 4))
    d['inject'] = _compute('inject', G.INJECT, [C, M, L, T],
                           [('albTex', F3), ('norTex', F3), ('emiTex', F3), ('liqTex', F3), ('shadowAtlas', F2)] + TR,
                           [('directOut', 'RGBA16F', F3, W), ('radOut', 'RGBA16F', F3, W)], local=(4, 4, 4))
    d['mip'] = _compute('mip', G.MIP, [], [('srcTex', F3)], [('dstImg', 'RGBA16F', F3, W)], local=(4, 4, 4))
    d['bounce'] = _compute('bounce', G.BOUNCE, [C, M, S, K],
                           [('directTex', F3), ('albTex', F3), ('norTex', F3), ('liqTex', F3), ('emiTex', F3)] + RAD + [('envTex', F2)],
                           [('radOut', 'RGBA16F', F3, W)], local=(4, 4, 4))
    d['fogamb'] = _compute('fogamb', G.FOGAMB, [C, S, K], [('albTex', F3)] + RAD + [('envTex', F2)],
                           [('ambOut', 'RGBA16F', F3, W)], local=(4, 4, 4))
    d['light'] = _compute('light', G.LIGHT_PASS, [C, S, G.SKYBG_DEFAULT, L, B, K, T],
                          [('gA', F2), ('gN', F2), ('gE', F2), ('gP', F2)] + RAD + [('envTex', F2), ('shadowAtlas', F2)] + TR,
                          [('colorOut', 'RGBA16F', F2, W), ('specOut', 'RGBA16F', F2, W), ('specW', 'RGBA16F', F2, W)])
    d['reflect'] = _compute('reflect', G.REFLECT_PASS, [C],
                            [('colorIn', F2), ('specWTex', F2), ('specTex', F2), ('gP', F2), ('gN', F2), ('gPs', F2), ('colorS', F2)],
                            [('colorOut', 'RGBA16F', F2, W)])
    d['liquid'] = _compute('liquid', G.LIQUID_PASS, [C, S, L, B, K], push=[('FLOAT', 'oitOn')], samplers=
                           [('colorIn', F2), ('colorS', F2), ('lA', F2), ('lN', F2), ('lE', F2), ('lP', F2), ('lB', F2), ('lBN', F2), ('lBA', F2), ('lBE', F2), ('oitE', F2), ('oitT', F2),
                            ('gP', F2), ('gPs', F2)] + RAD + [('envTex', F2), ('shadowAtlas', F2)],
                           images=[('colorOut', 'RGBA16F', F2, W)])
    d['fog'] = _compute('fog', G.FOG_PASS, [C, M, S, L, T],
                        [('colorIn', F2), ('gP', F2), ('lP', F2), ('lN', F2), ('fogAmb', F3), ('envTex', F2), ('shadowAtlas', F2)] + TR,
                        [('colorOut', 'RGBA16F', F2, W)])
    d['accum'] = _compute('accum', G.ACCUM, [], [('colorIn', F2)], [('accumImg', 'RGBA32F', F2, RW)])
    d['hairblur'] = _compute('hairblur', G.HAIR_BLUR, [], [('colorIn', F2), ('gN', F2), ('gP', F2)],
                             [('colorOut', 'RGBA32F', F2, W)], [('FLOAT', 'blurAmt')])
    d['resolve'] = _compute('resolve', G.RESOLVE, [], [('accumTex', F2), ('bloomTex', F2)],
                            [('outImg', 'RGBA32F', F2, W)], [('FLOAT', 'bloomOn'), ('FLOAT', 'bloomAmt')])
    d['bdown'] = _compute('bdown', G.BLOOM_DOWN, [], [('srcTex', F2)], [('dstImg', 'RGBA16F', F2, W)], [('FLOAT', 'divide')])
    d['bup'] = _compute('bup', G.BLOOM_UP, [], [('srcTex', F2)], [('dstImg', 'RGBA16F', F2, RW)], [('FLOAT', 'radiusMix')])
    U = 'UINT_3D'
    d['voxres'] = _compute('voxres', G.VOX_RESOLVE, [], [(n, U) for n in VOX_IMAGES],
                           [('albOut', 'RGBA16F', F3, W), ('norOut', 'RGBA16F', F3, W), ('emiOut', 'RGBA16F', F3, W),
                            ('liqOut', 'RGBA16F', F3, W)], local=(4, 4, 4))
    d['liqfill'] = _compute('liqfill', G.LIQ_FILL, [], [], [('liqImg', 'RGBA16F', F3, RW)])
    d['nop'] = _compute('nop', G.NOP, [], [], [])
    DP = [('FLOAT', 'dofK'), ('FLOAT', 'dofFocus'), ('FLOAT', 'dofMax'), ('VEC4', 'camFwd')]
    d['dofcoc'] = _compute('dofcoc', G.DOF_COC, [], [('colorIn', F2), ('gP', F2)], [('cocOut', 'RGBA16F', F2, W)], DP)
    d['doftile'] = _compute('doftile', G.DOF_TILE, [], [('cocTex', F2)], [('tileOut', 'RGBA16F', F2, W)], local=(4, 4, 1))
    d['dofgather'] = _compute('dofgather', G.DOF_GATHER, [G.COMMON, G.LIGHTS.split('int cubeFace')[0]],
                              [('cocTex', F2), ('tileTex', F2), ('colorIn', F2), ('shadowAtlas', F2)],
                              [('outImg', 'RGBA32F', F2, W)], DP)
    d['envpack'] = _compute('envpack', G.ENV_PACK, [], [('sharp', F2)], [('atlas', 'RGBA16F', F2, W)])
    d['voxvis'] = _compute('voxvis', G.VOXVIS, [C], [('rad0', F3)], [('colorOut', 'RGBA16F', F2, W)])
    return d


# ------------------------------------------------------------------ yardımcılar

def tex3d(dims, fmt='RGBA16F', data=None, filt=True):
    dx, dy, dz = dims
    if data is not None:
        buf = gpu.types.Buffer('FLOAT', data.size, np.ascontiguousarray(data, np.float32).ravel())
        t = gpu.types.GPUTexture((dx, dy, dz), format=fmt, data=buf)
    else:
        t = gpu.types.GPUTexture((dx, dy, dz), format=fmt)
    t.filter_mode(filt)
    return t


def tex2d(w, h, fmt='RGBA16F', filt=False):
    t = gpu.types.GPUTexture((w, h), format=fmt)
    t.filter_mode(filt)
    return t


def groups(n, l):
    return (n + l - 1) // l


def perspective(fov, near, far, aspect=1.0):
    f = 1.0 / math.tan(fov * 0.5)
    return Matrix(((f / aspect, 0, 0, 0), (0, f, 0, 0),
                   (0, 0, (far + near) / (near - far), 2 * far * near / (near - far)), (0, 0, -1, 0)))


def orthographic(half, near, far):
    return Matrix(((1 / half, 0, 0, 0), (0, 1 / half, 0, 0),
                   (0, 0, -2 / (far - near), -(far + near) / (far - near)), (0, 0, 0, 1)))


def look_at(eye, fwd, up):
    f = Vector(fwd).normalized()
    if abs(f.dot(Vector(up).normalized())) > 0.999:
        up = (1, 0, 0) if abs(f.x) < 0.9 else (0, 1, 0)
    r = f.cross(Vector(up)).normalized()
    u = r.cross(f)
    R = Matrix(((r.x, r.y, r.z, 0), (u.x, u.y, u.z, 0), (-f.x, -f.y, -f.z, 0), (0, 0, 0, 1)))
    return R @ Matrix.Translation(-Vector(eye))


CUBE_DIRS = [((1, 0, 0), (0, 0, 1)), ((-1, 0, 0), (0, 0, 1)), ((0, 1, 0), (0, 0, 1)),
             ((0, -1, 0), (0, 0, 1)), ((0, 0, 1), (0, 1, 0)), ((0, 0, -1), (0, 1, 0))]


class Settings:
    """Sahne özelliklerinden okunan, render başına sabit ayarlar"""

    def __init__(self, scene, viewport):
        p = scene.akis
        self.viewport = viewport
        self.samples = p.viewport_samples if viewport else p.samples
        self.gi_res = int(p.viewport_gi_resolution if viewport else p.gi_resolution)
        self.bounces = p.gi_bounces if not viewport else min(p.gi_bounces, p.viewport_bounces)
        self.gi_range = p.gi_range
        self.gi_intensity = p.gi_intensity
        self.spec_intensity = p.specular_intensity
        self.tex_budget = getattr(p, 'texture_budget', 1024) * (0.5 if viewport else 1.0)
        self.hair_blur = float(getattr(p, 'hair_blur', 0.35))
        self.shadow_res = int(p.shadow_resolution) if not viewport else min(int(p.shadow_resolution), 2048)
        self.soft = p.shadow_softness
        self.ssr = p.use_ssr
        self.fog = p.use_fog
        self.fog_density = p.fog_density
        self.fog_color = tuple(p.fog_color)
        self.fog_height = p.fog_height
        self.fog_falloff = p.fog_falloff
        self.fog_aniso = p.fog_anisotropy
        self.fog_noise = p.fog_noise
        self.fog_noise_scale = p.fog_noise_scale
        self.fog_wind = p.fog_wind
        self.fog_absorption = p.fog_absorption
        self.fog_steps = p.fog_steps if not viewport else max(8, p.fog_steps // 2)
        self.fog_distance = p.fog_distance
        self.liquid_absorb = p.liquid_absorption
        self.bloom = p.use_bloom
        self.bloom_int = p.bloom_intensity
        self.bloom_radius = p.bloom_radius
        self.debug = int(p.debug_view)
        self.use_fake_fog = getattr(p, 'use_fake_fog', True)
        self.use_glsl = getattr(p, 'use_node_glsl', True) and not __import__('os').environ.get('AKIS_NOGLSL')
        import os as _o
        self.gpu_voxel = not _o.environ.get('AKIS_CPUVOX')
        self.emit_lights = getattr(p, 'use_emit_lights', True) and not _o.environ.get('AKIS_NOEMITL')
        self.use_dof = getattr(p, 'use_dof', True)
        self.ao_strength = getattr(p, 'ao_strength', 1.0)
        self.ao_radius = getattr(p, 'ao_radius', 0.5)
        self.transparent = scene.render.film_transparent
        self.time = scene.frame_current / max(scene.render.fps / scene.render.fps_base, 1e-3)


# ------------------------------------------------------------------ ana sınıf

class AkisRenderer:
    def __init__(self):
        self.S = shaders()
        self.ubo = UBO()
        self.geo_cache = {}
        self.batch_cache = {}
        self.img_cache = {}
        self.vox_sig = None
        self.vox = None
        self.grid = None
        self.screen = None
        self.screen_size = (0, 0)
        self.bloom_tex = []
        self.white = gpu.types.GPUTexture((1, 1), format='RGBA16F',
                                          data=gpu.types.Buffer('FLOAT', 4, [1, 1, 1, 1]))
        self.black3 = tex3d((1, 1, 1), data=np.ones(4, np.float32))
        self.snap = None
        self.stats = {}

    # ---------------------------------------------------------- yardımcı
    def image_tex(self, img):
        if img is None:
            return self.white
        key = (img.name, img.size[0], img.size[1], img.is_dirty)
        t = self.img_cache.get(key)
        if t is None:
            try:
                t = self._from_image_limited(img)
                t.filter_mode(True)
                try:
                    t.mipmap_mode(True, True)
                except Exception:
                    pass
            except Exception:
                t = self.white
            self.img_cache[key] = t
        return t

    def texture_limit(self):
        """Doku bütçesine sığan en büyük kenar sınırı (Blender'ın GPU doku sınırı tercihi ile uygulanır)"""
        lim = getattr(self, '_tex_lim', None)
        if lim is not None:
            return lim
        budget = getattr(self.st, 'tex_budget', 1024) * 1024 * 1024
        sizes = [tuple(i.size) for i in bpy.data.images if i.users and i.size[0] > 0 and i.type == 'IMAGE']
        # Çözünürlük sınırı: bir doku ekranın uzun kenarından fazla piksel kaplayamaz,
        # fazlası mip'te zaten atılır -> uzun kenarın üstündeki ilk 2'nin kuvveti yeterli
        cands = (8192, 4096, 2048, 1024, 512, 256)
        res = getattr(self.st, 'tex_res', 0)
        if res:
            top = 256
            while top < res and top < 8192:
                top *= 2
            cands = tuple(L for L in cands if L <= top)
        else:
            cands = (0,) + cands
        lim = 0
        for L in cands:
            tot = 0.0
            for (x, y) in sizes:
                if L:
                    f = min(1.0, L / max(x, y))
                    # Blender sınırı ikinin kuvvetine yuvarlayarak küçültür
                    x, y = x * f, y * f
                tot += x * y * 4 * 1.34
            lim = L
            if tot <= budget:
                break
        self._tex_lim = lim
        if lim:
            print('AKIŞ: dokular en fazla %d px (çözünürlük %d, bütçe %d MB)' % (lim, getattr(self.st, 'tex_res', 0), budget // (1 << 20)))
        return lim

    def _from_image_limited(self, img):
        lim = self.texture_limit()
        if not lim or max(img.size) <= lim:
            return gpu.texture.from_image(img)
        sysp = bpy.context.preferences.system
        old = sysp.gl_texture_limit
        try:
            sysp.gl_texture_limit = 'CLAMP_%d' % lim
            img.gl_free()  # tam boyutlu önbellek varsa sınırla yeniden yüklensin
            return gpu.texture.from_image(img)
        finally:
            sysp.gl_texture_limit = old

    def batches(self, di):
        """çizim indeksine göre (slot, batch) listesi; köşe malzeme VBO'su çizim başına"""
        key, geo, M, mats, fl = self.snap.draws[di]
        ent = self.batch_cache.get(key)
        if ent is None or ent[0] is not geo:
            fmt = gpu.types.GPUVertFormat()
            fmt.attr_add(id='pos', comp_type='F32', len=3, fetch_mode='FLOAT')
            fmt.attr_add(id='nor', comp_type='F32', len=3, fetch_mode='FLOAT')
            fmt.attr_add(id='uv', comp_type='F32', len=2, fetch_mode='FLOAT')
            vb = gpu.types.GPUVertBuf(fmt, len(geo.pos))
            vb.attr_fill('pos', geo.pos)
            vb.attr_fill('nor', geo.nor)
            vb.attr_fill('uv', geo.uv)
            ibs = []
            for slot, start, count in geo.ranges:
                idx = geo.tris[start:start + count].reshape(-1, 3)
                ibs.append((slot, gpu.types.GPUIndexBuf(type='TRIS', seq=idx)))
            ent = (geo, vb, ibs)
            self.batch_cache[key] = ent
        va = self.vat[di]
        if va.get('batches') is None or va.get('vb_geo') is not geo:
            fmt2 = gpu.types.GPUVertFormat()
            fmt2.attr_add(id='va', comp_type='F32', len=4, fetch_mode='FLOAT')
            fmt2.attr_add(id='vb', comp_type='F32', len=4, fetch_mode='FLOAT')
            fmt2.attr_add(id='vc', comp_type='F32', len=4, fetch_mode='FLOAT')
            vb2 = gpu.types.GPUVertBuf(fmt2, len(geo.pos))
            vb2.attr_fill('va', va['GA'])
            vb2.attr_fill('vb', va['GB'])
            vb2.attr_fill('vc', va['GC'])
            out = []
            for slot, ib in ent[2]:
                bt = gpu.types.GPUBatch(type='TRIS', buf=ent[1], elem=ib)
                bt.vertbuf_add(vb2)
                out.append((slot, bt))
            va['batches'] = out
            va['vb_geo'] = geo
            va['vb2'] = vb2
            if di not in getattr(self, 'inst_base', {}):
                va['GA'] = va['GB'] = va['GC'] = None   # VBO'ya yüklendi: CPU kopyası gereksiz
        return va['batches']

    def compile_materials(self, snap):
        """Her benzersiz malzemeyi GLSL'e derle; parametre UBO'larını tazele"""
        done = {}
        for key, geo, M, mats, fl in snap.draws:
            for m in mats:
                mid = id(m)
                if mid in done:
                    continue
                done[mid] = True
                m['_glsl'] = None
                out = m.get('_out')
                if out is None or m['kind'] == 'volume' or not getattr(self.st, 'use_glsl', True):
                    continue
                try:
                    res = NG.compile_material(m.get('_mat'), out)
                except Exception as e:
                    print('AKIŞ: düğüm çevirisi başarısız (%s): %s' % (m.get('_mat').name if m.get('_mat') else '?', e))
                    res = None
                if res is None:
                    continue
                sh, np_ = material_shader(res)
                if sh is None:
                    continue
                buf = NG.param_buffer(res['params'], np_)
                ubo = gpu.types.GPUUniformBuf(gpu.types.Buffer('FLOAT', buf.size, buf.ravel().tolist()))
                m['_glsl'] = dict(sh=sh, ubo=ubo, images=res['images'], attrs=res['attrs'],
                                  vox=vox_shader(res) if getattr(self.st, 'vox_full', False) else None)

    # ---------------------------------------------------------- saç / kürk
    def prepare_hair(self, depsgraph, st):
        t = time.time()
        try:
            self.hair = HAIR.collect(depsgraph, not st.viewport, scene_data.parse_material)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.hair = []
        self.hair_tex = HAIR.pack(self.hair) if self.hair else None
        # baskın ışık (saç yaygın terimi için): en güçlü güneş, yoksa en güçlü yerel ışık
        self.hair_light = (0.0, 0.0, 1.0, -1.0)
        best = None
        for l in getattr(self.snap, 'lights', []):
            if l.get('virtual'):
                continue
            pw = float(max(l['col'])) * (100.0 if l['type'] == 'SUN' else 1.0)
            if best is None or pw > best[0]:
                best = (pw, l)
        if best is not None:
            l = best[1]
            if l['type'] == 'SUN':
                d = -Vector(l['dir']).normalized()
                self.hair_light = (d.x, d.y, d.z, 0.0)
            else:
                self.hair_light = (l['pos'][0], l['pos'][1], l['pos'][2], 1.0)
        hcache = self.__dict__.setdefault('_hair_glsl', {})
        for hs in self.hair:
            m = hs['mat']
            hs['glsl'] = None
            mk = (hs['key'], m['_mat'].name if m.get('_mat') else None)
            if not st.viewport and mk in hcache:
                # fark hesabı: derlenmiş saç shader'ı yeniden kullanılır; dokular adla bu karenin verisinden çözülür
                c_ = hcache[mk]
                hs['glsl'] = dict(sh=c_['sh'], ubo=c_['ubo'], images=[bpy.data.images.get(nm) for nm in c_['image_names']])
                continue
            out = m.get('_out')
            if out is None or not getattr(st, 'use_glsl', True):
                continue
            try:
                res = NG.compile_material(m.get('_mat'), out, hair=True)
            except Exception as e:
                res = None
            if res is None:
                continue
            sh = hair_material_shader(res)
            if sh is None:
                continue
            np_ = ((res['nparams'] + 7) // 8) * 8
            buf = NG.param_buffer(res['params'], np_)
            ubo = gpu.types.GPUUniformBuf(gpu.types.Buffer('FLOAT', buf.size, buf.ravel().tolist()))
            hs['glsl'] = dict(sh=sh, ubo=ubo, images=res['images'])
            hcache[mk] = dict(sh=sh, ubo=ubo, image_names=[im.name if im is not None else None for im in res['images']])
        if _os_env('AKIS_GDBG'):
            for hs in self.hair:
                m = hs['mat']
                print('HAIRSYS', hs['key'], 'P', hs['P'], 'n', hs['count'], 'mode', hs['mode'], 'glsl', bool(hs['glsl']), 'out', m.get('_out') is not None,
                      'kind', m.get('kind'), 'base', [round(x, 2) for x in m['base']], 'curve', hs.get('clump_curve'), 'len', float(np.median(hs['length'])))
        self.stats['hair'] = time.time() - t
        self.stats['hair_strands'] = sum(h['count'] for h in self.hair)
        if self.hair:
            print('AKIŞ: saç %d sistem, %d kılavuz -> %d şerit (%.2fs)' % (
                len(self.hair), sum(h['P'] for h in self.hair), self.stats['hair_strands'], self.stats['hair']))

    def _hair_set(self, sh, hs, mult, eye, finv, shadow_pass=False):
        o = hs['off']
        _suf(sh, 'hA', (float(hs['P']), float(hs['K']), float(hs['nch']), float(hs['mode'])))
        _suf(sh, 'hB', (float(o[0]), float(o[1]), float(o[2]), 0.0))
        _suf(sh, 'hC', (hs['root'], hs['tip'], hs['shape'], float(mult)))
        cc = hs.get('clump_curve')
        _suf(sh, 'hD', (hs['child_radius'], hs['child_length'], 2.0 if cc else hs['clump'], hs['clump_shape']))
        cc = cc or [0.0] * 8
        _suf(sh, 'hH', tuple(cc[:4]))
        _suf(sh, 'hI', tuple(cc[4:]))
        _suf(sh, 'hE', (hs['rough'], hs['rough_size'], hs['rough_end'], hs['rough_end_shape']))
        _suf(sh, 'hF', (float(hs['kink']), hs['kink_amp'], hs['kink_freq'], float(finv)))
        _suf(sh, 'hG', eye)
        _suf(sh, 'hK', (hs.get('parting', 0.0), hs.get('parting_min', 0.0), hs.get('parting_max', 0.0), hs.get('rough2', 0.0)))
        _suf(sh, 'hL', (hs.get('rough2_size', 1.0), hs.get('rough2_thres', 0.0), hs.get('kink_flat', 0.0), hs.get('kink_amp_clump', 0.0)))
        _suf(sh, 'hM', (*hs.get('kink_axis', (0.0, 0.0, 1.0)), hs.get('kink_axis_random', 0.0)))
        _suf(sh, 'hN', (hs.get('kink_shape', 0.0), hs.get('kink_amp_random', 0.0), float(hs.get('extra', 0)), 0.0))
        sl = hs.get('slots', [])
        _suf(sh, 'hP', (hs.get('randlen', 0.0), hs.get('clen', 1.0), hs.get('clen_thres', 0.0), float(len(sl))))
        for k in range(2):
            d = sl[k] if k < len(sl) else None
            _suf(sh, 'hS%da' % k, (d['dens'], d['length'], d['kfreq'], float(d['blend'])) if d else (0.0, 0.0, 0.0, 1.0))
            _suf(sh, 'hS%db' % k, (d['kamp'], d['clump'], d['rough'], d['default']) if d else (0.0, 0.0, 0.0, 1.0))
        _suf(sh, 'hO', (self.HAIR_ALPHA_MAX if not shadow_pass else 1.0, 0.0, 0.0, 0.0))
        so = hs.get('surf_off', (0, 0))
        _suf(sh, 'hQ', (float(so[0]), float(so[1]), 0.0, 0.0))
        _suf(sh, 'hGM', Matrix(hs['genm'].tolist()) if hs.get('genm') is not None else Matrix.Identity(4))
        ms = hs.get('masks', [])
        _sus(sh, 'hMap0', ms[0] if len(ms) > 0 else self.white)
        _sus(sh, 'hMap1', ms[1] if len(ms) > 1 else self.white)
        _suf(sh, 'hJ', getattr(self, 'hair_light', (0.0, 0.0, 1.0, -1.0)))
        _sus(sh, 'hairTex', self.hair_tex)
        self.bind_inst(sh)

    HAIR_SHADOW_DENSITY = 0.35
    HAIR_ALPHA_MAX = 0.8

    def draw_hair(self, VP, eye, cam, focal, shadow=False, lightVP=None):
        """Saç şeritlerini çiz (G-buffer veya gölge). Dönüş: çizilen şerit sayısı"""
        hl = getattr(self, 'hair', None)
        if not hl or self.hair_tex is None:
            return 0
        boxes = np.array([[h['box'][0], h['box'][1]] for h in hl], np.float32)
        vis = frustum_mask(boxes, VP)
        gpu.state.face_culling_set('NONE')
        finv = 1.0 / max(focal, 1.0)
        drawn = 0
        for i, hs in enumerate(hl):
            if not vis[i] or not hs['fl'][1 if shadow else 0]:
                continue
            n, mult = HAIR.lod(hs, cam, focal)
            if not shadow:
                # yarı saydam teller: sayı 1/a_maks kadar artar, toplam kaplama korunur
                n = min(hs['count'], int(math.ceil(n / self.HAIR_ALPHA_MAX)))
                mult = hs['count'] / max(n, 1)
            if shadow:
                # olasılıksal opaklık: şeritlerin yalnızca bir kısmı (kalınlık telafisi olmadan) gölgeye yazılır;
                # yumuşak gölge filtresi bunu kısmi geçirgenliğe çevirir (ince kat yarı saydam, yoğun kütle gölgeli)
                n = max(1, int(n * self.HAIR_SHADOW_DENSITY))
            gl = hs.get('glsl') if not shadow else None
            sh = self.S['hshadow'] if shadow else (gl['sh'] if gl else self.S['hgbuf'])
            sh.bind()
            self.bind_ubo(sh)
            self._hair_set(sh, hs, mult, eye, finv, shadow)
            _suf(sh, 'model', Matrix(hs['matrix'].tolist()))
            if shadow:
                _suf(sh, 'lightVP', lightVP)
            else:
                m = hs['mat']
                _suf(sh, 'mode', 0.0)
                _suf(sh, 'mBase', m['base'])
                _suf(sh, 'mPar', (m['rough'], m['metal'], 0.0, m['ior']))
                _suf(sh, 'mEmit', (*m['emit'], 0.0))
                if gl:
                    _sub(sh, 'mp', gl['ubo'])
                    for ki, img in enumerate(gl['images']):
                        _sus(sh, 'mtex%d' % ki, self.image_tex(img))
            Kd = hs['K'] + hs.get('extra', 0)
            batch = HAIR.strip_batch(Kd)[0]
            per = max(1, self.DRAW_TRIS // (2 * Kd))
            for s0 in range(0, n, per):
                o = hs['off']
                _suf(sh, 'hB', (float(o[0]), float(o[1]), float(o[2]), float(s0)))
                batch.draw_instanced(sh, instance_start=0, instance_count=min(per, n - s0))
            drawn += n
        return drawn

    def make_virtual_lights(self, snap, st):
        """Güçlü yayıcı mesh'leri gölge haritalı sanal nokta ışıklara çevirir (Cycles yayıcıları ışık gibi örnekler).
        Bu nesnelerin voksel emisyonu sıfırlanır: ışıkları dolaylı aydınlatmaya gölge testli enjeksiyonla girer."""
        self.virt_draws = set()
        if not getattr(st, 'emit_lights', True):
            return
        cache = getattr(self, '_area_cache', {})
        newc = {}
        cands = []
        for di, (key, geo, M, mats, fl) in enumerate(snap.draws):
            if not (fl[1] or fl[2]) or di in getattr(snap, 'inst', {}):
                continue
            em = [(slot, s, c, mats[min(slot, len(mats) - 1)]) for slot, s, c in geo.ranges]
            em = [e for e in em if e[3]['kind'] == 'opaque' and max(e[3]['emit']) > 0.05]
            if not em:
                continue
            ck = (id(geo), M.tobytes())
            areas = cache.get(ck)
            if areas is None:
                areas = {}
                for slot, s, c, m in em:
                    T = geo.pos[geo.tris[s:s + c]].reshape(-1, 3, 3) @ M[:3, :3].T
                    areas[slot] = float(0.5 * np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1).sum())
            newc[ck] = areas
            col = np.zeros(3)
            area = 0.0
            for slot, s, c, m in em:
                a = areas.get(slot, 0.0)
                col += np.array(m['emit']) * a
                area += a
            if area <= 0:
                continue
            # Lambert yayıcı: akı = pi * L * A; eşdeğer nokta ışık şiddeti I = akı / (4 pi) = L*A/4
            I = col / 4.0
            lo, hi = snap.boxes[di]
            cands.append((float(I.max()), di, I, (lo + hi) * 0.5, area))
        self._area_cache = newc
        cands.sort(key=lambda x: -x[0])
        if not cands:
            return
        strongest = max([l['power'] for l in snap.lights] + [cands[0][0]])
        for pw, di, I, ctr, area in cands[:6]:
            if pw < max(0.5, 0.02 * strongest):
                break
            snap.lights.append(dict(type='POINT', pos=Vector(ctr.tolist()), dir=Vector((0, 0, -1)), radius=float(np.sqrt(area / (4 * np.pi))),
                                    cos_outer=-1.0, blend=0.0, shadow=True, spec=1.0, matrix=Matrix.Translation(ctr.tolist()),
                                    angle=0.0, spot_size=math.pi, smooth=0.0, gi=1.0, diffuse=1.0, col=Vector(I.tolist()),
                                    power=pw, exclude=di, virtual=True))
            self.virt_draws.add(di)

    def compute_vattr(self, snap):
        """çizim başına köşe malzeme dizileri (geometriye bağlı olmayanlar önbellekten)"""
        old = getattr(self, 'vat_cache', {})
        new = {}
        self.vat = []
        for di, (key, geo, M, mats, fl) in enumerate(snap.draws):
            _tr('vattr %d %s' % (di, key))
            dep = any(m.get('geodep') for m in mats)
            # imza: geometri kimliği + malzemenin sayısal değerleri (Blender işaretçileri ve derlenmiş nesneler hariç)
            sig = (id(geo), tuple(repr(sorted((k, v) for k, v in m.items()
                                               if not k.startswith('_') and k not in ('attr_names', 'tex', 'vol'))) for m in mats))
            if dep:
                sig = sig + (M.tobytes(),)
            ck = (key, di)
            e = old.pop(ck, None)   # önceki karenin girdisi: yenisi kurulurken bırakılır (bellek ikiye katlanmasın)
            gsig = tuple((m.get('_glsl') or {}).get('sh') is not None for m in mats)
            sig = sig + (gsig,)
            if e is None or e['sig'] != sig:
                og, vsz, dm = self.grid
                gb = (og - vsz * 2, og + vsz * (np.array(dm) + 2))
                _tr('  vma start geodep=%s n=%d indexed=%s' % (dep, len(geo.pos), geo.indexed))
                A, B, C = scene_data.vertex_material_arrays(geo, M, mats, bounds=gb,
                                                            skip_compiled=getattr(self.st, 'gpu_voxel', True))
                _tr('  vma done')
                GA, GB, GC = A, B, C
                if any(gsig):
                    GA, GB, GC = A.copy(), B.copy(), C.copy()
                    lo, hi = geo.bbox
                    for slot, start, count in geo.vranges:
                        m = mats[min(slot, len(mats) - 1)]
                        gl = m.get('_glsl')
                        if not gl:
                            continue
                        sl = slice(start, start + count)
                        vid = geo.vidx[sl]
                        GA[sl, :3] = (geo.vco[vid] - lo) / np.maximum(hi - lo, 1e-6)
                        GA[sl, 3] = 0.0
                        GB[sl] = 0.0
                        GC[sl, 2:4] = 0.0
                        for nm, nc, off in gl['attrs']:
                            ats = geo.attrs or {}
                            ac = ats.get('@' + nm)          # köşe alanlı (UV haritası): çıktı köşesi başına
                            a = ats.get(nm)
                            if ac is not None and not geo.indexed:
                                v = ac[sl]
                            elif a is not None:
                                v = a[vid]
                            else:
                                v = np.full((count, nc), 0.25, np.float32)
                            if v.ndim == 1:
                                v = v[:, None]
                            v = v[:, :nc] if v.shape[1] >= nc else np.repeat(v[:, :1], nc, 1)
                            for j in range(nc):
                                o = off + j
                                if o < 4:
                                    GB[sl, o] = v[:, j]
                                else:
                                    GC[sl, 2 + (o - 4)] = v[:, j]   # 5. ve 6. kanal: vC.zw
                        GC[sl, 1] = (hash(key) % 1000) / 1000.0
                if getattr(self.st, 'gpu_voxel', True) and not getattr(self, '_keep_cpu_vattr', False):
                    A = B = C = None   # CPU vokselleyici kullanılmıyor: yalnız GPU'ya gidecek kopya tutulur
                e = dict(sig=sig, A=A, B=B, C=C, GA=GA, GB=GB, GC=GC, batches=None, vb_geo=None)
            new[ck] = e
            self.vat.append(e)
        old.clear()
        self.vat_cache = new

    def upload_instances(self, snap):
        """Tüm örnek gruplarının model matrislerini tek bir RGBA32F dokuya yazar"""
        inst = getattr(snap, 'inst', {})
        isig = tuple((di, id(Ms)) for di, Ms in inst.items())
        if inst and isig == getattr(self, '_inst_sig', None) and getattr(self, 'inst_info', None):
            # fark hesabı: gruplar önceki karedekiyle aynı nesne -> doku ve kırpma bilgisi yeniden kurulmaz
            self.cur_plan = self.make_plan(None, None, 1.0, min_lv=0, max_lv=0)
            return
        self._inst_sig = isig
        self.inst_base = {}
        self.inst_info = {}
        self.cur_plan = None
        if not inst:
            self.inst_tex = self.white
            return
        parts = []
        base = 0
        for di, Ms in inst.items():
            self.inst_base[di] = (base, len(Ms))
            parts.append(np.transpose(Ms, (0, 2, 1)).reshape(-1, 4))  # her örnek: 4 sütun
            base += len(Ms)
        data = np.concatenate(parts).astype(np.float32)
        n = len(data)
        hgt = (n + 4095) // 4096
        buf = np.zeros((hgt * 4096, 4), np.float32)
        buf[:n] = data
        t = gpu.types.GPUTexture((4096, hgt), format='RGBA32F', data=gpu.types.Buffer('FLOAT', buf.size, buf.ravel()))
        t.filter_mode(False)
        self.inst_tex = t
        self.stats['instances'] = base
        # kırpma/LOD için örnek başına dünya merkezi ve yarıçapı
        self.inst_info = {}
        for di, Ms in inst.items():
            lo, hi = self.snap.draws[di][1].bbox
            lo = np.asarray(lo, np.float32); hi = np.asarray(hi, np.float32)
            c = (lo + hi) * 0.5
            r = float(np.linalg.norm(hi - lo) * 0.5)
            R = Ms[:, :3, :3]
            wc = np.einsum('nij,j->ni', R, c) + Ms[:, :3, 3]
            sc = np.sqrt((R * R).sum(axis=1)).max(axis=1)
            self.inst_info[di] = (self.inst_base[di][0], wc.astype(np.float32), (r * sc).astype(np.float32))
        self.cur_plan = self.make_plan(None, None, 1.0, min_lv=0, max_lv=0)
        live = {id(self.snap.draws[di][1]) for di in inst}
        lc = self.__dict__.get('lod_cache', {})
        for k in [k for k in lc if k[1] not in live]:
            del lc[k]
        if _os_env('AKIS_GDBG'):
            tot = 0
            for di, Ms in inst.items():
                nt = len(snap.draws[di][1].tris) // 3
                tot += nt * len(Ms)
                print('INSTG', snap.draws[di][0], len(Ms), 'x', nt, '=', nt * len(Ms))
            print('INST TOTAL tris', tot)

    def bind_inst(self, sh):
        _sus(sh, 'instTex', getattr(self, 'inst_tex', self.white))
        pl = getattr(self, 'cur_plan', None)
        _sus(sh, 'instIdx', pl['tex'] if pl else self.white)

    # ---------------------------------------------------------- örnek kırpma + LOD
    LOD_PX = (256.0, 64.0, 16.0)      # ekrandaki çap (piksel) eşikleri: L0 | L1 | L2 | L3
    LOD_CELLS = (0, 40, 14, 5)        # kümeleme ızgarası (en uzun kenar boyunca hücre)
    DRAW_TRIS = 8_000_000             # tek çizim çağrısındaki üst sınır (sürücü zaman aşımına karşı)

    def make_plan(self, VP, cam, focal, min_lv=0, max_lv=3, min_px=0.0, bounds=None):
        """Bir geçiş için görünür örneklerin indeks listesi: frustum kırpma + ekran boyutuna göre LOD.
        Dönüş: dict(tex=R32F indeks dokusu, ent={di: [(seviye, liste_ofseti, adet)]}, n=toplam)"""
        info = getattr(self, 'inst_info', {})
        planes = None
        if VP is not None:
            V = np.asarray(VP, np.float64)
            planes = [V[3] + V[0], V[3] - V[0], V[3] + V[1], V[3] - V[1], V[3] + V[2], V[3] - V[2]]
            planes = [(pl[:3] / max(np.linalg.norm(pl[:3]), 1e-12), pl[3] / max(np.linalg.norm(pl[:3]), 1e-12)) for pl in planes]
        parts, ent, off = [], {}, 0
        for di, (gbase, wc, rad) in info.items():
            vis = np.ones(len(wc), bool)
            if planes is not None:
                for nrm, d0 in planes:
                    vis &= (wc @ nrm.astype(np.float32) + np.float32(d0)) >= -rad
            if bounds is not None:
                vis &= np.all(wc + rad[:, None] >= bounds[0], axis=1) & np.all(wc - rad[:, None] <= bounds[1], axis=1)
            if cam is not None:
                dist = np.maximum(np.linalg.norm(wc - np.asarray(cam, np.float32), axis=1), 1e-3)
                px = 2.0 * rad * focal / dist
                if min_px > 0:
                    vis &= px >= min_px
                t0, t1, t2 = self.LOD_PX
                lv = np.where(px > t0, 0, np.where(px > t1, 1, np.where(px > t2, 2, 3)))
            else:
                lv = np.full(len(wc), 3)
            lv = np.clip(lv, min_lv, max_lv)
            idx = np.nonzero(vis)[0]
            if not len(idx):
                ent[di] = []
                continue
            lvv = lv[idx]
            order = np.argsort(lvv, kind='stable')
            idx, lvv = idx[order], lvv[order]
            lst = []
            for L in range(4):
                cnt = int((lvv == L).sum())
                if cnt:
                    lst.append((L, off, cnt))
                    off += cnt
            parts.append((idx + gbase).astype(np.float32))
            ent[di] = lst
        n = off
        hgt = max(1, (n + 4095) // 4096)
        buf = np.zeros(hgt * 4096, np.float32)
        if parts:
            buf[:n] = np.concatenate(parts)
        t = gpu.types.GPUTexture((4096, hgt), format='R32F', data=gpu.types.Buffer('FLOAT', buf.size, buf))
        t.filter_mode(False)
        return dict(tex=t, ent=ent, n=n)

    def set_plan(self, plan):
        self.cur_plan = plan

    def lod_batches(self, di, level):
        """Köşe kümeleme ile sadeleştirilmiş batch listesi (temel batch sırasıyla hizalı; boş dilim -> None)"""
        key, geo, M, mats, fl = self.snap.draws[di]
        va = self.vat[di]
        ck = (key, id(geo), level, id(va.get('GA')))
        cache = self.__dict__.setdefault('lod_cache', {})
        ent = cache.get(ck)
        if ent is not None:
            return ent
        P = np.asarray(geo.pos, np.float32).reshape(-1, 3)
        Nn = np.asarray(geo.nor, np.float32).reshape(-1, 3)
        UV = np.asarray(geo.uv, np.float32).reshape(-1, 2)
        lo, hi = geo.bbox
        lo = np.asarray(lo, np.float32)
        ext = float(max(np.max(np.asarray(hi, np.float32) - lo), 1e-6))
        cells = self.LOD_CELLS[level]
        cs = ext / cells
        q = np.floor((P - lo) / cs).astype(np.int64)
        K = cells + 3
        kk = (q[:, 0] * K + q[:, 1]) * K + q[:, 2]
        _, first, inv = np.unique(kk, return_index=True, return_inverse=True)
        inv = inv.ravel()
        cnt = np.bincount(inv).astype(np.float32)
        nP = np.stack([np.bincount(inv, P[:, i]) for i in range(3)], 1).astype(np.float32) / cnt[:, None]
        sN = np.stack([np.bincount(inv, Nn[:, i]) for i in range(3)], 1).astype(np.float32)
        ln = np.linalg.norm(sN, axis=1, keepdims=True)
        nN = np.where(ln > 0.2 * cnt[:, None], sN / np.maximum(ln, 1e-12), Nn[first])
        fmt = gpu.types.GPUVertFormat()
        fmt.attr_add(id='pos', comp_type='F32', len=3, fetch_mode='FLOAT')
        fmt.attr_add(id='nor', comp_type='F32', len=3, fetch_mode='FLOAT')
        fmt.attr_add(id='uv', comp_type='F32', len=2, fetch_mode='FLOAT')
        vb = gpu.types.GPUVertBuf(fmt, len(nP))
        vb.attr_fill('pos', nP)
        vb.attr_fill('nor', np.ascontiguousarray(nN, np.float32))
        vb.attr_fill('uv', np.ascontiguousarray(UV[first]))
        fmt2 = gpu.types.GPUVertFormat()
        for nm in ('va', 'vb', 'vc'):
            fmt2.attr_add(id=nm, comp_type='F32', len=4, fetch_mode='FLOAT')
        vb2 = gpu.types.GPUVertBuf(fmt2, len(nP))
        vb2.attr_fill('va', np.ascontiguousarray(va['GA'][first], np.float32))
        vb2.attr_fill('vb', np.ascontiguousarray(va['GB'][first], np.float32))
        vb2.attr_fill('vc', np.ascontiguousarray(va['GC'][first], np.float32))
        out = []
        for slot, start, count in geo.ranges:
            T = inv[np.asarray(geo.tris[start:start + count]).reshape(-1, 3)]
            T = T[(T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 0] != T[:, 2])]
            if len(T):
                _, ui = np.unique(np.sort(T, axis=1), axis=0, return_index=True)
                T = T[np.sort(ui)]
            if not len(T):
                out.append(None)
                continue
            bt = gpu.types.GPUBatch(type='TRIS', buf=vb, elem=gpu.types.GPUIndexBuf(type='TRIS', seq=T.astype(np.int32)))
            bt.vertbuf_add(vb2)
            out.append((bt, len(T)))
        ent = (vb, vb2, out)
        cache[ck] = ent
        return ent

    def draw_di(self, sh, di, batch):
        """Bir çizim kaydını çiz: örnek grubuysa geçiş planına göre (kırpılmış, LOD'lu, parçalı) örnekli çizim"""
        if di not in getattr(self, 'inst_base', {}):
            batch.draw(sh)
            return
        pl = getattr(self, 'cur_plan', None)
        lst = pl['ent'].get(di, []) if pl else []
        if not lst:
            return
        base = self.batches(di)
        j = next((k for k, (_, b) in enumerate(base) if b is batch), 0)
        key, geo, M, mats, fl = self.snap.draws[di]
        nt0 = max(1, geo.ranges[j][2] // 3) if j < len(geo.ranges) else 1
        for L, off, cnt in lst:
            if L == 0:
                b, nt = batch, nt0
            else:
                e = self.lod_batches(di, L)[2]
                if j >= len(e) or e[j] is None:
                    continue
                b, nt = e[j]
            chunk = max(1, self.DRAW_TRIS // max(nt, 1))
            for s0 in range(0, cnt, chunk):
                m = Matrix.Identity(4)
                m[0][3] = float(off + s0)
                m[3][3] = -1.0
                _suf(sh, 'model', m)
                b.draw_instanced(sh, instance_start=0, instance_count=min(chunk, cnt - s0))

    def gpu_sync(self):
        """GPU kuyruğunu boşalt (1 piksel okuma): örnek başına ağır iş birikince sürücü kuyruğu sessizce düşürebiliyor"""
        s = getattr(self, 'screen', None)
        if not s or s.get('accum') is None:
            return
        fb = s.get('sync_fb')
        if fb is None or s.get('sync_src') is not s['accum']:
            fb = gpu.types.GPUFrameBuffer(color_slots=(s['accum'],))
            s['sync_fb'] = fb
            s['sync_src'] = s['accum']
        with fb.bind():
            fb.read_color(0, 0, 1, 1, 4, 0, 'FLOAT')

    def bind_ubo(self, sh):
        sh.uniform_block('ak', self.ubo.buf)

    def dispatch3(self, sh, dims):
        gpu.compute.dispatch(sh, groups(dims[0], 4), groups(dims[1], 4), groups(dims[2], 4))

    def dispatch2(self, sh, w, h):
        gpu.compute.dispatch(sh, groups(w, 8), groups(h, 8), 1)

    # ---------------------------------------------------------- sahne hazırlığı
    def prepare(self, depsgraph, st, focus, dirty_keys=None, forward=None, focus_point=None, warm=False):
        t0 = time.time()
        scene = depsgraph.scene
        self.scene_world = scene.world
        self.prep_id = getattr(self, 'prep_id', 0) + 1
        import os as _os
        if _os.environ.get('AKIS_PROF'):
            import cProfile, pstats, io as _io
            _pr = cProfile.Profile(); _pr.enable()
            snap = scene_data.collect(depsgraph, self.geo_cache, dirty_keys)
            _pr.disable(); _s = _io.StringIO(); pstats.Stats(_pr, stream=_s).sort_stats('tottime').print_stats(12); print(_s.getvalue()[:3500])
        else:
            _tr('> collect')
            snap = scene_data.collect(depsgraph, self.geo_cache, dirty_keys)
            _tr('< collect')
            if _os_env('AKIS_TRACE'):
                tot = {}
                seen = set()
                for k_, g_ in self.geo_cache.items():
                    if g_ is None or id(g_) in seen or not hasattr(g_, '__slots__'):
                        continue
                    seen.add(id(g_))
                    for nm in g_.__slots__:
                        v_ = getattr(g_, nm, None)
                        if isinstance(v_, np.ndarray):
                            tot[nm] = tot.get(nm, 0) + v_.nbytes
                        elif isinstance(v_, dict):
                            for v2 in v_.values():
                                if isinstance(v2, np.ndarray):
                                    tot['attrs'] = tot.get('attrs', 0) + v2.nbytes
                ib = sum(v_.nbytes for v_ in getattr(snap, 'inst', {}).values())
                _tr('geo MB %s inst %dMB geos %d' % ({k: v // 2**20 for k, v in sorted(tot.items(), key=lambda x: -x[1])}, ib // 2**20, len(seen)))
        self.snap = snap
        if getattr(self, '_tex_bud', None) != (st.tex_budget, getattr(st, 'tex_res', 0)):
            self._tex_bud = (st.tex_budget, getattr(st, 'tex_res', 0))
            self._tex_lim = None
            self.img_cache = {}
        self.st = st
        self.cam_est = np.array(focus, np.float32)
        self.focal_est = float(getattr(st, 'tex_res', 0) or 1000)
        tv = time.time()
        self.stats['collect'] = tv - t0
        # --- ızgara yerleşimi
        rng = st.gi_range
        f = np.array(focus, np.float64)
        if focus_point is not None:
            f = np.array(focus_point, np.float64)
        elif forward is not None:
            f = f + np.array(forward, np.float64) * rng * 0.35
        q = rng / 8.0
        f = np.round(f / q) * q
        bmin, bmax = snap.bounds_min.astype(np.float64), snap.bounds_max.astype(np.float64)
        lo, hi = bmin.copy(), bmax.copy()
        for ax in range(3):
            if bmax[ax] - bmin[ax] > rng:
                # sahne bu eksende ızgaradan büyük: kameranın baktığı bölgeye kaydır
                l0 = min(max(f[ax] - rng * 0.5, bmin[ax]), bmax[ax] - rng)
                lo[ax], hi[ax] = l0, l0 + rng
        ext = np.maximum(hi - lo, 1e-2)
        pad = ext.max() * 0.04
        lo -= pad
        hi += pad
        ext = hi - lo
        N = st.gi_res
        vs = float(ext.max() / N)
        dims = [int(max(16, math.ceil(e / vs / 16.0) * 16)) for e in ext]
        ctr = (lo + hi) * 0.5
        origin = ctr - np.array(dims) * vs * 0.5
        self.grid = (origin.astype(np.float32), vs, tuple(dims))
        _tr('> self.compile_materials')
        self.compile_materials(snap)
        _gpu_probe('self.compile_materials')
        _tr('> self.compute_vattr')
        self.compute_vattr(snap)
        _gpu_probe('self.compute_vattr')
        _tr('> self.upload_instances')
        self.upload_instances(snap)
        _gpu_probe('self.upload_instances')
        _tr('> self.prepare_hair')
        self.prepare_hair(depsgraph, st)
        _tr('> self.make_virtual_lights')
        self.make_virtual_lights(snap, st)
        _gpu_probe('self.make_virtual_lights')
        self.stats['vattr'] = time.time() - tv

        # --- vokselleme (önbellekli)
        sig = (tuple((k, id(g), M.tobytes(), id(v['A'])) for (k, g, M, mats, fl), v in zip(snap.draws, self.vat)),
               tuple(sorted(str(m) for k, g, M, mats, fl in snap.draws for m in mats)),
               origin.tobytes(), vs, tuple(dims), st.liquid_absorb)
        _gpu_probe('start')
        self.alloc_gi(dims)
        if getattr(st, 'gpu_voxel', True) and self.gpu_voxelize(snap):
            self.vox_sig = None
        elif sig != self.vox_sig:
            if any(v.get('A') is None for v in self.vat):
                # CPU yedeği: köşe malzeme dizileri bellekte tutulmuyordu, yeniden hesapla
                self._keep_cpu_vattr = True
                self.vat_cache = {}
                self.compute_vattr(snap)
            A, Nn, E, Lq, nocc = voxelize(snap.draws, origin, vs, dims, st.liquid_absorb, [v for v in self.vat], getattr(snap, 'inst', None))
            self.vox = dict(alb=tex3d(dims, data=A), nor=tex3d(dims, data=Nn), emi=tex3d(dims, data=E),
                            liq=tex3d(dims, data=Lq), has_liquid=bool(Lq[..., 0].any()))
            self.vox_sig = sig
            self.stats['voxels'] = nocc
        _gpu_probe('voxelize')
        _gpu_finish()
        t1 = time.time()
        self.alloc_gi(dims)
        _tr('> self.setup_lights')
        self.setup_lights(snap, st)
        _gpu_probe('self.setup_lights')
        _tr('> self.setup_static_ubo')
        self.setup_static_ubo(snap, st)
        _gpu_probe('self.setup_static_ubo')
        _tr('> self.render_shadows')
        self.render_shadows(snap)
        _gpu_probe('self.render_shadows')
        _gpu_finish()
        _tr('> self.build_gi')
        self.build_gi(st, warm=warm)
        _gpu_probe('self.build_gi')
        _gpu_finish()
        self.stats['prepare'] = time.time() - t0
        self.stats['voxelize'] = t1 - t0

    def gpu_voxelize(self, snap):
        """Sahneyi üç eksenden ışık ızgarasına raster'lar; atomik toplama + çözümleme"""
        origin, vs, dims = self.grid
        basic = vox_shader(None)
        if basic is None:
            return False
        if getattr(self, '_vacc_dims', None) != tuple(dims):
            self._vacc = [gpu.types.GPUTexture(tuple(dims), format='R32UI') for _ in VOX_IMAGES]
            for t in self._vacc:
                t.filter_mode(False)
            self.vox = dict(alb=tex3d(dims), nor=tex3d(dims), emi=tex3d(dims), liq=tex3d(dims), has_liquid=False)
            self._vacc_dims = tuple(dims)
            S = 2
            m = max(dims) * S
            self._vfb_tex = gpu.types.GPUTexture((m, m), format='R8')
            self._vfb = gpu.types.GPUFrameBuffer(color_slots=(self._vfb_tex,))
        for t in self._vacc:
            t.clear(format='UINT', value=(0,))
        u = self.ubo
        u.set('gOrigin', (*origin, vs)); u.set('gDim', (*dims, 5)); u.upload()
        S = 2
        has_liq = False
        axes = [(1, 2), (2, 0), (0, 1)]  # her eksen için (u, v) boyutları
        gmin = origin; gmax = origin + vs * np.array(dims, np.float32)
        B = snap.boxes
        vmask = (np.all(B[:, 1] >= gmin, axis=1) & np.all(B[:, 0] <= gmax, axis=1)) if len(B) else np.zeros(0, bool)
        if self.inst_info:
            # vokselleme: ızgaraya kırp, en kaba LOD (voksel zaten örnekten büyük)
            self.set_plan(self.make_plan(None, None, 1.0, min_lv=3, bounds=(gmin, gmax)))
        with self._vfb.bind():
            gpu.state.depth_test_set('NONE')
            gpu.state.depth_mask_set(False)
            gpu.state.face_culling_set('NONE')
            # not: renk maskesi kapatılırsa sürücü fragment shader'ı hiç çalıştırmıyor (atomik yazımlar kaybolur)
            for ax in range(3):
                du, dv = dims[axes[ax][0]], dims[axes[ax][1]]
                self._vfb.viewport_set(0, 0, du * S, dv * S)
                cur = None
                for di, (key, geo, M, mats, fl) in enumerate(snap.draws):
                    if not (fl[1] or fl[2]) or not vmask[di]:
                        continue
                    Mm = None
                    for slot, batch in self.batches(di):
                        m = mats[min(slot, len(mats) - 1)]
                        if m['kind'] not in ('opaque', 'liquid'):
                            continue
                        gl = m.get('_glsl')
                        virt = di in self.virt_draws
                        sh = basic if virt else ((gl.get('vox') if gl else None) or basic)
                        if sh is not cur:
                            sh.bind(); self.bind_ubo(sh); self.bind_inst(sh)
                            for k, nm in enumerate(VOX_IMAGES):
                                sh.image(nm, self._vacc[k])
                            _suf(sh, 'mode2', float(ax))
                            cur = sh
                            Mm = None
                        if Mm is None:
                            Mm = Matrix(M.tolist())
                        _suf(sh, 'model', Mm)
                        _suf(sh, 'mode', 1.0 if m['kind'] == 'liquid' else 0.0)
                        if sh is basic:
                            uni = bool(gl) or virt
                            _suf(sh, 'useUni', 1.0 if uni else 0.0)
                            if uni:
                                _suf(sh, 'mBase', m['base'])
                                _suf(sh, 'mPar', (m['rough'], m['metal'], m['trans'], m['ior']))
                                _suf(sh, 'mEmit', (0.0, 0.0, 0.0, 0.0) if virt else (*m['emit'], 0.0))
                        if gl and sh is not basic:
                            _sub(sh, 'mp', gl['ubo'])
                            for k, img in enumerate(gl['images']):
                                _sus(sh, 'mtex%d' % k, self.image_tex(img))
                        has_liq = has_liq or m['kind'] == 'liquid'
                        self.draw_di(sh, di, batch)

        # raster görüntü yazımlarını görünür kıl (dispatch sonrası bariyer)
        gpu.compute.dispatch(self.S['nop'], 1, 1, 1)
        sh = self.S['voxres']
        sh.bind(); self.bind_ubo(sh)
        for k, nm in enumerate(VOX_IMAGES):
            sh.uniform_sampler(nm, self._vacc[k])
        sh.image('albOut', self.vox['alb']); sh.image('norOut', self.vox['nor'])
        sh.image('emiOut', self.vox['emi']); sh.image('liqOut', self.vox['liq'])
        self.dispatch3(sh, dims)
        if has_liq:
            sh = self.S['liqfill']
            sh.bind(); self.bind_ubo(sh)
            sh.image('liqImg', self.vox['liq'])
            self.dispatch2(sh, dims[0], dims[1])
        self.vox['has_liquid'] = has_liq
        self.stats['voxels'] = -1
        import os as _o
        if _o.environ.get('AKIS_VDBG'):
            try:
                a = np.asarray(self._vacc[1].read())
                print('VDBG acc1 shape', a.shape, a.dtype, 'nonzero', int((a != 0).sum()), 'max', a.max())
                b = np.asarray(self.vox['alb'].read())
                print('VDBG alb occ', float(b[..., 3].sum()))
                l1 = np.asarray(self._vacc[7].read()); lq = np.asarray(self.vox['liq'].read())
                print('VDBG liq shell', int((l1 != 0).sum()), 'liq tex nonzero', int((lq[..., 0] > 0).sum()), 'has', has_liq)
            except Exception as e:
                print('VDBG err', e)
        return True

    def alloc_gi(self, dims):
        key = tuple(dims)
        if getattr(self, '_gi_dims', None) == key:
            return
        self._gi_dims = key
        half = tuple(max(1, d // 2) for d in dims)
        self.med = tex3d(dims)
        self.direct = tex3d((dims[0] * 2, dims[1], dims[2]), filt=False)  # [ön | arka]
        self.trans = [tex3d(half) for _ in range(4)]
        self.fogamb = tex3d(half)
        self.pyr = []
        for _ in range(2):
            lv = []
            d = list(dims)
            for i in range(5):
                lv.append(tex3d((d[0] * 6, d[1], d[2])))  # [+X | -X | +Y | -Y | +Z | -Z]
                d = [max(1, (x + 1) // 2) for x in d]
            self.pyr.append(lv)
        self.cur = 0
        self.half = half

    # ---------------------------------------------------------- ışıklar ve gölgeler
    def setup_lights(self, snap, st):
        lights = sorted(snap.lights, key=lambda l: -l['power'])[:16]
        self.lights = lights
        tiles_needed = 0
        for l in lights:
            if l['shadow']:
                n = 6 if l['type'] == 'POINT' else (2 if l['type'] == 'SUN' else 1)
                if tiles_needed + n <= G.MAX_SHADOW:
                    l['stile'] = tiles_needed
                    tiles_needed += n
                else:
                    l['stile'] = -1
            else:
                l['stile'] = -1
        self.n_tiles = tiles_needed
        res = st.shadow_res
        g = max(1, math.ceil(math.sqrt(max(tiles_needed, 1))))
        # karo boyutu: atlas / ızgara (en az 512 hedeflenir)
        atlas = res if g <= 2 else min(8192, res * g // 2)
        atlas = min(atlas, 8192)
        self.tile_grid = g
        self.atlas_res = atlas
        if getattr(self, '_atlas_key', None) != atlas:
            self.atlas = tex2d(atlas, atlas, 'R32F')
            self.atlas_depth = gpu.types.GPUTexture((atlas, atlas), format='DEPTH_COMPONENT32F')
            self.atlas_fb = gpu.types.GPUFrameBuffer(depth_slot=self.atlas_depth, color_slots=(self.atlas,))
            self._atlas_key = atlas
        # gölge matrisleri
        origin, vs, dims = self.grid
        gmin = Vector(origin.tolist())
        gmax = gmin + Vector(dims) * vs
        gctr = (gmin + gmax) * 0.5
        grad = (gmax - gmin).length * 0.5
        far_default = max(grad * 3.0, 20.0)
        self.shadow_mats = []
        has_medium = st.fog or snap.volumes or snap.world['fog'] > 0 or self.vox['has_liquid']
        fog_slot = 0
        for l in lights:
            l['fslot'] = -1
            if has_medium and fog_slot < 4:
                l['fslot'] = fog_slot
                fog_slot += 1
            if l['stile'] < 0:
                continue
            t = l['type']
            if t == 'POINT':
                for k, (d, up) in enumerate(CUBE_DIRS):
                    V = look_at(l['pos'], d, up)
                    P = perspective(math.radians(90.0), 0.02, far_default)
                    self.shadow_mats.append((l['stile'] + k, P @ V, 0.0, far_default, 0.5, l['radius'], l))
            elif t in {'SPOT', 'AREA'}:
                fov = min(l['spot_size'] + 0.05, math.radians(170))
                V = look_at(l['pos'], l['dir'], (0, 0, 1))
                P = perspective(fov, 0.02, far_default)
                self.shadow_mats.append((l['stile'], P @ V, 0.0, far_default, 0.5 / math.tan(fov * 0.5), l['radius'], l))
            elif t == 'SUN':
                for k, rr in enumerate((grad, grad * 5.0)):
                    eye = gctr - l['dir'] * rr * 2.0
                    V = look_at(eye, l['dir'], (0, 0, 1))
                    P = orthographic(rr, 0.0, rr * 4.0)
                    self.shadow_mats.append((l['stile'] + k, P @ V, 1.0, rr * 4.0, 1.0 / (2.0 * rr), l['radius'], l))
                l['blend'] = 2.0  # kademeli gölge işareti (güneşte spot karışımı kullanılmaz)
        self.has_medium = bool(has_medium)

    def render_shadows(self, snap):
        g = self.tile_grid
        T = self.atlas_res // g
        sh = self.S['shadow']
        with self.atlas_fb.bind():
            self.atlas_fb.clear(color=(1.0, 0, 0, 0), depth=1.0)
            if not self.shadow_mats:
                return
            gpu.state.depth_test_set('LESS_EQUAL')
            gpu.state.depth_mask_set(True)
            gpu.state.face_culling_set('NONE')
            sh.bind()
            self.bind_ubo(sh)
            self.bind_inst(sh)
            for (tile, VP, ortho, rng, upu, lsz, l) in self.shadow_mats:
                tx, ty = tile % g, tile // g
                self.atlas_fb.viewport_set(tx * T, ty * T, T, T)
                sh.uniform_float('lightVP', VP)
                if self.inst_info:
                    # gölge: döşeme frustumuna kırp, kameraya göre bir kademe kaba LOD, alt-piksel örnekleri at
                    self.set_plan(self.make_plan(VP, self.cam_est, self.focal_est, min_lv=1, min_px=0.75))
                    self.bind_inst(sh)
                smask = frustum_mask(snap.boxes, VP)
                for di, (key, geo, M, mats, fl) in enumerate(snap.draws):
                    if not fl[1] or not smask[di] or l.get('exclude') == di:
                        continue
                    sh.uniform_float('model', Matrix(M.tolist()))
                    for slot, batch in self.batches(di):
                        m = mats[min(slot, len(mats) - 1)]
                        if m['kind'] != 'opaque':
                            continue
                        self.draw_di(sh, di, batch)
                if getattr(self, 'hair', None):
                    if ortho:
                        dv = l['dir']
                        eye = (-dv[0], -dv[1], -dv[2], 0.0)
                    else:
                        lp = l['pos']
                        eye = (lp[0], lp[1], lp[2], 1.0)
                    if self.draw_hair(VP, eye, self.cam_est, self.focal_est, shadow=True, lightVP=VP):
                        sh.bind()
                        self.bind_ubo(sh)
                        self.bind_inst(sh)
                        sh.uniform_float('lightVP', VP)
            gpu.state.depth_test_set('NONE')
            gpu.state.depth_mask_set(False)

    # ---------------------------------------------------------- UBO
    def setup_static_ubo(self, snap, st):
        u = self.ubo
        origin, vs, dims = self.grid
        u.set('gOrigin', (*origin, vs))
        u.set('gDim', (*dims, 5))
        import os as _os
        u.set('gi', (st.gi_intensity, vs * max(dims) * 1.2, st.spec_intensity, float(_os.environ.get('AKIS_GIDBG', '0'))))
        w = snap.world
        self.env_tex = self.image_tex(w['env']) if w['env'] is not None else self.white
        envmode = 1.0 if w['env'] is not None else 0.0
        self.world_gl = None
        wres = None
        wo = scene_data._output_node(self.scene_world.node_tree) if (self.scene_world and self.scene_world.node_tree) else None
        if wo is not None and getattr(st, 'use_glsl', True):
            try:
                wres = NG.compile_world(self.scene_world, wo)
            except Exception as e:
                print('AKIŞ: dünya çevirisi başarısız:', e)
        if wres is not None:
            ws = world_shaders(wres)
            if ws is not None:
                buf = NG.param_buffer(wres['params'], ws['np'])
                ws['ubo'] = gpu.types.GPUUniformBuf(gpu.types.Buffer('FLOAT', buf.size, buf.ravel().tolist()))
                ws['images'] = wres['images']
                self.world_gl = ws
        if self.world_gl is not None:
            EW, EH = 1024, 512
            if getattr(self, '_env_sharp', None) is None:
                self._env_sharp = tex2d(EW, EH, filt=True)
                self._env_atlas = tex2d(EW, EH * 2, filt=True)
            u.set('gOrigin', (*origin, vs))
            u.upload()
            sh = self.world_gl['bake']
            sh.bind(); self.bind_ubo(sh)
            _sub(sh, 'mp', self.world_gl['ubo'])
            for k, img in enumerate(self.world_gl['images']):
                _sus(sh, 'mtex%d' % k, self.image_tex(img))
            sh.image('envOut', self._env_sharp)
            self.dispatch2(sh, EW, EH)
            sh = self.S['envpack']
            sh.bind(); self.bind_ubo(sh)
            sh.uniform_sampler('sharp', self._env_sharp)
            sh.image('atlas', self._env_atlas)
            self.dispatch2(sh, EW, EH * 2)
            self.env_tex = self._env_atlas
            envmode = 2.0
        elif w['env'] is None:
            baked = scene_data.bake_world(self.scene_world)
            if baked is not None:
                hh, ww = baked.shape[:2]
                t = gpu.types.GPUTexture((ww, hh), format='RGBA16F',
                                         data=gpu.types.Buffer('FLOAT', baked.size, baked.ravel()))
                t.filter_mode(True)
                self.env_tex = t
                envmode = 2.0
        u.set('sky', (*w['color'], envmode))
        u.set('aoP', (st.ao_strength, st.ao_radius, 8 if st.viewport else 12, 0))
        wv = getattr(self.scene_world, 'cycles_visibility', None) if self.scene_world else None
        u.set('skyVis', (1.0 if (wv is None or wv.diffuse) else 0.0, 1.0 if (wv is None or wv.glossy) else 0.0,
                         1.0 if (wv is None or wv.scatter) else 0.0, 1.0))
        z = w.get('zenith')
        u.set('skyZen', (*(z if z is not None else w['color']), 1.0 if z is not None else 0.0))
        ff = getattr(snap, 'fake_fog', None)
        u.set('dfog', (*(ff[0] if ff else (0, 0, 0)), ff[1] if ff and st.use_fake_fog else 0.0))
        u.set('skyParam', (w['rot'], w['strength'], 8.0, w['fog']))
        u.set('fog', (st.fog_density if st.fog else 0.0, st.fog_falloff, st.fog_height, st.fog_aniso))
        u.set('fogColor', (*st.fog_color[:3], st.fog_noise))
        u.set('fogNoise', (st.fog_noise_scale, st.fog_wind, st.fog_absorption, st.fog_steps))
        u.set('misc', (st.liquid_absorb, 1.0 if st.ssr else 0.0, 1.0 if st.transparent else 0.0, st.fog_distance))
        u.set('counts', (len(self.lights), len(snap.volumes[:8]), 1.0 if self.has_medium else 0.0, 1.0 if st.fog else 0.0))
        u.set('shadowInfo', (self.atlas_res, st.soft, 1.0, 16))
        u.set('frame', (0, st.samples, st.time, st.debug))
        for i, l in enumerate(self.lights):
            tcode = {'POINT': 0, 'SPOT': 1, 'SUN': 2, 'AREA': 3}[l['type']]
            u.set('Lpos', (*l['pos'], tcode), i)
            u.set('Lcol', (*l['col'], l['radius']), i)
            u.set('Ldir', (*l['dir'], l['cos_outer']), i)
            u.set('Lpar', (l['blend'], l['stile'], l['fslot'], l['spec']), i)
            u.set('Lext', (l.get('smooth', 0.0), l.get('gi', 1.0), l.get('diffuse', 1.0), 0), i)
            u.set('Lax', (*l.get('ax', (0, 0, 0)), 0), i)
            u.set('Lay', (*l.get('ay', (0, 0, 0)), 0), i)
        g = self.tile_grid
        for (tile, VP, ortho, rng, upu, lsz, l) in self.shadow_mats:
            u.set('Smat', VP, tile)
            u.set('Srect', ((tile % g) / g, (tile // g) / g, 1.0 / g, 1.0 / g), tile)
            u.set('Spar', (ortho, rng, upu, lsz), tile)
        for i, v in enumerate(snap.volumes[:8]):
            vol = v['vol']
            u.set('Vinv', v['inv'], i)
            u.set('Vcol', (*vol['color'], vol['density']), i)
            u.set('Vabs', (*vol['absorb'], v['noise']), i)
            u.set('Vemit', (*vol['emit'], v['edge']), i)
            u.set('Vpar', (v['shape'], 0, 0, 0), i)
        u.upload()

    # ---------------------------------------------------------- GI
    def bind_rad(self, sh, lv):
        for i in range(5):
            sh.uniform_sampler('rad%d' % i, lv[i])

    def build_mips(self, lv):
        sh = self.S['mip']
        sh.bind()
        self.bind_ubo(sh)
        for i in range(1, 5):
            sh.uniform_sampler('srcTex', lv[i - 1])
            sh.image('dstImg', lv[i])
            gpu.compute.dispatch(sh, groups(self._lvd[i][0] * 6, 4), groups(self._lvd[i][1], 4), groups(self._lvd[i][2], 4))

    def _lvdims(self, i):
        return self._lvd[i][2]

    def build_gi(self, st, warm=False):
        origin, vs, dims = self.grid
        d = list(dims)
        self._lvd = []
        for i in range(5):
            self._lvd.append(tuple(d))
            d = [max(1, (x + 1) // 2) for x in d]
        V = self.vox
        S = self.S
        # 1) ortam (sis + sıvı) sönüm hacmi
        if self.has_medium:
            sh = S['medium']
            sh.bind(); self.bind_ubo(sh)
            sh.uniform_sampler('liqTex', V['liq'])
            sh.image('medOut', self.med)
            self.dispatch3(sh, dims)
            # 2) ışık başına geçirgenlik hacimleri
            sh = S['trans']
            sh.bind(); self.bind_ubo(sh)
            sh.uniform_sampler('medTex', self.med)
            sh.uniform_sampler('shadowAtlas', self.atlas)
            for l_i, l in enumerate(self.lights):
                if l['fslot'] < 0:
                    continue
                sh.uniform_int('lightIdx', l_i)
                sh.image('transOut', self.trans[l['fslot']])
                self.dispatch3(sh, self.half)
        # 3) doğrudan ışık enjeksiyonu
        sh = S['inject']
        sh.bind(); self.bind_ubo(sh)
        for n in ('alb', 'nor', 'emi', 'liq'):
            sh.uniform_sampler(n + 'Tex', V[n])
        sh.uniform_sampler('shadowAtlas', self.atlas)
        for i in range(4):
            sh.uniform_sampler('trans%d' % i, self.trans[i])
        gkey = (origin.tobytes(), vs, tuple(dims))
        warm_ok = warm and getattr(self, '_gi_key', None) == gkey and st.bounces > 0
        self._gi_key = gkey
        sh.image('directOut', self.direct)
        if warm_ok:
            # fark yaklaşımı: önceki karenin ışınım alanı korunur, üstüne yalnızca yeni doğrudan ışık + 1 sekme
            sh.image('radOut', self.pyr[1 - self.cur][0])
            self.dispatch3(sh, dims)
            nb = 1
        else:
            sh.image('radOut', self.pyr[0][0])
            self.dispatch3(sh, dims)
            self.cur = 0
            self.build_mips(self.pyr[0])
            nb = st.bounces
        self.stats['gi_warm'] = warm_ok
        # 4) ışık akışı: sekme yinelemeleri
        for b in range(nb):
            src = self.pyr[self.cur]
            dst = self.pyr[1 - self.cur]
            sh = S['bounce']
            sh.bind(); self.bind_ubo(sh)
            sh.uniform_sampler('directTex', self.direct)
            for n in ('alb', 'nor', 'liq', 'emi'):
                sh.uniform_sampler(n + 'Tex', V[n])
            self.bind_rad(sh, src)
            sh.uniform_sampler('envTex', self.env_tex)
            sh.image('radOut', dst[0])
            self.dispatch3(sh, dims)
            self.cur = 1 - self.cur
            self.build_mips(dst)
        # 5) sis için çoklu saçılma ortam ışığı
        if self.has_medium:
            sh = S['fogamb']
            sh.bind(); self.bind_ubo(sh)
            sh.uniform_sampler('albTex', V['alb'])
            self.bind_rad(sh, self.pyr[self.cur])
            sh.uniform_sampler('envTex', self.env_tex)
            sh.image('ambOut', self.fogamb)
            self.dispatch3(sh, self.half)

    # ---------------------------------------------------------- ekran kaynakları
    def alloc_screen(self, w, h):
        if self.screen_size == (w, h):
            return
        self.screen_size = (w, h)
        s = {}

        def gb(prefix):
            A = tex2d(w, h)
            Nn = tex2d(w, h)
            E = tex2d(w, h)
            P = tex2d(w, h, 'RGBA32F')
            D = gpu.types.GPUTexture((w, h), format='DEPTH_COMPONENT32F')
            fb = gpu.types.GPUFrameBuffer(depth_slot=D, color_slots=(A, Nn, E, P))
            return dict(A=A, N=Nn, E=E, P=P, D=D, fb=fb)

        s['g'] = gb('g')
        s['l'] = gb('l')
        s['b'] = gb('b')
        s['c0'] = tex2d(w, h, filt=True)
        s['c1'] = tex2d(w, h, filt=True)
        s['spec'] = tex2d(w, h)
        s['specw'] = tex2d(w, h)
        s['accum'] = tex2d(w, h, 'RGBA32F')
        s['out'] = tex2d(w, h, 'RGBA32F')
        self.screen = s
        self.bloom_tex = []
        bw, bh = w // 2, h // 2
        while bw >= 8 and bh >= 8 and len(self.bloom_tex) < 7:
            self.bloom_tex.append(tex2d(bw, bh, filt=True))
            bw //= 2
            bh //= 2

    # ---------------------------------------------------------- bir örnek çiz
    def draw_sample(self, view, proj, cam_pos, ortho, w, h, sample, total):
        _tr('sample %d' % sample)
        st = self.st
        self.alloc_screen(w, h)
        s = self.screen
        u = self.ubo
        # alt piksel titreşimi (Halton 2,3)
        def halton(i, b):
            f, r = 1.0, 0.0
            while i > 0:
                f /= b
                r += f * (i % b)
                i //= b
            return r
        # G-buffer yeniden kullanımı (fark hesabı): yalnızca NG farklı alt-piksel konumu raster'lanır,
        # sonraki örnekler aynı G-buffer'ı kullanıp yalnızca ışık/GI/gölge gürültüsünü yeniden örnekler
        set_bytes = w * h * 44
        NG = int(max(1, min(8, (384 * 1024 * 1024) // max(set_bytes, 1))))
        has_hair = bool(getattr(self, 'hair', None))
        if has_hair:
            NG = 1   # saç: G-buffer her örnekte yeniden raster'lanır (olasılıksal saydamlık), tek takım yeter
        k = sample % NG if total > 1 else 0
        kj = sample if has_hair else k
        if total > 1:
            jx, jy = halton(kj + 1, 2) - 0.5, halton(kj + 1, 3) - 0.5
        else:
            jx = jy = 0.0
        J = Matrix.Translation((2.0 * jx / w, 2.0 * jy / h, 0.0))
        VP = J @ proj @ view
        u.set('viewProj', VP)
        u.set('invViewProj', VP.inverted_safe())
        u.set('camPos', (*cam_pos, 1.0 if ortho else 0.0))
        u.set('res', (w, h, 1.0 / w, 1.0 / h))
        u.set('frame', (sample, total, st.time, st.debug))
        u.upload()
        S = self.S
        V = self.vox
        snap = self.snap
        # --- G-buffer: opak, sıvı ön yüz, sıvı arka yüz
        gsh = S['gbuf']
        vkey = (tuple(map(tuple, proj)), tuple(map(tuple, view)), w, h, getattr(self, 'prep_id', 0))
        if getattr(self, '_gsets_key', None) != (w, h):
            self._gsets = {0: s['g']}
            self._gsets_key = (w, h)
            self._gvalid = {}
        if k not in self._gsets:
            A_ = tex2d(w, h); N_ = tex2d(w, h); E_ = tex2d(w, h); P_ = tex2d(w, h, 'RGBA32F')
            D_ = gpu.types.GPUTexture((w, h), format='DEPTH_COMPONENT32F')
            self._gsets[k] = dict(A=A_, N=N_, E=E_, P=P_, D=D_, fb=gpu.types.GPUFrameBuffer(depth_slot=D_, color_slots=(A_, N_, E_, P_)))
        gset = self._gsets[k]
        reuse_g = self._gvalid.get(k) == vkey and not getattr(self, 'hair', None)   # saç: her örnekte yeni titreşim deseni
        cmask = frustum_mask(snap.boxes, proj @ view)
        if self.inst_info:
            pk = (vkey, 'plan')
            if getattr(self, '_cam_plan_key', None) != pk:
                focal = abs(proj[1][1]) * h * 0.5
                self._cam_plan = self.make_plan(proj @ view, cam_pos, focal)
                self._cam_plan_key = pk
                if _os_env('AKIS_GDBG'):
                    print('CAMPLAN', self._cam_plan['n'], 'örnek',
                          {L: sum(c for e in self._cam_plan['ent'].values() for (l2, o, c) in e if l2 == L) for L in range(4)})
            self.set_plan(self._cam_plan)
        has_liq = any(m['kind'] in ('liquid', 'thin') for _, _, _, mats, _ in snap.draws for m in mats)
        passes = [] if reuse_g else [('g', ('opaque',), 'NONE', 0.0)]
        self._gvalid[k] = vkey
        if has_liq:
            passes += [('l', ('liquid', 'thin'), 'BACK', 1.0), ('b', ('liquid', 'thin'), 'FRONT', 1.0)]
        for name in ('l', 'b'):
            if not has_liq:
                with s[name]['fb'].bind():
                    s[name]['fb'].clear(color=(0, 0, 0, 0), depth=1.0)
        _dbg_n = [] if (_os_env('AKIS_GDBG') and sample == 0) else None
        for name, kind, cull, mode in passes:
            fb = gset['fb'] if name == 'g' else s[name]['fb']
            with fb.bind():
                fb.clear(color=(0, 0, 0, 0), depth=1.0)
                gpu.state.depth_test_set('LESS_EQUAL')
                gpu.state.depth_mask_set(True)
                gpu.state.face_culling_set(cull)
                cur_sh = None
                for di, (key, geo, M, mats, fl) in enumerate(snap.draws):
                    if not fl[0] or not cmask[di]:
                        continue
                    Mm = Matrix(M.tolist())
                    for slot, batch in self.batches(di):
                        m = mats[min(slot, len(mats) - 1)]
                        if m['kind'] not in kind:
                            continue
                        gl = m.get('_glsl')
                        sh_ = gl['sh'] if gl else gsh
                        if sh_ is not cur_sh:
                            sh_.bind()
                            self.bind_ubo(sh_)
                            self.bind_inst(sh_)
                            _suf(sh_, 'mode', mode)
                            cur_sh = sh_
                        if gl:
                            _sub(sh_, 'mp', gl['ubo'])
                            for ki, img in enumerate(gl['images']):
                                _sus(sh_, 'mtex%d' % ki, self.image_tex(img))
                        _suf(sh_, 'model', Mm)
                        if m['kind'] == 'thin':
                            gpu.state.face_culling_set('NONE' if name == 'l' else 'FRONT')
                            _suf(sh_, 'mBase', (*m['base'][:3], 1.0))
                            _suf(sh_, 'mPar', (m['rough'], -1.0 - (0 if gl else m['facing']), 2.0, m['transp']))
                        else:
                            gpu.state.face_culling_set(cull)
                            _suf(sh_, 'mBase', m['base'])
                            _suf(sh_, 'mPar', (m['rough'], m['metal'], m['trans'], m['ior']))
                        _suf(sh_, 'mEmit', (*m['emit'], 1.0 if m['tex'] is not None else 0.0))
                        _sus(sh_, 'baseTex', self.image_tex(m['tex']) if not gl else self.white)
                        if _dbg_n is not None:
                            fb.read_color(0, 0, 1, 1, 4, 0, 'FLOAT')
                        _td = time.time()
                        self.draw_di(sh_, di, batch)
                        if _dbg_n is not None:
                            fb.read_color(0, 0, 1, 1, 4, 0, 'FLOAT')
                            _dbg_n.append((round(time.time() - _td, 3), key, slot, m['kind'], bool(gl), len(geo.tris) if hasattr(geo, 'tris') else -1, len(geo.pos)))
                if name == 'g' and getattr(self, 'hair', None):
                    eye = (*cam_pos, 1.0) if not ortho else (view[2][0], view[2][1], view[2][2], 0.0)
                    self.draw_hair(proj @ view, eye, cam_pos, abs(proj[1][1]) * h * 0.5)
                gpu.state.face_culling_set('NONE')
                gpu.state.depth_test_set('NONE')
                gpu.state.depth_mask_set(False)
        g = gset
        if _dbg_n is not None:
            _dbg_n.sort(reverse=True)
            print('GDRAWS', len(_dbg_n), 'total %.2fs' % sum(x[0] for x in _dbg_n))
            for x in _dbg_n[:12]:
                print('GSLOW', x)
        if _os_env('AKIS_GDBG') and not reuse_g:
            import numpy as _n
            for nm in ('A', 'N', 'E', 'P'):
                a_ = _n.asarray(gset[nm].read(), dtype=_n.float32).reshape(h, w, 4)
                try:
                    _n.save(_os_env('AKIS_GDBG') + '_%s%d.npy' % (nm, sample), a_)
                except Exception:
                    pass
                print('GDBG', sample, nm, 'nan', int(_n.isnan(a_).sum()), 'mean', _n.nanmean(a_, (0, 1)).round(3).tolist(),
                      'cov', float((_n.abs(a_).sum(-1) > 0).mean()))
        oit_on = False
        if has_liq and any(m['kind'] == 'thin' for _, _, _, mats, _ in snap.draws for m in mats):
            oit_on = self.thin_oit(snap, gset, cmask, w, h)
        # --- hata ayıklama: voksel görünümü
        if st.debug == 6:
            sh = S['voxvis']
            sh.bind(); self.bind_ubo(sh)
            sh.uniform_sampler('rad0', self.pyr[self.cur][0])
            sh.image('colorOut', s['c0'])
            self.dispatch2(sh, w, h)
            self._accum(s['c0'], w, h)
            return
        # --- aydınlatma
        wg = getattr(self, 'world_gl', None)
        sh = wg['light'] if wg else S['light']
        sh.bind(); self.bind_ubo(sh)
        if wg:
            _sub(sh, 'mp', wg['ubo'])
            for k, img in enumerate(wg['images']):
                _sus(sh, 'mtex%d' % k, self.image_tex(img))
        sh.uniform_sampler('gA', g['A']); sh.uniform_sampler('gN', g['N'])
        sh.uniform_sampler('gE', g['E']); sh.uniform_sampler('gP', g['P'])
        self.bind_rad(sh, self.pyr[self.cur])
        sh.uniform_sampler('envTex', self.env_tex)
        sh.uniform_sampler('shadowAtlas', self.atlas)
        for i in range(4):
            sh.uniform_sampler('trans%d' % i, self.trans[i])
        sh.image('colorOut', s['c0']); sh.image('specOut', s['spec']); sh.image('specW', s['specw'])
        self.dispatch2(sh, w, h)
        # --- yansımalar (SSR + koni)
        sh = S['reflect']
        sh.bind(); self.bind_ubo(sh)
        sh.uniform_sampler('colorIn', s['c0']); sh.uniform_sampler('colorS', s['c0'])
        sh.uniform_sampler('specWTex', s['specw']); sh.uniform_sampler('specTex', s['spec'])
        sh.uniform_sampler('gP', g['P']); sh.uniform_sampler('gPs', g['P']); sh.uniform_sampler('gN', g['N'])
        sh.image('colorOut', s['c1'])
        self.dispatch2(sh, w, h)
        cur, other = s['c1'], s['c0']
        # --- sıvılar
        if has_liq and st.debug == 0:
            sh = S['liquid']
            sh.bind(); self.bind_ubo(sh)
            sh.uniform_sampler('colorIn', cur); sh.uniform_sampler('colorS', cur)
            L = s['l']
            sh.uniform_sampler('lA', L['A']); sh.uniform_sampler('lN', L['N']); sh.uniform_sampler('lE', L['E'])
            sh.uniform_sampler('lP', L['P']); sh.uniform_sampler('lB', s['b']['P']); sh.uniform_sampler('lBN', s['b']['N'])
            sh.uniform_sampler('lBA', s['b']['A']); sh.uniform_sampler('lBE', s['b']['E'])
            sh.uniform_sampler('oitE', s.get('oitE', self.white)); sh.uniform_sampler('oitT', s.get('oitT', self.white))
            sh.uniform_float('oitOn', 1.0 if oit_on else 0.0)
            sh.uniform_sampler('gP', g['P']); sh.uniform_sampler('gPs', g['P'])
            self.bind_rad(sh, self.pyr[self.cur])
            sh.uniform_sampler('envTex', self.env_tex)
            sh.uniform_sampler('shadowAtlas', self.atlas)
            sh.image('colorOut', other)
            self.dispatch2(sh, w, h)
            cur, other = other, cur
        # --- sis / hacimler
        ff = getattr(snap, 'fake_fog', None)
        fog_on = (st.fog and st.fog_density > 0) or snap.volumes or snap.world['fog'] > 0 or (ff and st.use_fake_fog)
        if fog_on and st.debug in (0, 7):
            sh = S['fog']
            sh.bind(); self.bind_ubo(sh)
            sh.uniform_sampler('colorIn', cur)
            sh.uniform_sampler('gP', g['P']); sh.uniform_sampler('lP', s['l']['P']); sh.uniform_sampler('lN', s['l']['N'])
            sh.uniform_sampler('fogAmb', self.fogamb)
            sh.uniform_sampler('envTex', self.env_tex)
            sh.uniform_sampler('shadowAtlas', self.atlas)
            for i in range(4):
                sh.uniform_sampler('trans%d' % i, self.trans[i])
            sh.image('colorOut', other)
            self.dispatch2(sh, w, h)
            cur, other = other, cur
        self._accum(cur, w, h)

    def thin_oit(self, snap, gset, cmask, w, h):
        """Tüm ince yüzey katmanları: toplamsal emisyon + çarpımsal geçirgenlik (opak derinliğe karşı, sırasız)"""
        s = self.screen
        key = (w, h, id(gset['D']))
        if s.get('oit_key') != key:
            if s.get('oit_wh') != (w, h):
                s['oitE'] = tex2d(w, h, 'RGBA16F')
                s['oitT'] = tex2d(w, h, 'RGBA16F')
                s['oit_wh'] = (w, h)
            s['oitFE'] = gpu.types.GPUFrameBuffer(depth_slot=gset['D'], color_slots=(s['oitE'],))
            s['oitFT'] = gpu.types.GPUFrameBuffer(depth_slot=gset['D'], color_slots=(s['oitT'],))
            s['oit_key'] = key
        gsh = self.S['gbuf']
        for fb, mode, clear, blend in ((s['oitFE'], 2.0, (0, 0, 0, 0), 'ADDITIVE'), (s['oitFT'], 3.0, (1, 1, 1, 1), 'MULTIPLY')):
            with fb.bind():
                fb.clear(color=clear)
                gpu.state.depth_test_set('LESS_EQUAL')
                gpu.state.depth_mask_set(False)
                gpu.state.face_culling_set('NONE')
                gpu.state.blend_set(blend)
                cur = None
                for di, (key2, geo, M, mats, fl) in enumerate(snap.draws):
                    if not fl[0] or not cmask[di]:
                        continue
                    Mm = None
                    for slot, batch in self.batches(di):
                        m = mats[min(slot, len(mats) - 1)]
                        if m['kind'] != 'thin':
                            continue
                        gl = m.get('_glsl')
                        sh_ = gl['sh'] if gl else gsh
                        if sh_ is not cur:
                            sh_.bind(); self.bind_ubo(sh_); self.bind_inst(sh_)
                            _suf(sh_, 'mode', mode)
                            cur = sh_
                        if gl:
                            _sub(sh_, 'mp', gl['ubo'])
                            for ki, img in enumerate(gl['images']):
                                _sus(sh_, 'mtex%d' % ki, self.image_tex(img))
                        if Mm is None:
                            Mm = Matrix(M.tolist())
                        _suf(sh_, 'model', Mm)
                        _suf(sh_, 'mBase', (*m['base'][:3], 1.0))
                        _suf(sh_, 'mPar', (m['rough'], -1.0 - (0 if gl else m['facing']), 2.0, m['transp']))
                        _suf(sh_, 'mEmit', (*m['emit'], 1.0 if m['tex'] is not None else 0.0))
                        _sus(sh_, 'baseTex', self.white)
                        self.draw_di(sh_, di, batch)
                gpu.state.blend_set('NONE')
                gpu.state.depth_test_set('NONE')
        return True

    def _accum(self, tex, w, h):
        sh = self.S['accum']
        sh.bind(); self.bind_ubo(sh)
        sh.uniform_sampler('colorIn', tex)
        sh.image('accumImg', self.screen['accum'])
        self.dispatch2(sh, w, h)

    def resolve(self, count):
        """Biriktirilmiş örnekleri böl, parlamayı (bloom) uygula, sonucu döndür"""
        st = self.st
        s = self.screen
        w, h = self.screen_size
        self.ubo.set('frame', (0, count, st.time, st.debug))
        self.ubo.upload()
        bloom = st.bloom and len(self.bloom_tex) > 1 and st.debug == 0
        if bloom:
            sh = self.S['bdown']
            sh.bind(); self.bind_ubo(sh)
            src = s['accum']
            for i, t in enumerate(self.bloom_tex):
                sh.uniform_sampler('srcTex', src)
                sh.uniform_float('divide', 1.0 if i == 0 else 0.0)
                sh.image('dstImg', t)
                self.dispatch2(sh, t.width, t.height)
                src = t
            sh = self.S['bup']
            sh.bind(); self.bind_ubo(sh)
            for i in range(len(self.bloom_tex) - 2, -1, -1):
                sh.uniform_sampler('srcTex', self.bloom_tex[i + 1])
                sh.uniform_float('radiusMix', st.bloom_radius)
                sh.image('dstImg', self.bloom_tex[i])
                self.dispatch2(sh, self.bloom_tex[i].width, self.bloom_tex[i].height)
        sh = self.S['resolve']
        sh.bind(); self.bind_ubo(sh)
        sh.uniform_sampler('accumTex', s['accum'])
        sh.uniform_sampler('bloomTex', self.bloom_tex[0] if self.bloom_tex else s['accum'])
        sh.uniform_float('bloomOn', 1.0 if bloom else 0.0)
        sh.uniform_float('bloomAmt', st.bloom_int)
        sh.image('outImg', s['out'])
        self.dispatch2(sh, w, h)
        _tr('resolve')
        if getattr(self, 'hair', None) and st.debug == 0 and getattr(st, 'hair_blur', 1.0) > 0.0:
            # saç birleştirme (tangent yönünde kenar korumalı süzgeç)
            g0 = getattr(self, '_gsets', {}).get(0, s.get('g'))
            if s.get('hb') is None or s.get('hb_wh') != (w, h):
                s['hb'] = tex2d(w, h, 'RGBA32F')
                s['hb_wh'] = (w, h)
            sh = self.S['hairblur']
            sh.bind(); self.bind_ubo(sh)
            sh.uniform_sampler('colorIn', s['out'])
            sh.uniform_sampler('gN', g0['N'])
            sh.uniform_sampler('gP', g0['P'])
            sh.uniform_float('blurAmt', float(getattr(st, 'hair_blur', 1.0)))
            sh.image('colorOut', s['hb'])
            self.dispatch2(sh, w, h)
            s['out'], s['hb'] = s['hb'], s['out']
        dof = getattr(self, 'dof', None)
        if dof and st.debug == 0:
            return self.apply_dof(dof, w, h)
        return s['out']

    def set_dof(self, cam_eval, w, h, depsgraph=None):
        """Kamera DOF ayarlarından piksel ölçekli CoC katsayısı (None -> DOF kapalı)"""
        self.dof = None
        cd = cam_eval.data
        if cd.type != 'PERSP' or not cd.dof.use_dof or not getattr(self.st, 'use_dof', True):
            return
        f = cd.lens / 1000.0
        if cd.dof.focus_object is not None:
            fo = cd.dof.focus_object
            if depsgraph is not None:
                fo = fo.evaluated_get(depsgraph)
            fwd = (cam_eval.matrix_world.to_3x3() @ Vector((0, 0, -1))).normalized()
            zf = max((fo.matrix_world.translation - cam_eval.matrix_world.translation).dot(fwd), f * 1.01)
        else:
            zf = max(cd.dof.focus_distance, f * 1.01)
        A = f / max(cd.dof.aperture_fstop, 1e-3)
        fit = cd.sensor_fit
        horiz = fit == 'HORIZONTAL' or (fit == 'AUTO' and w >= h)
        sensor = (cd.sensor_width if (fit != 'VERTICAL') else cd.sensor_height) / 1000.0
        px_per_m = (w if horiz else h) / sensor
        K = A * f / (zf - f) * px_per_m
        fwd = (cam_eval.matrix_world.to_3x3() @ Vector((0, 0, -1))).normalized()
        self.dof = dict(K=float(K), zf=float(zf), maxc=float(min(48.0, 0.04 * max(w, h))), fwd=tuple(fwd))

    def apply_dof(self, dof, w, h):
        s = self.screen
        if s.get('dof_w') != (w, h):
            s['coc'] = tex2d(w, h, 'RGBA16F')
            s['doft'] = tex2d((w + 15) // 16, (h + 15) // 16, 'RGBA16F')
            s['dofo'] = tex2d(w, h, 'RGBA32F')
            s['dof_w'] = (w, h)
        gP = self._gsets[0]['P'] if getattr(self, '_gsets', None) else s['g']['P']
        sh = self.S['dofcoc']
        sh.bind(); self.bind_ubo(sh)
        sh.uniform_sampler('colorIn', s['out']); sh.uniform_sampler('gP', gP)
        sh.uniform_float('dofK', dof['K']); sh.uniform_float('dofFocus', dof['zf']); sh.uniform_float('dofMax', dof['maxc'])
        sh.uniform_float('camFwd', (*dof['fwd'], 0.0))
        sh.image('cocOut', s['coc'])
        self.dispatch2(sh, w, h)
        sh = self.S['doftile']
        sh.bind(); self.bind_ubo(sh)
        sh.uniform_sampler('cocTex', s['coc'])
        sh.image('tileOut', s['doft'])
        gpu.compute.dispatch(sh, groups((w + 15) // 16, 4), groups((h + 15) // 16, 4), 1)
        sh = self.S['dofgather']
        sh.bind(); self.bind_ubo(sh)
        sh.uniform_sampler('cocTex', s['coc']); sh.uniform_sampler('tileTex', s['doft']); sh.uniform_sampler('colorIn', s['out'])
        _sus(sh, 'shadowAtlas', self.white)
        _suf(sh, 'dofMax', dof['maxc'])
        sh.image('outImg', s['dofo'])
        self.dispatch2(sh, w, h)
        return s['dofo']


def scene_focus(depsgraph, origin, rot3, frame):
    """Ekranın ortasından ve çevresinden ışın atarak kameranın baktığı noktayı bulur."""
    c = [Vector(x) for x in frame]
    ctr = sum(c, Vector()) / 4.0
    right = (c[0] - c[3]) * 0.5
    up = (c[0] - c[1]) * 0.5
    o = Vector(origin)
    dists = []
    for u, v in ((0, 0), (-0.35, 0), (0.35, 0), (0, -0.35), (0, 0.35), (-0.25, -0.25), (0.25, -0.25)):
        d = (rot3 @ (ctr + right * u + up * v)).normalized()
        p = o.copy()
        tot = 0.0
        for _ in range(6):
            hit, loc, nrm, idx, ob, mw = depsgraph.scene.ray_cast(depsgraph, p, d)
            if not hit:
                break
            step = (loc - p).length
            tot += step
            if ob is not None and getattr(ob, 'visible_shadow', True) and getattr(ob, 'visible_camera', True):
                dists.append(tot)
                break
            p = loc + d * 1e-3
            tot += 1e-3
    if not dists:
        return None
    dmed = float(np.median(dists))
    d0 = (rot3 @ ctr).normalized()
    return tuple(o + d0 * dmed)
