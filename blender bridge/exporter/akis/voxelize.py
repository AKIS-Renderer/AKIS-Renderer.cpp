# AKIŞ - CPU (numpy) üçgen -> voksel dönüştürücü
import numpy as np

_pattern_cache = {}
_img_avg_cache = {}


def _pattern(n):
    p = _pattern_cache.get(n)
    if p is None:
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing='ij')
        m = (i + j) <= n
        u = (i[m] / n).astype(np.float32)
        v = (j[m] / n).astype(np.float32)
        # merkez noktasını da ekle (n=1 durumunda üçgenin içini kapsamak için)
        u = np.append(u, np.float32(1 / 3))
        v = np.append(v, np.float32(1 / 3))
        p = (u, v)
        _pattern_cache[n] = p
    return p


def image_average(img):
    if img is None:
        return (1.0, 1.0, 1.0)
    key = (img.name, img.size[0], img.size[1])
    if key in _img_avg_cache:
        return _img_avg_cache[key]
    try:
        n = img.size[0] * img.size[1] * img.channels
        if n == 0:
            raise ValueError
        src, tmp = img, None
        if max(img.size) > 256:
            # büyük doku: önce küçült (8K bir dokunun tüm pikselleri float olarak ~1 GB eder)
            import bpy
            tmp = img.copy()
            tmp.scale(min(256, img.size[0]), min(256, img.size[1]))
            src = tmp
        try:
            n = src.size[0] * src.size[1] * src.channels
            a = np.empty(n, np.float32)
            src.pixels.foreach_get(a)
            a = a.reshape(-1, src.channels)
        finally:
            if tmp is not None:
                bpy.data.images.remove(tmp)
        avg = tuple(float(x) for x in a[:, :3].mean(axis=0)) if img.channels >= 3 else (float(a.mean()),) * 3
        if not img.is_float and img.colorspace_settings.name.lower().startswith('srgb'):
            pass  # blender pixels zaten doğrusal float olarak gelir
    except Exception:
        avg = (0.7, 0.7, 0.7)
    _img_avg_cache[key] = avg
    return avg


