"""SON SİNYAL — doku üretici (numpy). Tüm dokular dikişsiz (periyodik) ve .blend içine gömülmek için PNG yazılır.
Kullanım: python3 dokular.py ÇIKTI_KLASÖRÜ"""
import os, sys, math
import numpy as np
from scipy.ndimage import gaussian_filter, zoom
from PIL import Image, ImageDraw, ImageFont

OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
rng = np.random.default_rng(7)


def fnoise(n, beta=2.0, seed=0, lo=2.0):
    """Periyodik 1/f^beta gürültüsü (FFT), [0,1] aralığında. lo: en düşük frekans (dikişsizlik için tam sayı)."""
    r = np.random.default_rng(seed)
    f = np.fft.fftfreq(n) * n
    fx, fy = np.meshgrid(f, f)
    fr = np.sqrt(fx ** 2 + fy ** 2)
    fr = np.maximum(fr, lo)
    amp = fr ** (-beta / 2)
    ph = np.exp(2j * np.pi * r.random((n, n)))
    x = np.real(np.fft.ifft2(amp * ph))
    x = (x - x.mean()) / (x.std() + 1e-9)
    return np.clip(0.5 + 0.17 * x, 0, 1)


def fbm(n, octaves=6, beta=2.0, seed=0, gain=0.5):
    acc = np.zeros((n, n))
    a, s = 1.0, seed
    tot = 0
    for o in range(octaves):
        z = fnoise(n // (2 ** (octaves - 1 - o)) if n // (2 ** (octaves - 1 - o)) >= 8 else 8, beta, s)
        acc += a * zoom(z, n / z.shape[0], order=3, mode='wrap')[:n, :n]
        tot += a; a *= gain; s += 101
    return np.clip(acc / tot, 0, 1)


def toimg(a, name, mode="RGB"):
    a = np.clip(a, 0, 1)
    if a.ndim == 2:
        im = Image.fromarray((a * 255 + 0.5).astype(np.uint8), "L")
    else:
        im = Image.fromarray((a * 255 + 0.5).astype(np.uint8), mode)
    im.save(os.path.join(OUT, name))
    return im


def normal_from_height(h, strength=2.0):
    """Teğet uzayı normal haritası (OpenGL/Y+ yukarı). h: [0,1] dikişsiz."""
    dx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * 0.5
    dy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * 0.5
    nx, ny, nz = -dx * strength, dy * strength, np.ones_like(h)
    l = np.sqrt(nx ** 2 + ny ** 2 + nz ** 2)
    return np.stack([nx / l * 0.5 + 0.5, ny / l * 0.5 + 0.5, nz / l * 0.5 + 0.5], -1)


def lerp(a, b, t):
    a, b, t = np.asarray(a, float), np.asarray(b, float), np.asarray(t, float)
    iscol = lambda x: x.ndim == 1 and x.shape[0] in (3, 4)
    t_ch = t.ndim >= 2 and t.shape[-1] in (1, 3, 4)      # maske zaten kanal eksenli mi
    out_ndim = max(a.ndim, b.ndim, t.ndim + (1 if ((iscol(a) or iscol(b)) and not t_ch) else 0))
    def fix(x, is_t=False):
        if x.ndim == out_ndim:
            return x
        if not is_t and x.ndim == 1:                              # renk -> (1,1,…,3)
            return x.reshape((1,) * (out_ndim - 1) + x.shape)
        if is_t and x.ndim == out_ndim - 1:                        # maske -> kanal eksenli
            return x[..., None]
        return x.reshape((1,) * (out_ndim - x.ndim) + x.shape)
    return fix(a) + (fix(b) - fix(a)) * fix(t, True)


def hexc(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)])


