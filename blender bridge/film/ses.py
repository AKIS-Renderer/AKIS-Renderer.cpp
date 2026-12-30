"""SON SİNYAL — ses tasarımı ve müzik (tamamen numpy sentezi, olaylar.json ile senkron).
kullanım: python3 ses.py olaylar.json cikti.wav"""
import sys, json, math
import numpy as np
from scipy import signal
from scipy.io import wavfile

SR = 48000
SURE = 300.0                      # saniye (7200 kare / 24)
N = int(SURE * SR)
FPS = 24
rng = np.random.default_rng(3)
olay = json.load(open(sys.argv[1])) if len(sys.argv) > 1 else []
OUT = sys.argv[2] if len(sys.argv) > 2 else "ses.wav"

kare = lambda f: f / FPS
E = {}
for o in olay:
    E.setdefault(o["tur"], []).append(kare(o["kare"]))
for k in E: E[k] = sorted(E[k])


def t_(dur): return np.arange(int(dur * SR)) / SR


def env(n, a, d, s, r, dur):
    """ADSR zarfı (saniye)."""
    a, d, r = int(a * SR), int(d * SR), int(r * SR)
    e = np.ones(n)
    a = min(a, n); e[:a] = np.linspace(0, 1, a)
    if a + d < n: e[a:a + d] = np.linspace(1, s, d); e[a + d:] = s
    if r > 0 and r < n: e[-r:] *= np.linspace(1, 0, r)
    return e


def osc(f, dur, kind="sine", detune=0.0):
    t = t_(dur); ph = 2 * np.pi * f * (1 + detune) * t
    if kind == "sine": return np.sin(ph)
    if kind == "saw": return 2 * ((f * (1 + detune) * t) % 1.0) - 1
    if kind == "tri": return 2 * np.abs(2 * ((f * (1 + detune) * t) % 1.0) - 1) - 1
    if kind == "square": return np.sign(np.sin(ph))


def lp(x, fc, q=0.7):
    b, a = signal.butter(2, min(fc / (SR / 2), 0.99), btype="low"); return signal.lfilter(b, a, x)


def hp(x, fc):
    b, a = signal.butter(2, max(fc / (SR / 2), 1e-4), btype="high"); return signal.lfilter(b, a, x)


def bp(x, f0, f1):
    b, a = signal.butter(2, [max(f0 / (SR / 2), 1e-4), min(f1 / (SR / 2), 0.99)], btype="band"); return signal.lfilter(b, a, x)


def noise(dur): return rng.standard_normal(int(dur * SR))


def place(mix, sig, t, gain=1.0, pan=0.0):
    i = int(t * SR)
    if i >= N or i + len(sig) <= 0: return
    if i < 0: sig = sig[-i:]; i = 0
    n = min(len(sig), N - i)
    l = math.cos((pan + 1) * math.pi / 4); r = math.sin((pan + 1) * math.pi / 4)
    mix[i:i + n, 0] += sig[:n] * gain * l * 1.414; mix[i:i + n, 1] += sig[:n] * gain * r * 1.414


# ------------------------------------------------------------------ müzik
NOTA = {"D2": 73.42, "F2": 87.31, "A2": 110.0, "Bb1": 58.27, "C2": 65.41, "G1": 49.0, "D3": 146.83, "F3": 174.61, "A3": 220.0,
        "Bb2": 116.54, "C3": 130.81, "D4": 293.66, "E4": 329.63, "F4": 349.23, "G4": 392.0, "A4": 440.0, "Bb3": 233.08, "C4": 261.63, "D5": 587.33}
AKORLAR = [["D2", "F3", "A3", "D4"], ["Bb1", "D3", "F3", "Bb3"], ["F2", "A3", "C4", "F4"], ["C2", "G1", "C3", "E4"]]


def pad(dur, akor, fc=900, gain=1.0):
    n = int(dur * SR); out = np.zeros(n)
    for nm in akor:
        f = NOTA[nm]
        for dt in (-0.004, 0.0, 0.005):
            s = osc(f, dur, "saw", dt) * 0.3 + osc(f / 2, dur, "tri", 0) * 0.3
            out[:len(s)] += s
    out = lp(out, fc) * env(n, 1.2, 0.5, 0.8, 1.5, dur)
    return out / (len(akor) * 3) * gain