def voxelize(draws, origin, vs, dims, liquid_scale=1.0, vattr=None, inst=None):
    """draws: [(key, geo, M(4x4), mats)]. Döndürür: alb, nor, emi, liq dizileri (dz,dy,dx,4) float32"""
    dx, dy, dz = dims
    nvox = dx * dy * dz
    cnt = np.zeros(nvox, np.float64)
    acc = {k: None for k in ('ar', 'ag', 'ab', 'nx', 'ny', 'nz', 'er', 'eg', 'eb')}
    lcnt = np.zeros(nvox, np.float64)
    lacc = {k: None for k in ('lr', 'lg', 'lb')}
    origin = np.asarray(origin, np.float32)
    gmax = origin + vs * np.array(dims, np.float32)

    o_flat, o_alb, o_emi, o_nrm, l_flat, l_sig, o_rm = [], [], [], [], [], [], []
    for di, (key, geo, M, mats, fl) in enumerate(draws):
        if not (fl[1] or fl[2]) or (inst is not None and di in inst):
            continue
        P = geo.pos[geo.tris] @ M[:3, :3].T + M[:3, 3]
        tris = P.reshape(-1, 3, 3)
        T = tris.shape[0]
        if T == 0:
            continue
        tmin = tris.min(axis=1)
        tmax = tris.max(axis=1)
        keep = np.all(tmax >= origin, axis=1) & np.all(tmin <= gmax, axis=1)
        if not keep.any():
            continue
        tm = np.clip(geo.tri_mat, 0, len(mats) - 1)
        # malzeme başına özellikler
        kinds = np.array([{'opaque': 0, 'liquid': 1, 'volume': 2, 'thin': 2}[m['kind']] for m in mats])
        alb = np.zeros((len(mats), 3), np.float32)
        emi = np.zeros((len(mats), 3), np.float32)
        liq = np.zeros((len(mats), 3), np.float32)
        for i, m in enumerate(mats):
            b = np.array(m['base'][:3], np.float32)
            if m['tex'] is not None:
                b = b * np.array(image_average(m['tex']), np.float32)
            alb[i] = np.clip(b * (1.0 - m['metal']) + 0.5 * b * m['metal'], 0.0, 0.95)
            emi[i] = m['emit']
            liq[i] = -np.log(np.clip(b, 0.02, 1.0)) * liquid_scale + 0.02
        tri_kind = kinds[tm]
        if vattr is not None:
            # köşe başına malzeme -> üçgen başına ortalama
            VA = vattr[di]['A'][geo.tris].reshape(-1, 3, 4).mean(axis=1)
            VB = vattr[di]['B'][geo.tris].reshape(-1, 3, 4).mean(axis=1)
            tb = VA[:, :3]; tmet = VB[:, 3:4]
            tri_alb = np.clip(tb * (1.0 - tmet) + 0.5 * tb * tmet, 0.0, 0.95).astype(np.float32)
            tri_emi = VB[:, :3].astype(np.float32)
            tri_liq = (-np.log(np.clip(tb, 0.02, 1.0)) * liquid_scale + 0.02).astype(np.float32)
            tri_rm = np.stack([VA[:, 3], VB[:, 3]], 1).astype(np.float32)
        else:
            tri_alb = alb[tm]; tri_emi = emi[tm]; tri_liq = liq[tm]
            tri_rm = np.array([[m['rough'], m['metal']] for m in mats], np.float32)[tm]
        sel = keep & (tri_kind != 2)
        if not sel.any():
            continue
        tris = tris[sel]
        tm = tm[sel]
        tri_kind = tri_kind[sel]
        tri_alb = tri_alb[sel]; tri_emi = tri_emi[sel]; tri_liq = tri_liq[sel]; tri_rm = tri_rm[sel]
        has_emi = bool(tri_emi.any())
        A = tris[:, 0]
        e1 = tris[:, 1] - A
        e2 = tris[:, 2] - A
        nrm = np.cross(e1, e2)
        ln = np.linalg.norm(nrm, axis=1, keepdims=True)
        nrm = nrm / np.maximum(ln, 1e-12)
        edge = np.maximum(np.maximum(np.linalg.norm(e1, axis=1), np.linalg.norm(e2, axis=1)),
                          np.linalg.norm(tris[:, 2] - tris[:, 1], axis=1))
        nsub = np.clip(np.ceil(edge / (0.5 * vs)), 1, 1500).astype(np.int32)
        for n in np.unique(nsub):
            idx = np.nonzero(nsub == n)[0]
            u, v = _pattern(int(n))
            P_ = len(u)
            chunk = max(1, 3_000_000 // P_)
            for c0 in range(0, len(idx), chunk):
                ii = idx[c0:c0 + chunk]
                pts = A[ii, None, :] + e1[ii, None, :] * u[None, :, None] + e2[ii, None, :] * v[None, :, None]
                g = np.floor((pts - origin) * (1.0 / vs)).astype(np.int32)
                ok = (g[..., 0] >= 0) & (g[..., 0] < dx) & (g[..., 1] >= 0) & (g[..., 1] < dy) & (g[..., 2] >= 0) & (g[..., 2] < dz)
                flat = (g[..., 2].astype(np.int64) * dy + g[..., 1]) * dx + g[..., 0]
                tid = np.broadcast_to(np.arange(len(ii))[:, None], flat.shape)
                flat = flat[ok]
                tid = tid[ok]
                if flat.size == 0:
                    continue
                # aynı üçgenin aynı voksele düşen örneklerini tekilleştir (büyük üçgen baskınlığını azaltır)
                pair = np.unique(flat * len(ii) + tid)
                flat = pair // len(ii)
                tid = (pair % len(ii)).astype(np.int64)
                tri = ii[tid]
                k = tri_kind[tri]
                mi = tm[tri]
                o = k == 0
                if o.any():
                    to_ = tri[o]
                    o_flat.append(flat[o]); o_alb.append(tri_alb[to_]); o_nrm.append(nrm[to_]); o_rm.append(tri_rm[to_])
                    if has_emi:
                        o_emi.append((len(o_flat) - 1, tri_emi[to_]))
                l = k == 1
                if l.any():
                    l_flat.append(flat[l]); l_sig.append(tri_liq[tri[l]])
    if o_flat:
        f = np.concatenate(o_flat); aa = np.concatenate(o_alb); nn = np.concatenate(o_nrm)
        cnt = np.bincount(f, minlength=nvox).astype(np.float64)
        for ch, key2 in enumerate(('ar', 'ag', 'ab')):
            acc[key2] = np.bincount(f, weights=aa[:, ch], minlength=nvox)
        for ch, key2 in enumerate(('nx', 'ny', 'nz')):
            acc[key2] = np.bincount(f, weights=nn[:, ch], minlength=nvox)
        rm = np.concatenate(o_rm)
        acc['rough'] = np.bincount(f, weights=rm[:, 0], minlength=nvox)
        acc['metal'] = np.bincount(f, weights=rm[:, 1], minlength=nvox)
        for i, ee in o_emi:
            for ch, key2 in enumerate(('er', 'eg', 'eb')):
                b_ = np.bincount(o_flat[i], weights=ee[:, ch], minlength=nvox)
                acc[key2] = b_ if acc[key2] is None else acc[key2] + b_
    if l_flat:
        f = np.concatenate(l_flat); ll = np.concatenate(l_sig)
        lcnt = np.bincount(f, minlength=nvox).astype(np.float64)
        for ch, key2 in enumerate(('lr', 'lg', 'lb')):
            lacc[key2] = np.bincount(f, weights=ll[:, ch], minlength=nvox)

    shp = (dz, dy, dx, 4)
    A_ = np.zeros((nvox, 4), np.float32)
    N_ = np.zeros((nvox, 4), np.float32)
    E_ = np.zeros((nvox, 4), np.float32)
    L_ = np.zeros((nvox, 4), np.float32)
    oi = np.flatnonzero(cnt)
    if oi.size:
        inv = 1.0 / cnt[oi]
        for ch, k in enumerate(('ar', 'ag', 'ab')):
            A_[oi, ch] = acc[k][oi] * inv
        A_[oi, 3] = 1.0
        for ch, k in enumerate(('nx', 'ny', 'nz')):
            N_[oi, ch] = acc[k][oi] * inv
        N_[oi, 3] = acc['rough'][oi] * inv
        E_[oi, 3] = acc['metal'][oi] * inv
        for ch, k in enumerate(('er', 'eg', 'eb')):
            if acc[k] is not None:
                E_[oi, ch] = acc[k][oi] * inv
    li = np.flatnonzero(lcnt)
    if li.size:
        linv = 1.0 / lcnt[li]
        for ch, k in enumerate(('lr', 'lg', 'lb')):
            L_[li, ch] = lacc[k][li] * linv
    occ_count = int(oi.size)
    if li.size:
        # sıvının içini z sütunları boyunca doldur (bardak, havuz vb. için hacimsel soğurma)
        L4 = L_.reshape(shp)
        m = (lcnt > 0).reshape(dz, dy, dx)
        fill = (np.cumsum(m, axis=0) > 0) & (np.cumsum(m[::-1], axis=0)[::-1] > 0) & ~m
        colmax = L4[..., :3].max(axis=0)  # (dy,dx,3)
        zz, yy, xx = np.nonzero(fill)
        L4[zz, yy, xx, :3] = colmax[yy, xx]
        L_ = L4.reshape(-1, 4)
    return A_.reshape(shp), N_.reshape(shp), E_.reshape(shp), L_.reshape(shp), occ_count
