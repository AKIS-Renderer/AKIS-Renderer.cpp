# AKIŞ - Blender düğüm ağacı -> GLSL derleyicisi
# Her malzeme kendi fragment shader'ına derlenir; sayısal girdiler bir UBO'dan (mp.p[i]) okunur, böylece
# animasyonlu değerler yeniden derleme gerektirmez. Yapı (düğümler, bağlantılar, enum ayarları) değişirse
# imza değişir ve yeniden derlenir.
import hashlib
import math

LIB = r"""
#define PI 3.14159265359
uint nk_h(uint x){ x ^= x >> 15; x *= 0x2C1B3C6Du; x ^= x >> 12; x *= 0x297A2D39u; x ^= x >> 15; return x; }
uint nk_h3i(ivec3 c){ return nk_h(uint(c.x) ^ nk_h(uint(c.y) ^ nk_h(uint(c.z) + 0x51ED27u))); }
float nk_u(uint h){ return float(h >> 8)*(1.0/16777216.0); }
vec3 nk_hash33(vec3 p){ uint h = nk_h3i(ivec3(floor(p))); uint h2 = nk_h(h); return vec3(nk_u(h), nk_u(h2), nk_u(nk_h(h2))); }
float nk_hash13(vec3 p){ return nk_u(nk_h3i(ivec3(floor(p)))); }
/* kafes köşesine bağlı rastgele gradyan (tablosuz; hash bitlerinden) */
vec3 nk_gvec(ivec3 c){
  uint h = nk_h3i(c);
  vec3 g = vec3(float(h & 2047u), float((h >> 11) & 2047u), float((h >> 22) & 1023u)*2.0)/1023.5 - 1.0;
  return g*inversesqrt(max(dot(g, g), 1e-6));
}
/* gradyan gürültüsü, ~[-1,1] */
float nk_gnoise(vec3 p){
  ivec3 i = ivec3(floor(p)); vec3 f = p - floor(p);
  vec3 w = f*f*f*(f*(f*6.0 - 15.0) + 10.0);
  float v[8];
  for(int k=0;k<8;k++){
    ivec3 o = ivec3(k & 1, (k >> 1) & 1, (k >> 2) & 1);
    v[k] = dot(nk_gvec(i + o), f - vec3(o));
  }
  float x0 = mix(v[0], v[1], w.x), x1 = mix(v[2], v[3], w.x), x2 = mix(v[4], v[5], w.x), x3 = mix(v[6], v[7], w.x);
  return mix(mix(x0, x1, w.y), mix(x2, x3, w.y), w.z)*1.6;
}
float nk_snoise(vec3 p){ return clamp(nk_gnoise(p), -1.0, 1.0); }
/* fraktal toplam: tam oktavlar + kesirli son oktav; sonuç [0,1] */
float nk_fbm_raw(vec3 p, float detail, float rough, float lac){
  detail = clamp(detail, 0.0, 10.0);
  float g = clamp(rough, 0.0, 1.0);
  float total = 0.0, amp = 1.0, freq = 1.0;
  int full = int(detail);
  for(int i=0;i<=11;i++){
    float k = i <= full ? 1.0 : (i == full + 1 ? detail - float(full) : 0.0);
    if(k <= 0.0) break;
    total += nk_snoise(p*freq)*amp*k;
    amp *= g; freq *= lac;
  }
  return total;
}
float nk_fbm(vec3 p, float detail, float rough, float lac){
  detail = clamp(detail, 0.0, 10.0);
  float g = clamp(rough, 0.0, 1.0);
  float total = 0.0, wsum = 0.0, amp = 1.0, freq = 1.0;
  int full = int(detail);
  for(int i=0;i<=11;i++){
    float k = i <= full ? 1.0 : (i == full + 1 ? detail - float(full) : 0.0);
    if(k <= 0.0) break;
    total += nk_snoise(p*freq)*amp*k;
    wsum += amp*k;
    amp *= g; freq *= lac;
  }
  return 0.5 + 0.5*total/max(wsum, 1e-6);
}
float nk_noise_tex_raw(vec3 p, float scale, float detail, float rough, float lac, float dist, out vec3 col){
  p *= scale;
  if(dist != 0.0) p += vec3(nk_snoise(p + vec3(12.3, 45.1, 78.4)), nk_snoise(p + vec3(91.7, 23.2, 54.6)), nk_snoise(p + vec3(37.9, 68.3, 15.8)))*dist;
  float f = nk_fbm_raw(p, detail, rough, lac);
  col = vec3(f, nk_fbm_raw(p + vec3(31.4, 15.9, 26.5), detail, rough, lac), nk_fbm_raw(p + vec3(53.5, 89.7, 93.2), detail, rough, lac));
  return f;
}
/* yalnız Fac kullanılıyorsa: renk kanallarının iki ek fBm'i hesaplanmaz */
float nk_noise_f_raw(vec3 p, float scale, float detail, float rough, float lac, float dist){
  p *= scale;
  if(dist != 0.0) p += vec3(nk_snoise(p + vec3(12.3, 45.1, 78.4)), nk_snoise(p + vec3(91.7, 23.2, 54.6)), nk_snoise(p + vec3(37.9, 68.3, 15.8)))*dist;
  return nk_fbm_raw(p, detail, rough, lac);
}
float nk_noise_f(vec3 p, float scale, float detail, float rough, float lac, float dist){
  p *= scale;
  if(dist != 0.0) p += vec3(nk_snoise(p + vec3(12.3, 45.1, 78.4)), nk_snoise(p + vec3(91.7, 23.2, 54.6)), nk_snoise(p + vec3(37.9, 68.3, 15.8)))*dist;
  return nk_fbm(p, detail, rough, lac);
}
float nk_noise_tex(vec3 p, float scale, float detail, float rough, float lac, float dist, out vec3 col){
  p *= scale;
  if(dist != 0.0){
    p += vec3(nk_snoise(p + vec3(12.3, 45.1, 78.4)), nk_snoise(p + vec3(91.7, 23.2, 54.6)), nk_snoise(p + vec3(37.9, 68.3, 15.8)))*dist;
  }
  float f = nk_fbm(p, detail, rough, lac);
  col = vec3(f, nk_fbm(p + vec3(31.4, 15.9, 26.5), detail, rough, lac), nk_fbm(p + vec3(53.5, 89.7, 93.2), detail, rough, lac));
  return f;
}
float nk_voronoi(vec3 p, float scale, float rnd, out vec3 col, out vec3 pos){
  p *= scale;
  vec3 cell = floor(p); vec3 lp = p - cell;
  float md = 8.0; vec3 tc = cell; vec3 tp = vec3(0.0);
  for(int k=-1;k<=1;k++) for(int j=-1;j<=1;j++) for(int i=-1;i<=1;i++){
    vec3 o = vec3(i,j,k);
    vec3 pp = o + nk_hash33(cell + o)*clamp(rnd,0.0,1.0);
    float d = length(pp - lp);
    if(d < md){ md = d; tc = cell + o; tp = pp + cell; }
  }
  col = nk_hash33(tc + vec3(7.0)); pos = tp/max(scale, 1e-6);
  return md;
}
float nk_wave(vec3 p, float scale, float dist, float detail, float dscale, float rough, int bands, int prof){
  p *= scale;
  float n = bands == 1 ? length(p)*20.0 : (p.x + p.y + p.z)*10.0;
  if(dist != 0.0) n += dist*(nk_fbm(p*dscale, detail, rough, 2.0)*2.0 - 1.0);
  if(prof == 1) return fract(n*0.5/PI);
  if(prof == 2){ float t = fract(n*0.5/PI); return 1.0 - abs(t*2.0 - 1.0); }
  return 0.5 + 0.5*sin(n - PI*0.5);
}
/* dielektrik Fresnel yansıtırlığı, s ve p kutuplanmalarının ortalaması (eta = n2/n1) */
float nk_fresnel(float cosi, float eta){
  float ci = clamp(abs(cosi), 0.0, 1.0);
  float st2 = (1.0 - ci*ci)/(eta*eta);
  if(st2 >= 1.0) return 1.0;
  float ct = sqrt(1.0 - st2);
  float rs = (ci - eta*ct)/(ci + eta*ct);
  float rp = (eta*ci - ct)/(eta*ci + ct);
  return 0.5*(rs*rs + rp*rp);
}
mat3 nk_euler(vec3 r){
  float cx=cos(r.x), sx=sin(r.x), cy=cos(r.y), sy=sin(r.y), cz=cos(r.z), sz=sin(r.z);
  mat3 X = mat3(1,0,0, 0,cx,sx, 0,-sx,cx);
  mat3 Y = mat3(cy,0,-sy, 0,1,0, sy,0,cy);
  mat3 Z = mat3(cz,sz,0, -sz,cz,0, 0,0,1);
  return Z*Y*X;
}
vec3 nk_rgb2hsv(vec3 c){
  float mx = max(c.r, max(c.g, c.b)), mn = min(c.r, min(c.g, c.b)), d = mx - mn;
  float h = 0.0;
  if(d > 1e-8){
    if(mx == c.r) h = (c.g - c.b)/d;
    else if(mx == c.g) h = 2.0 + (c.b - c.r)/d;
    else h = 4.0 + (c.r - c.g)/d;
    h = fract(h/6.0 + 1.0);
  }
  return vec3(h, mx > 0.0 ? d/mx : 0.0, mx);
}
vec3 nk_hsv2rgb(vec3 c){
  float h = fract(c.x)*6.0, s = clamp(c.y, 0.0, 1.0), v = c.z;
  float k = floor(h), f = h - k;
  float p = v*(1.0 - s), q = v*(1.0 - s*f), t = v*(1.0 - s*(1.0 - f));
  int i = int(k) % 6;
  if(i == 0) return vec3(v, t, p);
  if(i == 1) return vec3(q, v, p);
  if(i == 2) return vec3(p, v, t);
  if(i == 3) return vec3(p, q, v);
  if(i == 4) return vec3(t, p, v);
  return vec3(v, p, q);
}
/* Blender karışım tanımları: Burn/Dodge faktörü bölene uygular */
vec3 nk_burn(vec3 a, vec3 b, float f){
  vec3 t = vec3(1.0 - f) + f*b;
  vec3 r = vec3(1.0) - (vec3(1.0) - a)/max(t, vec3(1e-6));
  return mix(clamp(r, 0.0, 1.0), vec3(0.0), vec3(lessThanEqual(t, vec3(0.0))));
}
vec3 nk_dodge(vec3 a, vec3 b, float f){
  vec3 t = vec3(1.0) - f*b;
  vec3 r = a/max(t, vec3(1e-6));
  return mix(clamp(r, 0.0, 1.0), vec3(1.0), vec3(lessThanEqual(t, vec3(0.0)))*vec3(greaterThan(a, vec3(0.0))));
}
float nk_lum(vec3 c){ return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
vec3 nk_blackbody(float t){
  float q = clamp((t - 800.0)/6000.0, 0.0, 1.0);
  return vec3(1.0, 0.3 + 0.65*q, 0.05 + 0.9*q*q);
}
float nk_safediv(float a, float b){ return b != 0.0 ? a/b : 0.0; }
vec3 nk_safediv3(vec3 a, vec3 b){ return vec3(nk_safediv(a.x,b.x), nk_safediv(a.y,b.y), nk_safediv(a.z,b.z)); }
float nk_wrap(float v, float lo, float hi){ float r = hi - lo; return r != 0.0 ? v - r*floor((v - lo)/r) : lo; }
float nk_pingpong(float a, float s){ return s != 0.0 ? abs(fract((a - s)/(s*2.0))*s*2.0 - s) : 0.0; }
float nk_smin(float a, float b, float k){ if(k <= 0.0) return min(a,b); float h = max(k - abs(a - b), 0.0)/k; return min(a,b) - h*h*h*k/6.0; }

struct Cl { vec3 base; float rough; float metal; float spec; vec3 emit; float transp; vec3 N; float trans; float ior; float alpha; float sss; };
Cl clNew(vec3 N){ Cl c; c.base = vec3(0.8); c.rough = 0.5; c.metal = 0.0; c.spec = 1.0; c.emit = vec3(0.0); c.transp = 0.0; c.N = N; c.trans = 0.0; c.ior = 1.45; c.alpha = 1.0; c.sss = 0.0; return c; }
Cl clMix(Cl a, Cl b, float f){
  f = clamp(f, 0.0, 1.0); Cl c;
  c.base = mix(a.base, b.base, f);
  /* yaygın albedo korunur: Cycles'ta karışımın yaygın payı yalnız yaygın kapanışın rengini taşır
     (ör. yeşil yaygın + gri parlak -> yaygın albedo (1-f) x yeşil; gri renk yaygına sızmaz) */
  float mm = mix(a.metal, b.metal, f);
  if(a.metal != b.metal && mm < 0.999)
    c.base = min(mix(a.base*(1.0 - a.metal), b.base*(1.0 - b.metal), f)/(1.0 - mm), vec3(1.0));
  c.rough = exp(mix(log(max(a.rough, 0.02)), log(max(b.rough, 0.02)), f));
  c.metal = mix(a.metal, b.metal, f); c.spec = mix(a.spec, b.spec, f); c.emit = mix(a.emit, b.emit, f);
  c.transp = mix(a.transp, b.transp, f); c.N = normalize(mix(a.N, b.N, f) + vec3(0.0, 0.0, 1e-6));
  c.trans = mix(a.trans, b.trans, f); c.ior = mix(a.ior, b.ior, f); c.alpha = mix(a.alpha, b.alpha, f); c.sss = mix(a.sss, b.sss, f);
  return c;
}
Cl clAdd(Cl a, Cl b){
  Cl c = clMix(a, b, 0.5);
  c.emit = a.emit + b.emit; c.transp = min(1.0, a.transp + b.transp); c.sss = max(a.sss, b.sss);
  if(a.transp > 0.5 && b.transp < 0.5 && max(b.base.r, max(b.base.g, b.base.b)) == 0.0) c.base = a.base;
  else if(b.transp > 0.5 && a.transp < 0.5 && max(a.base.r, max(a.base.g, a.base.b)) == 0.0) c.base = b.base;
  return c;
}
"""

