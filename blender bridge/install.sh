#!/bin/sh
# AKIŞ C++ Blender köprüsü — derle ve paketle. SPDX-License-Identifier: GPL-3.0-or-later
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
CORE="$HERE/../akisrenderer.cpp"
cmake -S "$CORE" -B "$CORE/build/rel" -DCMAKE_BUILD_TYPE=Release >/dev/null
cmake --build "$CORE/build/rel" -j"$(nproc)" --target akis
mkdir -p "$HERE/akis_cpp/lib"
cp "$CORE/build/rel/libakis.so" "$HERE/akis_cpp/lib/"
cp "$CORE/LICENSE" "$HERE/akis_cpp/lib/LICENSE-libakis-CC0.txt"
cd "$HERE"
rm -f akis_cpp.zip
python3 - <<'PY'
import os, zipfile
with zipfile.ZipFile("akis_cpp.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for root, _d, files in os.walk("akis_cpp"):
        for f in files:
            if "__pycache__" in root: continue
            z.write(os.path.join(root, f))
print("hazır: akis_cpp.zip  (Blender > Tercihler > Eklentiler > Diskten yükle)")
PY
