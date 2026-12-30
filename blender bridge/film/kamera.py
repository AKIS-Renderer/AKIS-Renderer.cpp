"""SON SİNYAL — kamera planları. Her plan: (f0, f1, fn(f) -> dict(pos, look, lens, fstop, odak, sars))."""
import math
import numpy as np
from mathutils import Vector, Matrix
import bpy
import kopru as K

SF = 1
H = K.H


def V(a): return Vector((float(a[0]), float(a[1]), float(a[2])))


def M4(a):
    m = Matrix.Identity(4)
    for i in range(4):
        for j in range(4): m[i][j] = float(a[i][j])
    return m


def sarsinti(f, amp, tohum=0.0):
    """El kamerası: birkaç frekansın toplamı (m ve radyan)."""
    if amp <= 0: return Vector((0, 0, 0)), 0.0, 0.0
    t = f / 24.0
    dx = 0.6 * K.vnoise(t * 0.9, tohum, 1) + 0.3 * K.vnoise(t * 2.3, tohum + 3, 2) + 0.1 * K.vnoise(t * 5.1, tohum + 7, 3)
    dy = 0.6 * K.vnoise(t * 1.1, tohum + 11, 4) + 0.3 * K.vnoise(t * 2.7, tohum + 13, 5) + 0.1 * K.vnoise(t * 4.7, tohum + 17, 6)
    dz = 0.6 * K.vnoise(t * 0.8, tohum + 23, 7) + 0.4 * K.vnoise(t * 3.1, tohum + 29, 8)
    return Vector((dx, dy, dz)) * amp, float(dz) * amp * 0.25, float(dx) * amp * 0.25


def yerel(M, p, konum, hedef):
    """Nesne çerçevesinde kamera: konum/hedef yerel, dünya konum/ bakış döner."""
    return M4(M[p]) @ V(konum), M4(M[p]) @ V(hedef)


class Plan:
    def __init__(self, f0, f1): self.f0, self.f1 = f0, f1
    def __call__(self, f): raise NotImplementedError


def statik(konum, hedef, lens=35, fstop=5.6, odak=0.0, sars=0.0, kayma=(0, 0, 0), tohum=0.0, lens_kayma=0.0, roll=0.0):
    def fn(f, R, W):
        t = (f - self_t[0]) / max(1, self_t[1] - self_t[0])
        p = V(konum) + V(kayma) * t; l = V(hedef)
        return dict(pos=p, look=l, lens=lens + lens_kayma * t, fstop=fstop, odak=odak or (l - p).length, sars=sars, tohum=tohum, roll=roll)
    return fn


def takip(kaynak, konum, hedef, lens=35, fstop=4.0, odak=0.0, sars=0.0, tohum=0.0, yerel_mi=True, look_kaynak=None, lens_kayma=0.0):
    """kaynak: 'R' (rover) ya da 'W' (avci) ya da sabit nokta (x,y,z). yerel_mi: konum/hedef kaynak çerçevesinde."""
    def fn(f, R, W):
        if kaynak == 'R': M = R["M"][f - SF]
        elif kaynak == 'W': M = W["M"][f - SF]
        else: M = np.eye(4); M[:3, 3] = kaynak
        if yerel_mi:
            p = M4(M) @ V(konum); l = M4(M) @ V(hedef)
        else:
            base = V(M[:3, 3]); p = base + V(konum); l = base + V(hedef)
        if look_kaynak == 'W': l = V(W["pos"][f - SF]) + V(hedef)
        if look_kaynak == 'R': l = V(R["pos"][f - SF]) + V(hedef)
        return dict(pos=p, look=l, lens=lens + lens_kayma * ((f - self_t[0]) / max(1, self_t[1] - self_t[0])), fstop=fstop, odak=odak or (l - p).length, sars=sars, tohum=tohum, roll=0.0)
    return fn


def karisim(a, b, f0, f1, g0, g1):
    """İki kamera işlevi arasında zamanla geçiş (orthogonal değil, basit lerp)."""
    def fn(f, R, W):
        t = min(1, max(0, (f - g0) / max(1, g1 - g0))); t = t * t * (3 - 2 * t)
        A = a(f, R, W); B = b(f, R, W)
        return dict(pos=A["pos"].lerp(B["pos"], t), look=A["look"].lerp(B["look"], t), lens=A["lens"] + (B["lens"] - A["lens"]) * t,
                    fstop=A["fstop"], odak=0.0, sars=A["sars"], tohum=A["tohum"], roll=0.0)
    return fn


self_t = [0, 0]
PLANLAR = []


def plan(f0, f1, fn):
    PLANLAR.append((f0, f1, fn))


def hz(x, y): return float(H(x, y))