LUMW = 'vec3(0.2126, 0.7152, 0.0722)'

GLOBALS = """
vec3 G_P; vec3 G_N0; vec3 G_NG; vec3 G_V; vec3 G_gen; vec3 G_lpos; vec3 G_lnor; vec3 G_uv; vec3 G_cam; vec3 G_win; vec3 G_T;
vec4 G_attr; vec3 G_objloc; float G_objrand; float G_back; float G_camray;
vec4 G_hair; /* saç: (intercept, rastgele, uzunluk, saç mı) */
vec2 G_attr2; /* ek öznitelik kanalları (vC.zw) */
"""
CLEMIT = """
Cl _clemit(vec3 e){ Cl c = clNew(G_N0); c.base = vec3(0.0); c.spec = 0.0; c.emit = e; return c; }
"""

SURFACE_FS = """
void main(){
  G_P = wpos; vec3 n = normalize(wnor); G_back = gl_FrontFacing ? 0.0 : 1.0;
  if(mode < 0.5 && !gl_FrontFacing) n = -n;
  G_N0 = n;
  G_NG = normalize(cross(dFdx(wpos), dFdy(wpos)) + vec3(0.0, 0.0, 1e-12)); if(dot(G_NG, n) < 0.0) G_NG = -G_NG;
  G_V = ak.camPos.w > 0.5 ? -normalize((ak.invViewProj*vec4(0,0,1,0)).xyz) : normalize(ak.camPos.xyz - wpos);
  G_gen = vA.xyz; G_lpos = lpos; G_lnor = normalize(lnor + vec3(0.0, 0.0, 1e-9)); G_uv = vec3(vuv, 0.0);
  G_cam = wpos - ak.camPos.xyz; G_win = vec3(gl_FragCoord.xy*ak.res.zw, 0.0);
  G_T = normalize(cross(n, vec3(0.0, 0.0, 1.0)) + vec3(1e-6, 0.0, 0.0)); G_attr = vB; G_objloc = model[3].xyz;
  G_objrand = vC.y; G_hair = vec4(0.0); G_attr2 = vC.zw; G_camray = 1.0;
  Cl c = surf_eval();
  if(mode > 1.5){
    /* sırasız ince yüzey geçişleri: 2 = emisyon (toplamsal), 3 = geçirgenlik (çarpımsal) */
    out0 = mode < 2.5 ? vec4(max(c.emit, vec3(0.0)), 1.0) : vec4(max(c.base, vec3(0.0))*clamp(c.transp, 0.0, 1.0), 1.0);
    out1 = vec4(0.0); out2 = vec4(0.0); out3 = vec4(0.0);
    return;
  }
  if(mode < 0.5 && (c.alpha < 0.5 || c.transp > 0.5)) discard;   /* Saydam BSDF (ör. kameraya görünmez gölge kartı) */
  vec3 N = normalize(c.N);
  if(dot(N, n) < 0.0) N = normalize(N - 1.01*dot(N, n)*n);
  out0 = vec4(max(c.base, vec3(0.0)), clamp(c.rough, 0.0, 1.0));
  if(mPar.z > 1.5){
    /* yansımasız ince yüzey (Saydam BSDF + emisyon kartları): cam sayılmasın; pürüzlülük 1 -> Fresnel/parlama yok */
    if(c.spec < 0.01) out0.a = 1.0;
    out1 = vec4(N, -1.0);
    out2 = vec4(max(c.emit, vec3(0.0)), clamp(c.transp, 0.0, 1.0));
  } else if(mode > 0.5){
    out1 = vec4(N, c.metal);
    out2 = vec4(max(c.emit, vec3(0.0)), max(c.ior, 1.0001));
  } else {
    out1 = vec4(N, clamp(c.metal, 0.0, 1.0));
    out2 = vec4(max(c.emit, vec3(0.0)), clamp(c.spec, 0.0, 4.0));
  }
  out3 = vec4(wpos, 1.0 + clamp(c.sss, 0.0, 1.0));   /* .w: 1 = yüzey, 1+sss = yüzey altı saçılımlı */
}
"""

VOX_FS = """
void main(){
  G_P = wpos; vec3 n = normalize(wnor); G_back = 0.0;
  G_N0 = n; G_NG = n; G_V = n;
  G_gen = vA.xyz; G_lpos = lpos; G_lnor = normalize(lnor + vec3(0.0, 0.0, 1e-9)); G_uv = vec3(vuv, 0.0);
  G_cam = wpos - ak.camPos.xyz; G_win = vec3(0.0); G_T = normalize(cross(n, vec3(0.0, 0.0, 1.0)) + vec3(1e-6, 0.0, 0.0));
  G_attr = vB; G_objloc = model[3].xyz; G_objrand = vC.y; G_hair = vec4(0.0); G_attr2 = vC.zw; G_camray = 0.0;
  Cl c = surf_eval();
  if(c.alpha < 0.5) discard;
  voxWrite(c.base, c.rough, c.metal, c.emit, n, mode > 0.5);
  out0 = vec4(0.0);
}
"""

WORLD_SKYBG = """
/* cam = 1: kamera ışını (görünen arka plan), cam = 0: aydınlatma (Light Path 'Is Camera Ray' hileleri için) */
vec3 skyEval(vec3 D, float cam){
  G_gen = D; G_N0 = D; G_NG = D; G_P = D*1.0e4; G_V = -D; G_lpos = D; G_lnor = D; G_uv = D; G_cam = D;
  G_win = vec3(0.0); G_T = vec3(1.0, 0.0, 0.0); G_attr = vec4(0.0); G_objloc = vec3(0.0); G_objrand = 0.5; G_hair = vec4(0.0); G_attr2 = vec2(0.0);
  G_back = 0.0; G_camray = cam;
  /* Window koordinatı: her ışında (kamera ve aydınlatma) yönün kamera görüntü düzlemine izdüşümü (Cycles gibi);
     kameranın arkasındaki yönler de düzlemin dışına düşer (gradyan arka planlar aydınlatmada da doğru kararır) */
  { vec4 wc = ak.viewProj*vec4(ak.camPos.xyz + D*100.0, 1.0); G_win = vec3(wc.xy/max(abs(wc.w), 1e-6)*0.5 + 0.5, 0.0); }
  return max(surf_eval().emit, vec3(0.0));
}
vec3 skyBG(vec3 D){ return skyEval(D, 1.0); }
"""


