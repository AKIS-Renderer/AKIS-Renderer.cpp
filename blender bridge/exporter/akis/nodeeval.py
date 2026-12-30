# AKIŞ - düğüm ağacı yaklaşık değerlendiricisi
# Değerler: float | np.ndarray (N,) | 3'lü demet. CTX['geo'] verilirse köşe başına (numpy) değerlendirir:
# doku koordinatları, konum, normal, mesh öznitelikleri ve gürültü gerçek değerleriyle hesaplanır.
import math
import numpy as np

CTX = {'camera': 0.0, 'dist': 10.0, 'z': 0.5, 'dot': 1.0, 'geo': None}

GEO_NODES = {'TEX_COORD', 'NEW_GEOMETRY', 'ATTRIBUTE', 'VERTEX_COLOR', 'OBJECT_INFO'}


def _f(v):
    """renk/vektör -> skaler"""
    if isinstance(v, tuple):
        if len(v) >= 3:
            return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
        return v[0] if v else 0.0
    return v


def _c(v):
    """skaler -> renk"""
    if isinstance(v, tuple):
        return (v + (v[-1],) * 3)[:3] if len(v) < 3 else v[:3]
    return (v, v, v)


def default_of(sock):
    if not hasattr(sock, 'default_value'):
        return 0.0
    v = sock.default_value
    if isinstance(v, str):
        return 0.0
    try:
        t = tuple(float(x) for x in v)
        return t[:3] if len(t) >= 3 else t
    except TypeError:
        return float(v)


def sock(s, depth=0):
    if s is None:
        return 0.0
    if not s.is_linked or depth > 40:
        return default_of(s)
    lk = s.links[0]
    if getattr(lk, 'is_muted', False):
        return default_of(s)
    return node_out(lk.from_node, lk.from_socket, depth + 1)


def _inputs_by_type(node, typ):
    return [i for i in node.inputs if i.type == typ and getattr(i, 'enabled', True)]


def _clip01(x):
    return np.clip(x, 0.0, 1.0)


def _smooth(x):
    x = _clip01(x)
    return x * x * (3 - 2 * x)


def _safe_div(a, b):
    if isinstance(b, np.ndarray) or isinstance(a, np.ndarray):
        b_ = np.where(b != 0, b, 1.0)
        return np.where(b != 0, a / b_, 0.0)
    return a / b if b != 0 else 0.0


def _math(op, a, b, c):
    with np.errstate(all='ignore'):
        if op == 'ADD': return a + b
        if op == 'SUBTRACT': return a - b
        if op == 'MULTIPLY': return a * b
        if op == 'DIVIDE': return _safe_div(a, b)
        if op == 'MULTIPLY_ADD': return a * b + c
        if op == 'POWER': return np.power(np.maximum(a, 0.0), b)
        if op == 'EXPONENT': return np.exp(np.minimum(a, 50.0))
        if op == 'LOGARITHM': return np.where((np.asarray(a) > 0) & (np.asarray(b) > 0), np.log(np.maximum(a, 1e-12)) / np.log(np.where(b == 1, 2.0, np.maximum(b, 1e-12))), 0.0)
        if op == 'SQRT': return np.sqrt(np.maximum(a, 0.0))
        if op == 'ABSOLUTE': return np.abs(a)
        if op == 'MINIMUM': return np.minimum(a, b)
        if op == 'MAXIMUM': return np.maximum(a, b)
        if op == 'LESS_THAN': return np.where(np.asarray(a) < b, 1.0, 0.0)
        if op == 'GREATER_THAN': return np.where(np.asarray(a) > b, 1.0, 0.0)
        if op == 'SIGN': return np.sign(a)
        if op == 'ROUND': return np.round(a)
        if op == 'FLOOR': return np.floor(a)
        if op == 'CEIL': return np.ceil(a)
        if op == 'FRACT': return a - np.floor(a)
        if op == 'MODULO': return np.fmod(a, np.where(b != 0, b, 1.0))
        if op == 'SINE': return np.sin(a)
        if op == 'COSINE': return np.cos(a)
        if op == 'TANGENT': return np.tan(a)
        if op in ('SMOOTH_MIN',): return np.minimum(a, b)
        if op in ('SMOOTH_MAX',): return np.maximum(a, b)
        if op == 'INVERSE_SQRT': return np.where(np.asarray(a) > 0, 1 / np.sqrt(np.maximum(a, 1e-12)), 0.0)
    return a


def _scalar(v):
    """dizi -> tek değer (ortalama)"""
    if isinstance(v, tuple):
        return tuple(_scalar(x) for x in v)
    if isinstance(v, np.ndarray):
        return float(np.mean(v)) if v.size else 0.0
    return float(v)