def pluck(f, dur=1.6, gain=1.0):
    n = int(dur * SR); t = t_(dur)
    s = np.sin(2 * np.pi * f * t) * np.exp(-t * 3.0) + 0.4 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * 6.0) + 0.15 * np.sin(2 * np.pi * 3.01 * f * t) * np.exp(-t * 9.0)
    return s * env(n, 0.005, 0.2, 0.6, 0.3, dur) * gain


def kick(dur=0.5, gain=1.0, f0=110, f1=42):
    n = int(dur * SR); t = t_(dur)
    f = f1 + (f0 - f1) * np.exp(-t * 18)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 7) * gain


def boom(dur=2.5, gain=1.0):
    n = int(dur * SR); t = t_(dur)
    s = kick(dur, 1.0, 90, 30) + lp(noise(dur), 400) * np.exp(-t * 2.2) * 1.5 + bp(noise(dur), 800, 3000) * np.exp(-t * 9) * 0.5
    return s * gain


def riser(dur, gain=1.0, f0=200, f1=1800):
    n = int(dur * SR); t = t_(dur)
    s = bp(noise(dur), 300, 3000) * (t / dur) ** 2 + 0.5 * np.sin(2 * np.pi * np.cumsum(f0 * (f1 / f0) ** (t / dur)) / SR) * (t / dur) ** 2
    return s * gain


def whoosh(dur=1.2, gain=1.0):
    n = int(dur * SR); t = t_(dur)
    return bp(noise(dur), 400, 2500) * np.sin(np.pi * t / dur) ** 2 * gain


muz = np.zeros((N, 2)); sfx = np.zeros((N, 2)); amb = np.zeros((N, 2))

# --- bölümler: (başlangıç s, süre s, akor indeksi, pad kazancı, filtre)
bolum = [(3, 18, 0, 0.9, 700), (21, 14, 1, 0.8, 800), (35, 14, 2, 0.8, 900), (49, 9, 3, 0.9, 900),
         (58, 6, 0, 1.1, 1200), (64, 12, 1, 1.2, 1500), (76, 12, 2, 1.2, 1600), (88, 9, 3, 1.1, 1400),
         (97, 10, 0, 0.6, 500), (107, 10, 1, 0.6, 500), (117, 12, 2, 0.5, 400),
         (130, 10, 3, 0.7, 600), (140, 10, 0, 0.7, 600), (150, 10, 1, 0.8, 700), (160, 10, 2, 0.8, 800), (170, 10, 3, 0.9, 900),
         (180, 10, 0, 0.7, 600), (190, 10, 1, 0.8, 800), (200, 10, 2, 0.9, 900), (210, 10, 3, 1.0, 1100),
         (220, 8, 0, 0.8, 700), (228, 8, 1, 0.8, 700), (236, 10, 2, 0.9, 900), (246, 10, 3, 1.0, 1000),
         (256, 6, 0, 1.0, 900), (262, 8, 1, 0.5, 350), (270, 9, 2, 0.3, 300),
         (280, 10, 0, 0.9, 900), (290, 10, 1, 1.0, 1100), (300, 10, 2, 1.1, 1300), (310, 10, 3, 1.2, 1500),
         (320, 10, 0, 1.3, 1700), (330, 10, 1, 1.2, 1600), (240, 10, 2, 0.9, 1200), (250, 10, 3, 1.0, 1400),
         (260, 10, 0, 1.0, 1400), (270, 10, 1, 1.0, 1400), (280, 10, 2, 1.1, 1600), (290, 8, 3, 1.0, 1400)]
# Not: 240–270 s'de (kule sonrası) sessizlik olmalı; o aralıkta pad'i sessize çek
for (t0, d, ci, g, fc) in bolum:
    if 159 <= t0 < 175: g = 0.0          # kule çöker: müzik susar (159.6 s)
    if 163 <= t0 < 176: g = 0.0
    if 158.5 <= t0 + d > 159.5 and t0 < 159.5:
        pass
    place(muz, pad(d + 1.0, AKORLAR[ci], fc, g), t0, 0.5)

