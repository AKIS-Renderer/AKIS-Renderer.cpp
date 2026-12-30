#!/usr/bin/env python3
# AKIŞ — test sahnesi üreteci (USDA + USDZ). CC0 1.0 — kamu malı. Yalnızca Python standart kitaplığı.
import math, os, struct, sys, zipfile, zlib

def png(path, w, h, fn):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw += bytes(fn(x, y))
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")
    open(path, "wb").write(data)

def sphere(r, seg=48, ring=24):
    pts, nrm, uv, cnt, idx = [], [], [], [], []
    for j in range(ring + 1):
        t = math.pi * j / ring
        for i in range(seg + 1):
            p = 2 * math.pi * i / seg
            n = (math.sin(t) * math.cos(p), math.cos(t), math.sin(t) * math.sin(p))
            pts.append(tuple(r * c for c in n)); nrm.append(n); uv.append((i / seg, 1 - j / ring))
    for j in range(ring):
        for i in range(seg):
            a = j * (seg + 1) + i; b = a + seg + 1
            cnt.append(4); idx += [a, a + 1, b + 1, b]
    return pts, nrm, uv, cnt, idx

def fmt3(v): return "[" + ", ".join("(%g, %g, %g)" % p for p in v) + "]"
def fmt2(v): return "[" + ", ".join("(%g, %g)" % p for p in v) + "]"
def fmti(v): return "[" + ", ".join(str(i) for i in v) + "]"

def mesh(name, geo, mat, xf, extra=""):
    pts, nrm, uv, cnt, idx = geo
    s = '    def Mesh "%s" (prepend apiSchemas = ["MaterialBindingAPI"])\n    {\n' % name
    s += "        int[] faceVertexCounts = %s\n        int[] faceVertexIndices = %s\n" % (fmti(cnt), fmti(idx))
    s += "        point3f[] points = %s\n" % fmt3(pts)
    if nrm: s += '        normal3f[] normals = %s (interpolation = "vertex")\n' % fmt3(nrm)
    if uv: s += '        texCoord2f[] primvars:st = %s (interpolation = "vertex")\n' % fmt2(uv)
    s += '        uniform token subdivisionScheme = "none"\n'
    s += "        rel material:binding = </World/Looks/%s>\n" % mat
    s += xf + extra + "    }\n"
    return s

def xf(t=(0, 0, 0), r=(0, 0, 0), sc=(1, 1, 1)):
    return ("        double3 xformOp:translate = (%g, %g, %g)\n        float3 xformOp:rotateXYZ = (%g, %g, %g)\n"
            "        float3 xformOp:scale = (%g, %g, %g)\n"
            '        uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:rotateXYZ", "xformOp:scale"]\n') % (t + r + sc)

def material(name, base=(0.8, 0.8, 0.8), rough=0.5, metal=0.0, emit=(0, 0, 0), tex=None, opacity=1.0):
    s = '        def Material "%s"\n        {\n' % name
    s += "            token outputs:surface.connect = </World/Looks/%s/PBR.outputs:surface>\n" % name
    s += '            def Shader "PBR"\n            {\n                uniform token info:id = "UsdPreviewSurface"\n'
    if tex: s += "                color3f inputs:diffuseColor.connect = </World/Looks/%s/Tex.outputs:rgb>\n" % name
    else: s += "                color3f inputs:diffuseColor = (%g, %g, %g)\n" % base
    s += "                float inputs:roughness = %g\n                float inputs:metallic = %g\n" % (rough, metal)
    s += "                color3f inputs:emissiveColor = (%g, %g, %g)\n                float inputs:opacity = %g\n" % (emit + (opacity,))
    s += "                token outputs:surface\n            }\n"
    if tex:
        s += '            def Shader "Tex"\n            {\n                uniform token info:id = "UsdUVTexture"\n'
        s += "                asset inputs:file = @%s@\n                float3 outputs:rgb\n            }\n" % tex
    s += "        }\n"
    return s