# --- köşe başına değer gürültüsü (numpy)
def _mix32(x):
    # glsl.py içindeki akH ile aynı karıştırıcı (AKIŞ'a özgü sabitler)
    x = x ^ (x >> np.uint32(15)); x = x * np.uint32(0x2C1B3C6D)
    x = x ^ (x >> np.uint32(12)); x = x * np.uint32(0x297A2D39)
    return x ^ (x >> np.uint32(15))


def _hash(ix, iy, iz):
    with np.errstate(over='ignore'):
        a = np.asarray(ix, np.int64).astype(np.uint32); b = np.asarray(iy, np.int64).astype(np.uint32)
        c = np.asarray(iz, np.int64).astype(np.uint32)
        h = _mix32(a ^ _mix32(b ^ _mix32(c + np.uint32(0x51ED27))))
    return (h >> np.uint32(8)).astype(np.float32) * (1.0 / 16777216.0)


def _vnoise(x, y, z):
    ix, iy, iz = np.floor(x), np.floor(y), np.floor(z)
    fx, fy, fz = x - ix, y - iy, z - iz
    fx = fx * fx * (3 - 2 * fx); fy = fy * fy * (3 - 2 * fy); fz = fz * fz * (3 - 2 * fz)
    r = 0.0
    for a in (0, 1):
        wa = fx if a else 1 - fx
        for b in (0, 1):
            wb = fy if b else 1 - fy
            for c in (0, 1):
                wc = fz if c else 1 - fz
                r = r + wa * wb * wc * _hash(ix + a, iy + b, iz + c)
    return r


def _noise(vec, scale, detail, rough):
    x, y, z = (np.asarray(v, np.float32) * scale for v in vec)
    oct_ = int(min(max(detail, 0), 3)) + 1
    s, a, tot = 0.0, 1.0, 0.0
    for _ in range(oct_):
        s = s + a * _vnoise(x, y, z)
        tot += a
        x, y, z = x * 2.03 + 1.7, y * 2.03 + 9.2, z * 2.03 + 3.1
        a *= max(min(rough, 1.0), 0.0)
    v = s / tot
    # Blender'ın Perlin gürültüsü 0.5 etrafında daha dar dağılır; kontrastı hafifçe artır
    return np.clip(v, 0.0, 1.0)


def _geo():
    return CTX.get('geo')