# kule çöküşü anında (158.7 s) pad'i kısa süre kes: 157–166 s arası müziği sönümle
tt = np.arange(N) / SR
def kes(t0, t1, derinlik=0.0):
    """[t0,t1) aralığını derinliğe çeker, kenarlar 0.4 s yumuşak (kayan ortalama, O(N))."""
    m = np.ones(N); m[(tt >= t0) & (tt < t1)] = derinlik
    c = np.cumsum(np.concatenate([[0.0], m]))
    k = int(0.4 * SR); idx = np.arange(N)
    lo = np.clip(idx - k // 2, 0, N); hi = np.clip(idx + k // 2, 0, N)
    return (c[hi] - c[lo]) / np.maximum(hi - lo, 1)
muz *= kes(159.0, 176.0, 0.0)[:, None]

# melodik motif (pentatonik): merak (20–54 s), umut (175–255 s)
motif = ["D4", "F4", "A4", "C4", "A3", "D4", "G4", "A4"]
def melodi(t0, t1, aralik, gain, octv=0):
    t = t0; i = 0
    while t < t1:
        nm = motif[i % len(motif)]; f = NOTA[nm] * (2 ** octv)
        place(muz, pluck(f, 2.0), t, gain, pan=0.3 * math.sin(i))
        if i % 4 == 2: place(muz, pluck(f / 2, 2.5), t + 0.05, gain * 0.6, pan=-0.3)
        t += aralik; i += 1
melodi(21, 54, 1.75, 0.45)
melodi(176, 257, 1.4, 0.6)
melodi(262, 295, 1.8, 0.5)

# --- ritim: kovalamaca bölümleri
def davul(t0, t1, tempo=132, gain=1.0, ikinci=False):
    beat = 60 / tempo; t = t0; i = 0
    while t < t1:
        place(muz, kick(0.5, 1.0), t, 0.9 * gain)
        if i % 2 == 1: place(muz, lp(noise(0.15), 6000) * np.exp(-t_(0.15) * 30), t, 0.25 * gain, pan=0.2)   # trampet
        if i % 4 == 2: place(muz, bp(noise(0.3), 3000, 9000) * np.exp(-t_(0.3) * 14), t, 0.35 * gain, pan=-0.15)   # zil
        if ikinci and i % 4 in (1, 3): place(muz, kick(0.3, 0.6, 160, 70), t + beat / 2, 0.5 * gain)
        t += beat; i += 1
davul(64, 95, 132, 0.9)
davul(122, 136, 120, 0.6)
davul(186, 202, 138, 0.9, True)
davul(206, 222, 140, 0.9, True)
davul(228, 244, 132, 0.8, True)
# bas ostinato
def bas(t0, t1, tempo, gain=0.7):
    beat = 60 / tempo; t = t0; i = 0
    while t < t1:
        f = NOTA[["D2", "D2", "F2", "D2", "C2", "C2", "Bb1", "C2"][i % 8]]
        n = int(beat * 0.9 * SR); s = lp(osc(f, beat * 0.9, "saw") + 0.5 * osc(f, beat * 0.9, "square"), 350) * env(n, 0.005, 0.1, 0.5, 0.05, beat * 0.9)
        place(muz, s, t, gain); t += beat; i += 1
bas(64, 95, 132); bas(186, 202, 138, 0.6); bas(206, 222, 140, 0.6); bas(228, 244, 132, 0.6)

# --- gerilim: düşük uğultu (54–59 s, 1300–1420 kare), kalp atışı (hurda alanı 106–118 s), yükseliş
def uğultu(t0, t1, gain=0.8, f=32):
    d = t1 - t0; n = int(d * SR); t = t_(d)
    s = np.sin(2 * np.pi * f * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 7 * t)) + 0.3 * lp(noise(d), 120)
    place(muz, s * env(n, 0.8, 0.3, 0.9, 0.8, d), t0, gain)
uğultu(54, 59.5, 0.7); uğultu(100, 118, 0.4, 28); uğultu(139, 152, 0.5, 30); uğultu(153, 159.6, 0.9, 26)
t = 106.0
while t < 118.5:
    place(sfx, kick(0.5, 1.0, 80, 38), t, 0.7); place(sfx, kick(0.5, 0.7, 80, 38), t + 0.28, 0.45); t += 1.05
place(muz, riser(4.5, 0.8), 59.5 - 4.5, 0.5)
place(muz, riser(5.5, 0.9, 150, 2500), 153 - 5.5, 0.5)
place(muz, riser(8.0, 0.6, 100, 900), 200 - 8.0, 0.5)