def srgb_to_lin(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def lin_to_srgb(c):
    c = np.clip(c, 0, 1).astype(np.float32)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


# ------------------------------------------------------------------ gökyüzü (eq dikdörtgen, doğrusal değerler -> sRGB PNG)
def sky(n=1024):
    W, H = n * 2, n
    v = (np.arange(H) + 0.5) / H                     # 0: tepe (zenit), 1: alt (nadir)
    u = (np.arange(W) + 0.5) / W
    el = ((0.5 - v) * np.pi).astype(np.float32)       # yükseltim (radyan), + yukarı
    EL = np.repeat(el[:, None], W, 1); AZ = np.repeat((u * 2 * np.pi)[None, :].astype(np.float32), H, 0)
    saz, sel = 0.62 * 2 * np.pi, math.radians(9)      # güneş: ufürum 0.62, yükselti 9°
    sz, cz = np.sin(sel), np.cos(sel)
    ang = np.arccos(np.clip(np.sin(EL) * sz + np.cos(EL) * cz * np.cos(AZ - saz), -1, 1)).astype(np.float32)
    t = np.clip(EL / math.radians(70), 0, 1)
    hor = np.array([1.30, 0.52, 0.22], np.float32); mid = np.array([0.30, 0.14, 0.14], np.float32); zen = np.array([0.035, 0.045, 0.085], np.float32)
    c = np.where((t < 0.25)[..., None], lerp(hor, mid, t / 0.25), lerp(mid, zen, (t - 0.25) / 0.75))
    # güneş çevresi parıltı ve disk (diskin asıl parlaklığı SUN ışığından gelir)
    glow = np.exp(-ang / 0.5)[..., None] * np.array([1.2, 0.55, 0.22], np.float32) + np.exp(-ang / 0.10)[..., None] * np.array([1.5, 1.0, 0.6], np.float32)
    c = c + glow * (EL > -0.02)[..., None]
    disk = (ang < 0.028)[..., None]
    c = c * (1 - disk) + disk * np.array([14.0, 10.0, 6.0], np.float32)   # HDR benzeri: PNG'de 1.0'e kırpılır, çevre dokusu için bulanıklaştırılmış olur
    # fırtına bulutları
    cl = fbm(1024, 7, 2.4, 11).astype(np.float32)
    cl = zoom(cl, (H / 1024, W / 1024), order=3, mode="wrap")
    band = np.clip((EL - 0.03) / 0.5, 0, 1) * np.clip((1.35 - EL) / 0.7, 0, 1)
    mask = np.clip((cl - 0.43) * 3.0, 0, 1) * band
    dark = np.array([0.045, 0.035, 0.04], np.float32); lit = np.array([1.1, 0.42, 0.16], np.float32)
    cloud = lerp(dark, lit, np.exp(-ang / 0.55) * 0.95 + 0.05)
    c = lerp(c, cloud, (mask * 0.93)[..., None])
    gnd = np.array([0.22, 0.13, 0.07], np.float32)    # alt yarımküre: kum (yansımalar için)
    c = np.where((EL < 0)[..., None], lerp(gnd * 0.5, gnd, np.clip(1 + EL / 1.2, 0, 1)), c)
    c = np.clip(c, 0, 1)
    c = lerp(c, np.array([0.9, 0.45, 0.22], np.float32), np.exp(-np.abs(EL) / 0.045)[..., None] * 0.4)   # ufuk tozu
    toimg(lin_to_srgb(np.clip(c, 0, 1)), "gokyuzu.png")


# ------------------------------------------------------------------ kum
def sand(n=1024):
    f = fbm(n, 7, 2.1, 21)
    # rüzgar dalgalanması: bükülmüş sinüs
    y, x = np.mgrid[0:n, 0:n] / n
    warp = fbm(n, 4, 2.0, 22)
    rip = np.sin((y * 14 + warp * 1.4 + x * 2.0) * 2 * np.pi) * 0.5 + 0.5
    rip = rip ** 1.5
    grain = fnoise(n, 0.3, 23)
    h = 0.55 * rip + 0.25 * f + 0.2 * grain
    dark, light = hexc("#b9834f"), hexc("#e8c58f")
    c = lerp(dark, light, (0.35 * rip + 0.65 * f)[..., None])
    c = c * (0.92 + 0.08 * grain[..., None])
    toimg(c, "kum_c.png"); toimg(0.82 + 0.12 * grain, "kum_r.png"); toimg(normal_from_height(h, 1.6), "kum_n.png")
    # çakıllı, koyu varyant (şehir zemini)
    g2 = fbm(n, 6, 1.6, 24)
    c2 = lerp(hexc("#5a5049"), hexc("#9a8a74"), g2[..., None]) * (0.9 + 0.1 * grain[..., None])
    toimg(c2, "zemin_c.png"); toimg(normal_from_height(0.6 * g2 + 0.4 * grain, 2.0), "zemin_n.png"); toimg(0.75 + 0.15 * grain, "zemin_r.png")


# ------------------------------------------------------------------ metal (panel çizgili, çizik, yıpranmış)
def metal_panel(n=1024, base="#6a6f74", rust="#7a3b16", rust_amount=0.0, panels=4, seed=31, name="metal", stripes=None, rust_col2="#b5561f"):
    f = fbm(n, 6, 2.0, seed)
    fine = fnoise(n, 0.4, seed + 1)
    # panel çizgileri
    y, x = np.mgrid[0:n, 0:n]
    cell = n // panels
    edge = np.minimum(x % cell, cell - 1 - x % cell)
    seam = np.clip(1 - edge / 3.0, 0, 1)
    per = zoom(rng.random((panels, panels)), cell, order=0, mode='wrap')[:n, :n]
    c = hexc(base)[None, None, :] * (0.86 + 0.14 * per[..., None]) * (0.93 + 0.07 * f[..., None]) * (0.97 + 0.03 * fine[..., None])
    if stripes:
        sc = hexc(stripes)
        sm = ((x // cell + y // cell) % 2 == 0) if stripes == "checker" else (((y % (cell * 2)) < cell // 3) & ((x % (cell * 4)) > cell))
        c = np.where(sm[..., None], sc[None, None, :] * (0.9 + 0.1 * f[..., None]), c)
    # pas: lekeli, kenar ve panel dikişlerinde yoğun
    rf = fbm(n, 7, 2.3, seed + 5)
    rd = np.clip((rf - (0.62 - rust_amount * 0.45)) * 4.0, 0, 1)
    rd = np.maximum(rd, seam * np.clip((rf - 0.45) * 3, 0, 1) * rust_amount * 2)
    rd = np.clip(rd, 0, 1)
    rc = lerp(hexc(rust), hexc(rust_col2), fbm(n, 5, 1.8, seed + 7)[..., None])
    c = lerp(c, rc, rd[..., None])
    # çizikler
    sc_ = np.zeros((n, n))
    for _ in range(140):
        x0, y0 = rng.integers(0, n, 2); a = rng.uniform(0, math.pi); L = rng.integers(8, 60)
        for k in range(L):
            xx, yy = int(x0 + k * math.cos(a)) % n, int(y0 + k * math.sin(a)) % n
            sc_[yy, xx] = 1
    sc_ = gaussian_filter(sc_, 0.7, mode='wrap')
    c = lerp(c, np.array([0.8, 0.8, 0.82]), np.clip(sc_ * 0.8, 0, 1) * (rd < 0.5))
    h = 0.5 * seam + 0.08 * fine + 0.1 * f + 0.25 * rd * f
    toimg(c, name + "_c.png"); toimg(normal_from_height(h, 1.5), name + "_n.png")
    r = np.clip(0.38 + 0.3 * f + 0.45 * rd - 0.25 * sc_, 0.05, 1)
    m = np.clip(0.95 - 0.85 * rd, 0, 1)
    toimg(np.stack([r, m, np.zeros_like(r)], -1), name + "_rm.png")
    return c


# ------------------------------------------------------------------ beton / cephe
def concrete(n=1024, base="#8a8178", seed=41, name="beton", stains=0.6):
    f = fbm(n, 7, 2.0, seed); fine = fnoise(n, 0.3, seed + 1)
    c = hexc(base)[None, None, :] * (0.8 + 0.25 * f[..., None]) * (0.94 + 0.06 * fine[..., None])
    # akıntı lekeleri (dikey)
    st = zoom(rng.random((8, n // 8)), (n / 8, 8), order=3, mode='wrap')[:n, :n]
    st = gaussian_filter(st, (30, 1.5), mode='wrap')
    st = np.clip((st - 0.5) * 3, 0, 1) * stains
    c = lerp(c, c * 0.55, st[..., None])
    # çatlaklar: sırtlı gürültü eşiği
    cr = np.abs(fbm(n, 6, 2.2, seed + 9) - 0.5)
    crack = np.clip(1 - cr / 0.006, 0, 1) * (fbm(n, 3, 2.0, seed + 3) > 0.5)
    c = lerp(c, c * 0.35, crack[..., None])
    # delikler / kabarmalar
    hole = np.clip((fbm(n, 5, 2.6, seed + 13) - 0.72) * 12, 0, 1)
    c = lerp(c, c * 0.25, hole[..., None])
    h = 0.5 * f + 0.2 * fine - 0.9 * crack - 0.6 * hole
    toimg(c, name + "_c.png"); toimg(normal_from_height(h, 2.2), name + "_n.png"); toimg(0.78 + 0.15 * f, name + "_r.png")


def facade(n=1024, base="#7d766d", seed=51, name="cephe"):
    """Bina cephesi: pencereli, yükseklik boyunca tekrar eder (v yönünde)."""
    W, H = n, n * 2
    f = fbm(n, 6, 2.0, seed)
    f = np.concatenate([f, f], 0)
    c = hexc(base)[None, None, :] * (0.82 + 0.22 * f[..., None])
    y, x = np.mgrid[0:H, 0:W]
    cw, ch = W // 4, H // 8          # 4 sütun, 8 kat
    wx0, wx1 = cw // 5, cw - cw // 5
    wy0, wy1 = ch // 4, ch - ch // 3
    win = ((x % cw) > wx0) & ((x % cw) < wx1) & ((y % ch) > wy0) & ((y % ch) < wy1)
    fl = zoom(rng.random((1, 4)), (1, cw), order=0)[:H, :W]
    fl = np.repeat(fl, H // W * 1, axis=0)[:H, :W]
    broke = zoom(rng.random((8, 4)), (ch, cw), order=0)[:H, :W] > 0.6
    glass = lerp(np.array([0.05, 0.07, 0.08]), np.array([0.02, 0.02, 0.025]), f[..., None])
    c = np.where(win[..., None] & ~broke[..., None], glass * (0.8 + 0.4 * f[..., None]), c)
    dark = np.array([0.015, 0.015, 0.018])
    c = np.where(win[..., None] & broke[..., None], dark, c)
    # çerçeve gölgesi + kiriş
    beam = (y % ch) < 6
    c = lerp(c, c * 0.7, beam[..., None])
    st = gaussian_filter(zoom(rng.random((16, 4)), (H / 16, cw), order=3)[:H, :W], (40, 2))
    c = lerp(c, c * 0.6, np.clip((st - 0.5) * 3, 0, 1)[..., None] * 0.7)
    h = 0.4 * f + 0.6 * (~win) - 0.3 * beam
    toimg(c, name + "_c.png"); toimg(normal_from_height(h, 2.0), name + "_n.png"); toimg(np.where(win, 0.25, 0.85)[..., None].repeat(3, -1), name + "_r.png")


def rock(n=1024, name="kaya"):
    f = fbm(n, 7, 1.9, 61); rid = 1 - np.abs(fbm(n, 6, 2.0, 62) - 0.5) * 2
    y, x = np.mgrid[0:n, 0:n]
    strat = np.sin((y / n * 9 + f * 0.8) * 2 * np.pi) * 0.5 + 0.5
    c = lerp(hexc("#6b4a33"), hexc("#c08a5c"), (0.5 * strat + 0.5 * f)[..., None]) * (0.85 + 0.15 * rid[..., None])
    toimg(c, name + "_c.png"); toimg(normal_from_height(0.4 * f + 0.3 * rid + 0.3 * strat, 2.5), name + "_n.png"); toimg(0.8 + 0.15 * f, name + "_r.png")


def decals(n=512):
    """Rover gövde etiketi: 'P-07' ve uyarı şeritleri (saydam zemin, emission kanalı)."""
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    try:
        fo = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 150)
        fs = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 34)
    except Exception:
        fo = fs = ImageFont.load_default()
    d.text((40, 60), "P-07", font=fo, fill=(235, 225, 200, 255))
    d.text((44, 230), "KEŞİF SINIFI", font=fs, fill=(235, 225, 200, 255))
    d.rectangle((40, 290, 300, 330), fill=(220, 170, 40, 255))
    for k in range(9):
        d.polygon([(40 + k * 40, 330), (60 + k * 40, 330), (80 + k * 40, 290), (60 + k * 40, 290)], fill=(30, 30, 30, 255))
    im.save(os.path.join(OUT, "etiket.png"))


sky()
sand()
metal_panel(1024, "#8a6a3a", "#6e3413", 0.75, 2, 71, "pas", stripes="#d9c9a2")
metal_panel(1024, "#4a4e52", "#5a2d12", 0.25, 4, 72, "govde", stripes=None)
metal_panel(1024, "#3c4047", "#4a2410", 0.18, 4, 73, "avci", stripes=None)
metal_panel(512, "#c9c4b4", "#6e3413", 0.5, 2, 74, "govde_acik")
metal_panel(1024, "#5a5f66", "#4a2a14", 0.55, 2, 75, "cop", stripes=None)
concrete(1024, "#8a8178", 41, "beton")
concrete(1024, "#5e5a55", 42, "beton_koyu", 0.9)
facade(1024, "#7d766d", 51, "cephe")
facade(1024, "#4f4a46", 52, "cephe_koyu")
rock()
decals()
print("dokular bitti:", sorted(os.listdir(OUT)))