class Unsupported(Exception):
    pass


# köprü kancası: renk rampasının (B-spline / Cardinal) N örnekli tablosu, cr -> [(r,g,b,a)...] (Cycles da rampayı tabloya döker)
RAMP_TABLE = None
# isteğe bağlı kanca: Principled Hair düğümünü çeviren işlev f(gen, node, closure_adı); None ise taban renk yaklaşımı
HAIR_PRINCIPLED = None


class Gen:
    """Tek bir çıkış soketini GLSL'e derler.
    mode: 'surface' (fragment) | 'world' (compute; türev yok)"""

    default_uv = None

    def __init__(self, mode='surface'):
        self.mode = mode
        self.lines = []
        self.pre = []   # fonksiyon dışı bildirimler (sabit tablolar: global const dizi GPU'da sabit bellekte kalır)
        self.params = []        # (getter, kind) kind: 'f' | 'v'
        self.memo = {}
        self.images = []        # bpy.types.Image
        self.attrs = []         # (ad, bileşen sayısı, ofset)
        self.attr_off = 0
        self.n = 0
        self.sig = []
        self.group_stack = []

    # ---------- yardımcılar
    def var(self, typ, expr):
        self.n += 1
        name = 'v%d' % self.n
        self.lines.append('  %s %s = %s;' % ({'f': 'float', 'v': 'vec3', 'c': 'vec3', 'cl': 'Cl', 'v2': 'vec2', 'v4': 'vec4'}[typ], name, expr))
        return name

    def param(self, getter, kind):
        i = len(self.params)
        self.params.append((getter, kind))
        return ('mp.p[%d].x' % i) if kind == 'f' else ('mp.p[%d].xyz' % i)

    def param_value(self, value):
        if isinstance(value, (tuple, list)):
            v = tuple(float(x) for x in value)
            return self.param(lambda v=v: v, 'v')
        v = float(value)
        return self.param(lambda v=v: v, 'f')

    def sock_param(self, s):
        dv = s.default_value
        try:
            n = len(dv)
        except TypeError:
            n = 0
        if n:
            return self.param(lambda s=s: tuple(s.default_value), 'v'), ('c' if s.type == 'RGBA' else 'v')
        return self.param(lambda s=s: float(s.default_value), 'f'), 'f'

    @staticmethod
    def conv(expr, frm, to):
        if frm == to or (frm in 'vc' and to in 'vc'):
            return expr
        if to == 'f':
            if frm == 'c':
                return 'dot(%s, %s)' % (expr, LUMW)
            if frm == 'v':
                return 'dot(%s, vec3(1.0/3.0))' % expr
            if frm == 'cl':
                return 'nk_lum(%s.emit)' % expr
        if to in 'vc':
            if frm == 'f':
                return 'vec3(%s)' % expr
            if frm == 'cl':
                return '%s.emit' % expr
        if to == 'cl':
            if frm in 'fvc':
                e = expr if frm != 'f' else 'vec3(%s)' % expr
                return '_clemit(%s)' % e
        return expr

    def attr_alloc(self, nm, ncomp):
        """öznitelik kanalı ayır: 0-3 -> vB (G_attr), 4-5 -> vC.zw (G_attr2); 3 bileşenliler yalnız vB'ye sığar"""
        for a in self.attrs:
            if a[0] == nm:
                return a
        off = self.attr_off
        if ncomp > 1 and off < 4 and off + ncomp > 4:
            off = 4
        if (ncomp == 3 and off + 3 > 4) or off + ncomp > 6:
            return None
        a = (nm, ncomp, off)
        self.attrs.append(a)
        self.attr_off = off + ncomp
        return a

    def attr_expr(self, a):
        nm, nc, off = a
        comps = ['G_attr.%s' % 'xyzw'[o] if o < 4 else 'G_attr2.%s' % 'xy'[o - 4] for o in range(off, off + nc)]
        return comps[0] if nc == 1 else 'vec%d(%s)' % (nc, ', '.join(comps))

    def default_vector(self, node, sname):
        """bağlanmamış vektör girdileri için Blender varsayılanı"""
        if sname == 'Normal':
            return 'G_N0'
        t = node.type
        if t == 'TEX_IMAGE':
            return 'G_uv'
        if t == 'TEX_ENVIRONMENT':
            return 'G_gen'
        return 'G_gen'

    def inp(self, node, key, want):
        """düğüm girdisini (ad veya indeks) derle, istenen türe çevir"""
        if isinstance(key, int):
            s = node.inputs[key]
        else:
            s = node.inputs.get(key)
            if s is None:
                return {'f': '0.0', 'v': 'vec3(0.0)', 'c': 'vec3(0.0)', 'cl': 'clNew(G_N0)'}[want]
        return self.sock(s, want, node)

    def sock(self, s, want, node=None):
        if s.is_linked:
            lk = s.links[0]
            if not getattr(lk, 'is_muted', False) and getattr(lk, 'is_valid', True):
                e, t = self.out(lk.from_node, lk.from_socket)
                return self.conv(e, t, want)
        if s.type == 'SHADER':
            return 'clNew(G_N0)' if want == 'cl' else self.conv('vec3(0.0)', 'c', want)
        if s.type == 'VECTOR' and getattr(s, 'hide_value', False):
            n = node if node is not None else s.node
            return self.conv(self.default_vector(n, s.name), 'v', want)
        if hasattr(s, 'default_value') and not isinstance(s.default_value, str):
            e, t = self.sock_param(s)
            return self.conv(e, t, want)
        if s.type == 'VECTOR':
            n = node if node is not None else s.node
            return self.conv(self.default_vector(n, s.name), 'v', want)
        return {'f': '0.0', 'v': 'vec3(0.0)', 'c': 'vec3(0.0)', 'cl': 'clNew(G_N0)'}[want]

    def otype(self, sock):
        return {'VALUE': 'f', 'INT': 'f', 'BOOLEAN': 'f', 'RGBA': 'c', 'VECTOR': 'v', 'SHADER': 'cl'}.get(sock.type, 'f')

    def out(self, node, osock):
        key = (node.id_data.name, node.name, osock.identifier, tuple(self.group_stack_ids()))
        if key in self.memo:
            return self.memo[key]
        e, t = self._out(node, osock)
        # bileşik ifadeleri parantezle (öncelik hatalarını önler: (a + b).xy)
        if t != 'cl' and any(ch in e for ch in '+-*/?<>=&|,') and not (e.startswith('(') and e.endswith(')') and e.count('(') == 1):
            e = '(' + e + ')'
        r = (e, t)
        self.memo[key] = r
        return r

    def group_stack_ids(self):
        return [g.name for g, _ in self.group_stack]

    # ---------- düğüm türleri
    def _out(self, n, o):
        t = n.type
        name = o.name
        self.sig.append(t)
        if getattr(n, 'mute', False):
            for i in n.inputs:
                if i.type == o.type:
                    return self.sock(i, self.otype(o), n), self.otype(o)
            return '0.0', 'f'
        if t == 'REROUTE':
            return self.sock(n.inputs[0], self.otype(o), n), self.otype(o)
        if t == 'GROUP_INPUT':
            if not self.group_stack:
                return '0.0', 'f'
            g, outer = self.group_stack[-1]
            s = outer.inputs.get(name)
            if s is None:
                return '0.0', 'f'
            self.group_stack.pop()
            try:
                e = self.sock(s, self.otype(o), outer)
            finally:
                self.group_stack.append((g, outer))
            return e, self.otype(o)
        if t == 'GROUP':
            tree = n.node_tree
            if tree is None:
                return '0.0', 'f'
            for gn in tree.nodes:
                if gn.type == 'GROUP_OUTPUT' and getattr(gn, 'is_active_output', True):
                    s = gn.inputs.get(name)
                    if s is None:
                        break
                    self.group_stack.append((tree, n))
                    try:
                        e = self.sock(s, self.otype(o), gn)
                    finally:
                        self.group_stack.pop()
                    return e, self.otype(o)
            return '0.0', 'f'
        if t == 'VALUE':
            return self.param(lambda o=o: float(o.default_value), 'f'), 'f'
        if t == 'RGB':
            return self.param(lambda o=o: tuple(o.default_value)[:3], 'v'), 'c'

        # --- girdiler
        if t == 'TEX_COORD':
            m = {'Generated': 'G_gen', 'Normal': 'G_lnor', 'UV': 'G_uv', 'Object': 'G_lpos',
                 'Camera': 'G_cam', 'Window': 'G_win', 'Reflection': 'reflect(-G_V, G_N0)'}
            return m.get(name, 'G_gen'), 'v'
        if t == 'NEW_GEOMETRY':
            if name == 'Position': return 'G_P', 'v'
            if name in ('Normal',): return 'G_N0', 'v'
            if name == 'True Normal': return 'G_NG', 'v'
            if name == 'Incoming': return 'G_V', 'v'
            if name == 'Backfacing': return 'G_back', 'f'
            if name == 'Tangent': return 'G_T', 'v'
            if name == 'Pointiness': return '0.5', 'f'
            if name == 'Random Per Island': return '0.5', 'f'
            return 'vec3(0.0)', 'v'
        if t in ('ATTRIBUTE', 'VERTEX_COLOR'):
            nm = getattr(n, 'attribute_name', '') or getattr(n, 'layer_name', '')
            if getattr(n, 'attribute_type', 'GEOMETRY') != 'GEOMETRY' or self.mode == 'world':
                return ('0.0', 'f') if name in ('Fac', 'Alpha') else ('vec3(0.0)', 'c')
            if getattr(self, 'hair', False) and nm == 'surface_uv_coordinate':
                return ('G_uv.x', 'f') if name in ('Fac', 'Alpha') else ('G_uv', 'v')   # Curves saçı: telin kök UV'si
            a = self.attr_alloc(nm, 3 if name in ('Color', 'Vector') else 1)
            if a is None:
                return ('0.25', 'f') if name in ('Fac', 'Alpha') else ('vec3(0.25)', 'c')
            e = self.attr_expr(a)
            if a[1] == 1:
                return (e, 'f') if name in ('Fac', 'Alpha') else ('vec3(%s)' % e, 'c')
            if a[1] == 2:
                e = 'vec3(%s, 0.0)' % e
            return ('dot(%s, vec3(1.0/3.0))' % e, 'f') if name in ('Fac', 'Alpha') else (e, 'c')
        if t == 'UVMAP':
            nm = getattr(n, 'uv_map', '')
            if not nm or nm == self.default_uv or self.mode == 'world' or getattr(self, 'hair', False):
                return 'G_uv', 'v'   # saçta tek UV vardır: kökün emitter UV'si
            a = self.attr_alloc(nm, 2)
            if a is None:
                return 'G_uv', 'v'
            return 'vec3(%s, 0.0)' % self.attr_expr(a), 'v'
        if t == 'LAYER_WEIGHT':
            bl = self.inp(n, 'Blend', 'f')
            N = self.inp(n, 'Normal', 'v')
            if name == 'Fresnel':
                return self.var('f', 'nk_fresnel(dot(G_V, %s), 1.0/max(1.0 - clamp(%s,0.0,1.0), 1e-5))' % (N, bl)), 'f'
            b = self.var('f', 'clamp(%s, 0.0, 0.99999)' % bl)
            ex = self.var('f', '(%s <= 0.5) ? (%s*2.0) : (1.0/(2.0 - 2.0*%s))' % (b, b, b))
            return self.var('f', '1.0 - pow(clamp(abs(dot(G_V, %s)), 0.0, 1.0), %s)' % (N, ex)), 'f'
        if t == 'FRESNEL':
            ior = self.inp(n, 'IOR', 'f')
            N = self.inp(n, 'Normal', 'v')
            return self.var('f', 'nk_fresnel(dot(G_V, %s), max(%s, 1e-5))' % (N, ior)), 'f'
        if t == 'LIGHT_PATH':
            if name == 'Is Camera Ray': return 'G_camray', 'f'
            if name in ('Ray Length',): return 'length(G_P - ak.camPos.xyz)', 'f'
            return '0.0', 'f'
        if t == 'CAMERA':
            if name in ('View Distance', 'View Z Depth'): return 'length(ak.camPos.xyz - G_P)', 'f'
            return '-G_V', 'v'
        if t == 'HAIR_INFO':
            if name == 'Is Strand': return 'G_hair.w', 'f'
            if name == 'Intercept': return 'G_hair.x', 'f'
            if name == 'Random': return 'G_hair.y', 'f'
            if name == 'Length': return 'G_hair.z', 'f'
            if name == 'Thickness': return '0.001', 'f'
            if name == 'Tangent Normal': return 'G_N0', 'v'
            return '0.0', 'f'
        if t == 'PARTICLE_INFO':
            if name == 'Random': return 'G_hair.y', 'f'
            if name == 'Index': return '0.0', 'f'
            return '0.0', 'f'
        if t == 'OBJECT_INFO':
            if name == 'Location': return 'G_objloc', 'v'
            if name == 'Random': return 'G_objrand', 'f'
            if name == 'Color': return 'vec3(1.0)', 'c'
            return '1.0', 'f'
        if t in ('AMBIENT_OCCLUSION',):
            return ('1.0', 'f') if name == 'AO' else (self.inp(n, 'Color', 'c'), 'c')
        if t == 'WIREFRAME':
            return '0.0', 'f'
        if t == 'BEVEL':
            return 'G_N0', 'v'
        if t == 'BLACKBODY':
            return 'nk_blackbody(%s)' % self.inp(n, 'Temperature', 'f'), 'c'
        if t == 'LIGHT_FALLOFF':
            # kamera/ışık ışını için: Quadratic = fiziksel (güç olduğu gibi); Linear/Constant mesafe ile ölçeklenir
            st = self.inp(n, 'Strength', 'f')
            if name == 'Quadratic':
                return st, 'f'
            d = 'max(length(ak.camPos.xyz - G_P), 1e-3)'
            return ('(%s*%s)' % (st, d), 'f') if name == 'Linear' else ('(%s*%s*%s)' % (st, d, d), 'f')

        # --- dönüştürücüler
        if t == 'MATH':
            return self.math(n), 'f'
        if t == 'VECT_MATH':
            return self.vmath(n, name)
        if t == 'MAP_RANGE':
            return self.maprange(n, name)
        if t == 'CLAMP':
            v = self.inp(n, 'Value', 'f'); a = self.inp(n, 'Min', 'f'); b = self.inp(n, 'Max', 'f')
            if getattr(n, 'clamp_type', 'MINMAX') == 'RANGE':
                return 'clamp(%s, min(%s,%s), max(%s,%s))' % (v, a, b, a, b), 'f'
            return 'min(max(%s, %s), %s)' % (v, a, b), 'f'
        if t in ('MIX', 'MIX_RGB'):
            return self.mix(n)
        if t == 'VALTORGB':
            return self.ramp(n, name)
        if t in ('SEPXYZ', 'SEPARATE_XYZ', 'SEPRGB', 'SEPARATE_RGB', 'SEPARATE_COLOR', 'SEPHSV'):
            src = n.inputs[0]
            v = self.var('v', self.sock(src, 'v', n))
            if t == 'SEPHSV' or getattr(n, 'mode', 'RGB') == 'HSV':
                v = self.var('v', 'nk_rgb2hsv(%s)' % v)
            idx = {'X': 0, 'Y': 1, 'Z': 2, 'R': 0, 'G': 1, 'B': 2, 'Red': 0, 'Green': 1, 'Blue': 2,
                   'H': 0, 'S': 1, 'V': 2, 'Hue': 0, 'Saturation': 1, 'Value': 2}.get(name, 0)
            return '%s.%s' % (v, 'xyz'[idx]), 'f'
        if t in ('COMBXYZ', 'COMBINE_XYZ', 'COMBRGB', 'COMBINE_RGB', 'COMBINE_COLOR', 'COMBHSV'):
            a, b, c = (self.sock(n.inputs[i], 'f', n) for i in range(3))
            e = 'vec3(%s, %s, %s)' % (a, b, c)
            if t == 'COMBHSV' or getattr(n, 'mode', 'RGB') == 'HSV':
                e = 'nk_hsv2rgb(%s)' % e
            return e, ('v' if 'XYZ' in t else 'c')
        if t == 'RGBTOBW':
            return 'dot(%s, %s)' % (self.inp(n, 0, 'c'), LUMW), 'f'
        if t == 'INVERT':
            f = self.inp(n, 'Fac', 'f'); c = self.inp(n, 'Color', 'c')
            return 'mix(%s, vec3(1.0) - %s, %s)' % (c, c, f), 'c'
        if t == 'GAMMA':
            return 'pow(max(%s, vec3(0.0)), vec3(%s))' % (self.inp(n, 'Color', 'c'), self.inp(n, 'Gamma', 'f')), 'c'
        if t == 'BRIGHTCONTRAST':
            c = self.inp(n, 'Color', 'c'); b = self.inp(n, 'Bright', 'f'); k = self.inp(n, 'Contrast', 'f')
            return 'max((1.0 + %s)*%s + vec3(%s - %s*0.5), vec3(0.0))' % (k, c, b, k), 'c'
        if t == 'HUE_SAT':
            c = self.inp(n, 'Color', 'c'); f = self.inp(n, 'Fac', 'f')
            h = self.inp(n, 'Hue', 'f'); s = self.inp(n, 'Saturation', 'f'); v = self.inp(n, 'Value', 'f')
            hsv = self.var('v', 'nk_rgb2hsv(%s)' % c)
            r = 'nk_hsv2rgb(vec3(fract(%s.x + %s - 0.5), clamp(%s.y*%s, 0.0, 1.0), %s.z*%s))' % (hsv, h, hsv, s, hsv, v)
            return 'mix(%s, %s, %s)' % (c, r, f), 'c'
        if t == 'CURVE_RGB' or t == 'CURVE_VEC' or t == 'CURVE_FLOAT':
            # eğri: ortadaki noktalarla yaklaşık doğrusal (yapısal değişiklikte yeniden derlenir)
            if t == 'CURVE_FLOAT':
                return self.inp(n, 'Value', 'f'), 'f'
            return self.inp(n, 'Color' if t == 'CURVE_RGB' else 'Vector', 'c'), 'c'
        if t == 'MAPPING':
            v = self.inp(n, 'Vector', 'v')
            loc = self.inp(n, 'Location', 'v') if n.inputs.get('Location') and n.inputs['Location'].enabled else 'vec3(0.0)'
            rot = self.inp(n, 'Rotation', 'v')
            scl = self.inp(n, 'Scale', 'v') if n.inputs.get('Scale') and n.inputs['Scale'].enabled else 'vec3(1.0)'
            vt = getattr(n, 'vector_type', 'POINT')
            if vt == 'POINT':
                return 'nk_euler(%s)*(%s*%s) + %s' % (rot, v, scl, loc), 'v'
            if vt == 'TEXTURE':
                return 'nk_safediv3(transpose(nk_euler(%s))*(%s - %s), %s)' % (rot, v, loc, scl), 'v'
            if vt == 'VECTOR':
                return 'nk_euler(%s)*(%s*%s)' % (rot, v, scl), 'v'
            return 'normalize(nk_euler(%s)*nk_safediv3(%s, %s))' % (rot, v, scl), 'v'
        if t == 'VECTOR_ROTATE':
            return self.inp(n, 'Vector', 'v'), 'v'
        if t == 'NORMAL':
            nv = self.param(lambda o=n.outputs[0]: tuple(o.default_value), 'v')
            if name == 'Dot':
                return 'dot(normalize(%s), normalize(%s))' % (self.inp(n, 'Normal', 'v'), nv), 'f'
            return nv, 'v'
        if t == 'BUMP':
            return self.bump(n), 'v'
        if t == 'NORMAL_MAP':
            return self.normalmap(n), 'v'
        if t in ('DISPLACEMENT', 'VECTOR_DISPLACEMENT'):
            return 'vec3(0.0)', 'v'

        # --- dokular
        if t == 'TEX_NOISE':
            v = self.inp(n, 'Vector', 'v')
            sc = self.inp(n, 'Scale', 'f'); dt = self.inp(n, 'Detail', 'f'); rg = self.inp(n, 'Roughness', 'f')
            lc = self.inp(n, 'Lacunarity', 'f') if n.inputs.get('Lacunarity') else '2.0'
            ds = self.inp(n, 'Distortion', 'f')
            self.n += 1
            cn = 'nc%d' % self.n
            fn = 'nf%d' % self.n
            fnc = 'nk_noise_tex' if getattr(n, 'normalize', True) else 'nk_noise_tex_raw'
            co = n.outputs.get('Color')
            if name != 'Color' and not (co is not None and co.is_linked):
                fnf = 'nk_noise_f' if getattr(n, 'normalize', True) else 'nk_noise_f_raw'
                self.lines.append('  float %s = %s(%s, %s, %s, %s, %s, %s);' % (fn, fnf, v, sc, dt, rg, lc, ds))
                return fn, 'f'
            self.lines.append('  vec3 %s; float %s = %s(%s, %s, %s, %s, %s, %s, %s);' % (cn, fn, fnc, v, sc, dt, rg, lc, ds, cn))
            return (cn, 'c') if name == 'Color' else (fn, 'f')
        if t == 'TEX_VORONOI':
            v = self.inp(n, 'Vector', 'v'); sc = self.inp(n, 'Scale', 'f')
            rn = self.inp(n, 'Randomness', 'f') if n.inputs.get('Randomness') else '1.0'
            self.n += 1
            k = self.n
            self.lines.append('  vec3 vc%d, vp%d; float vd%d = nk_voronoi(%s, %s, %s, vc%d, vp%d);' % (k, k, k, v, sc, rn, k, k))
            if name == 'Color': return 'vc%d' % k, 'c'
            if name == 'Position': return 'vp%d' % k, 'v'
            return 'vd%d' % k, 'f'
        if t == 'TEX_WAVE':
            v = self.inp(n, 'Vector', 'v'); sc = self.inp(n, 'Scale', 'f'); ds = self.inp(n, 'Distortion', 'f')
            dt = self.inp(n, 'Detail', 'f'); dsc = self.inp(n, 'Detail Scale', 'f'); rg = self.inp(n, 'Detail Roughness', 'f')
            bands = 1 if getattr(n, 'wave_type', 'BANDS') == 'RINGS' else 0
            prof = {'SIN': 0, 'SAW': 1, 'TRI': 2}.get(getattr(n, 'wave_profile', 'SIN'), 0)
            f = self.var('f', 'nk_wave(%s, %s, %s, %s, %s, %s, %d, %d)' % (v, sc, ds, dt, dsc, rg, bands, prof))
            return (('vec3(%s)' % f), 'c') if name == 'Color' else (f, 'f')
        if t == 'TEX_GRADIENT':
            v = self.var('v', self.inp(n, 'Vector', 'v'))
            gt = getattr(n, 'gradient_type', 'LINEAR')
            e = {'LINEAR': '%s.x', 'QUADRATIC': 'max(%s.x, 0.0)*max(%s.x, 0.0)', 'EASING': 'smoothstep(0.0, 1.0, %s.x)',
                 'DIAGONAL': '(%s.x + %s.y)*0.5', 'SPHERICAL': 'max(1.0 - length(%s), 0.0)',
                 'QUADRATIC_SPHERE': 'pow(max(1.0 - length(%s), 0.0), 2.0)',
                 'RADIAL': 'atan(%s.y, %s.x)/(2.0*PI) + 0.5'}.get(gt, '%s.x')
            e = e.replace('%s', v)
            f = self.var('f', 'clamp(%s, 0.0, 1.0)' % e)
            return (('vec3(%s)' % f), 'c') if name == 'Color' else (f, 'f')
        if t == 'TEX_CHECKER':
            v = self.inp(n, 'Vector', 'v'); sc = self.inp(n, 'Scale', 'f')
            c1 = self.inp(n, 'Color1', 'c'); c2 = self.inp(n, 'Color2', 'c')
            f = self.var('f', 'mod(dot(floor(%s*%s*0.999999 + 1e-5), vec3(1.0)), 2.0)' % (v, sc))
            return ('mix(%s, %s, %s)' % (c2, c1, f), 'c') if name == 'Color' else (f, 'f')
        if t == 'TEX_WHITE_NOISE':
            v = self.inp(n, 'Vector', 'v')
            h = self.var('v', 'nk_hash33(%s*1024.0)' % v)
            return (h, 'c') if name == 'Color' else ('%s.x' % h, 'f')
        if t in ('TEX_MAGIC', 'TEX_BRICK', 'TEX_MUSGRAVE', 'TEX_GABOR'):
            if t == 'TEX_MUSGRAVE':
                v = self.inp(n, 'Vector', 'v'); sc = self.inp(n, 'Scale', 'f'); dt = self.inp(n, 'Detail', 'f')
                f = self.var('f', 'nk_fbm(%s*%s, %s, 0.5, 2.0)' % (v, sc, dt))
                return f, 'f'
            return ('vec3(0.5)', 'c') if name == 'Color' else ('0.5', 'f')
        if t in ('TEX_IMAGE', 'TEX_ENVIRONMENT'):
            img = n.image
            if img is None:
                return ('vec3(1.0, 0.0, 1.0)', 'c') if name == 'Color' else ('1.0', 'f')
            if img not in self.images and len(self.images) >= 8:
                # sampler sınırı: fazla dokular ortalama renge iner
                from .voxelize import image_average
                return (self.param_value(image_average(img)), 'c') if name == 'Color' else ('1.0', 'f')
            if img in self.images:
                k = self.images.index(img)
            else:
                k = len(self.images)
                self.images.append(img)
            v = self.inp(n, 'Vector', 'v')
            if t == 'TEX_ENVIRONMENT':
                d = self.var('v', 'normalize(%s)' % v)
                uv = 'vec2(0.5 - atan(%s.y, %s.x)/(2.0*PI), 0.5 + asin(clamp(%s.z, -1.0, 1.0))/PI)' % (d, d, d)
            else:
                uv = '(%s).xy' % v
            ext = getattr(n, 'extension', 'REPEAT') if t == 'TEX_IMAGE' else 'REPEAT'
            uvv = self.var('v2', uv)
            if ext == 'EXTEND':
                uvs = 'clamp(%s, vec2(0.0), vec2(1.0))' % uvv
            elif ext == 'MIRROR':
                uvs = '(vec2(1.0) - abs(mod(%s, vec2(2.0)) - vec2(1.0)))' % uvv
            else:
                uvs = uvv
            fn = 'textureLod' if self.mode == 'world' else 'texture'
            lod = ', 0.0' if self.mode == 'world' else ''
            smp = self.var('v4', '%s(mtex%d, %s%s)' % (fn, k, uvs, lod))
            if ext == 'CLIP':
                # sınır dışı: Cycles gibi saydam siyah
                smp = self.var('v4', '%s*((all(greaterThanEqual(%s, vec2(0.0))) && all(lessThanEqual(%s, vec2(1.0)))) ? 1.0 : 0.0)' % (smp, uvv, uvv))
            if name == 'Alpha':
                return '%s.a' % smp, 'f'
            return self.var('v', '%s.rgb' % smp), 'c'
        if t == 'TEX_SKY':
            return 'mix(vec3(0.6, 0.7, 0.85), vec3(0.15, 0.35, 0.8), clamp(G_gen.z, 0.0, 1.0))', 'c'

        # --- shader'lar
        if o.type == 'SHADER':
            return self.shader(n), 'cl'
        if o is not None and hasattr(o, 'default_value') and not isinstance(o.default_value, str):
            try:
                return self.param_value(tuple(o.default_value)[:3]), 'c'
            except TypeError:
                return self.param_value(o.default_value), 'f'
        return '0.0', 'f'

    def math(self, n):
        op = n.operation
        a = self.sock(n.inputs[0], 'f', n)
        b = self.sock(n.inputs[1], 'f', n) if len(n.inputs) > 1 else '0.0'
        c = self.sock(n.inputs[2], 'f', n) if len(n.inputs) > 2 else '0.0'
        e = {
            'ADD': '(%s + %s)' % (a, b), 'SUBTRACT': '(%s - %s)' % (a, b), 'MULTIPLY': '(%s * %s)' % (a, b),
            'DIVIDE': 'nk_safediv(%s, %s)' % (a, b), 'MULTIPLY_ADD': '(%s*%s + %s)' % (a, b, c),
            'POWER': '(%s >= 0.0 ? pow(%s, %s) : (fract(%s) == 0.0 ? pow(abs(%s), %s)*(mod(%s, 2.0) == 0.0 ? 1.0 : -1.0) : 0.0))' % (a, a, b, b, a, b, b),
            'LOGARITHM': '((%s > 0.0 && %s > 0.0) ? log(%s)/log(%s) : 0.0)' % (a, b, a, b),
            'SQRT': 'sqrt(max(%s, 0.0))' % a, 'INVERSE_SQRT': '(%s > 0.0 ? inversesqrt(%s) : 0.0)' % (a, a),
            'ABSOLUTE': 'abs(%s)' % a, 'EXPONENT': 'exp(min(%s, 80.0))' % a,
            'MINIMUM': 'min(%s, %s)' % (a, b), 'MAXIMUM': 'max(%s, %s)' % (a, b),
            'LESS_THAN': '(%s < %s ? 1.0 : 0.0)' % (a, b), 'GREATER_THAN': '(%s > %s ? 1.0 : 0.0)' % (a, b),
            'SIGN': 'sign(%s)' % a, 'COMPARE': '(abs(%s - %s) <= max(%s, 1e-5) ? 1.0 : 0.0)' % (a, b, c),
            'SMOOTH_MIN': 'nk_smin(%s, %s, %s)' % (a, b, c), 'SMOOTH_MAX': '-nk_smin(-%s, -%s, %s)' % (a, b, c),
            'ROUND': 'floor(%s + 0.5)' % a, 'FLOOR': 'floor(%s)' % a, 'CEIL': 'ceil(%s)' % a, 'TRUNC': 'trunc(%s)' % a,
            'FRACT': '(%s - floor(%s))' % (a, a), 'MODULO': '(%s != 0.0 ? mod(%s, %s) - (%s < 0.0 && mod(%s,%s) != 0.0 ? %s : 0.0) : 0.0)' % (b, a, b, a, a, b, b),
            'FLOORED_MODULO': '(%s != 0.0 ? %s - floor(%s/%s)*%s : 0.0)' % (b, a, a, b, b),
            'WRAP': 'nk_wrap(%s, %s, %s)' % (a, c, b), 'SNAP': '(%s != 0.0 ? floor(%s/%s)*%s : 0.0)' % (b, a, b, b),
            'PINGPONG': 'nk_pingpong(%s, %s)' % (a, b),
            'SINE': 'sin(%s)' % a, 'COSINE': 'cos(%s)' % a, 'TANGENT': 'tan(%s)' % a,
            'ARCSINE': 'asin(clamp(%s, -1.0, 1.0))' % a, 'ARCCOSINE': 'acos(clamp(%s, -1.0, 1.0))' % a,
            'ARCTANGENT': 'atan(%s)' % a, 'ARCTAN2': 'atan(%s, %s)' % (a, b),
            'SINH': 'sinh(%s)' % a, 'COSH': 'cosh(%s)' % a, 'TANH': 'tanh(%s)' % a,
            'RADIANS': 'radians(%s)' % a, 'DEGREES': 'degrees(%s)' % a,
        }.get(op, a)
        if getattr(n, 'use_clamp', False):
            e = 'clamp(%s, 0.0, 1.0)' % e
        return self.var('f', e)

    def vmath(self, n, name):
        op = n.operation
        a = self.sock(n.inputs[0], 'v', n)
        b = self.sock(n.inputs[1], 'v', n)
        c = self.sock(n.inputs[2], 'v', n) if len(n.inputs) > 2 else 'vec3(0.0)'
        sc = n.inputs.get('Scale')
        s = self.sock(sc, 'f', n) if sc is not None else '1.0'
        fl = {'DOT_PRODUCT': 'dot(%s, %s)' % (a, b), 'DISTANCE': 'distance(%s, %s)' % (a, b), 'LENGTH': 'length(%s)' % a}
        if op in fl:
            return self.var('f', fl[op]), 'f'
        e = {
            'ADD': '(%s + %s)' % (a, b), 'SUBTRACT': '(%s - %s)' % (a, b), 'MULTIPLY': '(%s * %s)' % (a, b),
            'DIVIDE': 'nk_safediv3(%s, %s)' % (a, b), 'MULTIPLY_ADD': '(%s*%s + %s)' % (a, b, c),
            'CROSS_PRODUCT': 'cross(%s, %s)' % (a, b),
            'PROJECT': '(dot(%s,%s) != 0.0 ? %s*(dot(%s,%s)/dot(%s,%s)) : vec3(0.0))' % (b, b, b, a, b, b, b),
            'REFLECT': 'reflect(%s, normalize(%s))' % (a, b), 'REFRACT': 'refract(%s, normalize(%s), %s)' % (a, b, s),
            'FACEFORWARD': 'faceforward(%s, %s, %s)' % (a, b, c),
            'SCALE': '(%s * %s)' % (a, s), 'NORMALIZE': '(length(%s) > 0.0 ? normalize(%s) : vec3(0.0))' % (a, a),
            'ABSOLUTE': 'abs(%s)' % a, 'MINIMUM': 'min(%s, %s)' % (a, b), 'MAXIMUM': 'max(%s, %s)' % (a, b),
            'FLOOR': 'floor(%s)' % a, 'CEIL': 'ceil(%s)' % a, 'FRACTION': 'fract(%s)' % a,
            'MODULO': 'mod(%s, %s)' % (a, b), 'SINE': 'sin(%s)' % a, 'COSINE': 'cos(%s)' % a, 'TANGENT': 'tan(%s)' % a,
            'SNAP': 'floor(nk_safediv3(%s, %s))*%s' % (a, b, b),
            'WRAP': 'vec3(nk_wrap(%s.x,%s.x,%s.x), nk_wrap(%s.y,%s.y,%s.y), nk_wrap(%s.z,%s.z,%s.z))' % (a, c, b, a, c, b, a, c, b),
        }.get(op, a)
        v = self.var('v', e)
        return (('dot(%s, vec3(1.0/3.0))' % v), 'f') if name == 'Value' else (v, 'v')

    def maprange(self, n, name):
        if getattr(n, 'data_type', 'FLOAT') != 'FLOAT':
            ins = [i for i in n.inputs if i.enabled]
            v, a, b, lo, hi = (self.sock(ins[k], 'v', n) for k in range(5))
            x = self.var('v', 'clamp(nk_safediv3(%s - %s, %s - %s), 0.0, 1.0)' % (v, a, b, a))
            return '(%s + (%s - %s)*%s)' % (lo, hi, lo, x), 'v'
        v = self.sock(n.inputs[0], 'f', n); a = self.sock(n.inputs[1], 'f', n); b = self.sock(n.inputs[2], 'f', n)
        lo = self.sock(n.inputs[3], 'f', n); hi = self.sock(n.inputs[4], 'f', n)
        it = getattr(n, 'interpolation_type', 'LINEAR')
        x = self.var('f', 'nk_safediv(%s - %s, %s - %s)' % (v, a, b, a))
        if it == 'SMOOTHSTEP':
            x = self.var('f', 'smoothstep(0.0, 1.0, %s)' % x)
        elif it == 'SMOOTHERSTEP':
            x = self.var('f', 'clamp(%s,0.0,1.0)*clamp(%s,0.0,1.0)*clamp(%s,0.0,1.0)*(clamp(%s,0.0,1.0)*(clamp(%s,0.0,1.0)*6.0-15.0)+10.0)' % (x, x, x, x, x))
        elif it == 'STEPPED':
            st = self.sock(n.inputs[5], 'f', n)
            x = self.var('f', '(%s > 0.0 ? floor(%s*(%s + 1.0))/%s : 0.0)' % (st, x, st, st))
        if it == 'LINEAR' and getattr(n, 'clamp', True):
            x = self.var('f', 'clamp(%s, 0.0, 1.0)' % x)
        return self.var('f', '%s + (%s - %s)*%s' % (lo, hi, lo, x)), 'f'

    def mix(self, n):
        t = n.type
        if t == 'MIX' and getattr(n, 'data_type', 'RGBA') != 'RGBA':
            typ = {'FLOAT': 'VALUE', 'VECTOR': 'VECTOR'}.get(n.data_type, 'VECTOR')
            ins = [i for i in n.inputs if i.type == typ and i.enabled]
            fs = [i for i in n.inputs if i.name == 'Factor' and i.enabled]
            f = self.sock(fs[0], 'f' if fs[0].type == 'VALUE' else 'v', n) if fs else '0.5'
            if getattr(n, 'clamp_factor', True) and fs and fs[0].type == 'VALUE':
                f = 'clamp(%s, 0.0, 1.0)' % f
            w = 'f' if typ == 'VALUE' else 'v'
            a, b = self.sock(ins[-2], w, n), self.sock(ins[-1], w, n)
            return self.var(w, 'mix(%s, %s, %s)' % (a, b, f)), w
        if t == 'MIX':
            fs = [i for i in n.inputs if i.name == 'Factor' and i.enabled and i.type == 'VALUE']
            f = self.sock(fs[0], 'f', n) if fs else '0.5'
            cols = [i for i in n.inputs if i.type == 'RGBA' and i.enabled]
            clamp_r = getattr(n, 'clamp_result', False)
        else:
            f = self.sock(n.inputs[0], 'f', n)
            cols = [n.inputs[1], n.inputs[2]]
            clamp_r = getattr(n, 'use_clamp', False)
        if getattr(n, 'clamp_factor', True):
            f = 'clamp(%s, 0.0, 1.0)' % f
        f = self.var('f', f)
        a = self.var('c', self.sock(cols[0], 'c', n))
        b = self.var('c', self.sock(cols[1], 'c', n))
        bt = getattr(n, 'blend_type', 'MIX')
        e = {
            'MIX': 'mix(%(a)s, %(b)s, %(f)s)',
            'MULTIPLY': 'mix(%(a)s, %(a)s*%(b)s, %(f)s)',
            'ADD': '(%(a)s + %(b)s*%(f)s)',
            'SUBTRACT': '(%(a)s - %(b)s*%(f)s)',
            'SCREEN': '(vec3(1.0) - (vec3(1.0 - %(f)s) + %(f)s*(vec3(1.0) - %(b)s))*(vec3(1.0) - %(a)s))',
            'DARKEN': 'mix(%(a)s, min(%(a)s, %(b)s), %(f)s)',
            'LIGHTEN': 'mix(%(a)s, max(%(a)s, %(b)s), %(f)s)',
            'DIFFERENCE': 'mix(%(a)s, abs(%(a)s - %(b)s), %(f)s)',
            'EXCLUSION': 'mix(%(a)s, %(a)s + %(b)s - 2.0*%(a)s*%(b)s, %(f)s)',
            'DIVIDE': 'mix(%(a)s, nk_safediv3(%(a)s, %(b)s), %(f)s)',
            'OVERLAY': 'mix(%(a)s, mix(2.0*%(a)s*%(b)s, vec3(1.0) - 2.0*(vec3(1.0)-%(a)s)*(vec3(1.0)-%(b)s), step(0.5, %(a)s)), %(f)s)',
            'SOFT_LIGHT': '((1.0 - %(f)s)*%(a)s + %(f)s*((vec3(1.0) - %(a)s)*%(b)s*%(a)s + %(a)s*(vec3(1.0) - (vec3(1.0) - %(b)s)*(vec3(1.0) - %(a)s))))',
            'LINEAR_LIGHT': '(%(a)s + %(f)s*(2.0*%(b)s - vec3(1.0)))',
            'BURN': 'nk_burn(%(a)s, %(b)s, %(f)s)',
            'DODGE': 'nk_dodge(%(a)s, %(b)s, %(f)s)',
            'VALUE': 'mix(%(a)s, nk_hsv2rgb(vec3(nk_rgb2hsv(%(a)s).xy, nk_rgb2hsv(%(b)s).z)), %(f)s)',
            'SATURATION': 'mix(%(a)s, nk_hsv2rgb(vec3(nk_rgb2hsv(%(a)s).x, nk_rgb2hsv(%(b)s).y, nk_rgb2hsv(%(a)s).z)), %(f)s)',
            'HUE': 'mix(%(a)s, nk_hsv2rgb(vec3(nk_rgb2hsv(%(b)s).x, nk_rgb2hsv(%(a)s).yz)), %(f)s)',
            'COLOR': 'mix(%(a)s, nk_hsv2rgb(vec3(nk_rgb2hsv(%(b)s).xy, nk_rgb2hsv(%(a)s).z)), %(f)s)',
        }.get(bt, 'mix(%(a)s, %(b)s, %(f)s)') % dict(a=a, b=b, f=f)
        if clamp_r:
            e = 'clamp(%s, 0.0, 1.0)' % e
        return self.var('c', e), 'c'

    def ramp(self, n, name):
        f = self.var('f', 'clamp(%s, 0.0, 1.0)' % self.sock(n.inputs[0], 'f', n))
        cr = n.color_ramp
        els = cr.elements
        k = len(els)
        self.sig.append(('ramp', k, cr.interpolation))
        cols = [self.param(lambda e=e: tuple(e.color), 'v').replace('.xyz', '') for e in els]
        poss = [self.param(lambda e=e: float(e.position), 'f') for e in els]
        self.n += 1
        c = 'rc%d' % self.n
        self.lines.append('  vec4 %s = %s;' % (c, cols[0]))
        mode = cr.interpolation
        if mode in ('B_SPLINE', 'CARDINAL') and RAMP_TABLE is not None:
            tab = RAMP_TABLE(cr)
            m_ = len(tab)
            self.sig.append(('ramptab', hash(tuple(tab))))
            self.pre.append('const vec4 %st[%d] = vec4[](%s);' % (c, m_, ', '.join('vec4(%.5f, %.5f, %.5f, %.5f)' % tuple(q) for q in tab)))
            self.lines.append('  { float rx = %s*%d.0; int ri = min(int(rx), %d); %s = mix(%st[ri], %st[ri + 1], rx - float(ri)); }' % (
                f, m_ - 1, m_ - 2, c, c, c))
            if name == 'Alpha':
                return '%s.a' % c, 'f'
            return '%s.rgb' % c, 'c'
        for i in range(1, k):
            p0, p1 = poss[i - 1], poss[i]
            if mode == 'CONSTANT':
                w = '(%s >= %s ? 1.0 : 0.0)' % (f, p1)
            else:
                w = 'clamp((%s - %s)/max(%s - %s, 1e-6), 0.0, 1.0)' % (f, p0, p1, p0)
                if mode == 'EASE':
                    w = 'smoothstep(0.0, 1.0, %s)' % w
            self.lines.append('  if(%s > %s) %s = mix(%s, %s, %s);' % (f, p0, c, cols[i - 1], cols[i], w))
        if name == 'Alpha':
            return '%s.a' % c, 'f'
        return '%s.rgb' % c, 'c'

    def bump(self, n):
        Nin = self.inp(n, 'Normal', 'v')
        if self.mode == 'world':
            return Nin
        h = self.var('f', self.inp(n, 'Height', 'f'))
        st = self.inp(n, 'Strength', 'f'); ds = self.inp(n, 'Distance', 'f')
        sg = -1.0 if getattr(n, 'invert', False) else 1.0
        self.n += 1
        k = self.n
        L = self.lines
        # ekran türevlerinden yüksekliğin dünya uzayındaki yüzey gradyanı: g·dPdx = dhx, g·dPdy = dhy
        L.append('  vec3 bN%d = normalize(%s); vec3 bx%d = dFdx(G_P), by%d = dFdy(G_P);' % (k, Nin, k, k))
        L.append('  float bga%d = dot(bx%d,bx%d), bgb%d = dot(bx%d,by%d), bgc%d = dot(by%d,by%d);' % (k, k, k, k, k, k, k, k, k))
        L.append('  float bdet%d = bga%d*bgc%d - bgb%d*bgb%d; float bhx%d = dFdx(%s), bhy%d = dFdy(%s);' % (k, k, k, k, k, k, h, k, h))
        L.append('  vec3 bgr%d = abs(bdet%d) > 1e-20 ? ((bgc%d*bhx%d - bgb%d*bhy%d)*bx%d + (bga%d*bhy%d - bgb%d*bhx%d)*by%d)/bdet%d : vec3(0.0);' % (
            k, k, k, k, k, k, k, k, k, k, k, k, k))
        L.append('  bgr%d -= bN%d*dot(bgr%d, bN%d);' % (k, k, k, k))
        L.append('  vec3 bout%d = normalize(bN%d - %.1f*(%s)*bgr%d);' % (k, k, sg, ds, k))
        L.append('  bout%d = normalize(mix(bN%d, bout%d, clamp(%s, 0.0, 1.0)));' % (k, k, k, st))
        return 'bout%d' % k

    def normalmap(self, n):
        Nin = 'G_N0'
        if self.mode == 'world':
            return Nin
        c = self.inp(n, 'Color', 'c'); st = self.inp(n, 'Strength', 'f')
        sp = getattr(n, 'space', 'TANGENT')
        self.n += 1
        k = self.n
        L = self.lines
        L.append('  vec3 nmc%d = %s*2.0 - 1.0;' % (k, c))
        if sp == 'TANGENT':
            # [dP/dx, dP/dy] = [T, B] * [dUV/dx, dUV/dy]  ->  T, B için 2x2 ters çözüm
            L.append('  vec3 npx%d = dFdx(G_P), npy%d = dFdy(G_P); vec2 nux%d = dFdx(G_uv.xy), nuy%d = dFdy(G_uv.xy);' % (k, k, k, k))
            L.append('  float nd%d = nux%d.x*nuy%d.y - nux%d.y*nuy%d.x;' % (k, k, k, k, k))
            L.append('  vec3 nT%d = (npx%d*nuy%d.y - npy%d*nux%d.y)/(abs(nd%d) > 1e-20 ? nd%d : 1.0);' % (k, k, k, k, k, k, k))
            L.append('  vec3 nB%d = (npy%d*nux%d.x - npx%d*nuy%d.x)/(abs(nd%d) > 1e-20 ? nd%d : 1.0);' % (k, k, k, k, k, k, k))
            L.append('  nT%d = normalize(nT%d - G_N0*dot(nT%d, G_N0) + vec3(1e-9)); nB%d = normalize(nB%d - G_N0*dot(nB%d, G_N0) + vec3(1e-9));' % (k, k, k, k, k, k))
            L.append('  vec3 nmo%d = normalize(nT%d*nmc%d.x + nB%d*nmc%d.y + G_N0*nmc%d.z);' % (k, k, k, k, k, k))
        else:
            L.append('  vec3 nmo%d = normalize(nmc%d);' % (k, k))
        L.append('  nmo%d = normalize(mix(G_N0, nmo%d, clamp(%s, 0.0, 1.0)));' % (k, k, st))
        return 'nmo%d' % k

    def shader(self, n):
        t = n.type
        if t == 'MIX_SHADER':
            f = n.inputs[0]
            from .nodeeval import upstream_types
            up = upstream_types(f)
            a = self.sock(n.inputs[1], 'cl', n)
            if ('CAMERA' in up or 'LIGHT_PATH' in up) and self.mode != 'world':
                def _top(i):
                    sk = n.inputs[i]
                    return sk.links[0].from_node.type if sk.is_linked else None
                from .nodeeval import upstream_types as _ut
                vis_trick = ('CAMERA' not in up and 'BSDF_TRANSPARENT' in (_top(1), _top(2))
                             and bool((_ut(n.inputs[1]) | _ut(n.inputs[2])) & {'BSDF_REFRACTION', 'BSDF_GLASS'}))
                # oran doğrudan (yönlendirmeler üzerinden) 'Is Camera Ray' ise saf ışın türü seçimidir: gerçekten derlenir
                src = f.links[0] if f.is_linked else None
                while src is not None and src.from_node.type == 'REROUTE':
                    ri = src.from_node.inputs[0]
                    src = ri.links[0] if ri.is_linked else None
                if src is not None and src.from_node.type == 'LIGHT_PATH' and src.from_socket.name == 'Is Camera Ray':
                    vis_trick = True
                if not vis_trick:
                    # kamera uzaklığına bağlı hile (sahte sis) ya da ışın türüne göre farklı BSDF: aydınlatma dalı
                    return a
            # yalnız ışın türü seçimi ('Is Camera Ray' vb.): G_camray ile gerçekten derlenir
            # (G-buffer'da kamera dalı, ışık ızgarasında aydınlatma dalı)
            b = self.sock(n.inputs[2], 'cl', n)
            return self.var('cl', 'clMix(%s, %s, %s)' % (a, b, self.sock(f, 'f', n)))
        if t == 'ADD_SHADER':
            return self.var('cl', 'clAdd(%s, %s)' % (self.sock(n.inputs[0], 'cl', n), self.sock(n.inputs[1], 'cl', n)))
        self.n += 1
        c = 'cl%d' % self.n
        L = self.lines
        nrm = n.inputs.get('Normal')
        N = self.sock(nrm, 'v', n) if nrm is not None and nrm.is_linked else 'G_N0'
        L.append('  Cl %s = clNew(normalize(%s));' % (c, N))
        if t == 'BSDF_PRINCIPLED':
            L.append('  %s.base = %s;' % (c, self.inp(n, 'Base Color', 'c')))
            L.append('  %s.alpha = %s;' % (c, self.inp(n, 'Alpha', 'f')))
            L.append('  %s.rough = %s;' % (c, self.inp(n, 'Roughness', 'f')))
            L.append('  %s.metal = %s;' % (c, self.inp(n, 'Metallic', 'f')))
            tw = 'Transmission Weight' if n.inputs.get('Transmission Weight') else 'Transmission'
            L.append('  %s.trans = %s;' % (c, self.inp(n, tw, 'f')))
            L.append('  %s.ior = %s;' % (c, self.inp(n, 'IOR', 'f')))
            ec = 'Emission Color' if n.inputs.get('Emission Color') else 'Emission'
            L.append('  %s.emit = %s*%s;' % (c, self.inp(n, ec, 'c'), self.inp(n, 'Emission Strength', 'f')))
            if n.inputs.get('Specular IOR Level'):
                L.append('  %s.spec = 2.0*%s;' % (c, self.inp(n, 'Specular IOR Level', 'f')))
            sw = 'Subsurface Weight' if n.inputs.get('Subsurface Weight') else ('Subsurface' if n.inputs.get('Subsurface') else None)
            if sw:
                L.append('  %s.sss = clamp(%s, 0.0, 1.0);' % (c, self.inp(n, sw, 'f')))
        elif t == 'BSDF_HAIR' and getattr(n, 'component', 'Reflection') == 'Reflection':
            # Kajiya-Kay tipi saç yansıması: renkli parlak lob (şerit normali silindirik olduğundan bant oluşur)
            # renk hem yansıyan hem geçen lobdan gelir: renk taşıyan yaygın taban + orta şiddetli parlama
            L.append('  %s.base = %s; %s.metal = 0.0; %s.spec = 0.3; %s.rough = clamp(0.1 + 1.2*%s, 0.2, 1.0);' % (
                c, self.inp(n, 'Color', 'c'), c, c, c, self.inp(n, 'RoughnessU', 'f')))
        elif t == 'BSDF_HAIR_PRINCIPLED' and HAIR_PRINCIPLED is not None:
            HAIR_PRINCIPLED(self, n, c)   # köprünün çeviricisi (Blender parametreleri -> bu motorun saç modeli)
        elif t in ('BSDF_DIFFUSE', 'SUBSURFACE_SCATTERING', 'BSDF_TRANSLUCENT', 'BSDF_SHEEN', 'BSDF_VELVET', 'BSDF_TOON',
                   'BSDF_HAIR', 'BSDF_HAIR_PRINCIPLED', 'BSDF_OREN_NAYAR'):
            col = 'Color' if n.inputs.get('Color') else 'Base Color'
            L.append('  %s.base = %s; %s.rough = 1.0; %s.spec = 0.0;' % (c, self.inp(n, col, 'c'), c, c))
            if t == 'SUBSURFACE_SCATTERING':
                L.append('  %s.sss = 1.0;' % c)
        elif t in ('BSDF_GLOSSY', 'BSDF_ANISOTROPIC', 'BSDF_METALLIC'):
            col = 'Color' if n.inputs.get('Color') else 'Base Color'
            L.append('  %s.base = %s; %s.metal = 1.0; %s.rough = %s;' % (c, self.inp(n, col, 'c'), c, c, self.inp(n, 'Roughness', 'f')))
        elif t in ('BSDF_GLASS', 'BSDF_REFRACTION'):
            L.append('  %s.base = %s; %s.trans = 1.0; %s.rough = %s; %s.ior = %s;' % (
                c, self.inp(n, 'Color', 'c'), c, c, self.inp(n, 'Roughness', 'f'), c, self.inp(n, 'IOR', 'f')))
        elif t in ('EMISSION', 'BACKGROUND'):
            L.append('  %s.base = vec3(0.0); %s.spec = 0.0; %s.emit = %s*%s;' % (c, c, c, self.inp(n, 'Color', 'c'), self.inp(n, 'Strength', 'f')))
        elif t == 'BSDF_TRANSPARENT':
            L.append('  %s.base = %s; %s.transp = 1.0; %s.rough = 0.0; %s.spec = 0.0;' % (c, self.inp(n, 'Color', 'c'), c, c, c))
        elif t == 'HOLDOUT':
            L.append('  %s.base = vec3(0.0); %s.spec = 0.0; %s.alpha = 0.0;' % (c, c, c))
        elif t == 'GROUP':
            pass
        return c