# ------------------------------------------------------------------ ortam ve efektler
# rüzgar: filtreli gürültü, yavaş dalgalı; kentte hafif azalır, fenerde artar
w = bp(noise(SURE), 150, 1400) * (0.55 + 0.45 * np.sin(2 * np.pi * 0.07 * tt + 1.0) * np.sin(2 * np.pi * 0.023 * tt))
w *= np.clip((tt - 0) / 4.0, 0, 1) * np.clip((299 - tt) / 4.0, 0, 1)
amb[:, 0] += w * 0.35; amb[:, 1] += np.roll(w, 2400) * 0.35
w2 = bp(noise(SURE), 80, 500) * 0.6 * (0.5 + 0.5 * np.sin(2 * np.pi * 0.05 * tt + 2.0))
amb[:, 0] += w2 * 0.25; amb[:, 1] += w2 * 0.25

# motor: rover hareket ederken (kare→s) hafif elektrik vızıltısı + teker hışırtısı
rover_hareket = [(12.5, 29.5), (33, 41), (59, 72), (92, 95), (95, 118), (118.5, 120.5), (120.5, 128), (128.5, 131), (131, 143), (143, 145),
                 (145, 175), (176, 192), (192.5, 194), (194, 200), (206, 222), (228, 244), (261, 270), (270, 300)]
for (a, b) in rover_hareket:
    d = b - a; n = int(d * SR); t = t_(d)
    hum = lp(osc(58, d, "saw") + 0.5 * osc(116, d, "square"), 500) * 0.3 + bp(noise(d), 300, 1500) * 0.25
    hum *= env(n, 0.4, 0.2, 1.0, 0.5, d)
    place(amb, hum, a, 0.22, pan=0.1)
# avcı adımları: yürüdüğü aralıklarda ağır thud
avci_hareket = [(60, 95), (97, 101), (101.5, 103), (103.5, 106), (112.5, 115), (115.5, 118), (118, 120), (121, 123), (125, 127), (128, 131), (131, 143), (143, 148), (166, 176), (177, 182), (183, 186), (186, 192), (196, 198), (198, 204), (206, 214), (214, 222), (226, 234), (240, 248), (250, 258), (258, 268)]
for (a, b) in avci_hareket:
    t = a
    while t < b:
        place(sfx, boom(1.2, 1.0), t, 0.28, pan=-0.15 + 0.3 * rng.random()); t += 0.52
# atışlar ve patlamalar (olaylar.json)
for ts in E.get("atis", []):
    place(sfx, bp(noise(0.4), 600, 5000) * np.exp(-t_(0.4) * 10), ts, 0.6)                 # fırlatma
    place(sfx, np.sin(2 * np.pi * np.cumsum(900 * (0.2) ** (t_(0.5) / 0.5)) / SR) * np.exp(-t_(0.5) * 5), ts, 0.25)
for ts in E.get("patlama", []):
    place(sfx, boom(3.0, 1.0), ts, 0.85)
    place(sfx, bp(noise(1.5), 2000, 8000) * np.exp(-t_(1.5) * 3), ts, 0.3)
# kule çöküşü: gıcırtı + artan gürültü (153 s → 159.6 s), ardından dev gümbürtü ve moloz
n = int(6.6 * SR); t = t_(6.6)
creak = bp(noise(6.6), 150, 900) * (0.3 + 0.7 * (t / 6.6) ** 1.5) * (0.6 + 0.4 * np.sin(2 * np.pi * (3 + 8 * t / 6.6) * t))
place(sfx, creak, 153.0, 0.45)
place(sfx, riser(6.5, 1.0, 60, 400), 153.0, 0.6)
place(sfx, boom(5.0, 1.0), 159.6, 1.3)
for k in range(18):
    place(sfx, lp(noise(0.25), 2500) * np.exp(-t_(0.25) * 18), 159.7 + rng.uniform(0, 2.5), 0.35, pan=rng.uniform(-0.7, 0.7))
# moloz yağışı 160–165 s
for k in range(40):
    place(sfx, bp(noise(0.08), 1500, 6000) * np.exp(-t_(0.08) * 50), 160.0 + rng.uniform(0, 4.5) ** 1.3, 0.12, pan=rng.uniform(-0.8, 0.8))
