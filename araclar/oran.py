#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 hvkmjij — AKIŞ Renderer araçları
"""İki görüntüyü karşılaştırır (ör. AKIŞ ve Cycles): tüm resim ve isteğe bağlı bölgeler için kanal başına ortalama oran,
ortalama mutlak fark ve 8/255'ten büyük farkı olan piksel yüzdesi. PNG ve PFM (doğrusal) okur.
kullanım: oran.py AKIS.png CYCLES.png [ad:y0,y1,x0,x1 ...]     (bölge koordinatları piksel, ilk görüntünün boyutunda)"""
import sys
import numpy as np
from PIL import Image


def oku(yol, boyut=None):
    if yol.lower().endswith(".pfm"):
        with open(yol, "rb") as f:
            tur = f.readline().strip()
            w, h = map(int, f.readline().split())
            olcek = float(f.readline())
            a = np.frombuffer(f.read(), "<f4" if olcek < 0 else ">f4").reshape(h, w, 3 if tur == b"PF" else 1)
        a = a[::-1].astype(np.float32)
        if a.shape[2] == 1:
            a = np.repeat(a, 3, 2)
        return a
    im = Image.open(yol).convert("RGB")
    if boyut and im.size != boyut:
        im = im.resize(boyut, Image.BILINEAR)
    return np.asarray(im, np.float32) / 255.0


def main():
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(1)
    a = oku(sys.argv[1])
    b = oku(sys.argv[2], (a.shape[1], a.shape[0]))
    if b.shape != a.shape:
        sys.exit("boyutlar farklı: %s / %s" % (a.shape, b.shape))
    bolgeler = [("tüm resim", (0, a.shape[0], 0, a.shape[1]))]
    for x in sys.argv[3:]:
        ad, k = x.split(":")
        bolgeler.append((ad, tuple(int(v) for v in k.split(","))))
    for ad, (y0, y1, x0, x1) in bolgeler:
        pa, pb = a[y0:y1, x0:x1].reshape(-1, 3), b[y0:y1, x0:x1].reshape(-1, 3)
        oran = pa.mean(0) / np.maximum(pb.mean(0), 1e-4)
        d = np.abs(pa - pb)
        print("%-12s oran R %.2f G %.2f B %.2f | ort. fark %.4f | >8/255 %.2f%%" % (
            ad, oran[0], oran[1], oran[2], d.mean(), (d.max(1) > 8 / 255).mean() * 100))


if __name__ == "__main__":
    main()