def kur_planlar():
    # ---- 1. açılış: geniş, sis içinde kanyon ve kent; başlık
    plan(72, 480, statik((-318, -70, hz(-318, -70) + 24), (-160, 20, 6), 32, 8.0, kayma=(10, 6, -1.5), lens_kayma=4))
    # ---- 2. tekerler kadraja girer (alçak sabit)
    plan(480, 600, statik((-246, 7.5, hz(-246, 7.5) + 0.45), (-236, 9.5, hz(-236, 9.5) + 0.5), 40, 2.8, odak=6, sars=0.0))
    plan(600, 720, takip('R', (-4.6, 0.8, 2.0), (0, 0.2, 0.7), 40, 2.8, odak=5.0, sars=0.01))
    plan(720, 790, takip('R', (0.95, 1.75, 1.55), (0, 0.3, 1.38), 55, 2.0, odak=1.85))
    plan(790, 880, takip('R', (0, 0.7, 1.55), (0, 12, 0.5), 40, 2.8, odak=25))
    plan(880, 1000, takip((-207.6, 14.6, hz(-207.6, 14.6) + 0.5), (0, 0, 0), (0, 0, 0.6), 35, 2.8, odak=0, yerel_mi=False, look_kaynak='R'))
    plan(1000, 1080, takip('R', (1.6, 1.5, 1.3), (0.35, 0.9, 0.8), 50, 2.0, odak=1.6))
    plan(1080, 1300, takip('R', (1.3, 2.0, 1.3), (0, 0.4, 1.1), 50, 2.8, odak=2.2))
    plan(1300, 1360, statik((-228, 6, hz(-228, 6) + 2.6), (-262, 40, hz(-262, 40) + 2.6), 135, 2.8, sars=0.004))
    plan(1360, 1420, statik((-219.5, 11.0, hz(-219.5, 11.0) + 0.35), (-221, 12.5, hz(-221, 12.5) + 0.6), 50, 2.0, odak=2.5, sars=0.02))
    plan(1420, 1500, statik((-211.5, 10.5, hz(-211.5, 10.5) + 0.5), (-214, 12, hz(-214, 12) + 0.7), 35, 4.0, sars=0.01))
    # ---- avcı kalkar
    plan(1500, 1600, statik((-248, 24, hz(-248, 24) + 1.2), (-262, 40, hz(-262, 40) + 4), 28, 5.6, kayma=(1.5, -1, 0.3), sars=0.02))
    plan(1600, 1700, takip('W', (4.5, 9.5, 1.6), (0, 3.4, 0.0), 50, 2.8, odak=7.0, sars=0.01))
    plan(1700, 1730, takip('R', (-3.5, -4.0, 1.6), (2, 6, 1.0), 35, 4.0, sars=0.05))
    plan(1730, 1900, takip('R', (-6, -9, 3.5), (0, 4, 0.5), 32, 5.6, sars=0.02))
    plan(1900, 1990, takip('R', (0, -2.2, 1.4), (0, 8, 0.6), 28, 2.8, odak=6.0, sars=0.03))
    plan(1990, 2100, statik((-136, 7, hz(-136, 7) + 2.5), (-118, 0, 3), 35, 5.6, sars=0.01))
    plan(2100, 2200, takip('R', (0, 0.7, 1.55), (0, 12, 1.6), 60, 2.8, odak=30))
    plan(2200, 2250, statik((-97.5, 15.5, hz(-97.5, 15.5) + 0.6), (-98.5, -3.0, -2.0), 32, 4.0, sars=0.01))
    plan(2250, 2290, statik((-97.0, -13.0, hz(-97, -13) + 1.4), (-106, 6, 4), 30, 4.0, sars=0.02))
    plan(2290, 2350, statik((-96.5, -13.2, hz(-96.5, -13.2) + 1.6), (-99, 1.5, 2.0), 28, 4.0, sars=0.03))
    plan(2350, 2470, takip('R', (-7, -8, 2.6), (3, 5, 0.5), 35, 5.6, sars=0.015))
    plan(2470, 2600, statik((-62, 6, hz(-62, 6) + 5), (-44, -5, 1.5), 35, 5.6, sars=0.01))
    plan(2600, 2790, takip('R', (0.9, -1.2, 0.8), (0, 0.6, 0.9), 50, 2.0, odak=1.6, sars=0.006))
    plan(2790, 2850, statik((-45.5, -8.0, hz(-45.5, -8.0) + 0.5), (-44, -3, 3), 32, 4.0, sars=0.02))
    plan(2850, 2935, statik((-66, -1, hz(-66, -1) + 4.5), (-46, -8, 1.5), 30, 5.6, sars=0.05))
    plan(2935, 3100, takip('R', (-3.5, -1.5, 1.3), (1, 4, 0.6), 35, 2.8, odak=4, sars=0.03))
    plan(3100, 3250, statik((52, -9, 2.5), (25, 2, 1.5), 50, 4.0, sars=0.01))
    plan(3250, 3400, karisim(statik((165, 10, 1.0), (140, 0, 0.8), 40, 4.0), statik((165, 10, 9.0), (140, 0, 0.8), 40, 4.0), 3250, 3400, 3250, 3400))
    plan(3400, 3500, statik((150, -18, 3.0), (134, 1, 3), 35, 5.6, sars=0.01))
    plan(3500, 3580, takip('R', (0.7, 1.1, 1.3), (0, 0.3, 1.35), 60, 2.0, odak=1.2))
    plan(3580, 3660, takip('W', (2.2, 7.2, 0.4), (0, 3.5, -0.3), 60, 2.8, odak=4.0))
    plan(3660, 3680, statik((136, 8, 2.0), (128, -11, 4), 50, 4.0, sars=0.01))
    plan(3680, 3830, statik((150, 14, 2.0), (124, -10, 22), 28, 5.6, sars=0.02))
    plan(3830, 3920, statik((168, 10, 2.6), (141, 4, 1.5), 35, 4.0, sars=0.12))
    plan(3920, 4100, statik((190, 0, 8), (130, -4, 4), 40, 5.6, sars=0.008))
    plan(4100, 4200, takip('W', (3.5, 5.0, -1.0), (0, 3.4, -0.2), 70, 2.8, odak=4.5))
    plan(4200, 4400, takip('R', (-2.8, 1.5, 1.0), (0, 0, 0.7), 40, 2.8, odak=3.0, sars=0.02))
    plan(4400, 4650, statik((300, 20, hz(300, 20) + 2.0), (300, 40, 8), 45, 5.6, sars=0.006))
    plan(4650, 4800, takip('R', (-1.2, 1.6, 1.3), (0, 1.2, 1.0), 50, 2.0, odak=1.8))
    plan(4800, 4880, statik((318, 40, hz(318, 40) + 1.0), (330, 60, 25), 24, 5.6, sars=0.02))
    # ---- diğer gözler (telefoto)
    plan(4880, 4970, statik((329.5, 58.5, hz(329.5, 58.5) + 3.0), (285, 20, hz(285, 20) + 1.0), 85, 2.8))
    plan(4970, 5060, statik((215, -10, 3.5), (215, -40, hz(215, -40) + 1.0), 85, 2.8))
    plan(5060, 5150, statik((90, 12, 4.0), (90, 60, hz(90, 60) + 1.0), 85, 2.8))
    plan(5150, 5400, statik((360, 110, hz(360, 110) + 9), (330, 60, 12), 40, 5.6, sars=0.005))
    plan(5400, 5700, statik((250, 110, 18), (320, 50, 14), 45, 5.6, kayma=(-6, -10, 1), sars=0.004))
    plan(5700, 6240, karisim(statik((322, 48, hz(322, 48) + 1.4), (329, 59.2, hz(329, 59.2) + 1.1), 50, 2.8, odak=14), statik((290, 10, hz(290, 10) + 14), (329, 59, 16), 40, 5.6), 5700, 6240, 5820, 6200))
    return PLANLAR


