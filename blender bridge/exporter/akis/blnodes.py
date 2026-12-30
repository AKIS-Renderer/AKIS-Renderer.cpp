# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 hvkmjij
# Blender (GPL-2.0-or-later) ve Cycles (Apache-2.0) uygulamalarından türetilmiş parçalar içerir; atıflar: ../../NOTICE
# AKIŞ — Blender düğümlerinin Blender ile sayısal olarak aynı sonucu veren GLSL karşılıkları.
#
# Bu dosya köprünün parçasıdır (GPL). Blender'ın gürültü dokusu algoritmasını izler: Jenkins lookup3 karması,
# Perlin degrade gürültüsü (0.9820 ölçeği), fBm ve renk kanalları için karma tabanlı sabit kaymalar.
# Çekirdek (CC0) bu kodu içermez: dışa aktarıcı, gerektiğinde fonksiyonları malzemenin GLSL metnine ekler ve
# çağrıları nk_* (çekirdeğin kendi yaklaşığı) yerine bl_* sürümüne yönlendirir. Böylece çekirdeğe Blender kodu girmez.

BL_NOISE = r"""
/* ---- Blender uyumlu gürültü (köprüden, GPL) ---- */
uint bl_rot(uint x, uint k){ return (x << k) | (x >> (32u - k)); }
void bl_final(inout uint a, inout uint b, inout uint c){
  c ^= b; c -= bl_rot(b, 14u); a ^= c; a -= bl_rot(c, 11u); b ^= a; b -= bl_rot(a, 25u);
  c ^= b; c -= bl_rot(b, 16u); a ^= c; a -= bl_rot(c, 4u);  b ^= a; b -= bl_rot(a, 14u);
  c ^= b; c -= bl_rot(b, 24u);
}
uint bl_hash_uint2(uint kx, uint ky){
  uint a, b, c; a = b = c = 0xdeadbeefu + (2u << 2u) + 13u;
  b += ky; a += kx; bl_final(a, b, c); return c;
}
uint bl_hash_uint3(uint kx, uint ky, uint kz){
  uint a, b, c; a = b = c = 0xdeadbeefu + (3u << 2u) + 13u;
  c += kz; b += ky; a += kx; bl_final(a, b, c); return c;
}
uint bl_hash_int3(int kx, int ky, int kz){ return bl_hash_uint3(uint(kx), uint(ky), uint(kz)); }
float bl_hash_vec2_to_float(vec2 k){ return float(bl_hash_uint2(floatBitsToUint(k.x), floatBitsToUint(k.y))) / float(0xFFFFFFFFu); }
float bl_fade(float t){ return t*t*t*(t*(t*6.0 - 15.0) + 10.0); }
float bl_negate_if(float v, uint c){ return c != 0u ? -v : v; }
float bl_grad(uint hash, float x, float y, float z){
  uint h = hash & 15u;
  float u = h < 8u ? x : y;
  float vt = (h == 12u || h == 14u) ? x : z;
  float v = h < 4u ? y : vt;
  return bl_negate_if(u, h & 1u) + bl_negate_if(v, h & 2u);
}
float bl_tri_mix(float v0, float v1, float v2, float v3, float v4, float v5, float v6, float v7, float x, float y, float z){
  float x1 = 1.0 - x, y1 = 1.0 - y, z1 = 1.0 - z;
  return z1*(y1*(v0*x1 + v1*x) + y*(v2*x1 + v3*x)) + z*(y1*(v4*x1 + v5*x) + y*(v6*x1 + v7*x));
}
float bl_perlin(vec3 p){
  vec3 fl = floor(p); ivec3 I = ivec3(fl); vec3 f = p - fl;
  float u = bl_fade(f.x), v = bl_fade(f.y), w = bl_fade(f.z);
  return bl_tri_mix(
    bl_grad(bl_hash_int3(I.x,     I.y,     I.z    ), f.x,       f.y,       f.z),
    bl_grad(bl_hash_int3(I.x + 1, I.y,     I.z    ), f.x - 1.0, f.y,       f.z),
    bl_grad(bl_hash_int3(I.x,     I.y + 1, I.z    ), f.x,       f.y - 1.0, f.z),
    bl_grad(bl_hash_int3(I.x + 1, I.y + 1, I.z    ), f.x - 1.0, f.y - 1.0, f.z),
    bl_grad(bl_hash_int3(I.x,     I.y,     I.z + 1), f.x,       f.y,       f.z - 1.0),
    bl_grad(bl_hash_int3(I.x + 1, I.y,     I.z + 1), f.x - 1.0, f.y,       f.z - 1.0),
    bl_grad(bl_hash_int3(I.x,     I.y + 1, I.z + 1), f.x,       f.y - 1.0, f.z - 1.0),
    bl_grad(bl_hash_int3(I.x + 1, I.y + 1, I.z + 1), f.x - 1.0, f.y - 1.0, f.z - 1.0), u, v, w);
}
float bl_snoise(vec3 p){ float r = bl_perlin(p); return isinf(r) ? 0.0 : 0.9820*r; }
float bl_fbm(vec3 co, float detail, float rough, float lac, bool norm){
  detail = clamp(detail, 0.0, 15.0); rough = max(rough, 0.0);
  vec3 p = co; float fscale = 1.0, amp = 1.0, maxamp = 0.0, sum = 0.0;
  for(int i = 0; i <= int(detail); i++){
    float t = bl_snoise(fscale*p);
    sum += t*amp; maxamp += amp; amp *= rough; fscale *= lac;
  }
  float rmd = detail - floor(detail);
  if(rmd != 0.0){
    float t = bl_snoise(fscale*p);
    float sum2 = sum + t*amp;
    return norm ? mix(0.5*sum/maxamp + 0.5, 0.5*sum2/(maxamp + amp) + 0.5, rmd) : mix(sum, sum2, rmd);
  }
  return norm ? 0.5*sum/maxamp + 0.5 : sum;
}
vec3 bl_offset(float seed){
  return vec3(100.0 + bl_hash_vec2_to_float(vec2(seed, 0.0))*100.0, 100.0 + bl_hash_vec2_to_float(vec2(seed, 1.0))*100.0,
              100.0 + bl_hash_vec2_to_float(vec2(seed, 2.0))*100.0);
}
float bl_noise_tex_n(vec3 co, float scale, float detail, float rough, float lac, float dist, bool norm, out vec3 col){
  vec3 p = co*scale;
  if(dist != 0.0) p += vec3(bl_snoise(p + bl_offset(0.0))*dist, bl_snoise(p + bl_offset(1.0))*dist, bl_snoise(p + bl_offset(2.0))*dist);
  float v = bl_fbm(p, detail, rough, lac, norm);
  col = vec3(v, bl_fbm(p + bl_offset(3.0), detail, rough, lac, norm), bl_fbm(p + bl_offset(4.0), detail, rough, lac, norm));
  return v;
}
float bl_noise_f_n(vec3 co, float scale, float detail, float rough, float lac, float dist, bool norm){
  vec3 p = co*scale;
  if(dist != 0.0) p += vec3(bl_snoise(p + bl_offset(0.0))*dist, bl_snoise(p + bl_offset(1.0))*dist, bl_snoise(p + bl_offset(2.0))*dist);
  return bl_fbm(p, detail, rough, lac, norm);
}
float bl_noise_f(vec3 co, float scale, float detail, float rough, float lac, float dist){ return bl_noise_f_n(co, scale, detail, rough, lac, dist, true); }
float bl_noise_f_raw(vec3 co, float scale, float detail, float rough, float lac, float dist){ return bl_noise_f_n(co, scale, detail, rough, lac, dist, false); }
float bl_noise_tex(vec3 co, float scale, float detail, float rough, float lac, float dist, out vec3 col){ return bl_noise_tex_n(co, scale, detail, rough, lac, dist, true, col); }
float bl_noise_tex_raw(vec3 co, float scale, float detail, float rough, float lac, float dist, out vec3 col){ return bl_noise_tex_n(co, scale, detail, rough, lac, dist, false, col); }
"""

