#!/usr/bin/env python3
"""AKIŞ GLSL kaynaklarını (tools/glsl_src/glsl.py, nodeglsl.py) src/shaders.inc C++ başlığına çevirir. CC0 1.0
Shader metinleri tek yerde tutulur: Blender köprüsünün malzeme çevirmeni (nodeglsl) ile motor aynı parçaları kullanır.
Kullanım: python3 tools/gen_shaders.py"""
import os, sys
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "glsl_src"))
import glsl, nodeglsl
out = os.path.join(here, "..", "src", "shaders.inc")
D = "AKISGL"
lines = ["// OTOMATİK ÜRETİLDİ: tools/gen_shaders.py (kaynak: tools/glsl_src/glsl.py, nodeglsl.py). Elle düzenlemeyin. CC0 1.0",
         "#pragma once", "namespace akis::glsl {"]
def emit(prefix, mod):
    for k, v in vars(mod).items():
        if not (k.isupper() and isinstance(v, str)):
            continue
        assert (")" + D + '"') not in v, k
        parts = [v[i:i + 60000] for i in range(0, len(v), 60000)] or [""]   # derleyici dizgi sınırı
        lines.append("inline const char* %s%s = %s;" % (prefix, k, " ".join('R"%s(%s)%s"' % (D, p, D) for p in parts)))
    for k, v in vars(mod).items():
        if k.isupper() and isinstance(v, int) and not isinstance(v, bool):
            lines.append("constexpr int %s%s = %d;" % (prefix, k, v))
emit("", glsl)
emit("NG_", nodeglsl)
lines.append("}  // namespace akis::glsl")
open(out, "w").write("\n".join(lines) + "\n")
print("yazıldı", out, sum(1 for l in lines if l.startswith("inline")), "dizgi")