def kamera_yaz(kamera, R, W, baslik_konum=None):
    kur_planlar()
    fr = list(range(SF, 7201))
    aktif = None
    for i, f in enumerate(fr):
        self_t[0], self_t[1] = f, f + 1
        for (f0, f1, fn) in PLANLAR:
            if f0 <= f <= f1: aktif = fn; self_t[0], self_t[1] = f0, f1; break
        if f < 72: aktif = PLANLAR[0][2]; self_t[0], self_t[1] = PLANLAR[0][0], PLANLAR[0][1]
        d = aktif(f, R, W)
        if f >= 6240:      # jenerik: sabit kara kutu içinde
            d = dict(pos=Vector((0, 0, 1000)), look=Vector((0, 0, 1000)) + Vector((0, 1, 0)), lens=40, fstop=8.0, odak=20, sars=0.0, tohum=0.0, roll=0.0)
        p, l = d["pos"], d["look"]
        sh, ry, rx = sarsinti(f, d["sars"], d["tohum"])
        p = p + sh
        kamera.location = p
        q = (l - p).to_track_quat('-Z', 'Y')
        kamera.rotation_euler = q.to_euler()
        if d["sars"] > 0:
            kamera.rotation_euler.rotate_axis('X', ry); kamera.rotation_euler.rotate_axis('Y', rx)
        if d["roll"]:
            kamera.rotation_euler.rotate_axis('Z', d["roll"])
        kamera.keyframe_insert("location", frame=f); kamera.keyframe_insert("rotation_euler", frame=f)
        kamera.data.lens = d["lens"]; kamera.data.keyframe_insert("lens", frame=f)
        kamera.data.dof.aperture_fstop = d["fstop"]; kamera.data.dof.keyframe_insert("aperture_fstop", frame=f)
        kamera.data.dof.focus_distance = d["odak"] or (l - p).length; kamera.data.dof.keyframe_insert("focus_distance", frame=f)
    # pozlama: karartma / açma
    sc = bpy.context.scene
    for f, e in ((1, -14.0), (72, -14.0), (150, 0.5), (6150, 0.5), (6240, -14.0), (6242, -14.0), (6250, 0.0), (7150, 0.0), (7200, -14.0)):
        sc.view_settings.exposure = e; sc.view_settings.keyframe_insert("exposure", frame=f)
    K.dogrusal_yap(sc.animation_data, kamera.animation_data, kamera.data.animation_data)
