# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 hvkmjij — AKIŞ Renderer araçları
# Aktarılmış USD'deki AKIŞ malzeme özniteliklerini ve üretilen GLSL'in başını gösterir.
# kullanım: blender -b --factory-startup --python usd_malzeme.py -- /mutlak/yol/sahne.usdc MALZEME_ADI_PARÇASI...
import sys
from pxr import Usd
a = sys.argv[sys.argv.index('--') + 1:]
st = Usd.Stage.Open(a[0])
for p in st.Traverse():
    if p.GetTypeName() == "Material" and any(k in p.GetName() for k in a[1:]):
        print("UM", p.GetPath(), {at.GetName(): (str(at.Get())[:200], at.GetNumTimeSamples()) for at in p.GetAttributes() if at.GetName().startswith("akis:") and at.GetName() not in ("akis:glsl",)})
        g = p.GetAttribute("akis:glsl").Get()
        print("GLSL", (g or "")[:1500])