def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    png(os.path.join(out_dir, "checker.png"), 256, 256,
        lambda x, y: (220, 210, 190, 255) if ((x // 32) + (y // 32)) % 2 == 0 else (70, 80, 95, 255))
    cube = ([(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)], None, None,
            [4] * 6, [0, 3, 2, 1, 4, 5, 6, 7, 0, 1, 5, 4, 2, 3, 7, 6, 1, 2, 6, 5, 0, 4, 7, 3])
    plane = ([(-8, 0, -8), (8, 0, -8), (8, 0, 8), (-8, 0, 8)], [(0, 1, 0)] * 4, [(0, 0), (4, 0), (4, 4), (0, 4)], [4], [0, 3, 2, 1])
    sph = sphere(1.0)
    s = '#usda 1.0\n(\n    defaultPrim = "World"\n    metersPerUnit = 1\n    upAxis = "Y"\n)\n\ndef Xform "World"\n{\n'
    s += '    def Scope "Looks"\n    {\n'
    s += material("Floor", tex="checker.png", rough=0.6)
    s += material("Red", base=(0.8, 0.12, 0.08), rough=0.35)
    s += material("Gold", base=(1.0, 0.76, 0.33), rough=0.25, metal=1.0)
    s += material("Mirror", base=(0.95, 0.95, 0.95), rough=0.05, metal=1.0)
    s += material("Glow", base=(0.1, 0.1, 0.1), emit=(4.0, 1.6, 0.4))
    s += material("Glass", base=(0.6, 0.85, 1.0), rough=0.1, opacity=0.4)
    s += "    }\n"
    s += mesh("Floor", plane, "Floor", xf())
    s += mesh("Cube", cube, "Red", xf((-2.2, 0.8, 0.3), (0, 25, 0), (0.8, 0.8, 0.8)))
    s += mesh("GoldBall", sph, "Gold", xf((0.2, 1.0, 0.0)))
    s += mesh("MirrorBall", sph, "Mirror", xf((2.3, 0.7, 0.8), sc=(0.7, 0.7, 0.7)))
    s += mesh("GlowBall", sph, "Glow", xf((-0.6, 0.35, 2.0), sc=(0.35, 0.35, 0.35)))
    s += mesh("GlassBall", sph, "Glass", xf((1.0, 0.5, 2.3), sc=(0.5, 0.5, 0.5)))
    # PointInstancer: küçük küpler halkası
    n = 24
    pos = [(math.cos(2 * math.pi * i / n) * 5.0, 0.25, math.sin(2 * math.pi * i / n) * 5.0) for i in range(n)]
    s += '    def PointInstancer "Ring"\n    {\n        rel prototypes = [</World/Ring/Protos/Box>]\n'
    s += "        int[] protoIndices = %s\n        point3f[] positions = %s\n" % (fmti([0] * n), fmt3(pos))
    s += '        def Scope "Protos"\n        {\n'
    s += mesh("Box", cube, "Red", xf(sc=(0.25, 0.25, 0.25))).replace("\n    ", "\n            ").replace('    def Mesh', '            def Mesh', 1)
    s += "        }\n    }\n"
    s += '    def DistantLight "Sun"\n    {\n        float inputs:intensity = 2.5\n        float inputs:angle = 3\n'
    s += '        color3f inputs:color = (1, 0.95, 0.88)\n' + xf(r=(-50, 35, 0)) + "    }\n"
    s += '    def SphereLight "Lamp"\n    {\n        float inputs:intensity = 60\n        float inputs:radius = 0.15\n'
    s += '        color3f inputs:color = (0.6, 0.75, 1)\n' + xf((2.5, 2.8, -1.5)) + "    }\n"
    s += '    def DomeLight "Sky"\n    {\n        float inputs:intensity = 0.6\n        color3f inputs:color = (0.55, 0.65, 0.85)\n    }\n'
    s += '    def Camera "Cam"\n    {\n        float focalLength = 0.35\n        float verticalAperture = 0.2025\n'
    s += '        float horizontalAperture = 0.36\n        float fStop = 2.8\n        float focusDistance = 7.5\n        float2 clippingRange = (0.05, 200)\n'
    s += '        matrix4d xformOp:transform = ( (0.8660254, 0, -0.5, 0), (-0.1294095, 0.9659258, -0.2241439, 0), (0.4829629, 0.258819, 0.8365163, 0), (3.6, 2.4, 6.4, 1) )\n'
    s += '        uniform token[] xformOpOrder = ["xformOp:transform"]\n    }\n'
    s += "}\n"
    usda = os.path.join(out_dir, "test.usda")
    open(usda, "w").write(s)
    with zipfile.ZipFile(os.path.join(out_dir, "test.usdz"), "w", zipfile.ZIP_STORED) as z:
        z.write(usda, "test.usda")
        z.write(os.path.join(out_dir, "checker.png"), "checker.png")
    print("yazıldı:", usda, os.path.join(out_dir, "test.usdz"))

def heavy(out_dir, n):
    """Bellek testi: n adet benzersiz yüksek çözünürlüklü küre (~66k üçgen/adet)."""
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "heavy.usda")
    with open(path, "w") as f:
        f.write('#usda 1.0\n(\n    upAxis = "Y"\n)\n\ndef Xform "World"\n{\n    def Scope "Looks"\n    {\n')
        for i in range(8):
            h = i / 8.0
            f.write(material("M%d" % i, base=(0.5 + 0.4 * math.sin(6.28 * h), 0.5 + 0.4 * math.sin(6.28 * h + 2), 0.5 + 0.4 * math.sin(6.28 * h + 4)),
                             rough=0.2 + 0.1 * (i % 5), metal=1.0 if i % 3 == 0 else 0.0))
        f.write("    }\n")
        f.write(mesh("Floor", ([(-40, 0, -40), (40, 0, -40), (40, 0, 40), (-40, 0, 40)], [(0, 1, 0)] * 4, None, [4], [0, 3, 2, 1]), "M1", xf()))
        g = int(math.ceil(math.sqrt(n)))
        for i in range(n):
            geo = sphere(1.0, 256, 128)
            x, z = (i % g - g / 2) * 2.6, (i // g - g / 2) * 2.6
            f.write(mesh("S%d" % i, geo, "M%d" % (i % 8), xf((x, 1.0 + 0.1 * (i % 3), z), sc=(1.0, 1.0 + 0.05 * (i % 4), 1.0))))
        f.write('    def DistantLight "Sun"\n    {\n        float inputs:intensity = 3\n' + xf(r=(-45, 30, 0)) + "    }\n")
        f.write('    def DomeLight "Sky"\n    {\n        float inputs:intensity = 0.7\n        color3f inputs:color = (0.6, 0.7, 0.9)\n    }\n}\n')
    print("yazıldı:", path, "%.1f MB" % (os.path.getsize(path) / 1e6))

if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--heavy":
        heavy(sys.argv[3] if len(sys.argv) > 3 else "tests/scenes", int(sys.argv[2]))
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else "tests/scenes")