# çekirdek yaklaşığı -> Blender uyumlu sürüm (aynı imza)
_SWAP = (("nk_noise_tex_raw(", "bl_noise_tex_raw("), ("nk_noise_tex(", "bl_noise_tex("),
         ("nk_noise_f_raw(", "bl_noise_f_raw("), ("nk_noise_f(", "bl_noise_f("))


def blenderize(src):
    """Derlenmiş malzeme/dünya GLSL'ini Blender uyumlu düğüm uygulamalarına çevirir; gereken kitaplığı başa ekler."""
    if not src:
        return src
    used = False
    for a, b in _SWAP:
        if a in src:
            src = src.replace(a, b)
            used = True
    lib = BL_NOISE if used else ""
    if "bl_hair_" in src or "bl_fresnel0(" in src:
        lib += BL_HAIR
    return lib + src


# ---------------------------------------------------------------------------------------------- Principled Hair
# Blender'ın Principled Hair parametrelerini (Cycles kaynağındaki dönüşümlerle) bu motorun saç modeline çevirir:
#   soğurma σ: renk kipinde σ = (ln(renk)/ölçek(β_r))², melanin kipinde eumelanin/feomelanin katsayıları + renk tonu σ'sı
#   motorun taban rengi: σ'nın tersi, renk = exp(-sqrt(σ)·ölçek(β_r)) (renk kipinde rengin kendisi)
#   uzunlamasına pürüzlülük: v = (0.726β + 0.812β² + 3.7β²⁰)², motorun lob üssü e ≈ 1/v
#   beyaz parlama (R lobu) gücü: IOR'un dik Fresnel'iyle orantılı; HAIR_SPEC ölçüm ile ayarlanır
HAIR_SPEC = 1.6   # Kürk (Animal Fur Examples) Cycles ölçümüne göre: beyaz pay 0.029