# zıpkın (152.5 s) ve kolon kırılması
place(sfx, bp(noise(0.35), 1200, 6000) * np.exp(-t_(0.35) * 12), 152.5, 0.5)
place(sfx, boom(1.5, 0.8), 152.8, 0.6)
# ayak darbesi (116.3 s)
place(sfx, boom(2.0, 1.0), kare(2790), 0.9)
# arama ışığı süpürmeleri (hurda alanı 108–116 s)
for ts in (108.0, 111.5, 114.5):
    place(sfx, whoosh(1.6, 1.0), ts, 0.25, pan=0.4 if ts < 111 else -0.4)
# kanyon: kaya sütunu (93.6 s), atlama inişleri
for ts in E.get("hacim", []):
    if abs(ts - kare(2246)) < 0.1 or abs(ts - kare(2330)) < 0.1 or abs(ts - kare(2244)) < 0.1:
        place(sfx, boom(2.0, 0.9), ts, 0.5, pan=0.2)
# avcı gözü söner (172.9 s): ince ton düşüşü
n = int(2.0 * SR); t = t_(2.0)
place(sfx, np.sin(2 * np.pi * np.cumsum(600 * (0.3) ** (t / 2.0)) / SR) * env(n, 0.01, 0.1, 0.6, 0.8, 2.0) * (0.7 + 0.3 * np.sign(np.sin(2 * np.pi * 9 * t))), kare(4150) - 1.2, 0.18)
# fener ateşlemesi (200 s): yükselen ışık tonu + parlak akor
place(sfx, riser(2.0, 0.6, 300, 3000), 198.0, 0.35)
for nm in ["D4", "A4", "D5", "F4"]:
    place(muz, pluck(NOTA[nm], 4.0, 1.0), 200.0 + rng.uniform(0, 0.15), 0.5, pan=rng.uniform(-0.5, 0.5))
n = int(5.0 * SR); t = t_(5.0)
shimmer = (np.sin(2 * np.pi * 1174.7 * t) + 0.5 * np.sin(2 * np.pi * 1760 * t)) * (0.5 + 0.5 * np.sin(2 * np.pi * 6 * t)) * env(n, 0.3, 1.0, 0.5, 2.0, 5.0)
place(muz, shimmer, 200.0, 0.25)
# diğer robotların gözleri: küçük parlak pings
for k, ts in enumerate(E.get("diger_go", []) if "diger_go" in E else [kare(4880 + 42 * i) for i in range(12)]):
    place(sfx, pluck(NOTA[["A4", "D5", "F4", "C4", "D4", "A4"][k % 6]], 1.2, 1.0), ts, 0.35, pan=math.sin(k * 1.7) * 0.8)
# çekirdek alınır (43.3 s): parlak peng
place(sfx, pluck(NOTA["D5"], 2.0, 1.0), kare(1040), 0.4); place(sfx, pluck(NOTA["A4"], 2.0, 1.0), kare(1040) + 0.12, 0.3)
# göz kırpma uyarısı: avcı gözü yanar (54.2 s)
place(sfx, bp(noise(0.6), 200, 1200) * np.exp(-t_(0.6) * 4), kare(1300), 0.35)

# ------------------------------------------------------------------ yankı (sentetik IR) ve karışım
def reverb(x, dur=2.2, mix_=0.25):
    n = int(dur * SR); t = t_(dur)
    ir = rng.standard_normal(n) * np.exp(-t * 2.2); ir = lp(ir, 3500); ir[:200] = 0
    ir /= np.sqrt(np.sum(ir ** 2)) + 1e-9
    wets = [signal.fftconvolve(x[:, c], ir)[:N] for c in range(2)]
    return x * (1 - mix_) + np.stack(wets, 1) * mix_ * 3.0
muz = reverb(muz, 2.6, 0.35); sfx = reverb(sfx, 1.4, 0.18); amb = reverb(amb, 1.0, 0.1)

mix = muz * 0.55 + sfx * 0.75 + amb * 0.6
# jenerik: 260–300 s müzik sönümlü
mix *= kes(296.5, 300.0, 0.0)[:, None]
# yumuşak sınırlayıcı
mix = np.tanh(mix * 1.2) / 1.2
tepe = np.abs(mix).max()
mix = mix / tepe * 0.89
wavfile.write(OUT, SR, (mix * 32767).astype(np.int16))
print("ses yazıldı:", OUT, "%.1f s, tepe %.2f" % (N / SR, tepe))