def node_out(n, out, depth=0):
    t = n.type
    name = out.name if out is not None else ''
    g = _geo()
    if t in {'RGB', 'VALUE'}:
        return default_of(n.outputs[0])
    if t == 'MATH':
        a = _f(sock(n.inputs[0], depth)); b = _f(sock(n.inputs[1], depth))
        c = _f(sock(n.inputs[2], depth)) if len(n.inputs) > 2 else 0.0
        r = _math(n.operation, a, b, c)
        return _clip01(r) if getattr(n, 'use_clamp', False) else r
    if t == 'MAP_RANGE':
        v = _f(sock(n.inputs[0], depth)); a = _f(sock(n.inputs[1], depth)); b = _f(sock(n.inputs[2], depth))
        lo = _f(sock(n.inputs[3], depth)); hi = _f(sock(n.inputs[4], depth))
        x = _safe_div(v - a, b - a)
        it = getattr(n, 'interpolation_type', 'LINEAR')
        if it in {'SMOOTHSTEP', 'SMOOTHERSTEP'}:
            x = _smooth(x)
        elif getattr(n, 'clamp', True):
            x = _clip01(x)
        return lo + (hi - lo) * x
    if t in {'MIX', 'MIX_RGB'}:
        if t == 'MIX' and getattr(n, 'data_type', 'RGBA') != 'RGBA':
            typ = 'VALUE' if n.data_type == 'FLOAT' else 'VECTOR'
            ins = _inputs_by_type(n, typ)
            fac = _f(sock(n.inputs[0], depth))
            if len(ins) >= 2:
                a, b = sock(ins[-2], depth), sock(ins[-1], depth)
                if typ == 'VALUE':
                    return _f(a) * (1 - fac) + _f(b) * fac
                return tuple(x * (1 - fac) + y * fac for x, y in zip(_c(a), _c(b)))
        fac = _f(sock(n.inputs[0], depth))
        if getattr(n, 'clamp_factor', True):
            fac = _clip01(fac)
        cols = _inputs_by_type(n, 'RGBA')
        if len(cols) < 2:
            return (0.5, 0.5, 0.5)
        a, b = _c(sock(cols[0], depth)), _c(sock(cols[1], depth))
        bt = getattr(n, 'blend_type', 'MIX')
        if bt == 'MULTIPLY': b = tuple(x * y for x, y in zip(a, b))
        elif bt == 'ADD': b = tuple(x + y for x, y in zip(a, b))
        elif bt == 'SCREEN': b = tuple(1 - (1 - x) * (1 - y) for x, y in zip(a, b))
        return tuple(x * (1 - fac) + y * fac for x, y in zip(a, b))
    if t == 'VALTORGB':
        f = _clip01(_f(sock(n.inputs[0], depth)))
        ramp = n.color_ramp
        if isinstance(f, np.ndarray):
            xs = np.linspace(0, 1, 129)
            lut = np.array([tuple(ramp.evaluate(float(x))) for x in xs], np.float32)
            if name == 'Alpha':
                return np.interp(f, xs, lut[:, 3])
            return tuple(np.interp(f, xs, lut[:, k]) for k in range(3))
        c = ramp.evaluate(float(f))
        return c[3] if name == 'Alpha' else tuple(c[:3])
    if t in {'TEX_NOISE', 'TEX_VORONOI', 'TEX_WAVE', 'TEX_MUSGRAVE', 'TEX_MAGIC', 'TEX_CHECKER', 'TEX_BRICK', 'TEX_WHITE_NOISE'}:
        if t == 'TEX_CHECKER' and name == 'Color':
            return tuple(0.5 * (x + y) for x, y in zip(_c(sock(n.inputs['Color1'], depth)), _c(sock(n.inputs['Color2'], depth))))
        if g is not None and t == 'TEX_NOISE':
            vi = n.inputs.get('Vector')
            vec = _c(sock(vi, depth)) if vi is not None and vi.is_linked else tuple(g['gen'][:, k] for k in range(3))
            sc = _scalar(_f(sock(n.inputs.get('Scale'), depth))) if n.inputs.get('Scale') else 5.0
            dt = _scalar(_f(sock(n.inputs.get('Detail'), depth))) if n.inputs.get('Detail') else 2.0
            rg = _scalar(_f(sock(n.inputs.get('Roughness'), depth))) if n.inputs.get('Roughness') else 0.5
            v = _noise(vec, sc, dt, rg)
            if name == 'Color':
                return (v, _noise(tuple(x + 17.0 for x in vec), sc, dt, rg), _noise(tuple(x + 41.0 for x in vec), sc, dt, rg))
            return v
        return (0.5, 0.5, 0.5) if name == 'Color' else 0.5
    if t == 'TEX_GRADIENT':
        return 0.5 if name == 'Fac' else (0.5, 0.5, 0.5)
    if t in {'TEX_IMAGE', 'TEX_ENVIRONMENT'}:
        from .voxelize import image_average
        return image_average(n.image) if name == 'Color' else 1.0
    if t == 'LAYER_WEIGHT':
        return 0.35 if name == 'Facing' else 0.1
    if t == 'FRESNEL':
        return 0.08
    if t == 'LIGHT_PATH':
        if name == 'Is Camera Ray':
            return CTX['camera']
        return 0.0
    if t == 'CAMERA':
        return CTX['dist'] if name in {'View Distance', 'View Z Depth'} else (0.0, 0.0, -1.0)
    if t == 'TEX_COORD':
        if g is not None:
            k = {'Object': 'obj', 'Generated': 'gen', 'Normal': 'nor', 'UV': 'uv'}.get(name, 'obj')
            a = g.get(k)
            if a is not None:
                return tuple(a[:, i] for i in range(3))
        return (0.5, 0.5, 0.5)
    if t == 'NEW_GEOMETRY':
        if g is not None:
            k = {'Position': 'pos', 'Normal': 'nor', 'True Normal': 'nor'}.get(name)
            if k:
                return tuple(g[k][:, i] for i in range(3))
        return (0.5, 0.5, 0.5)
    if t in {'SEPXYZ', 'SEPARATE_XYZ', 'SEPRGB', 'SEPARATE_RGB', 'SEPARATE_COLOR'}:
        src = n.inputs[0]
        up = src.links[0].from_node.type if src.is_linked else ''
        idx = {'X': 0, 'Y': 1, 'Z': 2, 'R': 0, 'G': 1, 'B': 2, 'Red': 0, 'Green': 1, 'Blue': 2}.get(name, 0)
        if g is None and up in {'TEX_COORD', 'NEW_GEOMETRY'}:
            return CTX['z'] if idx == 2 else 0.5
        return _c(sock(src, depth))[idx]
    if t in {'COMBXYZ', 'COMBINE_XYZ', 'COMBRGB', 'COMBINE_RGB', 'COMBINE_COLOR'}:
        return tuple(_f(sock(n.inputs[i], depth)) for i in range(3))
    if t == 'VECT_MATH':
        op = n.operation
        if op == 'DOT_PRODUCT':
            up = upstream_types(n.inputs[0]) | upstream_types(n.inputs[1])
            if g is None or ('NEW_GEOMETRY', 'Incoming') in up:
                return CTX['dot']
            a = _c(sock(n.inputs[0], depth)); b = _c(sock(n.inputs[1], depth))
            return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
        a = _c(sock(n.inputs[0], depth))
        if op == 'SCALE':
            s = _f(sock(n.inputs.get('Scale') or n.inputs[3], depth))
            return tuple(x * s for x in a)
        b = _c(sock(n.inputs[1], depth))
        if op == 'ADD': return tuple(x + y for x, y in zip(a, b))
        if op == 'SUBTRACT': return tuple(x - y for x, y in zip(a, b))
        if op == 'MULTIPLY': return tuple(x * y for x, y in zip(a, b))
        if op == 'LENGTH': return np.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])
        return a
    if t == 'MAPPING':
        v = _c(sock(n.inputs.get('Vector'), depth))
        loc = _c(sock(n.inputs.get('Location'), depth)) if n.inputs.get('Location') else (0, 0, 0)
        scl = _c(sock(n.inputs.get('Scale'), depth)) if n.inputs.get('Scale') else (1, 1, 1)
        return tuple(x * s + l for x, s, l in zip(v, scl, loc))
    if t in {'ATTRIBUTE', 'VERTEX_COLOR'}:
        nm = getattr(n, 'attribute_name', '') or getattr(n, 'layer_name', '')
        if g is not None and nm in g.get('attrs', {}):
            a = g['attrs'][nm]
            if a.ndim == 1:
                return a if name in {'Fac', 'Alpha'} else (a, a, a)
            return _f(tuple(a[:, i] for i in range(3))) if name == 'Fac' else tuple(a[:, i] for i in range(3))
        return 0.25 if name in {'Fac', 'Alpha'} else (0.25, 0.25, 0.25)
    if t in {'BRIGHTCONTRAST', 'GAMMA', 'HUE_SAT', 'CURVE_RGB', 'RGBTOBW', 'INVERT', 'CLAMP'}:
        if t == 'RGBTOBW': return _f(sock(n.inputs[0], depth))
        if t == 'INVERT':
            f = _f(sock(n.inputs[0], depth)); c = _c(sock(n.inputs[1], depth))
            return tuple(x * (1 - f) + (1 - x) * f for x in c)
        if t == 'CLAMP':
            return np.minimum(np.maximum(_f(sock(n.inputs[0], depth)), _f(sock(n.inputs[1], depth))), _f(sock(n.inputs[2], depth)))
        return sock(n.inputs['Color'] if 'Color' in n.inputs else n.inputs[0], depth)
    if t == 'LIGHT_FALLOFF':
        st = _f(sock(n.inputs.get('Strength'), depth))
        if name == 'Quadratic':
            return st
        return st * CTX['dist'] if name == 'Linear' else st * CTX['dist'] * CTX['dist']
    if t == 'BLACKBODY':
        k = _scalar(_f(sock(n.inputs[0], depth)))
        q = min(max((k - 800.0) / 6000.0, 0.0), 1.0)
        return (1.0, 0.3 + 0.65 * q, 0.05 + 0.9 * q * q)
    if t in {'BUMP', 'NORMAL_MAP', 'UVMAP'}:
        return (0.5, 0.5, 0.5)
    if t == 'OBJECT_INFO':
        return 0.5 if name == 'Random' else (0.5, 0.5, 0.5)
    if t == 'GROUP':
        tree = n.node_tree
        if tree:
            for gn in tree.nodes:
                if gn.type == 'GROUP_OUTPUT':
                    s = gn.inputs.get(name)
                    if s is not None:
                        return sock(s, depth)
    if out is not None and hasattr(out, 'default_value'):
        return default_of(out)
    return 0.5


def upstream_types(s, depth=0, acc=None):
    """bir soketin yukarı akışındaki düğüm türleri ve (tür, çıkış adı) çiftleri"""
    if acc is None:
        acc = set()
    if s is None or not s.is_linked or depth > 40:
        return acc
    lk = s.links[0]
    n = lk.from_node
    acc.add(n.type)
    acc.add((n.type, lk.from_socket.name))
    for i in n.inputs:
        upstream_types(i, depth + 1, acc)
    return acc


def with_ctx(fn, **kw):
    old = dict(CTX)
    CTX.update(kw)
    try:
        return fn()
    finally:
        CTX.clear()
        CTX.update(old)