def _closure_entry(gen, sock):
    return gen.sock(sock, 'cl')


_DEF_UV = {}


def _default_uv_name(mat):
    """Malzemeyi kullanan ilk mesh'in render-aktif UV haritası adı (G_uv bu haritadan gelir)"""
    if mat is None:
        return None
    if mat.name in _DEF_UV:
        return _DEF_UV[mat.name]
    import bpy
    name = None
    for ob in bpy.data.objects:
        if ob.type != 'MESH' or ob.data is None:
            continue
        if any(sl.material is mat for sl in ob.material_slots):
            for u in ob.data.uv_layers:
                if u.active_render:
                    name = u.name
            break
    _DEF_UV[mat.name] = name
    return name


def compile_material(mat, output_node, hair=False):
    """(kaynak, imza, params, images, attrs) döndürür; başarısızsa None"""
    s = output_node.inputs.get('Surface')
    if s is None or not s.is_linked:
        return None
    g = Gen('surface')
    g.default_uv = _default_uv_name(mat)
    g.hair = hair
    body = g.sock(s, 'cl')
    np_ = max(1, len(g.params))
    src = ''.join(x + '\n' for x in g.pre) + 'Cl surf_eval(){\n' + '\n'.join(g.lines) + '\n  return %s;\n}\n' % body
    sig = hashlib.md5((src + repr([k for _, k in g.params]) + repr(len(g.images)) + repr(g.attrs)).encode()).hexdigest()
    return dict(src=src, sig=sig, params=g.params, images=list(g.images), attrs=list(g.attrs), nparams=np_)


