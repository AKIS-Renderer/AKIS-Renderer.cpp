"""SON SİNYAL — animasyon fırını. Yollar, zaman çizelgesi, yürüyüş IK'sı, etkiler.
Her kare için durumu hesaplayıp diziye alır; sonra Blender'a anahtar kare olarak yazar."""
import math, json, random
import numpy as np
from mathutils import Vector, Matrix, Quaternion, Euler
import bpy
import kopru as K
import karakter as KR

FPS = 24
SF, EF = 1, 7200
D2R = math.pi / 180.0


def yumusat(v, pencere):
    """Hareketli ortalama (kenarlarda kısalır)."""
    if pencere <= 1: return v
    k = np.ones(pencere) / pencere
    pad = np.pad(v, (pencere // 2, pencere - 1 - pencere // 2), mode="edge")
    return np.convolve(pad, k, mode="valid")[:len(v)]


def ease(t): return t * t * (3 - 2 * t)


def ease_out(t): return 1 - (1 - t) ** 2.2


def ease_in(t): return t ** 2.4


class Yol:
    """(x, y, kare) noktalarından Catmull-Rom eğrisi; yay uzunluğu s ve kare→s zaman çizelgesi."""
    def __init__(self, noktalar):
        P = np.array([(p[0], p[1]) for p in noktalar], float); self.fr = np.array([p[2] for p in noktalar], float)
        seg = []
        n = len(P)
        for i in range(n - 1):
            p0 = P[max(i - 1, 0)]; p1 = P[i]; p2 = P[i + 1]; p3 = P[min(i + 2, n - 1)]
            t = np.linspace(0, 1, 60, endpoint=False)[:, None]
            seg.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t ** 2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
        seg.append(P[-1][None, :])
        self.pts = np.concatenate(seg, 0)
        d = np.linalg.norm(np.diff(self.pts, axis=0), axis=1)
        self.s = np.concatenate([[0], np.cumsum(d)])
        # her noktanın (kare noktası) s değeri: eğri üzerindeki en yakın örnek
        self.s_fr = []
        for p in P:
            self.s_fr.append(self.s[np.argmin(np.linalg.norm(self.pts - p, axis=1))])
        self.s_fr = np.array(self.s_fr); self.S = self.s[-1]

    def konum(self, s):
        s = np.clip(s, 0, self.S)
        x = np.interp(s, self.s, self.pts[:, 0]); y = np.interp(s, self.s, self.pts[:, 1])
        e = 0.5
        x2 = np.interp(s + e, self.s, self.pts[:, 0]); y2 = np.interp(s + e, self.s, self.pts[:, 1])
        return x, y, np.degrees(np.arctan2(x2 - x, y2 - y))

    def tablo(self, pencere=16):
        """Her kare için s (kare→s doğrusal, sonra yumuşatılmış)."""
        fr = np.arange(SF, EF + 1)
        s = np.interp(fr, self.fr, self.s_fr)
        s[fr < self.fr[0]] = self.s_fr[0]; s[fr > self.fr[-1]] = self.s_fr[-1]
        return yumusat(s, pencere)


def matris_u(cur, up):
    """İleri (birim) ve yukarı (birim) vektörlerden 4x4 dönüşüm (Y=ileri, Z=yukarı)."""
    up = np.asarray(up, float); cur = np.asarray(cur, float)
    cur = cur - up * np.dot(cur, up); cur /= np.linalg.norm(cur) + 1e-9
    r = np.cross(cur, up); r /= np.linalg.norm(r) + 1e-9
    up2 = np.cross(r, cur)
    M = np.eye(4); M[:3, 0] = r; M[:3, 1] = cur; M[:3, 2] = up2
    return M


def dondur_eksen(M, eksen, aci):
    R = Matrix.Rotation(aci, 4, eksen)
    M4 = Matrix.Identity(4)
    for i in range(4):
        for j in range(4): M4[i][j] = M[i][j]
    return np.array(M4 @ R)


# ------------------------------------------------------------------ zaman çizelgesi (kareler)
ROVER_YOL = Yol([
    (-262, 2, 300), (-250, 4, 420), (-238, 8, 520), (-226, 12, 600), (-220.5, 13.0, 700), (-220.5, 13.0, 800),
    (-212, 16, 900), (-207.8, 17.3, 1000), (-207.8, 17.3, 1420),
    (-212, 14, 1445), (-200, 8, 1472), (-185, 2, 1502), (-165, -1, 1542), (-145, 0, 1582), (-125, 0, 1622),
    (-115, -3, 1660), (-108, -6.5, 1690), (-108, -6.5, 2200),
    (-103, -5, 2218), (-101.2, -4.6, 2226), (-94.5, -3.4, 2244), (-90, -2.5, 2262),
    (-80, -1, 2292), (-60, -6, 2352), (-52, -9.5, 2400), (-47.0, -9.8, 2420), (-47.0, -9.8, 2850),
    (-42.5, -6.0, 2892), (-36, -3.5, 2935), (-20, -3, 2982), (0, 0, 3032), (30, 4, 3102), (60, 6, 3172),
    (90, 3, 3252), (115, 1, 3322), (135, 0, 3375), (148, 0, 3400), (148, 0, 3830),
    (144, 3, 3860), (141, 6, 3900), (141, 6, 4200), (160, 12, 4300), (200, 24, 4400), (240, 36, 4470),
    (280, 46, 4540), (315, 54, 4610), (329.0, 59.2, 4650), (329.0, 59.2, 7200),
])
AVCI_YOL = Yol([
    (-262, 40, 1420), (-258, 34, 1600), (-250, 30, 1640), (-235, 18, 1690), (-222, 10, 1730), (-205, 3, 1780),
    (-185, 0, 1820), (-165, -1, 1860), (-145, 0, 1900), (-128, 0, 1950), (-128, 0, 2210),
    (-118, 0, 2240), (-110, -1, 2270), (-104, -2, 2290), (-94, -2.5, 2330), (-88, -2, 2350),
    (-80, 0, 2372), (-62, -4, 2410), (-40, -1, 2470), (-40, -1, 2850),
    (-26, -1, 2900), (-10, 0, 2950), (10, 2, 3000), (40, 4, 3060), (70, 4, 3125), (95, 2, 3195), (112, 1, 3260), (120, 2, 3340), (120, 2, 7200),
])
# uçurumdan atlama (rover): 2226→2244 kareleri arasında x -101.2 → -94.5, havada
ROVER_ATLAYIS = (2226, 2244, 2.6)      # başlangıç, bitiş, tepe yüksekliği
AVCI_ATLAYIS = (2290, 2330, 5.0)
ROVER_SARKMA = (2850, 2892)            # halatla savrulma (hurda alanından kaçış)
ROVER_TAKLA = (3830, 3900)


def rover_durum(rover, olaylar):
    """Rover'un her karedeki dönüşümünü ve parça açılarını hesaplar."""
    fr = np.arange(SF, EF + 1); n = len(fr)
    s = ROVER_YOL.tablo(18)
    xs = np.zeros(n); ys = np.zeros(n); zs = np.zeros(n); hd = np.zeros(n)
    for i in range(n):
        xs[i], ys[i], hd[i] = ROVER_YOL.konum(s[i])
    v = np.gradient(s) * FPS                                   # m/s
    vz = yumusat(v, 9)
    Hs = K.H(xs, ys)
    # yön: yol teğeti; dururken son yön; senaryo dönüşleri
    head = hd.copy()
    for i in range(1, n):
        if abs(vz[i]) < 0.4: head[i] = head[i - 1]
    def dondur(f0, f1, hedef):
        i0, i1 = f0 - SF, f1 - SF
        h0 = head[i0]
        hedef = h0 + ((hedef - h0 + 180) % 360 - 180)
        for i in range(i0, i1 + 1):
            head[i] = h0 + (hedef - h0) * ease((fr[i] - f0) / (f1 - f0))
        for i in range(i1 + 1, n): head[i] = hedef
    dondur(3440, 3484, -114.0)        # meydanda avcıya (ve kolonlara) döner
    dondur(4236, 4272, 90.0)          # takladan sonra tekrar doğuya
    head_d = np.radians(head)
    fx, fy = np.sin(head_d), np.cos(head_d)
    # z: arazi + süspansiyon zıplaması; atlama ve takla
    heave = 0.03 * np.sin(fr * 1.9) * np.clip(vz / 6, 0, 1) + 0.02 * K.vnoise(fr / 3.0, 0.0, 9) * np.clip(vz / 4, 0, 1)
    zs = Hs + heave
    f0, f1, apex = ROVER_ATLAYIS
    air = (fr >= f0) & (fr <= f1)
    tt = (fr - f0) / (f1 - f0)
    zs[air] = np.maximum(zs[air], np.maximum(Hs[fr == f0][0], Hs[fr == f1][0])) + 4 * apex * (tt[air] * (1 - tt[air]))
    f0, f1 = ROVER_TAKLA
    tk = (fr >= f0) & (fr <= f1); ttk = (fr - f0) / (f1 - f0)
    zs[tk] = zs[tk] + 1.6 * 4 * ttk[tk] * (1 - ttk[tk])
    # yatış: hızlanma → burun kalkışı, dönüş → yatma
    acc = yumusat(np.gradient(vz) * FPS, 7)
    yaw_rate = yumusat(np.gradient(head) * FPS, 7)
    pitch = -acc * 0.025 + np.zeros(n); roll = -yaw_rate * 0.0025 * np.abs(vz)
    pitch[air] += np.radians(18) * (0.5 - tt[air]) * 2
    roll[tk] += 2 * math.pi * ease_out(ttk[tk])
    pitch[tk] += np.radians(25) * np.sin(math.pi * ttk[tk])
    M = np.zeros((n, 4, 4)); pos = np.stack([xs, ys, zs], 1)
    N = K.Hn(xs, ys)
    cur = np.stack([fx, fy, np.zeros(n)], 1)
    for i in range(n):
        Mi = matris_u(cur[i], N[i] if not (air[i] or tk[i]) else (0, 0, 1))
        if pitch[i] or roll[i]:
            Mi = dondur_eksen(Mi, 'Y', pitch[i]) if abs(pitch[i]) > 1e-6 else Mi
            Mi[:, :3] = (Mi[:, :3] @ np.array(Matrix.Rotation(roll[i], 3, 'Y')).T) if abs(roll[i]) > 1e-6 else Mi[:, :3]
        M[i] = Mi
    # takladan sonra hafif eğik kal (hasar)
    for i in range(ROVER_TAKLA[1] + 1 - SF, 4272 - SF + 1):
        M[i] = dondur_eksen(M[i], 'Y', math.radians(-6))
    pos[:, 2] = zs
    M[:, :3, 3] = pos                                      # öneleme: yerel kameralar ve uç konumları için
    # tekerler
    roll_ang = np.cumsum(vz) / FPS / 0.33
    wheel_off = np.stack([0.02 * K.vnoise(fr / 2.5, k * 3.1, 20 + k) * np.clip(vz / 5, 0, 1) for k in range(6)], 1)
    # bakış hedefleri (kare aralığı, hedef nokta, geçiş süresi)
    def P(x, y, dz=0.0): return np.array([x, y, float(K.H(x, y)) + dz])
    bakis = [(700, 1000, P(-206.8, 16.4, 1.0), 30), (1000, 1060, P(-206.8, 16.4, 1.0), 10),
             (1060, 1300, None, 20),            # çekirdek elde: pençe ucuna bakar (aşağıda doldurulur)
             (1300, 1420, P(-258, 34, 4.0), 8), (1472, 1560, P(-222, 10, 5.0), 20), (1700, 1760, P(-205, 3, 5.0), 20),
             (1990, 2060, P(-128, 0, 5.0), 20), (2110, 2200, P(-101, -4, 0.5), 20),
             (2600, 2700, P(-40, -1, 5.0), 30), (2790, 2900, P(-40, -1, 4.0), 8),
             (3440, 3660, P(120, 2, 5.0), 10), (3660, 3700, P(124, -16, 4.0), 6),
             (3920, 4200, P(124, -16, 20.0), 40), (4500, 4650, P(330, 60, 38.0), 30), (4650, 4800, P(330, 62.6, 2.1), 20),
             (4800, 7200, P(330, 60, 38.6), 30)]
    yaw = np.zeros(n); pitc = np.zeros(n)
    yaw_t = np.zeros(n); pitch_t = np.zeros(n)
    cur_yaw = 0.0; cur_pitch = 0.0
    arm = {}  # omuz, dirsek açıları (derece)
    omuz = np.full(n, 125.0); dirsek = np.full(n, 45.0)
    # kol senaryosu: (k0,k1,hedef_omuz,hedef_dirsek) geçişli
    def kol_git(f0, f1, o_, d_):
        i0, i1 = f0 - SF, f1 - SF
        o0, d0 = omuz[i0], dirsek[i0]
        t = np.linspace(0, 1, i1 - i0)
        omuz[i0:i1] = o0 + (o_ - o0) * ease(t); dirsek[i0:i1] = d0 + (d_ - d0) * ease(t)
        omuz[i1:] = o_; dirsek[i1:] = d_
    omuz[:] = 125.0; dirsek[:] = 45.0
    kol_git(960, 1010, 95.0, 8.0)      # uzan
    kol_git(1030, 1060, 55.0, 95.0)    # çekirdeği göğse çek
    kol_git(1290, 1330, 70.0, 110.0)   # alarm: çekirdeği sıkıca tut
    kol_git(3656, 3662, 30.0, 0.0)     # zıpkın fırlatır (ileri yukarı)
    kol_git(3672, 3720, 125.0, 45.0)
    kol_git(4740, 4790, 100.0, 20.0)   # çekirdeği yuvaya koyar
    kol_git(4800, 4860, 125.0, 45.0)
    tip = np.zeros((n, 3))             # pençe ucu (dünya)
    for i in range(n):
        Mk = Matrix.Identity(4)
        for r_ in range(4):
            for c_ in range(4): Mk[r_][c_] = M[i][r_, c_]
        F = Mk @ Matrix.Translation((0.3, 0.55, 0.8)) @ Matrix.Rotation(math.radians(omuz[i]), 4, 'X') @ Matrix.Translation((0, 0, 0.5)) \
             @ Matrix.Rotation(math.radians(dirsek[i]), 4, 'X') @ Matrix.Translation((0, 0, 0.58))
        tip[i] = np.array(F.translation)
        # bakış
        tgt = None
        for (a, b, pt, _) in bakis:
            if a <= fr[i] < b: tgt = tip[i] if pt is None else pt; break
        if tgt is None:
            yaw_t[i] = 0.0; pitch_t[i] = -0.08
        else:
            d_ = Vector(tgt) - (Mk @ Vector((0, 0.25, 1.3)))
            loc = np.array(Mk.to_3x3().inverted() @ d_)
            yaw_t[i] = math.atan2(loc[0], loc[1]); pitch_t[i] = math.atan2(loc[2], math.hypot(loc[0], loc[1]))
        yaw_t[i] = max(-2.4, min(2.4, yaw_t[i]))
        # yay-benzeri yumuşatma (hızlı geçiş)
        k = 0.35
        cur_yaw += (yaw_t[i] - cur_yaw) * k; cur_pitch += (pitch_t[i] - cur_pitch) * k
        yaw[i] = cur_yaw; pitc[i] = cur_pitch
        # sarsıntı: ön kameranın titreşimi hızla artar
        sh = 0.012 * np.clip(vz[i] / 8, 0, 1)
        yaw[i] += sh * K.vnoise(fr[i] / 1.7, 1.0, 31); pitc[i] += sh * K.vnoise(fr[i] / 1.7, 5.0, 32)
    # anten sallanması
    ant_x = 0.08 * np.clip(vz / 8, 0, 1) * K.vnoise(fr / 2.2, 0, 41) + 0.02 * K.vnoise(fr / 5.0, 3, 42)
    ant_y = 0.08 * np.clip(vz / 8, 0, 1) * K.vnoise(fr / 2.2, 7, 43)
    olay = olaylar
    def sars(f0, amp, uzun=30):
        t_ = (fr - f0); m = (t_ >= 0) & (t_ < uzun)
        ant_x[m] += amp * np.sin(t_[m] * 0.9) * (1 - t_[m] / uzun); ant_y[m] += amp * 0.7 * np.cos(t_[m] * 0.7) * (1 - t_[m] / uzun)
    sars(1310, 0.25, 90); sars(2790, 0.3, 40); sars(3830, 0.5, 70); sars(3836, 0.5, 70)
    # kafa sarsıntısı
    for f0, a in ((1310, 0.06), (2790, 0.08), (3830, 0.12), (3836, 0.12)):
        t_ = fr - f0; m = (t_ >= 0) & (t_ < 50)
        yaw[m] += a * np.sin(t_[m] * 0.8) * (1 - t_[m] / 50)
    return dict(fr=fr, pos=pos, M=M, v=vz, roll=roll_ang, woff=wheel_off, yaw=yaw, pitch=pitc, ant_x=ant_x, ant_y=ant_y,
                omuz=omuz, dirsek=dirsek, tip=tip, air=air, head=head, H=Hs)


def avci_durum(avci, olaylar):
    fr = np.arange(SF, EF + 1); n = len(fr)
    s = AVCI_YOL.tablo(20)
    xs = np.zeros(n); ys = np.zeros(n); hd = np.zeros(n)
    for i in range(n):
        xs[i], ys[i], hd[i] = AVCI_YOL.konum(s[i])
    v = yumusat(np.gradient(s) * FPS, 9)
    head = hd.copy()
    for i in range(1, n):
        if abs(v[i]) < 0.3: head[i] = head[i - 1]
    # ara sıra hedefe (rover'a) bakar: yön hafifçe rover'a döner
    Hs = K.H(xs, ys)
    # gövde yüksekliği: kalkışta çömelmiş → dik; çöküşte yere çöker
    zc = Hs + 5.0
    rise = np.clip((fr - 1420) / (1600 - 1420), 0, 1); zc -= 1.8 * (1 - ease(rise))
    fall = np.clip((fr - 3830) / (3920 - 3830), 0, 1); zc -= 2.9 * ease_out(fall)
    # yürüme salınımı
    zc += 0.12 * np.abs(np.sin(np.cumsum(v) / FPS / 2.0)) * np.clip(v / 6, 0, 1)
    f0, f1, apex = AVCI_ATLAYIS
    tt = np.clip((fr - f0) / (f1 - f0), 0, 1); air = (fr >= f0) & (fr <= f1)
    zc[air] = np.maximum(Hs[fr == f0][0], Hs[fr == f1][0]) + 5.0 + 2 * apex * (tt[air] * (1 - tt[air]) * 4)
    acc = yumusat(np.gradient(v) * FPS, 9)
    pitch = -acc * 0.012
    pitch[air] += math.radians(-12) * (0.5 - tt[air]) * 2
    yaw_rate = yumusat(np.gradient(head) * FPS, 9)
    roll = -yaw_rate * 0.004 * np.abs(v)
    M = np.zeros((n, 4, 4)); pos = np.stack([xs, ys, zc], 1)
    N = K.Hn(xs, ys)
    for i in range(n):
        Mi = matris_u((math.sin(math.radians(head[i])), math.cos(math.radians(head[i])), 0), N[i] if not air[i] else (0, 0, 1))
        if abs(pitch[i]) > 1e-6: Mi = dondur_eksen(Mi, 'Y', pitch[i])
        if abs(roll[i]) > 1e-6: Mi[:, :3] = Mi[:, :3] @ np.array(Matrix.Rotation(roll[i], 3, 'Y')).T
        M[i] = Mi
    M[:, :3, 3] = pos
    # ---- bacaklar: yürüyüş (çapraz çiftler), iki kemik IK
    KAL = KR.KALCA; L1, L2 = KR.L1, KR.L2
    T = np.clip(5.0 / np.maximum(v, 0.1), 0.5, 1.6)             # adım döngüsü (s)
    feet = np.zeros((4, n, 3)); uyluk_M = np.zeros((4, n, 4, 4)); kaval_M = np.zeros((4, n, 4, 4)); ayak_M = np.zeros((4, n, 4, 4))
    plant = np.zeros((4, 3)); prev = np.zeros((4, 3)); nxt = np.zeros((4, 3)); phase_off = (0.0, 0.5, 0.5, 0.0)
    last_p = np.zeros(4); adimlar = []
    for i in range(n):
        Mk = Matrix.Identity(4)
        for r_ in range(4):
            for c_ in range(4): Mk[r_][c_] = M[i][r_, c_]
        moving = v[i] > 0.4 and not air[i]
        if i == 0:
            for k in range(4):
                hp = np.array((Mk @ Vector((KAL[k][0] * 1.3, KAL[k][1] * 1.2, -0.4))))[:3]
                plant[k] = np.array([hp[0], hp[1], float(K.H(hp[0], hp[1]))]); prev[k] = nxt[k] = plant[k]
        for k in range(4):
            hx, hy = KAL[k]
            hip = np.array(Mk @ Vector((hx, hy, -0.4)))[:3]
            if moving:
                Tfr = T[i] * FPS
                p = ((fr[i] * 1.0) / Tfr + phase_off[k]) % 1.0
                if p >= 0.62:
                    if last_p[k] < 0.62 or last_p[k] > p:      # salınım başladı
                        prev[k] = plant[k]
                        R = np.array(Mk.to_3x3())
                        home = pos[i] + R @ np.array((hx, hy, 0.0))
                        vel = np.array([math.sin(math.radians(head[i])), math.cos(math.radians(head[i])), 0]) * v[i]
                        tgt = home + vel * (0.38 * T[i])
                        nxt[k] = np.array([tgt[0], tgt[1], float(K.H(tgt[0], tgt[1]))])
                        adimlar.append((int(fr[i]), float(nxt[k][0]), float(nxt[k][1]), k))
                    ts = (p - 0.62) / 0.38
                    f_ = prev[k] + (nxt[k] - prev[k]) * ease(ts) + np.array((0, 0, 1.6 * math.sin(math.pi * ts)))
                else:
                    f_ = plant[k] if not np.all(plant[k] == 0) else nxt[k]
                    if last_p[k] >= 0.62: plant[k] = nxt[k]
                last_p[k] = p
                foot = f_
            else:
                R = np.array(Mk.to_3x3())
                home = pos[i] + R @ np.array((hx, hy, 0.0))
                foot = np.array([home[0], home[1], float(K.H(home[0], home[1]))])
                if i > 0 and v[i - 1] > 0.4:                  # yeni durdu: ayaklar home'a kayar
                    foot = feet[k, i - 1] * 0.6 + foot * 0.4
                plant[k] = prev[k] = nxt[k] = foot; last_p[k] = 0.0
            if air[i]:                                        # havada bacaklar toplanır
                foot = np.array(Mk @ Vector((hx, hy, -3.2)))[:3]
            ankle = foot + np.array((0, 0, 0.42))
            d = ankle - hip; L = float(np.linalg.norm(d)); L = min(L, L1 + L2 - 0.08)
            dh = d / (np.linalg.norm(d) + 1e-9)
            a = math.acos(max(-1, min(1, (L1 * L1 + L * L - L2 * L2) / (2 * L1 * L))))
            side = np.array(Mk.to_3x3() @ Vector((1 if hx > 0 else -1, 0, 0)))
            axis = np.cross(dh, side); axis /= (np.linalg.norm(axis) + 1e-9)
            kd = Matrix.Rotation(-a, 3, Vector(axis)) @ Vector(dh)
            knee = hip + np.array(kd) * L1
            uyluk_M[k, i] = np.array(Matrix.Translation(hip) @ Vector((0, 0, 1)).rotation_difference(Vector(knee - hip)).to_matrix().to_4x4())
            kaval_M[k, i] = np.array(Matrix.Translation(knee) @ Vector((0, 0, 1)).rotation_difference(Vector(ankle - knee)).to_matrix().to_4x4())
            yaw = math.radians(head[i])
            ayak_M[k, i] = np.array(Matrix.Translation(ankle) @ Matrix.Rotation(yaw, 4, 'Z'))
            feet[k, i] = foot
    return dict(fr=fr, pos=pos, M=M, v=v, head=head, feet=feet, uyluk=uyluk_M, kaval=kaval_M, ayak=ayak_M, adimlar=adimlar, H=Hs)


# ------------------------------------------------------------------ anahtar kare yazımı
def yaz_kareler(rover, avci, R, W, diger, efekt, olaylar):
    fr = R["fr"]
    kok = rover["kok"]
    def M4(a):
        m = Matrix.Identity(4)
        for i in range(4):
            for j in range(4): m[i][j] = float(a[i][j])
        return m
    for i, f in enumerate(fr):
        kok.location = Vector(R["pos"][i]); kok.rotation_euler = M4(R["M"][i]).to_euler('XYZ')
        kok.keyframe_insert("location", frame=f); kok.keyframe_insert("rotation_euler", frame=f)
        for k, g in enumerate(rover["tekerler"]):
            g.rotation_euler = (float(R["roll"][i]), 0, 0); g.location = (g.location.x, g.location.y, 0.33 + float(R["woff"][i, k]))
            g.keyframe_insert("rotation_euler", frame=f); g.keyframe_insert("location", frame=f)
        rover["boyun"].rotation_euler = (0, 0, float(R["yaw"][i])); rover["boyun"].keyframe_insert("rotation_euler", frame=f)
        rover["kafa"].rotation_euler = (float(R["pitch"][i]), 0, 0); rover["kafa"].keyframe_insert("rotation_euler", frame=f)
        rover["anten"].rotation_euler = (float(R["ant_x"][i]), float(R["ant_y"][i]), 0); rover["anten"].keyframe_insert("rotation_euler", frame=f)
        rover["omuz"].rotation_euler = (math.radians(float(R["omuz"][i])), 0, 0); rover["omuz"].keyframe_insert("rotation_euler", frame=f)
        rover["dirsek"].rotation_euler = (math.radians(float(R["dirsek"][i])), 0, 0); rover["dirsek"].keyframe_insert("rotation_euler", frame=f)
    aw = avci["kok"]
    for i, f in enumerate(W["fr"]):
        aw.location = Vector(W["pos"][i]); aw.rotation_euler = M4(W["M"][i]).to_euler('XYZ')
        aw.keyframe_insert("location", frame=f); aw.keyframe_insert("rotation_euler", frame=f)
        for k, b in enumerate(avci["bacaklar"]):
            for key, ob in (("uyluk", b["uyluk"]), ("kaval", b["kaval"]), ("ayak", b["ayak"])):
                m = M4(W[key][k, i]); ob.matrix_world = m
                ob.keyframe_insert("location", frame=f); ob.keyframe_insert("rotation_euler", frame=f)
            for key, ob in (("uyluk", b["diz"]), ("kaval", b["kalca"])):
                pass
            knee = Vector(W["kaval"][k, i][:3, 3]); hip = Vector(W["uyluk"][k, i][:3, 3])
            b["diz"].location = knee; b["diz"].keyframe_insert("location", frame=f)
            b["kalca"].location = hip; b["kalca"].keyframe_insert("location", frame=f)
    print("KARELER yazıldı", flush=True)


def yaz_isiklar(rover, avci, efekt, olaylar):
    """Işık enerjileri ve emisyon güçleri: yalnız değişim karelerinde anahtar."""
    def seri(owner, path, noktalar):
        for f, val in noktalar:
            setattr(owner, path, val)
            if hasattr(owner, "keyframe_insert"):
                owner.keyframe_insert(path, frame=f)
    def dugum(mat, ad, noktalar):
        s = mat.node_tree.nodes["Principled BSDF"].inputs[ad]
        for f, val in noktalar:
            s.default_value = val; s.keyframe_insert("default_value", frame=f)
    # rover farları ve gözü
    fener = [(1, 0.0), (300, 0.0), (330, 260.0), (2520, 260.0), (2540, 0.0), (2820, 0.0), (2835, 260.0), (3830, 260.0), (3840, 40.0), (3960, 40.0), (4300, 160.0), (7200, 160.0)]
    seri(rover["far_isik"].data, "energy", fener)
    goz = [(1, 0.15), (290, 0.15), (320, 1.3), (2520, 1.3), (2545, 0.08), (2825, 0.08), (2840, 1.3), (3830, 1.3), (3860, 0.5), (7200, 0.5)]
    dugum(rover["goz_m"], "Emission Strength", goz)
    # anten ucu: kırmızı yanıp söner
    uc = []
    for f in range(300, 7200, 48): uc += [(f, 5.0), (f + 12, 0.0)]
    dugum(rover["anten_uc_m"], "Emission Strength", [(1, 0.0)] + uc + [(7200, 0.0)])
    # avcı gözü: 1300'de titreyerek yanar
    k = [(1, 0.0), (1298, 0.0), (1302, 3.0), (1308, 0.0), (1314, 3.0), (1320, 0.8), (1326, 3.0), (4100, 3.0), (4120, 0.3), (4130, 3.0), (4150, 0.0), (7200, 0.0)]
    dugum(avci["goz_m"], "Emission Strength", k)
    spot = [(1, 0.0), (1600, 0.0), (1640, 1800.0), (4100, 1800.0), (4150, 0.0), (7200, 0.0)]
    seri(avci["goz_isik"].data, "energy", spot)
    # namlu şarjı: her atıştan önce parlar
    atislar = [o for o in olaylar if o["tur"] == "atis"]
    nm = [(1, 0.0)]
    for o in atislar:
        f0 = o["kare"] - 26
        nm += [(f0, 0.0), (o["kare"] - 4, 12.0), (o["kare"], 0.0)]
    nm.append((7200, 0.0)); dugum(avci["namlu_m"], "Emission Strength", nm)
    # kredi ışıkları (mermi, patlama) olaylarda
    for (o, l) in efekt["mermi"]:
        seri(l.data, "energy", [(1, 0.0), (7200, 0.0)])
    for (o, l) in efekt["patlama"]:
        seri(l.data, "energy", [(1, 0.0), (7200, 0.0)])


def yaz_iz_hacimleri(rover, avci, R, W):
    """Rover ve avcı için arkalarından süzülen toz bulutu (hacim kutusu): yoğunluk hızla orantılı."""
    for (kok, hiz, k, z0) in ((rover["kok"], R["v"], 0.055, 0.9), (avci["kok"], W["v"], 0.035, 2.5)):
        ob = rover["iz"] if kok is rover["kok"] else avci["iz"]
        dens = ob.data.materials[0].node_tree.nodes["hacim"].inputs["Density"]
        for f in range(SF, EF + 1, 3):
            dens.default_value = float(min(1.0, hiz[f - SF] / 10.0) * k); dens.keyframe_insert("default_value", frame=f)


def yaz_olaylar(efekt, olaylar):
    """Mermi, patlama, toz, moloz havuzlarına olay başına anahtar yazar."""
    n_m, n_p, n_t, n_e = len(efekt["mermi"]), len(efekt["patlama"]), len(efekt["toz"]), len(efekt["enk"])
    say = {"atis": 0, "patlama": 0, "toz": 0, "enk": 0}
    for o in olaylar:
        if o["tur"] not in ("atis", "patlama", "toz", "enk", "hacim"):
            continue                                   # havuz dışı olaylar (kule, fener...) ozel_olaylar'da
        f = int(o["kare"]); p = Vector(o["pos"])
        if o["tur"] == "atis":
            m, l = efekt["mermi"][say["atis"] % n_m]; say["atis"] += 1
            m0 = Vector(o["kaynak"]); f1 = f + o["sure"]
            for ff, pp in ((f - 1, m0), (f, m0), (f1, p), (f1 + 1, p)):
                m.location = pp; m.scale = (1, 1, 2.2); m.keyframe_insert("location", frame=ff); m.keyframe_insert("scale", frame=ff)
                l.location = pp; l.keyframe_insert("location", frame=ff)
            K.gizle(m); m.keyframe_insert("location", frame=f1 + 2); m.keyframe_insert("scale", frame=f1 + 2)
            for ff, e in ((f - 1, 0.0), (f, 900.0), (f1, 900.0), (f1 + 1, 0.0), (7200, 0.0)):
                l.data.energy = e; l.data.keyframe_insert("energy", frame=ff)
        elif o["tur"] == "patlama":
            s, l = efekt["patlama"][say["patlama"] % n_p]; say["patlama"] += 1
            boy = o.get("boy", 3.0); om = o.get("omur", 16)
            for ff, sc in ((f - 1, 0.001), (f, 0.3), (f + 3, boy), (f + om, 0.001), (7200, 0.001)):
                s.location = p; s.scale = (sc, sc, sc); s.keyframe_insert("location", frame=ff); s.keyframe_insert("scale", frame=ff)
            for ff, e in ((f - 1, 0.0), (f, 700.0 * boy / 3), (f + 6, 300.0 * boy / 3), (f + om, 0.0), (5200, 0.0)):
                l.location = p; l.data.energy = e; l.keyframe_insert("location", frame=ff); l.data.keyframe_insert("energy", frame=ff)
        elif o["tur"] == "toz":
            t = efekt["toz"][say["toz"] % n_t]; say["toz"] += 1
            boy = o.get("boy", 2.0); om = int(o.get("omur", 50)); yks = o.get("yukseklik", 1.0); rsg = random.Random(f * 7 + say["toz"])
            drift = Vector((0.03 * rsg.random(), -0.015 * rsg.random(), 0.0))
            mat = t.data.materials[0]; al = mat.node_tree.nodes["Principled BSDF"].inputs["Alpha"]
            K.gizle(t); t.keyframe_insert("location", frame=f - 1); t.keyframe_insert("scale", frame=f - 1)
            for a in range(0, om + 1, 2):
                u = a / om
                t.location = p + Vector((0, 0, yks * u)) + drift * a
                sc = boy * (0.25 + 0.75 * math.sqrt(u)) * rsg.uniform(0.9, 1.1)
                t.scale = (sc, sc, sc * 0.8)
                t.keyframe_insert("location", frame=f + a); t.keyframe_insert("scale", frame=f + a)
                al.default_value = (1 - u ** 1.6) * 0.85; al.keyframe_insert("default_value", frame=f + a)
            K.gizle(t); t.keyframe_insert("location", frame=f + om + 2); t.keyframe_insert("scale", frame=f + om + 2)
            al.default_value = 0.0; al.keyframe_insert("default_value", frame=f + om + 2)
        elif o["tur"] == "hacim":
            h = efekt["hacim"][say.get("hacim", 0) % len(efekt["hacim"])]; say["hacim"] = say.get("hacim", 0) + 1
            boy = o["boy"]; om = int(o["omur"]); yog = o["yogunluk"]
            dens = h.data.materials[0].node_tree.nodes["hacim"].inputs["Density"]
            K.gizle(h); h.keyframe_insert("location", frame=f - 1); h.keyframe_insert("scale", frame=f - 1)
            dens.default_value = 0.0; dens.keyframe_insert("default_value", frame=f - 1)
            for a_ in range(0, om + 1, 4):
                u = a_ / om
                buy = 0.35 + 0.65 * (1 - (1 - u) ** 2)
                h.location = Vector(o["pos"]) + Vector((0, 0, 2.5 * u)) + Vector((0.6 * u * (f % 2 - 0.5), 0, 0))
                h.scale = (boy[0] * buy, boy[1] * buy, boy[2] * buy)
                h.keyframe_insert("location", frame=f + a_); h.keyframe_insert("scale", frame=f + a_)
                dens.default_value = yog * (1.0 if u < 0.12 else (1 - (u - 0.12) / 0.88) ** 1.4)
                dens.keyframe_insert("default_value", frame=f + a_)
            dens.default_value = 0.0; dens.keyframe_insert("default_value", frame=f + om + 2)
            K.gizle(h); h.keyframe_insert("location", frame=f + om + 2); h.keyframe_insert("scale", frame=f + om + 2)
        elif o["tur"] == "enk":
            e = efekt["enk"][say["enk"] % n_e]; say["enk"] += 1
            rsg = random.Random(f * 13 + say["enk"])
            vel = Vector(o.get("vel", (rsg.uniform(-1, 1) * 6, rsg.uniform(-1, 1) * 6, rsg.uniform(6, 14))))
            g = 9.8; om = o.get("omur", 60)
            K.gizle(e); e.keyframe_insert("location", frame=f - 1); e.keyframe_insert("rotation_euler", frame=f - 1)
            for a in range(0, om + 1, 2):
                tt = a / FPS
                pp = p + vel * tt + Vector((0, 0, -0.5 * g * tt * tt))
                zg = float(K.H(pp.x, pp.y)) + 0.15
                if pp.z < zg: pp.z = zg
                e.location = pp; e.rotation_euler = (tt * rsg.uniform(2, 6), tt * rsg.uniform(2, 6), tt * rsg.uniform(2, 6))
                e.keyframe_insert("location", frame=f + a); e.keyframe_insert("rotation_euler", frame=f + a)
            K.gizle(e); e.keyframe_insert("location", frame=f + om + 2)


def olaylari_kur(R, W, rover, efekt, enk_obj, sutun, kolonlar, harpu, kule_kok, cekirdek, cek_isik, fn_isin, fn_goz_m, fn_isik, diger, DIGER):
    """Senaryo olayları: atışlar, patlamalar, toz, moloz, kule, fener."""
    olay = []
    def P(x, y, dz=0.0): return (float(x), float(y), float(K.H(x, y)) + dz)
    def wp(i): return tuple(W["pos"][i])
    # avcı topu namlusu (kare → dünya konumu): gövde dönüşümünden
    def namlu(f):
        i = f - SF; m = W["M"][i]
        return tuple(np.array(m)[:3, :3] @ np.array((0.55, 4.6, -0.75)) + W["pos"][i])
    # atışlar: (kare, hedef nokta)
    atis = [(1700, None, 2.5), (1800, None, 3.0), (1860, None, 3.5), (2270, (-108, -6.5, 1.5), 3.0), (2850, (-47.0, -9.8, 1.0), 5.0), (3255, None, 5.0), (3330, None, 4.0)]
    for (f, hedef, boy) in atis:
        if hedef is None:
            # rover'ın birkaç kare sonraki konumu yakınına (ıskalayarak) düşer
            i = min(f + 12 - SF, len(W["fr"]) - 1)
            rp = R["pos"][i]; rsg = random.Random(f)
            hedef = (rp[0] + rsg.choice([-1, 1]) * rsg.uniform(6, 10), rp[1] + rsg.choice([-1, 1]) * rsg.uniform(3, 8), 0.5)
        p = P(hedef[0], hedef[1], hedef[2])
        olay.append(dict(tur="atis", kare=f, kaynak=namlu(f), pos=p, sure=12, boy=boy))
        olay.append(dict(tur="patlama", kare=f + 12, pos=p, boy=boy, omur=18))
        olay.append(dict(tur="hacim", kare=f + 12, pos=(p[0], p[1], p[2] + boy * 0.6), boy=(boy * 2.2, boy * 2.2, boy * 1.6), omur=110, yogunluk=0.05))
        for k in range(8):
            olay.append(dict(tur="enk", kare=f + 12, pos=p, omur=70))
    # zıpkın: kolonlara
    i = 3660 - SF; uj = R["tip"][i]
    olay.append(dict(tur="zipkin", kare=3660, kaynak=tuple(uj), pos=(124.0, -11.2, 4.0), sure=8))
    olay.append(dict(tur="kolon", kare=3668))
    olay.append(dict(tur="kule", kare=3672))
    # kule çöküşü: gövde boyunca dev toz dalgası
    olay.append(dict(tur="hacim", kare=3830, pos=(124.0, 4.0, 5.0), boy=(30, 60, 16), omur=420, yogunluk=0.045))
    olay.append(dict(tur="hacim", kare=3834, pos=(141.0, 6.0, 2.0), boy=(16, 16, 8), omur=300, yogunluk=0.04))
    for k in range(14):
        olay.append(dict(tur="enk", kare=3830, pos=(124.0 + random.uniform(-5, 5), -8 + random.uniform(-3, 3), 1.0), omur=90, vel=(random.uniform(-10, 10), random.uniform(-8, 8), random.uniform(8, 18))))
    olay.append(dict(tur="patlama", kare=3830, pos=(124.0, -8.0, 1.5), boy=1.0, omur=8))
    # (teker/adım tozu: iz bulutu hacimleri rover ve avcıya bağlı, bak. yaz_iz_hacimleri)
    # kalkış: avcı kumdan silkinir (tek geniş bulut)
    x0, y0 = wp(1500 - SF)[0], wp(1500 - SF)[1]
    olay.append(dict(tur="hacim", kare=1430, pos=(x0, y0, float(K.H(x0, y0)) + 2.0), boy=(16, 16, 8), omur=200, yogunluk=0.035))
    # kaya sütunu kırılır
    olay.append(dict(tur="hacim", kare=2246, pos=(-111, 8, float(K.H(-111, 8)) + 4), boy=(10, 10, 9), omur=130, yogunluk=0.05))
    olay.append(dict(tur="sutun", kare=2246))
    # iniş bulutları (avcı atlama inişi, rover inişi)
    olay.append(dict(tur="hacim", kare=2330, pos=wp(2330 - SF)[:2] + (float(K.H(wp(2330 - SF)[0], wp(2330 - SF)[1])) + 2.0,), boy=(18, 18, 9), omur=160, yogunluk=0.04))
    olay.append(dict(tur="hacim", kare=2244, pos=(R["pos"][2244 - SF][0], R["pos"][2244 - SF][1], float(K.H(R["pos"][2244 - SF][0], R["pos"][2244 - SF][1])) + 1.0), boy=(7, 7, 4), omur=90, yogunluk=0.04))
    # ayak darbesi (hurda alanında rover'ın yanına)
    olay.append(dict(tur="hacim", kare=2792, pos=(-46.0, -7.0, float(K.H(-46, -7)) + 1.5), boy=(8, 8, 5), omur=120, yogunluk=0.05))
    olay.append(dict(tur="ayakdarbe", kare=2790))
    # zıpkın: kolonlara
    i = 3660 - SF; uj = R["tip"][i]
    olay.append(dict(tur="zipkin", kare=3660, kaynak=tuple(uj), pos=(124.0, -11.2, 4.0), sure=8))
    olay.append(dict(tur="kolon", kare=3668))
    olay.append(dict(tur="kule", kare=3672))
    # kule çöküşü: gövde boyunca toz dalgası ve moloz
    for k in range(12):
        y_ = -20 + k * 5.0
    for k in range(14):
        olay.append(dict(tur="enk", kare=3830, pos=(124.0 + random.uniform(-5, 5), -8 + random.uniform(-3, 3), 1.0), omur=90, vel=(random.uniform(-10, 10), random.uniform(-8, 8), random.uniform(8, 18))))
    olay.append(dict(tur="patlama", kare=3830, pos=(124.0, -8.0, 1.5), boy=1.0, omur=8))
    # (teker/adım tozu: iz bulutu hacimleri rover ve avcıya bağlı, bak. yaz_iz_hacimleri)
    # kalkış: avcı kumdan silkinir (tek geniş bulut)
    x0, y0 = wp(1500 - SF)[0], wp(1500 - SF)[1]
    # çığ benzeri toz: avcı kanyona girerken kaya sütununu kırar
    olay.append(dict(tur="sutun", kare=2246))
    # iniş tozu (avcı atlama inişi), rover inişi
    # ayak darbesi (hurda alanında rover'ın yanına)
    olay.append(dict(tur="ayakdarbe", kare=2790))
    # hurda alanı büyük patlaması zaten atışta var; halat kaçışı tozu
    # fener ateşlemesi
    olay.append(dict(tur="fener", kare=4800))
    olay.append(dict(tur="cekirdek_al", kare=1040))
    olay.append(dict(tur="cekirdek_koy", kare=4790))
    # diğer robotların gözleri sırayla yanar
    for k in range(len(diger)):
        olay.append(dict(tur="diger_go", kare=4880 + k * 42, indeks=k))
    return olay


def ozel_olaylar(olay, rover, avci, enk_obj, sutun, kolonlar, kolon_kirik, harpu, kule_kok, cekirdek, cek_isik, fn_isin, fn_goz_m, fn_isik, diger, DIGER, R, efekt):
    """Havuz dışı olaylar: kule, kolonlar, sütun, zıpkın, çekirdek, fener, diğer robotlar."""
    # kule: pivot etrafında devrilir (X ekseni, negatif)
    kule_kok.rotation_euler = (0, 0, 0); kule_kok.keyframe_insert("rotation_euler", frame=1)
    kule_kok.keyframe_insert("rotation_euler", frame=3672)
    for f in range(3672, 3831, 2):
        u = (f - 3672) / (3830 - 3672)
        kule_kok.rotation_euler = (math.radians(-88.0) * ease_in(u), 0, 0); kule_kok.keyframe_insert("rotation_euler", frame=f)
    kule_kok.rotation_euler = (math.radians(-84.0), 0, 0); kule_kok.keyframe_insert("rotation_euler", frame=3846)   # sekme
    kule_kok.rotation_euler = (math.radians(-88.0), 0, 0); kule_kok.keyframe_insert("rotation_euler", frame=3860)
    # kolonlar: 3668'de kırılır
    for c in kolonlar[:2]:
        c.keyframe_insert("scale", frame=3666); K.gizle(c); c.keyframe_insert("scale", frame=3668); c.keyframe_insert("location", frame=3668)
    # kaya sütunu: 2246'de devrilir/kaybolur, molozları havuzdan
    sutun.keyframe_insert("rotation_euler", frame=2244); sutun.rotation_euler = (math.radians(70), math.radians(20), 0); sutun.keyframe_insert("rotation_euler", frame=2270)
    sutun.keyframe_insert("location", frame=2244); sutun.location = (sutun.location.x - 3.0, sutun.location.y, float(K.H(sutun.location.x - 3, sutun.location.y)) + 0.8); sutun.keyframe_insert("location", frame=2270)
    # zıpkın: rover ucundan kolonlara
    z = [o for o in olay if o["tur"] == "zipkin"][0]
    a = Vector(z["kaynak"]); b = Vector((124.0, -11.2, 4.0))
    K.gizle(harpu); harpu.keyframe_insert("location", frame=3659); harpu.keyframe_insert("scale", frame=3659)
    for f in range(3660, 3669):
        u = (f - 3660) / 8.0; p = a + (b - a) * u
        harpu.location = p; harpu.rotation_euler = (b - a).to_track_quat('Z', 'Y').to_euler(); harpu.scale = (1, 1, (b - a).length * u + 0.2)
        harpu.keyframe_insert("location", frame=f); harpu.keyframe_insert("rotation_euler", frame=f); harpu.keyframe_insert("scale", frame=f)
    harpu.location = (a + b) / 2; harpu.scale = (1, 1, (b - a).length); harpu.keyframe_insert("location", frame=3830); harpu.keyframe_insert("scale", frame=3830)
    K.gizle(harpu); harpu.keyframe_insert("location", frame=3832); harpu.keyframe_insert("scale", frame=3832)
    # çekirdek: yuvada → pençede (1040) → fener yuvasında (4790)
    tip = R["tip"]
    cek_isik.location = cekirdek.location; cek_isik.keyframe_insert("location", frame=1)
    cekirdek.keyframe_insert("location", frame=1039)
    for f in range(1040, 4789, 2):
        p = Vector(tuple(tip[f - SF])); cekirdek.location = p; cekirdek.keyframe_insert("location", frame=f)
        cek_isik.location = p; cek_isik.keyframe_insert("location", frame=f)
    fx, fy = K.FENER; FZ = float(K.H(fx, fy)); yuva = Vector((fx, fy + 2.6, FZ + 2.1))
    cekirdek.location = yuva; cekirdek.keyframe_insert("location", frame=4790)
    cek_isik.location = yuva; cek_isik.keyframe_insert("location", frame=4790)
    cekirdek.rotation_euler = (0, 0, 0); cekirdek.keyframe_insert("rotation_euler", frame=1)
    # fener: göz yanar, ışın büyür, ışık
    b = fn_goz_m.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"]
    for f, val in ((1, 0.0), (4790, 0.0), (4800, 1.5), (4808, 0.4), (4816, 3.0), (4824, 0.8), (4836, 8.0), (7200, 8.0)):
        b.default_value = val; b.keyframe_insert("default_value", frame=f)
    K.gizle(fn_isin); fn_isin.keyframe_insert("location", frame=4798); fn_isin.keyframe_insert("scale", frame=4798)
    for f, sz in ((4800, 0.001), (4830, 0.05), (4860, 0.9), (4880, 1.0), (7200, 1.0)):
        fn_isin.location = (fx, fy, FZ + 38 + 85 * sz); fn_isin.scale = (sz, sz, sz)
        fn_isin.keyframe_insert("location", frame=f); fn_isin.keyframe_insert("scale", frame=f)
    for f, e in ((1, 0.0), (4798, 0.0), (4800, 300.0), (4836, 3500.0), (4870, 2200.0), (7200, 2200.0)):
        fn_isik.data.energy = e; fn_isik.data.keyframe_insert("energy", frame=f)
    # çekirdek ışığı: fenerde sonra söner (ışın yerini alır)
    for f, e in ((1, 60.0), (4790, 60.0), (4830, 0.0), (7200, 0.0)):
        cek_isik.data.energy = e; cek_isik.data.keyframe_insert("energy", frame=f)
    # diğer robotlar: gözleri sırayla yanar, 5100'den sonra fener'e doğru yuvarlanır
    fx, fy = K.FENER
    for k, dg in enumerate(diger):
        f0 = 4880 + k * 42
        m = dg["goz_m"].node_tree.nodes["Principled BSDF"].inputs["Emission Strength"]
        for f, val in ((1, 0.0), (f0, 0.0), (f0 + 4, 3.0), (f0 + 10, 0.8), (f0 + 16, 3.0), (7200, 3.0)):
            m.default_value = val; m.keyframe_insert("default_value", frame=f)
        kok = dg["kok"]; x0, y0 = DIGER[k]
        kok.keyframe_insert("location", frame=5100 + k * 10); kok.keyframe_insert("rotation_euler", frame=5100 + k * 10)
        for f in range(5100 + k * 10, 7201, 6):
            u = min(1.0, (f - (5100 + k * 10)) / 1100.0)
            x = x0 + (fx - x0) * u * 0.85; y = y0 + (fy - y0) * u * 0.85
            kok.location = (x, y, float(K.H(x, y))); kok.rotation_euler = (0, 0, math.atan2(fx - x0, fy - y0))
            kok.keyframe_insert("location", frame=f); kok.keyframe_insert("rotation_euler", frame=f)


def hepsi(rover, avci, diger, efekt, sahne, DIGER):
    olay = []
    R = rover_durum(rover, olay); W = avci_durum(avci, olay)
    print("DURUM hesaplandı", flush=True)
    olay = olaylari_kur(R, W, rover, efekt, sahne["enk"], sahne["sutun"], sahne["kolonlar"], sahne["harpu"], sahne["kule_kok"],
                        sahne["cekirdek"], sahne["cek_isik"], sahne["fn_isin"], sahne["fn_goz_m"], sahne["fn_isik"], diger, DIGER)
    olay.sort(key=lambda o: o["kare"])
    json.dump([dict(tur=o["tur"], kare=o["kare"], pos=list(o["pos"]) if "pos" in o else None) for o in olay if o["tur"] not in ("toz",)],
              open(sahne["olay_dosya"], "w"), ensure_ascii=False, indent=0)
    yaz_kareler(rover, avci, R, W, diger, efekt, olay)
    yaz_isiklar(rover, avci, efekt, olay)
    yaz_olaylar(efekt, olay)
    yaz_iz_hacimleri(rover, avci, R, W)
    ozel_olaylar(olay, rover, avci, sahne["enk"], sahne["sutun"], sahne["kolonlar"], sahne["kolon_kirik"], sahne["harpu"], sahne["kule_kok"],
                 sahne["cekirdek"], sahne["cek_isik"], sahne["fn_isin"], sahne["fn_goz_m"], sahne["fn_isik"], diger, DIGER, R, efekt)
    # doğrusal interpolasyon (kare başına anahtar olduğundan fark etmez, havuzlarda sıçrama olmasın)
    sahipler = [o.animation_data for o in bpy.data.objects] + [l.animation_data for l in bpy.data.lights] + \
               [m.node_tree.animation_data for m in bpy.data.materials if m.node_tree]
    print("doğrusal anahtar:", K.dogrusal_yap(*sahipler), flush=True)
    return R, W, olay