BL_HAIR = r"""
/* ---- Blender uyumlu Principled Hair dönüşümleri (köprüden, GPL) ---- */
float bl_hair_scale(float x){ return (((((0.245*x) + 5.574)*x - 10.73)*x + 2.532)*x - 0.215)*x + 5.969; }
vec3 bl_hair_sigma_refl(vec3 c, float rad){ vec3 s = log(max(c, vec3(1e-6)))/bl_hair_scale(rad); return s*s; }
vec3 bl_hair_sigma_mel(float eu, float pheo){ return eu*vec3(0.506, 0.841, 1.653) + pheo*vec3(0.343, 0.733, 1.924); }
vec3 bl_hair_albedo(vec3 sigma, float rad){ return clamp(exp(-sqrt(max(sigma, vec3(0.0)))*bl_hair_scale(rad)), 0.0, 1.0); }
float bl_hair_rough(float beta){
  float b = clamp(beta, 0.001, 1.0);
  float v = 0.726*b + 0.812*b*b + 3.7*pow(b, 20.0); v *= v;   /* uzunlamasına varyans */
  float e = 1.0/max(v, 1e-4);                                 /* motorun lob üssü */
  return pow(2.0/(e + 2.0), 0.25);                            /* e = 2/r^4 - 2 */
}
float bl_fresnel0(float ior){ float r = (ior - 1.0)/(ior + 1.0); return r*r; }
"""


def principled_hair(g, n, c):
    """nodeglsl kancası: Principled Hair düğümü -> closure c (base, rough, spec)."""
    L = g.lines
    huang = getattr(n, 'model', 'CHIANG') == 'HUANG'
    par = getattr(n, 'parametrization', 'COLOR')
    rnd_in = n.inputs.get('Random')
    rnd = g.inp(n, 'Random', 'f') if (rnd_in is not None and rnd_in.is_linked) else 'G_hair.y'
    k = g.n
    L.append('  float hr%d = %s;' % (k, rnd))
    L.append('  float hfr%d = 1.0 + 2.0*(hr%d - 0.5)*%s;' % (k, k, g.inp(n, 'Random Roughness', 'f')))
    L.append('  float hb%d = %s*hfr%d;' % (k, g.inp(n, 'Roughness', 'f'), k))
    if not huang and n.inputs.get('Radial Roughness') is not None:
        L.append('  float hrad%d = %s*hfr%d;' % (k, g.inp(n, 'Radial Roughness', 'f'), k))
    else:
        L.append('  float hrad%d = hb%d;' % (k, k))
    if par == 'MELANIN':
        L.append('  float hm%d = %s*(1.0 + 2.0*(hr%d - 0.5)*clamp(%s, 0.0, 1.0));' % (k, g.inp(n, 'Melanin', 'f'), k, g.inp(n, 'Random Color', 'f')))
        L.append('  hm%d = -log(max(1.0 - hm%d, 0.0001));' % (k, k))
        L.append('  float hred%d = %s;' % (k, g.inp(n, 'Melanin Redness', 'f')))
        L.append('  vec3 hs%d = bl_hair_sigma_mel(hm%d*(1.0 - hred%d), hm%d*hred%d) + bl_hair_sigma_refl(%s, hrad%d);' % (
            k, k, k, k, k, g.inp(n, 'Tint', 'c'), k))
        L.append('  %s.base = bl_hair_albedo(hs%d, hrad%d);' % (c, k, k))
    elif par == 'ABSORPTION':
        L.append('  %s.base = bl_hair_albedo(%s, hrad%d);' % (c, g.inp(n, 'Absorption Coefficient', 'c'), k))
    else:   # COLOR (doğrudan renk): σ'nın tersi rengin kendisidir
        L.append('  %s.base = clamp(%s, 0.0, 1.0);' % (c, g.inp(n, 'Color', 'c')))
    L.append('  %s.rough = bl_hair_rough(hb%d);' % (c, k))
    L.append('  %s.spec = %r*bl_fresnel0(%s)/bl_fresnel0(1.55);' % (c, float(HAIR_SPEC), g.inp(n, 'IOR', 'f')))
    L.append('  %s.metal = 0.0;' % c)


# ---------------------------------------------------------------- renk rampası tablosu
RAMP_N = 65   # örnek sayısı (Cycles 256 kullanır; aradaki doğrusal aradeğerleme ile 65 görsel olarak eşdeğer)
def ramp_table(cr):
    """B-spline / Cardinal aradeğerlemeli rampa: Blender'ın kendi ColorRamp.evaluate() sonucu (Cycles/EEVEE de
    rampayı tabloya döküp doğrusal okur). Dönüş: RAMP_N adet (r, g, b, a)."""
    return [tuple(round(float(x), 5) for x in cr.evaluate(i / (RAMP_N - 1))) for i in range(RAMP_N)]