def compile_world(world, output_node):
    s = output_node.inputs.get('Surface')
    if s is None or not s.is_linked:
        return None
    g = Gen('world')
    body = g.sock(s, 'cl')
    src = ''.join(x + '\n' for x in g.pre) + 'Cl surf_eval(){\n' + '\n'.join(g.lines) + '\n  return %s;\n}\n' % body
    sig = hashlib.md5((src + repr([k for _, k in g.params]) + repr(len(g.images))).encode()).hexdigest()
    return dict(src=src, sig=sig, params=g.params, images=list(g.images), attrs=[], nparams=max(1, len(g.params)))


def param_buffer(params, n):
    import numpy as np
    a = np.zeros((n, 4), np.float32)
    for i, (getter, kind) in enumerate(params):
        try:
            v = getter()
        except Exception:
            v = 0.0
        if kind == 'f':
            a[i, 0] = float(v)
        else:
            vv = tuple(v)
            a[i, :len(vv[:4])] = vv[:4]
    return a


# saç şeridi: vC = (intercept, rastgele, uzunluk, 1); saydamlık uçlarda titreşimli (dither) kesme ile
_hair_discard = "  if(mode < 0.5 && (c.alpha < 0.5 || c.transp > 0.5)) discard;   /* Saydam BSDF (ör. kameraya görünmez gölge kartı) */"
assert _hair_discard in SURFACE_FS and "G_objrand = vC.y; G_hair = vec4(0.0); G_attr2 = vC.zw;" in SURFACE_FS   # saç türetmesi eşleşmeli
assert "G_attr = vB;" in SURFACE_FS
HAIR_SURFACE_FS = SURFACE_FS.replace("G_attr = vB;", "G_attr = vD;").replace("G_objrand = vC.y; G_hair = vec4(0.0); G_attr2 = vC.zw;", "G_objrand = vC.y; G_hair = vC; G_attr2 = vE;").replace(
    _hair_discard,
    "  { uint hq = uint(gl_FragCoord.x)*1973u + uint(gl_FragCoord.y)*9277u + uint(ak.frame.x)*26699u + uint(vC.y*65535.0)*7919u;\n"
    "    hq = (hq ^ (hq >> 15u))*0x2C1B3C6Du; hq = (hq ^ (hq >> 12u))*0x297A2D39u; hq ^= hq >> 15u;\n"
    "    float hr = float(hq & 0xFFFFu)/65535.0;\n"
    "    float tp = clamp(c.transp, 0.0, 1.0);\n"
    "    if(hr >= vB.w*(1.0 - tp)*clamp(c.alpha, 0.0, 1.0)) discard;   /* tel opaklığı x malzeme saydamlığı */\n"
    "    /* saydam (beyaz) BSDF ile karışmış rengi geri ayır: saç rengi açılmasın */\n"
    "    if(tp > 0.0 && tp < 0.98) c.base = max((c.base - vec3(tp))/(1.0 - tp), vec3(0.0));\n"
    "    c.transp = 0.0; }\n"
    "  /* çoklu saçılım (lif kümesi): ışık birçok telden geçtikçe renk koyulaşır ve doygunlaşır; beyaz korunur */\n"
    "  c.base = pow(clamp(c.base, vec3(0.0), vec3(1.0)), vec3(1.55));").replace(
    "    out1 = vec4(N, clamp(c.metal, 0.0, 1.0));",
    "    out1 = vec4(normalize(lnor), -2.0);   /* saç bayrağı + tangent */")
assert SURFACE_FS.count("  Cl c = surf_eval();") == 1
# tel opaklığı titreşim kesmesi pahalı malzeme değerlendirmesinden önce (aynı rastgele sayı: sonradan kesilecek parçaların
# üst kümesi değil alt kümesi elenir, sonuç birebir aynı)
HAIR_SURFACE_FS = HAIR_SURFACE_FS.replace("  Cl c = surf_eval();",
    "  if(mode < 0.5){ uint hq = uint(gl_FragCoord.x)*1973u + uint(gl_FragCoord.y)*9277u + uint(ak.frame.x)*26699u + uint(vC.y*65535.0)*7919u;\n"
    "    hq = (hq ^ (hq >> 15u))*0x2C1B3C6Du; hq = (hq ^ (hq >> 12u))*0x297A2D39u; hq ^= hq >> 15u;\n"
    "    if(float(hq & 0xFFFFu)/65535.0 >= vB.w) discard; }\n"
    "  Cl c = surf_eval();")

