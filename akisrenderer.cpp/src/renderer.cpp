// AKIŞ — GPU görüntüleme motoru (OpenGL 4.5, başsız EGL). CC0 1.0 — kamu malı.
//
// Kare başına boru hattı:
//   hazırlık: odak (derinlik ön geçişi) -> voksel ızgarası yerleşimi -> ışıklar ve gölge atlası -> dünya (GLSL'den pişirilen
//             ortam) -> vokselleme -> GI (enjeksiyon, 2 sekme, anizotropik mip; sıvı/sis geçirgenliği)
//   yineleme: G-tamponu (opak mesh + saç) -> sıvı ön/arka + ince yüzey OIT -> aydınlatma -> yansıma -> sıvı -> sis -> biriktirme
//   son işlem: [yerel süzgeç] -> parlama -> [kenar yumuşatma: tek yinelemede] -> saç birleştirme -> alan derinliği -> renk LUT'u
// Örnek grupları (çok kopyalı mesh'ler) köşe kümelemeli LOD ile çizilir (kamera L0..L3, gölge >= L1, voksel L3).
// GLSL parçaları tools/glsl_src'den shaders.inc'e üretilir. Hesap Z-yukarı dünya uzayındadır (Blender düzeni).
#include "akis/renderer.h"

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <tuple>
#include <vector>

#include "akis/gl.h"
#include "shaders.inc"
#include "superfast.inc"

namespace akis {
namespace {

using namespace akis::glsl;
constexpr float kPI = 3.14159265358979f;

double now_s() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }

// ------------------------------------------------------------------ UBO (renderer.py _UBO_FIELDS ile aynı sıra)
struct UF { const char* n; int s, c; };
const UF kFields[] = {
    {"viewProj", 16, 1}, {"invViewProj", 16, 1}, {"camPos", 4, 1}, {"res", 4, 1}, {"frame", 4, 1}, {"gOrigin", 4, 1},
    {"gDim", 4, 1}, {"gi", 4, 1}, {"sky", 4, 1}, {"skyParam", 4, 1}, {"fog", 4, 1}, {"fogColor", 4, 1}, {"fogNoise", 4, 1},
    {"misc", 4, 1}, {"counts", 4, 1}, {"shadowInfo", 4, 1}, {"Lpos", 4, 16}, {"Lcol", 4, 16}, {"Ldir", 4, 16}, {"Lpar", 4, 16},
    {"Smat", 16, 32}, {"Srect", 4, 32}, {"Spar", 4, 32}, {"Vinv", 16, 8}, {"Vcol", 4, 8}, {"Vabs", 4, 8}, {"Vemit", 4, 8},
    {"Vpar", 4, 8}, {"skyZen", 4, 1}, {"dfog", 4, 1}, {"dfg", 4, 128}, {"skyVis", 4, 1}, {"Lext", 4, 16}, {"aoP", 4, 1},
    {"Lax", 4, 16}, {"Lay", 4, 16}};

// yansıma ön-integrali (renderer.py dfg_table, n=64): GGX + yükseklik ilişkili Smith, Schlick'e göre (A, B)
std::vector<float> dfg_table() {
  const int n = 64;
  std::vector<float> out(16 * 16 * 2, 0.0f);
  for (int yi = 0; yi < 16; ++yi) {
    double rough = std::max(yi / 15.0, 0.02), a = rough * rough, a2 = a * a;
    for (int xi = 0; xi < 16; ++xi) {
      double nv = std::max(xi / 15.0, 0.01);
      double Vx = std::sqrt(1 - nv * nv), Vz = nv;
      double sA = 0, sB = 0;
      for (int j = 0; j < n; ++j)
        for (int i = 0; i < n; ++i) {
          double u1 = (i + 0.5) / n, u2 = (j + 0.5) / n;   // meshgrid(u, u): U1 sütun, U2 satır
          double ct = std::sqrt((1 - u1) / (1 + (a2 - 1) * u1)), st = std::sqrt(1 - ct * ct), ph = 2 * M_PI * u2;
          double hx = st * std::cos(ph), hz = ct;
          double vh = hx * Vx + hz * Vz;
          double nl = 2 * vh * hz - nv;
          if (!(nl > 0 && vh > 0)) continue;
          double gv = nl * std::sqrt(nv * nv * (1 - a2) + a2), gl = nv * std::sqrt(nl * nl * (1 - a2) + a2);
          double vis = 0.5 / std::max(gv + gl, 1e-9);
          double w = vis * 4 * nl * vh / std::max(hz, 1e-9);
          double fc = std::pow(1 - std::min(std::max(vh, 0.0), 1.0), 5.0);
          sA += w * (1 - fc); sB += w * fc;
        }
      out[size_t(yi * 16 + xi) * 2] = float(sA / (n * n));
      out[size_t(yi * 16 + xi) * 2 + 1] = float(sB / (n * n));
    }
  }
  return out;
}

struct Ubo {
  std::map<std::string, std::pair<int, int>> off;   // ad -> (ofset, eleman boyu)
  std::vector<float> d;
  GLuint buf = 0;
  Ubo() {
    int o = 0;
    for (auto& f : kFields) { off[f.n] = {o, f.s}; o += f.s * f.c; }
    d.assign(size_t(o), 0.0f);
    auto t = dfg_table();
    std::memcpy(&d[size_t(off["dfg"].first)], t.data(), t.size() * 4);
  }
  void set(const char* n, float a, float b = 0, float c = 0, float e = 0, int idx = 0) {
    auto& f = off.at(n); float* p = &d[size_t(f.first + idx * f.second)]; p[0] = a; p[1] = b; p[2] = c; p[3] = e;
  }
  void set3(const char* n, const V3& v, float w, int idx = 0) { set(n, v.x, v.y, v.z, w, idx); }
  void setm(const char* n, const M4& m, int idx = 0) { auto& f = off.at(n); std::memcpy(&d[size_t(f.first + idx * 16)], m.m, 64); }
  void upload() {
    if (!buf) glGenBuffers(1, &buf);
    glBindBuffer(GL_UNIFORM_BUFFER, buf);
    glBufferData(GL_UNIFORM_BUFFER, GLsizeiptr(d.size() * 4), d.data(), GL_DYNAMIC_DRAW);
    glBindBufferBase(GL_UNIFORM_BUFFER, 0, buf);
  }
};

// ------------------------------------------------------------------ shader bildirimleri (Blender GPUShaderCreateInfo kuralları)
enum TT { F2, F3, U3 };
struct Samp { std::string n; TT t; };
struct Img { std::string n; const char* fmt; TT t; int q; };   // q: 1 yazma, 2 okuma, 3 okuma+yazma
struct Push { const char* t; std::string n; };

const char* sampler_type(TT t) { return t == F2 ? "sampler2D" : t == F3 ? "sampler3D" : "usampler3D"; }
const char* image_type(TT t) { return t == F2 ? "image2D" : t == F3 ? "image3D" : "uimage3D"; }
std::string glsl_type(const char* t) {
  std::string s = t;
  if (s == "MAT4") return "mat4";
  if (s == "VEC4") return "vec4";
  if (s == "VEC3") return "vec3";
  if (s == "VEC2") return "vec2";
  if (s == "INT") return "int";
  return "float";
}
std::string lower(const char* f) { std::string s = f; for (auto& c : s) c = char(std::tolower(c)); return s; }

std::string head(int matp) {
  std::string h = "#version 450 core\n";
  h += UBO_STRUCT;
  if (matp) h += "struct MatP { vec4 p[" + std::to_string(matp) + "]; };\n";
  h += "layout(std140, binding = 0) uniform AkUBO { AkisData ak; };\n";
  if (matp) h += "layout(std140, binding = 1) uniform MatUBO { MatP mp; };\n";
  return h;
}
std::string decl_samplers(const std::vector<Samp>& s, int first = 0) {
  std::string o;
  for (size_t i = 0; i < s.size(); ++i) o += "layout(binding = " + std::to_string(first + int(i)) + ") uniform " + sampler_type(s[i].t) + " " + s[i].n + ";\n";
  return o;
}
std::string decl_images(const std::vector<Img>& im) {
  std::string o;
  for (size_t i = 0; i < im.size(); ++i) {
    const char* q = im[i].q == 1 ? "writeonly " : im[i].q == 2 ? "readonly " : "";
    o += "layout(binding = " + std::to_string(i) + ", " + lower(im[i].fmt) + ") uniform " + q + image_type(im[i].t) + " " + im[i].n + ";\n";
  }
  return o;
}
std::string decl_push(const std::vector<Push>& p) {
  std::string o;
  for (auto& x : p) o += "uniform " + glsl_type(x.t) + " " + x.n + ";\n";
  return o;
}

GLuint compile_stage(GLenum type, const std::string& src, const std::string& name, std::string* err) {
  GLuint s = glCreateShader(type);
  const char* c = src.c_str();
  glShaderSource(s, 1, &c, nullptr);
  glCompileShader(s);
  GLint ok = 0;
  glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
  if (!ok) {
    std::vector<char> log(16384);
    glGetShaderInfoLog(s, GLsizei(log.size()), nullptr, log.data());
    if (err) *err = "shader derlenemedi (" + name + "):\n" + std::string(log.data()).substr(0, 3000);
    glDeleteShader(s);
    return 0;
  }
  return s;
}
GLuint link(const std::vector<GLuint>& st, const std::string& name, std::string* err) {
  GLuint p = glCreateProgram();
  for (GLuint s : st) glAttachShader(p, s);
  glLinkProgram(p);
  for (GLuint s : st) glDeleteShader(s);
  GLint ok = 0;
  glGetProgramiv(p, GL_LINK_STATUS, &ok);
  if (!ok) {
    char log[8192];
    glGetProgramInfoLog(p, sizeof log, nullptr, log);
    if (err) *err = "program bağlanamadı (" + name + "):\n" + log;
    glDeleteProgram(p);
    return 0;
  }
  return p;
}

// compute: ci.typedef + ubo + samplers + images + push + local + includes + body
GLuint make_compute(const std::string& name, const std::string& body, const std::vector<std::string>& includes, const std::vector<Samp>& samplers,
                    const std::vector<Img>& images, const std::vector<Push>& push, int lx, int ly, int lz, int matp, std::string* err) {
  std::string src = head(matp) + decl_samplers(samplers) + decl_images(images) + decl_push(push);
  src += "layout(local_size_x = " + std::to_string(lx) + ", local_size_y = " + std::to_string(ly) + ", local_size_z = " + std::to_string(lz) + ") in;\n";
  for (auto& i : includes) src += i;
  src += body;
  GLuint c = compile_stage(GL_COMPUTE_SHADER, src, name, err);
  return c ? link({c}, name, err) : 0;
}

// raster: köşe girişleri bu motorun VAO düzenine bağlanır (0 pos, 1 nor, 2 uv, 3 öznitelik vec4, 4 öznitelik vec2);
// va/vb/vc (Python'un köşe malzeme dizileri) ve instModel() bu uyarlayıcıda üretilir, Python köşe shader'ı main_py olarak çalışır.
const char* kVsAdapter = R"GLSL(
layout(location = 0) in vec3 pos;
layout(location = 1) in vec3 nor;
layout(location = 2) in vec2 uv;
layout(location = 3) in vec4 akAttrA;
layout(location = 4) in vec2 akAttrB;
struct AkInst { mat4 m; };
layout(std430, binding = 0) readonly buffer AkInsts { AkInst akInst[]; };
layout(std430, binding = 1) readonly buffer AkIds { uint akIds[]; };
uniform int akBase;
uniform int akVaMode;          // 0: düğüm malzemesi (generated, öznitelikler), 1: önizleme malzemesi (uniform renkler)
uniform vec3 akGenMin, akGenInv, akGenOff;   // Generated = (pos - min) / boyut; kalınlığı sıfır eksen 0.5 (Blender tanımı)
uniform float akObjRand, akSpec;
vec4 va, vb, vc;
flat out vec3 akObjLoc;
mat4 instModel(){ return akInst[akIds[akBase + gl_InstanceID]].m; }
/* Object Info > Random: nesne/örnek başına [0,1) düzgün dağılımlı değer (örnek kimliğinin karması; PCG) */
float akRand(){ uint h = akIds[akBase + gl_InstanceID]*747796405u + 2891336453u; h = ((h >> ((h >> 28u) + 4u)) ^ h)*277803737u; h = (h >> 22u) ^ h; return float(h >> 8u)*(1.0/16777216.0); }
)GLSL";

const std::vector<Push> kGBPush = {{"MAT4", "model"}, {"VEC4", "mBase"}, {"VEC4", "mPar"}, {"VEC4", "mEmit"}, {"FLOAT", "mode"}};
std::vector<Push> hair_push(bool shadow) {
  std::vector<Push> p = shadow ? std::vector<Push>{{"MAT4", "model"}, {"MAT4", "lightVP"}} : kGBPush;
  for (const char* n : {"hA", "hB", "hC", "hD", "hE", "hF", "hG", "hH", "hI", "hJ", "hK", "hL", "hM", "hN", "hP", "hS0a", "hS0b", "hS1a", "hS1b", "hQ"}) p.push_back({"VEC4", n});
  p.push_back({"MAT4", "hGM"}); p.push_back({"VEC4", "hO"});
  return p;
}
// saç raster: örnekleyiciler renderer.py _raster(hair=True) yuvalarında (12 hairTex, 13 hMap0, 14 hMap1)
const char* kHairSamp = "layout(binding = 12) uniform sampler2D hairTex;\nlayout(binding = 13) uniform sampler2D hMap0;\nlayout(binding = 14) uniform sampler2D hMap1;\n";
const char* kHairIn = "layout(location = 0) in vec3 pos;\nlayout(location = 1) in vec3 nor;\nlayout(location = 2) in vec2 uv;\n";
std::string iface(const char* dir) {
  return std::string(dir) + " AkisIface { smooth vec3 wpos; smooth vec3 wnor; smooth vec2 vuv; smooth vec4 vA; smooth vec4 vB; smooth vec4 vC; smooth vec3 lpos; smooth vec3 lnor; smooth vec4 vD; smooth vec2 vE; };\n";
}
std::string rename_main(std::string s) {
  size_t p = s.find("void main(");
  if (p != std::string::npos) s.replace(p, 10, "void main_py(");
  return s;
}


// DOF toplama (kendi yazımımız; Python DOF_GATHER'ın yerine): Python sürümü pikselin kendi bulanıklığını da karonun en büyük
// ön plan yarıçapında örnekliyordu; küçük CoC'li pikseller örneksiz kalıp keskin/gürültülü dikdörtgen karolar oluşturuyordu.
// Burada iki halka var: (A) pikselin kendi yarıçapında arka plan/odak bulanıklığı, (B) karo yarıçapında yalnızca bu pikseli
// örten ön plan örnekleri; B'nin kapsama oranı A'nın üzerine karıştırılır.
const char* kDofGatherFix = R"GLSL(
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  ivec2 res = ivec2(ak.res.xy);
  if(px.x >= res.x || px.y >= res.y) return;
  vec4 cc = texelFetch(cocTex, px, 0);
  float cocC = cc.a;
  float nearT = texelFetch(tileTex, px/16, 0).r;
  vec4 orig = texelFetch(colorIn, px, 0);
  float Ra = clamp(abs(cocC), 0.0, dofMax);
  float Rb = clamp(nearT, 0.0, dofMax);
  if(Ra < 0.5 && Rb < 0.5){ imageStore(outImg, px, orig); return; }
  float rot = hash12(vec2(px))*6.2831853;
  float cr = cos(rot), sr = sin(rot);
  vec3 accA = cc.rgb; float wA = 1.0;
  if(Ra >= 0.5){
    const int NA = 32;
    for(int i=0;i<NA;i++){
      vec2 d = diskPt(i, NA);
      d = vec2(cr*d.x - sr*d.y, sr*d.x + cr*d.y)*Ra;
      float r = length(d);
      ivec2 q = clamp(px + ivec2(round(d)), ivec2(0), res - 1);
      vec4 s = texelFetch(cocTex, q, 0);
      float cs = s.a;
      /* arka plan örneği odaktaki ön planın üzerine kendi CoC'sinden fazla taşamaz */
      float eff = cs < cocC ? abs(cs) : min(abs(cs), abs(cocC) + 1.0);
      float w = clamp(eff - r + 1.0, 0.0, 1.0);
      accA += s.rgb*w; wA += w;
    }
  }
  vec3 colA = accA/wA;
  vec3 res3 = colA;
  if(Rb > Ra + 1.0){
    const int NB = 24;
    vec3 accB = vec3(0.0); float wB = 0.0; float hit = 0.0;
    for(int i=0;i<NB;i++){
      vec2 d = diskPt(i, NB);
      d = vec2(sr*d.x + cr*d.y, cr*d.x - sr*d.y)*Rb;
      float r = length(d);
      ivec2 q = clamp(px + ivec2(round(d)), ivec2(0), res - 1);
      vec4 s = texelFetch(cocTex, q, 0);
      float cs = s.a;
      if(cs >= cocC - 1.0) continue;              /* yalnızca bu pikselden daha önde olan */
      float w = clamp(-cs - r + 1.0, 0.0, 1.0);   /* bu pikseli örtüyor mu */
      /* örneğin kendi diskine düşen pay: alan yoğunluğu (Rb^2 / cs^2) ile kapsama oranı */
      float cov = w*min(Rb*Rb/max(cs*cs, 1.0), 4.0)/float(NB);
      accB += s.rgb*w; wB += w; hit += cov;
    }
    if(wB > 0.0) res3 = mix(colA, accB/wB, clamp(hit, 0.0, 1.0));
  }
  imageStore(outImg, px, vec4(res3, orig.a));
}
)GLSL";
GLuint hair_program(const Material* m, std::string* err);
// vokselleme raster programı (renderer.py vox_shader): VOX_VS + VOX_WRITE + (VOX_FS_BASIC | NG ... VOX_FS); 8 R32UI görüntü
GLuint vox_program(const Material* m, std::string* err) {
  int np = 0, nt = 0;
  if (m) { np = std::max(8, int((m->glsl_params.size() / 4 + 7) / 8 * 8)); nt = int(m->glsl_tex.size()); }
  std::vector<Push> vp = kGBPush; vp.push_back({"FLOAT", "mode2"}); vp.push_back({"FLOAT", "useUni"});
  std::string imgs;
  const char* nm[8] = {"vT0", "vT1", "vT2", "vT3", "vT4", "vT5", "vL0", "vL1"};
  for (int k = 0; k < 8; ++k) imgs += "layout(binding = " + std::to_string(k) + ", r32ui) uniform uimage3D " + nm[k] + ";\n";
  std::string vs = head(np) + decl_push(vp) + kVsAdapter + iface("out") + rename_main(VOX_VS);
  if (m) vs += "void main(){ va = vec4((pos - akGenMin) * akGenInv + akGenOff, 0.0); vb = akAttrA; vc = vec4(akSpec, akRand(), akAttrB); akObjLoc = instModel()[3].xyz; main_py(); }\n";
  else vs += "void main(){ va = vec4(mBase.rgb, mPar.x); vb = vec4(mEmit.rgb, mPar.y); vc = vec4(akSpec, akRand(), 0.0, 0.0); akObjLoc = instModel()[3].xyz; main_py(); }\n";
  std::string samp = "layout(binding = 0) uniform sampler2D baseTex;\n";
  for (int k = 0; k < nt; ++k) samp += "layout(binding = " + std::to_string(1 + k) + ") uniform sampler2D mtex" + std::to_string(k) + ";\n";
  std::string fs = head(np) + decl_push(vp) + samp + imgs + iface("in") + "flat in vec3 akObjLoc;\nlayout(location = 0) out vec4 out0;\n";
  if (m) {
    std::string surf = NG_VOX_FS;
    size_t q = surf.find("G_objloc = model[3].xyz;");
    if (q != std::string::npos) surf.replace(q, std::strlen("G_objloc = model[3].xyz;"), "G_objloc = akObjLoc;");
    fs += std::string(NG_GLOBALS) + NG_LIB + NG_CLEMIT + m->glsl + VOX_WRITE + surf;
  } else fs += std::string(VOX_WRITE) + VOX_FS_BASIC;
  GLuint v = compile_stage(GL_VERTEX_SHADER, vs, "vox_vs", err), f = v ? compile_stage(GL_FRAGMENT_SHADER, fs, m ? "vox_mat" : "vox_basic", err) : 0;
  return f ? link({v, f}, "vox", err) : 0;
}
}  // namespace

// ------------------------------------------------------------------ uygulama
struct Renderer::Impl {
  bool ctx = false, verbose = false;
  Ubo ubo;
  // programlar
  std::map<std::string, GLuint> progs;
  GLuint vao_empty = 0;
  // GPU sahne kopyaları
  struct GMesh { GLuint vao = 0, vb[4] = {0, 0, 0, 0}, ib = 0; uint32_t nidx = 0; uint64_t ver = ~0ull; };
  std::unordered_map<int, GMesh> meshes;
  struct GTex { GLuint t = 0; Store::Id src = Store::kNone; };
  std::unordered_map<int, GTex> texes;
  int tex_cap = 0;   // düşük VRAM: doku kenar sınırı (0 = sınırsız)
  GLuint white2 = 0, black3 = 0, white3 = 0;
  GLuint ssbo_inst = 0, ssbo_ids = 0;
  // ekran
  int W = 0, H = 0;
  struct GSet { GLuint A = 0, N = 0, E = 0, P = 0, D = 0, fb = 0; };
  GSet g, l, b;
  GLuint c0 = 0, c1 = 0, spec = 0, specw = 0, accum = 0, out = 0;
  // son işlem (renderer.py alloc_screen / resolve / apply_dof)
  std::vector<GLuint> bloom; std::vector<std::pair<int, int>> bloom_wh;
  GLuint hb = 0, coc = 0, doft = 0, dofo = 0;
  GLuint oitE = 0, oitT = 0, oitFE = 0, oitFT = 0;
  GLuint atr = 0;   // deneme: à-trous süzgeci ara tamponu   // ince yüzey OIT (G-tamponu derinliğine karşı)
  // gölge atlası
  int atlas_res = 0, tile_grid = 1;
  GLuint atlas = 0, atlas_depth = 0, atlas_fb = 0;
  // dünya
  GLuint env_sharp = 0, env_atlas = 0, env_tex = 0;
  std::string world_sig;
  // GI (renderer.py alloc_gi / gpu_voxelize)
  GLuint rad[5] = {0, 0, 0, 0, 0}, trans[4] = {0, 0, 0, 0};
  int gi_dims[3] = {0, 0, 0};
  GLuint vacc[8] = {0}, v_alb = 0, v_nor = 0, v_emi = 0, v_liq = 0, vfb = 0, vfb_tex = 0;
  GLuint med = 0, direct = 0, gtrans[4] = {0}, fogamb = 0, pyr[2][5] = {{0}};
  int lvd[5][3];
  int cur = 0;
  void alloc_gi(const int* d) {
    if (gi_dims[0] == d[0] && gi_dims[1] == d[1] && gi_dims[2] == d[2]) return;
    for (auto& t : vacc) del(t);
    del(v_alb); del(v_nor); del(v_emi); del(v_liq); del(vfb_tex); if (vfb) { glDeleteFramebuffers(1, &vfb); vfb = 0; }
    del(med); del(direct); for (auto& t : gtrans) del(t); del(fogamb);
    for (auto& lv : pyr) for (auto& t : lv) del(t);
    for (int k = 0; k < 3; ++k) gi_dims[k] = d[k];
    for (auto& t : vacc) {
      glGenTextures(1, &t); glBindTexture(GL_TEXTURE_3D, t); glTexStorage3D(GL_TEXTURE_3D, 1, GL_R32UI, d[0], d[1], d[2]);
      glTexParameteri(GL_TEXTURE_3D, GL_TEXTURE_MIN_FILTER, GL_NEAREST); glTexParameteri(GL_TEXTURE_3D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    }
    v_alb = tex3d(d[0], d[1], d[2], GL_RGBA16F, true); v_nor = tex3d(d[0], d[1], d[2], GL_RGBA16F, true);
    v_emi = tex3d(d[0], d[1], d[2], GL_RGBA16F, true); v_liq = tex3d(d[0], d[1], d[2], GL_RGBA16F, true);
    int m = std::max(d[0], std::max(d[1], d[2])) * 2;
    vfb_tex = tex2d(m, m, GL_R8, false);
    glGenFramebuffers(1, &vfb); glBindFramebuffer(GL_FRAMEBUFFER, vfb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, vfb_tex, 0);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    int hx = std::max(1, d[0] / 2), hy = std::max(1, d[1] / 2), hz = std::max(1, d[2] / 2);
    med = tex3d(d[0], d[1], d[2], GL_RGBA16F, true);
    direct = tex3d(d[0] * 2, d[1], d[2], GL_RGBA16F, false);
    for (auto& t : gtrans) t = tex3d(hx, hy, hz, GL_RGBA16F, true);
    fogamb = tex3d(hx, hy, hz, GL_RGBA16F, true);
    for (auto& lv : pyr) {
      int q[3] = {d[0], d[1], d[2]};
      for (int i = 0; i < 5; ++i) {
        lv[i] = tex3d(q[0] * 6, q[1], q[2], GL_RGBA16F, true);
        for (int k = 0; k < 3; ++k) q[k] = std::max(1, (q[k] + 1) / 2);
      }
    }
    int q[3] = {d[0], d[1], d[2]};
    for (int i = 0; i < 5; ++i) { for (int k = 0; k < 3; ++k) { lvd[i][k] = q[k]; q[k] = std::max(1, (q[k] + 1) / 2); } }
  }
  static void dispatch3(int x, int y, int z) { glDispatchCompute(GLuint((x + 3) / 4), GLuint((y + 3) / 4), GLuint((z + 3) / 4)); barrier(); }
  // ızgara
  V3 g_origin; float g_vs = 1; int g_dims[3] = {16, 16, 16};
  // saç: sistem başına hair.pack düzeninde RGBA32F doku (4096 genişlik)
  struct GHair { GLuint tex = 0; uint64_t ver = ~0ull; int n = 0, K = 0, T = 0, off_surf = 0, off_attr = 0; V3 lo, hi; std::vector<float> len; };
  std::unordered_map<int, GHair> hairs;
  std::unordered_map<int, GLuint> strips;   // K -> 2K köşeli şerit VAO
  GLuint strip(int K) {
    auto it = strips.find(K);
    if (it != strips.end()) return it->second;
    std::vector<float> P(size_t(2 * K) * 3, 0.0f);
    for (int k = 0; k < 2 * K; ++k) { P[size_t(k) * 3] = float(k / 2); P[size_t(k) * 3 + 1] = float(k & 1); }
    GLuint vao, vb; glGenVertexArrays(1, &vao); glBindVertexArray(vao); glGenBuffers(1, &vb);
    glBindBuffer(GL_ARRAY_BUFFER, vb); glBufferData(GL_ARRAY_BUFFER, GLsizeiptr(P.size() * 4), P.data(), GL_STATIC_DRAW);
    glEnableVertexAttribArray(0); glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, 0, nullptr);
    glBindVertexArray(0);
    strips[K] = vao;
    return vao;
  }
  // hair.pack: [kılavuz noktaları n*K][ek 4n: (uv, uzunluk, yoğunluk grubu) (generated, uzunluk grubu) (slot uv) (kümelenme grubu)][komşular n][yüzey 11T]
  // genel eğriler (BasisCurves, C API): Blender saç düzenine çevrilir; kılavuzlar yay uzunluğuyla K noktaya yeniden örneklenir,
  // çocuk yoksa teller oldukları gibi (kip 0), varsa basit çocuklarla (kip 1) çizilir. Kalınlık noktaların yarıçapından.
  struct ConvHair { uint64_t ver = ~0ull; Curves c; std::vector<float> pts, hd; };
  std::unordered_map<int, ConvHair> conv;
  const Curves* hair_curve(Scene& sc, int ci) {
    Curves& cv = sc.curves[size_t(ci)];
    if (cv.blender_hair()) return &cv;
    if (!cv.ncurves || cv.pts == Store::kNone || cv.counts == Store::kNone) return nullptr;
    ConvHair& h = conv[ci];
    if (h.ver == cv.version && !h.c.hu.empty()) return &h.c;
    size_t np_ = 0, nc_ = 0;
    const float* P = reinterpret_cast<const float*>(sc.store.lock(cv.pts, &np_));
    const uint32_t* C = reinterpret_cast<const uint32_t*>(sc.store.lock(cv.counts, &nc_));
    uint32_t maxc = 2;
    for (uint32_t i = 0; i < cv.ncurves; ++i) maxc = std::max(maxc, C[i]);
    const int K = int(std::min<uint32_t>(16, std::max<uint32_t>(3, maxc)));
    h.pts.clear(); h.hd.clear();
    double rr = 0, rt = 0;
    int n = 0;
    std::vector<V3> q; std::vector<float> acc;
    size_t off = 0;
    for (uint32_t i = 0; i < cv.ncurves; ++i) {
      const uint32_t c = C[i];
      const float* p = P + off * 4;
      off += c;
      if (c < 2) continue;
      q.resize(c); acc.assign(c, 0.0f);
      for (uint32_t k = 0; k < c; ++k) q[k] = cv.xform.point(V3(p[k * 4], p[k * 4 + 1], p[k * 4 + 2]));
      for (uint32_t k = 1; k < c; ++k) acc[k] = acc[k - 1] + length(q[k] - q[k - 1]);
      const float L = acc[c - 1];
      if (L <= 1e-7f) continue;
      uint32_t j = 0;
      for (int k = 0; k < K; ++k) {
        float s_ = L * float(k) / float(K - 1);
        while (j + 2 < c && acc[j + 1] < s_) ++j;
        float f = (s_ - acc[j]) / std::max(acc[j + 1] - acc[j], 1e-9f);
        V3 v = q[j] + (q[j + 1] - q[j]) * std::min(std::max(f, 0.0f), 1.0f);
        h.pts.insert(h.pts.end(), {v.x, v.y, v.z, 0.0f});
      }
      float sc_ = (length(cv.xform.dir(V3(1, 0, 0))) + length(cv.xform.dir(V3(0, 1, 0))) + length(cv.xform.dir(V3(0, 0, 1)))) / 3.0f;
      rr += p[3] * sc_; rt += p[(c - 1) * 4 + 3] * sc_;
      const V3 r0 = q[0];
      const float fi = float(n);
      const float ru = cv.root_uv.size() == size_t(cv.ncurves) * 2 ? cv.root_uv[i * 2] : 0.0f, rv = cv.root_uv.size() == size_t(cv.ncurves) * 2 ? cv.root_uv[i * 2 + 1] : 0.0f;
      h.hd.insert(h.hd.end(), {ru, rv, L, 1.0f, 0.5f, 0.5f, 0.5f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f, r0.x, r0.y, r0.z, fi, fi, 0.0f, 0.0f});
      ++n;
    }
    sc.store.unlock(cv.pts); sc.store.unlock(cv.counts);
    if (n == 0) return nullptr;
    const int nch = std::max(0, cv.children);
    const int mode = nch > 0 ? 1 : 0, count = nch > 0 ? n * nch : n;
    const float droot = float(2.0 * rr / n), dtip = float(2.0 * rt / n);
    h.c = Curves();
    h.c.material = cv.material; h.c.shadow = cv.shadow; h.c.version = cv.version;
    h.c.npts = uint32_t(n * K); h.c.ncurves = uint32_t(n); h.c.hK = uint32_t(K); h.c.hT = 0; h.c.hcount = uint32_t(count);
    h.c.hu = {float(n), float(K), float(std::max(nch, 1)), float(mode),
              std::max(droot, 1e-5f), std::max(dtip, 1e-5f), 0.0f, 0.0f,
              cv.child_radius, 1.0f, cv.clump, 0.0f,
              0, 0, 0, 0,  0, 0, 0, 0,  0, 0, 0, 0,  0, 0, 0, 0,  0, 0, 0, 0,  0, 0, 0, 0,
              0, 0, 1, 0,  0, 0, 0, 0,  0, 1, 0, 0,
              0, 0, 0, 1,  0, 0, 0, 1,  0, 0, 0, 1,  0, 0, 0, 1,
              0, 0, float(count), 0};
    h.ver = cv.version;
    return &h.c;
  }
  GHair* hair(Scene& sc, int ci) {
    const Curves* hcp = hair_curve(sc, ci);
    if (!hcp) return nullptr;
    const Curves& cv = *hcp;
    const bool own = sc.curves[size_t(ci)].blender_hair();
    GHair& g = hairs[ci];
    if (g.tex && g.ver == cv.version) return &g;
    const int K = int(cv.hK), n = int(cv.npts / std::max(cv.hK, 1u));
    size_t np_ = 0, nd = 0;
    const float* pts = own ? reinterpret_cast<const float*>(sc.store.lock(cv.pts, &np_)) : conv[ci].pts.data();
    const float* hd = own ? reinterpret_cast<const float*>(sc.store.lock(cv.hdata, &nd)) : conv[ci].hd.data();
    const int T = int(cv.hT);
    std::vector<float> buf;
    buf.reserve(size_t(n * K + n * 5 + T * 11) * 4 + 4096 * 4);
    g.len.assign(size_t(n), 0.0f);
    g.lo = V3(1e30f, 1e30f, 1e30f); g.hi = V3(-1e30f, -1e30f, -1e30f);
    for (int i = 0; i < n; ++i) {
      for (int k = 0; k < K; ++k) {
        const float* q = pts + size_t(i * K + k) * 4;
        buf.insert(buf.end(), {q[0], q[1], q[2], 0.0f});
        V3 v(q[0], q[1], q[2]); g.lo = vmin(g.lo, v); g.hi = vmax(g.hi, v);
        if (k) { const float* p0 = q - 4; g.len[size_t(i)] += std::sqrt((q[0] - p0[0]) * (q[0] - p0[0]) + (q[1] - p0[1]) * (q[1] - p0[1]) + (q[2] - p0[2]) * (q[2] - p0[2])); }
      }
    }
    for (int i = 0; i < n; ++i) {
      const float* r = hd + size_t(i) * 20;
      buf.insert(buf.end(), {r[0], r[1], g.len[size_t(i)], r[3]});      // uv, uzunluk, yoğunluk grubu
      buf.insert(buf.end(), {r[4], r[5], r[6], r[7]});                   // generated, uzunluk grubu
      buf.insert(buf.end(), {r[8], r[9], r[10], r[11]});                 // slot uv'leri
      buf.insert(buf.end(), {r[12], 0.0f, 0.0f, 0.0f});                  // kümelenme grubu
    }
    for (int i = 0; i < n; ++i) { const float* r = hd + size_t(i) * 20 + 16; buf.insert(buf.end(), {r[0], r[1], 0.0f, 0.0f}); }
    g.off_surf = int(buf.size() / 4);
    if (T > 0) {
      const float* sf = hd + size_t(n) * 20;
      size_t s0 = buf.size();
      buf.insert(buf.end(), sf, sf + size_t(T) * 44);
      // deforme yayıcı: üçgen köşeleri üç kılavuzun kök yer değiştirmesiyle taşınır (Python her karede güncel yüzeyi yazıyordu)
      for (int t = 0; t < T; ++t) {
        float* tr = &buf[s0 + size_t(t) * 44];
        int pid[3] = {int(tr[1 * 4 + 3] + 0.5f), int(tr[2 * 4 + 3] + 0.5f), int(tr[4 * 4 + 2] + 0.5f)};
        V3 dsum(0, 0, 0);
        for (int k = 0; k < 3; ++k) {
          int p = std::min(std::max(pid[k], 0), n - 1);
          const float* root = pts + size_t(p * K) * 4;
          const float* rest = hd + size_t(p) * 20 + 12;   // satır 3 yzw = dinlenme kökü
          dsum = dsum + V3(root[0] - rest[1], root[1] - rest[2], root[2] - rest[3]);
        }
        dsum = dsum * (1.0f / 3.0f);
        for (int k = 0; k < 3; ++k) { tr[k * 4] += dsum.x; tr[k * 4 + 1] += dsum.y; tr[k * 4 + 2] += dsum.z; }
      }
    }
    if (own) { sc.store.unlock(cv.pts); sc.store.unlock(cv.hdata); }
    // kılavuz başına 2 texel malzeme özniteliği (yoksa 0: shader varsayılanı kullanır)
    g.off_attr = 0;
    if (cv.hattr.size() == size_t(n) * 8) { g.off_attr = int(buf.size() / 4); buf.insert(buf.end(), cv.hattr.begin(), cv.hattr.end()); }
    size_t texels = buf.size() / 4, h = (texels + 4095) / 4096;
    buf.resize(h * 4096 * 4, 0.0f);
    if (g.tex) del(g.tex);
    g.tex = tex2d(4096, int(h), GL_RGBA32F, false);
    glBindTexture(GL_TEXTURE_2D, g.tex);
    glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, 4096, int(h), GL_RGBA, GL_FLOAT, buf.data());
    g.n = n; g.K = K; g.T = T; g.ver = cv.version;
    return &g;
  }

  ~Impl() {}

  GLuint prog(const std::string& key) { auto it = progs.find(key); return it == progs.end() ? 0 : it->second; }

  // -------------------------------------------------- yardımcılar
  static GLuint tex2d(int w, int h, GLenum fmt, bool filt) {
    GLuint t; glGenTextures(1, &t); glBindTexture(GL_TEXTURE_2D, t);
    glTexStorage2D(GL_TEXTURE_2D, 1, fmt, w, h);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, filt ? GL_LINEAR : GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, filt ? GL_LINEAR : GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    return t;
  }
  static GLuint tex3d(int x, int y, int z, GLenum fmt, bool filt, const float* data = nullptr) {
    GLuint t; glGenTextures(1, &t); glBindTexture(GL_TEXTURE_3D, t);
    glTexStorage3D(GL_TEXTURE_3D, 1, fmt, x, y, z);
    if (data) glTexSubImage3D(GL_TEXTURE_3D, 0, 0, 0, 0, x, y, z, GL_RGBA, GL_FLOAT, data);
    glTexParameteri(GL_TEXTURE_3D, GL_TEXTURE_MIN_FILTER, filt ? GL_LINEAR : GL_NEAREST);
    glTexParameteri(GL_TEXTURE_3D, GL_TEXTURE_MAG_FILTER, filt ? GL_LINEAR : GL_NEAREST);
    glTexParameteri(GL_TEXTURE_3D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_3D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_3D, GL_TEXTURE_WRAP_R, GL_CLAMP_TO_EDGE);
    return t;
  }
  static void del(GLuint& t) { if (t) { glDeleteTextures(1, &t); t = 0; } }
  void bind_sampler(int unit, GLuint t, GLenum target = GL_TEXTURE_2D) { glActiveTexture(GL_TEXTURE0 + unit); glBindTexture(target, t); }
  void bind_image(int unit, GLuint t, GLenum fmt, GLenum access, bool layered = false) { glBindImageTexture(GLuint(unit), t, 0, layered ? GL_TRUE : GL_FALSE, 0, access, fmt); }
  static void barrier() { glMemoryBarrier(GL_SHADER_IMAGE_ACCESS_BARRIER_BIT | GL_TEXTURE_FETCH_BARRIER_BIT | GL_FRAMEBUFFER_BARRIER_BIT); }
  static void dispatch2(int w, int h) { glDispatchCompute(GLuint((w + 7) / 8), GLuint((h + 7) / 8), 1); barrier(); }
  static GLint U(GLuint p, const char* n) { return glGetUniformLocation(p, n); }
  static void uf(GLuint p, const char* n, float v) { GLint l = U(p, n); if (l >= 0) glUniform1f(l, v); }
  static void ui(GLuint p, const char* n, int v) { GLint l = U(p, n); if (l >= 0) glUniform1i(l, v); }
  static void u4(GLuint p, const char* n, float a, float b, float c, float d) { GLint l = U(p, n); if (l >= 0) glUniform4f(l, a, b, c, d); }
  static void um(GLuint p, const char* n, const M4& m) { GLint l = U(p, n); if (l >= 0) glUniformMatrix4fv(l, 1, GL_FALSE, m.m); }

  // -------------------------------------------------- GPU mesh / doku
  GMesh* mesh(Scene& sc, int i) {
    if (i < 0 || size_t(i) >= sc.meshes.size()) return nullptr;
    Mesh& m = sc.meshes[size_t(i)];
    if (!m.nidx || m.idx == Store::kNone) return nullptr;
    GMesh& g = meshes[i];
    if (g.vao && g.ver == m.version) return &g;
    if (g.vao) { glDeleteBuffers(4, g.vb); glDeleteBuffers(1, &g.ib); glDeleteVertexArrays(1, &g.vao); g = GMesh(); }
    glGenVertexArrays(1, &g.vao);
    glBindVertexArray(g.vao);
    glGenBuffers(4, g.vb);
    Store::Id ids[3] = {m.pos, m.nor, m.uv};
    int comps[3] = {3, 3, 2};
    for (int k = 0; k < 3; ++k) {
      size_t n = 0;
      const void* p = sc.store.lock(ids[k], &n);
      glBindBuffer(GL_ARRAY_BUFFER, g.vb[k]);
      glBufferData(GL_ARRAY_BUFFER, GLsizeiptr(n), p, GL_STATIC_DRAW);
      sc.store.unlock(ids[k]);
      glEnableVertexAttribArray(GLuint(k));
      glVertexAttribPointer(GLuint(k), comps[k], GL_FLOAT, GL_FALSE, 0, nullptr);
    }
    if (m.attr != Store::kNone) {
      size_t n = 0;
      const void* p = sc.store.lock(m.attr, &n);
      glBindBuffer(GL_ARRAY_BUFFER, g.vb[3]);
      glBufferData(GL_ARRAY_BUFFER, GLsizeiptr(n), p, GL_STATIC_DRAW);
      sc.store.unlock(m.attr);
      glEnableVertexAttribArray(3); glVertexAttribPointer(3, 4, GL_FLOAT, GL_FALSE, 24, nullptr);
      glEnableVertexAttribArray(4); glVertexAttribPointer(4, 2, GL_FLOAT, GL_FALSE, 24, reinterpret_cast<const void*>(16));
    }
    size_t n = 0;
    const void* p = sc.store.lock(m.idx, &n);
    glGenBuffers(1, &g.ib);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, g.ib);
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, GLsizeiptr(n), p, GL_STATIC_DRAW);
    sc.store.unlock(m.idx);
    glBindVertexArray(0);
    g.nidx = m.nidx; g.ver = m.version;
    return &g;
  }
  // örnek LOD'u (renderer.py lod_batches): yerel kutu en uzun kenarı boyunca 'cells' hücreli ızgarada köşe kümeleme;
  // konum ortalama, normal ortalaması (|toplam| > 0.2 n ise) yoksa ilk köşenin, uv/öznitelik ilk köşenin; dejenere ve yinelenen üçgenler atılır
  std::map<std::pair<int, int>, GMesh> lods;
  GMesh* lod(Scene& sc, int i, int level) {
    static const int kCells[4] = {0, 40, 14, 5};
    if (level <= 0) return mesh(sc, i);
    if (i < 0 || size_t(i) >= sc.meshes.size()) return nullptr;
    Mesh& m = sc.meshes[size_t(i)];
    if (!m.nidx || m.idx == Store::kNone) return nullptr;
    GMesh& g = lods[{i, level}];
    if (g.ver == m.version) return g.nidx ? &g : nullptr;
    if (g.vao) { glDeleteBuffers(4, g.vb); glDeleteBuffers(1, &g.ib); glDeleteVertexArrays(1, &g.vao); g = GMesh(); }
    g.ver = m.version;
    size_t np_ = 0, nn = 0, nu = 0, ni = 0, na = 0;
    const float* P = reinterpret_cast<const float*>(sc.store.lock(m.pos, &np_));
    const float* N = reinterpret_cast<const float*>(sc.store.lock(m.nor, &nn));
    const float* UVp = reinterpret_cast<const float*>(sc.store.lock(m.uv, &nu));
    const uint32_t* IX = reinterpret_cast<const uint32_t*>(sc.store.lock(m.idx, &ni));
    const float* AT = m.attr != Store::kNone ? reinterpret_cast<const float*>(sc.store.lock(m.attr, &na)) : nullptr;
    const size_t nv = np_ / 12;
    const bool hasN = nn / 12 >= nv, hasU = nu / 8 >= nv, hasA = AT && na / 24 >= nv;
    V3 lo = m.bmin; V3 e = m.bmax - m.bmin;
    float ext = std::max(std::max(e.x, e.y), std::max(e.z, 1e-6f));
    const int cells = kCells[std::min(level, 3)];
    const float cs = ext / float(cells);
    const int64_t K = cells + 3;
    std::unordered_map<int64_t, uint32_t> cl; cl.reserve(nv);
    std::vector<uint32_t> inv(nv), first;
    std::vector<double> sp, sn; std::vector<float> cnt;
    for (size_t v = 0; v < nv; ++v) {
      const float* q = P + v * 3;
      int64_t a = int64_t(std::floor((q[0] - lo.x) / cs)), b = int64_t(std::floor((q[1] - lo.y) / cs)), c = int64_t(std::floor((q[2] - lo.z) / cs));
      int64_t key = (a * K + b) * K + c;
      auto it = cl.find(key);
      uint32_t id;
      if (it == cl.end()) { id = uint32_t(first.size()); cl.emplace(key, id); first.push_back(uint32_t(v)); sp.insert(sp.end(), {0, 0, 0}); sn.insert(sn.end(), {0, 0, 0}); cnt.push_back(0); }
      else id = it->second;
      inv[v] = id;
      sp[id * 3] += q[0]; sp[id * 3 + 1] += q[1]; sp[id * 3 + 2] += q[2];
      if (hasN) { sn[id * 3] += N[v * 3]; sn[id * 3 + 1] += N[v * 3 + 1]; sn[id * 3 + 2] += N[v * 3 + 2]; }
      cnt[id] += 1;
    }
    const size_t nc = first.size();
    std::vector<float> oP(nc * 3), oN(nc * 3), oU(nc * 2, 0.0f), oA(hasA ? nc * 6 : 0);
    for (size_t c = 0; c < nc; ++c) {
      for (int k = 0; k < 3; ++k) oP[c * 3 + k] = float(sp[c * 3 + k] / cnt[c]);
      double l = std::sqrt(sn[c * 3] * sn[c * 3] + sn[c * 3 + 1] * sn[c * 3 + 1] + sn[c * 3 + 2] * sn[c * 3 + 2]);
      for (int k = 0; k < 3; ++k) oN[c * 3 + k] = (l > 0.2 * cnt[c]) ? float(sn[c * 3 + k] / std::max(l, 1e-12)) : (hasN ? N[first[c] * 3 + k] : 0.0f);
      if (hasU) { oU[c * 2] = UVp[first[c] * 2]; oU[c * 2 + 1] = UVp[first[c] * 2 + 1]; }
      if (hasA) for (int k = 0; k < 6; ++k) oA[c * 6 + k] = AT[first[c] * 6 + k];
    }
    std::vector<uint32_t> oI; oI.reserve(m.nidx / 2);
    std::unordered_set<uint64_t> seen;
    for (uint32_t t = 0; t + 2 < m.nidx; t += 3) {
      uint32_t a = inv[IX[t]], b = inv[IX[t + 1]], c = inv[IX[t + 2]];
      if (a == b || b == c || a == c) continue;
      uint32_t x = std::min({a, b, c}), z = std::max({a, b, c}), y = a + b + c - x - z;
      uint64_t key = (uint64_t(x) * 2654435761ull) ^ (uint64_t(y) << 21) ^ (uint64_t(z) << 42) ^ (uint64_t(y) * 40503ull) ^ uint64_t(z);
      // çakışmaya dayanıklı: anahtar + tam kontrol yerine üçlü 21 bit sınırı içinde kesin anahtar
      if (nc < (1u << 21)) key = (uint64_t(x) << 42) | (uint64_t(y) << 21) | uint64_t(z);
      if (!seen.insert(key).second) continue;
      oI.insert(oI.end(), {a, b, c});
    }
    sc.store.unlock(m.pos); sc.store.unlock(m.nor); sc.store.unlock(m.uv); sc.store.unlock(m.idx); if (AT) sc.store.unlock(m.attr);
    if (oI.empty()) return nullptr;
    glGenVertexArrays(1, &g.vao); glBindVertexArray(g.vao); glGenBuffers(4, g.vb);
    const std::vector<float>* src[3] = {&oP, &oN, &oU};
    int comps[3] = {3, 3, 2};
    for (int k = 0; k < 3; ++k) {
      glBindBuffer(GL_ARRAY_BUFFER, g.vb[k]); glBufferData(GL_ARRAY_BUFFER, GLsizeiptr(src[k]->size() * 4), src[k]->data(), GL_STATIC_DRAW);
      glEnableVertexAttribArray(GLuint(k)); glVertexAttribPointer(GLuint(k), comps[k], GL_FLOAT, GL_FALSE, 0, nullptr);
    }
    if (hasA) {
      glBindBuffer(GL_ARRAY_BUFFER, g.vb[3]); glBufferData(GL_ARRAY_BUFFER, GLsizeiptr(oA.size() * 4), oA.data(), GL_STATIC_DRAW);
      glEnableVertexAttribArray(3); glVertexAttribPointer(3, 4, GL_FLOAT, GL_FALSE, 24, nullptr);
      glEnableVertexAttribArray(4); glVertexAttribPointer(4, 2, GL_FLOAT, GL_FALSE, 24, reinterpret_cast<const void*>(16));
    }
    glGenBuffers(1, &g.ib); glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, g.ib);
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, GLsizeiptr(oI.size() * 4), oI.data(), GL_STATIC_DRAW);
    glBindVertexArray(0);
    g.nidx = uint32_t(oI.size());
    return &g;
  }
  // doku: Blender gibi alt satır önce (malzeme GLSL'indeki texture(mtex, uv) Blender UV'siyle doğrudan çalışır), CPU mip zinciri
  GLuint texture(Scene& sc, int i) {
    if (i < 0 || size_t(i) >= sc.textures.size()) return white2;
    const Texture& t = sc.textures[size_t(i)];
    if (t.data == Store::kNone) return white2;
    auto it = texes.find(i);
    if (it != texes.end() && it->second.t && it->second.src == t.data) return it->second.t;
    if (it != texes.end() && it->second.t) del(it->second.t);
    glFinish();   // sürücü: GPU meşgulken oluşturulan doku içeriği bozuluyor
    size_t n = 0;
    const uint8_t* p = sc.store.lock(t.data, &n);
    int w = t.w, h = t.h;
    std::vector<uint8_t> capped;   // düşük VRAM: en uzun kenar tex_cap'e inene dek 2x2 ortalama (üst satır önce düzeni korunur)
    while (tex_cap > 0 && std::max(w, h) > tex_cap && w > 1 && h > 1) {
      const int px_ = t.hdr ? 16 : 4, nw = w / 2, nh = h / 2;
      std::vector<uint8_t> o(size_t(nw) * nh * px_);
      for (int y = 0; y < nh; ++y) for (int x = 0; x < nw; ++x) {
        if (t.hdr) {
          const float* a = reinterpret_cast<const float*>(p);
          float* d = reinterpret_cast<float*>(o.data()) + (size_t(y) * nw + x) * 4;
          for (int c = 0; c < 4; ++c) d[c] = 0.25f * (a[(size_t(2 * y) * w + 2 * x) * 4 + c] + a[(size_t(2 * y) * w + 2 * x + 1) * 4 + c] + a[(size_t(2 * y + 1) * w + 2 * x) * 4 + c] + a[(size_t(2 * y + 1) * w + 2 * x + 1) * 4 + c]);
        } else {
          for (int c = 0; c < 4; ++c) o[(size_t(y) * nw + x) * 4 + c] = uint8_t((p[(size_t(2 * y) * w + 2 * x) * 4 + c] + p[(size_t(2 * y) * w + 2 * x + 1) * 4 + c] + p[(size_t(2 * y + 1) * w + 2 * x) * 4 + c] + p[(size_t(2 * y + 1) * w + 2 * x + 1) * 4 + c] + 2) / 4);
        }
      }
      capped.swap(o); p = capped.data(); w = nw; h = nh;
    }
    GLint pu = 0; glGetIntegerv(0x84E0, &pu);
    glActiveTexture(GL_TEXTURE0 + 31);
    GLuint tex; glGenTextures(1, &tex); glBindTexture(GL_TEXTURE_2D, tex);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    int levels = 1; while ((w | h) >> levels) ++levels;
    if (t.hdr) {
      std::vector<float> a(size_t(w) * h * 4);
      const float* f = reinterpret_cast<const float*>(p);
      for (int y = 0; y < h; ++y) std::memcpy(&a[size_t(y) * w * 4], f + size_t(h - 1 - y) * w * 4, size_t(w) * 16);
      glTexStorage2D(GL_TEXTURE_2D, levels, GL_RGBA16F, w, h);
      glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, w, h, GL_RGBA, GL_FLOAT, a.data());
      int lw = w, lh = h;
      for (int L = 1; L < levels; ++L) {
        int nw = std::max(1, lw / 2), nh = std::max(1, lh / 2);
        std::vector<float> o(size_t(nw) * nh * 4);
        for (int y = 0; y < nh; ++y) for (int x = 0; x < nw; ++x) for (int c = 0; c < 4; ++c) {
          int x0 = std::min(2 * x, lw - 1), x1 = std::min(2 * x + 1, lw - 1), y0 = std::min(2 * y, lh - 1), y1 = std::min(2 * y + 1, lh - 1);
          o[(size_t(y) * nw + x) * 4 + c] = 0.25f * (a[(size_t(y0) * lw + x0) * 4 + c] + a[(size_t(y0) * lw + x1) * 4 + c] + a[(size_t(y1) * lw + x0) * 4 + c] + a[(size_t(y1) * lw + x1) * 4 + c]);
        }
        a.swap(o); lw = nw; lh = nh;
        glTexSubImage2D(GL_TEXTURE_2D, L, 0, 0, lw, lh, GL_RGBA, GL_FLOAT, a.data());
      }
    } else {
      std::vector<uint8_t> a(size_t(w) * h * 4);
      for (int y = 0; y < h; ++y) std::memcpy(&a[size_t(y) * w * 4], p + size_t(h - 1 - y) * w * 4, size_t(w) * 4);
      glTexStorage2D(GL_TEXTURE_2D, levels, t.srgb ? GL_SRGB8_ALPHA8 : GL_RGBA8, w, h);
      glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, a.data());
      static float dec[256]; static uint8_t enc[4097]; static bool init = false;
      if (!init) {
        for (int k = 0; k < 256; ++k) { float c = k / 255.0f; dec[k] = c <= 0.04045f ? c / 12.92f : std::pow((c + 0.055f) / 1.055f, 2.4f); }
        for (int k = 0; k <= 4096; ++k) { float l = k / 4096.0f; float c = l <= 0.0031308f ? l * 12.92f : 1.055f * std::pow(l, 1.0f / 2.4f) - 0.055f; enc[k] = uint8_t(std::min(255.0f, c * 255.0f + 0.5f)); }
        init = true;
      }
      int lw = w, lh = h;
      for (int L = 1; L < levels; ++L) {
        int nw = std::max(1, lw / 2), nh = std::max(1, lh / 2);
        std::vector<uint8_t> o(size_t(nw) * nh * 4);
        for (int y = 0; y < nh; ++y) for (int x = 0; x < nw; ++x) {
          int x0 = std::min(2 * x, lw - 1), x1 = std::min(2 * x + 1, lw - 1), y0 = std::min(2 * y, lh - 1), y1 = std::min(2 * y + 1, lh - 1);
          const uint8_t *q0 = &a[(size_t(y0) * lw + x0) * 4], *q1 = &a[(size_t(y0) * lw + x1) * 4], *q2 = &a[(size_t(y1) * lw + x0) * 4], *q3 = &a[(size_t(y1) * lw + x1) * 4];
          uint8_t* r = &o[(size_t(y) * nw + x) * 4];
          for (int c = 0; c < 3; ++c) {
            if (t.srgb) r[c] = enc[int((dec[q0[c]] + dec[q1[c]] + dec[q2[c]] + dec[q3[c]]) * 1024.0f + 0.5f)];
            else r[c] = uint8_t((q0[c] + q1[c] + q2[c] + q3[c] + 2) / 4);
          }
          r[3] = uint8_t((q0[3] + q1[3] + q2[3] + q3[3] + 2) / 4);
        }
        a.swap(o); lw = nw; lh = nh;
        glTexSubImage2D(GL_TEXTURE_2D, L, 0, 0, lw, lh, GL_RGBA, GL_UNSIGNED_BYTE, a.data());
      }
    }
    sc.store.unlock(t.data);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT);
    glActiveTexture(GLenum(pu));
    texes[i] = {tex, t.data};
    return tex;
  }

  // -------------------------------------------------- ekran
  void make_gset(GSet& s) {
    s.A = tex2d(W, H, GL_RGBA16F, false); s.N = tex2d(W, H, GL_RGBA16F, false); s.E = tex2d(W, H, GL_RGBA16F, false);
    s.P = tex2d(W, H, GL_RGBA32F, false); s.D = tex2d(W, H, GL_DEPTH_COMPONENT32F, false);
    glGenFramebuffers(1, &s.fb); glBindFramebuffer(GL_FRAMEBUFFER, s.fb);
    GLuint cs[4] = {s.A, s.N, s.E, s.P};
    for (int k = 0; k < 4; ++k) glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0 + k, GL_TEXTURE_2D, cs[k], 0);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_TEXTURE_2D, s.D, 0);
    GLenum db[4] = {GL_COLOR_ATTACHMENT0, GL_COLOR_ATTACHMENT0 + 1, GL_COLOR_ATTACHMENT0 + 2, GL_COLOR_ATTACHMENT0 + 3};
    glDrawBuffers(4, db);
  }
  void free_gset(GSet& s) { del(s.A); del(s.N); del(s.E); del(s.P); del(s.D); if (s.fb) glDeleteFramebuffers(1, &s.fb); s = GSet(); }
  void alloc_screen(int w, int h) {
    if (W == w && H == h && g.fb) return;
    free_gset(g); free_gset(l); free_gset(b);
    del(c0); del(c1); del(spec); del(specw); del(accum); del(out);
    W = w; H = h;
    make_gset(g); make_gset(l); make_gset(b);
    c0 = tex2d(w, h, GL_RGBA16F, true); c1 = tex2d(w, h, GL_RGBA16F, true);
    spec = tex2d(w, h, GL_RGBA16F, false); specw = tex2d(w, h, GL_RGBA16F, false);
    accum = tex2d(w, h, GL_RGBA32F, false); out = tex2d(w, h, GL_RGBA32F, false);
    for (auto& t : bloom) del(t);
    bloom.clear(); bloom_wh.clear();
    for (int bw = w / 2, bh = h / 2; bw >= 8 && bh >= 8 && bloom.size() < 7; bw /= 2, bh /= 2) { bloom.push_back(tex2d(bw, bh, GL_RGBA16F, true)); bloom_wh.push_back({bw, bh}); }
    del(hb); del(coc); del(doft); del(dofo);
    del(oitE); del(oitT); if (oitFE) glDeleteFramebuffers(1, &oitFE); if (oitFT) glDeleteFramebuffers(1, &oitFT);
    oitE = tex2d(w, h, GL_RGBA16F, false); oitT = tex2d(w, h, GL_RGBA16F, false);
    del(atr); atr = tex2d(w, h, GL_RGBA32F, false);
    for (int k = 0; k < 2; ++k) {
      GLuint& fb = k ? oitFT : oitFE;
      glGenFramebuffers(1, &fb); glBindFramebuffer(GL_FRAMEBUFFER, fb);
      glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, k ? oitT : oitE, 0);
      glFramebufferTexture2D(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_TEXTURE_2D, g.D, 0);
    }
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    hb = tex2d(w, h, GL_RGBA32F, false); coc = tex2d(w, h, GL_RGBA16F, false);
    doft = tex2d((w + 15) / 16, (h + 15) / 16, GL_RGBA16F, false); dofo = tex2d(w, h, GL_RGBA32F, false);
  }
};

Renderer::Renderer() : d_(new Impl) {}
Renderer::~Renderer() { release(); }
void Renderer::release() {}

bool Renderer::init(std::string* err, bool verbose) {
  Impl& I = *d_;
  I.verbose = verbose;
  if (I.ctx) return true;
  char e[512] = {0};
  if (!gl::create_headless_context(e, sizeof e, verbose)) { if (err) *err = e; return false; }
  I.ctx = true;
  gl::bind();
  struct Unbind { ~Unbind() { gl::unbind(); } } ub_;
  const std::string C = COMMON, S = SKY, L = LIGHTS, B = BRDF, K = CONE, T = TRANS;
  const std::vector<Samp> RAD = {{"rad0", F3}, {"rad1", F3}, {"rad2", F3}, {"rad3", F3}, {"rad4", F3}};
  const std::vector<Samp> TR = {{"trans0", F3}, {"trans1", F3}, {"trans2", F3}, {"trans3", F3}};
  auto cat = [](std::vector<Samp> a, const std::vector<Samp>& b) { a.insert(a.end(), b.begin(), b.end()); return a; };
  auto add = [&](const std::string& k, GLuint p) { if (!p) return false; I.progs[k] = p; return true; };
  // aydınlatma (dünya derlenmemişse varsayılan gökyüzü arka planı)
  std::vector<Samp> ls = cat(cat(cat({{"gA", F2}, {"gN", F2}, {"gE", F2}, {"gP", F2}}, RAD), {{"envTex", F2}, {"shadowAtlas", F2}}), TR);
  std::vector<Img> lo = {{"colorOut", "RGBA16F", F2, 1}, {"specOut", "RGBA16F", F2, 1}, {"specW", "RGBA16F", F2, 1}};
  if (!add("light", make_compute("light", LIGHT_PASS, {C, S, SKYBG_DEFAULT, L, B, K, T}, ls, lo, {}, 8, 8, 1, 0, err))) return false;
  if (!add("reflect", make_compute("reflect", REFLECT_PASS, {C}, {{"colorIn", F2}, {"specWTex", F2}, {"specTex", F2}, {"gP", F2}, {"gN", F2}, {"gPs", F2}, {"colorS", F2}},
                                   {{"colorOut", "RGBA16F", F2, 1}}, {}, 8, 8, 1, 0, err))) return false;
  if (!add("accum", make_compute("accum", ACCUM, {}, {{"colorIn", F2}}, {{"accumImg", "RGBA32F", F2, 3}}, {}, 8, 8, 1, 0, err))) return false;
  if (!add("resolve", make_compute("resolve", RESOLVE, {}, {{"accumTex", F2}, {"bloomTex", F2}}, {{"outImg", "RGBA32F", F2, 1}},
                                   {{"FLOAT", "bloomOn"}, {"FLOAT", "bloomAmt"}}, 8, 8, 1, 0, err))) return false;
  {
    const std::string M = MEDIUM;
    std::vector<Samp> lq = {{"colorIn", F2}, {"colorS", F2}, {"lA", F2}, {"lN", F2}, {"lE", F2}, {"lP", F2}, {"lB", F2}, {"lBN", F2}, {"lBA", F2}, {"lBE", F2},
                            {"oitE", F2}, {"oitT", F2}, {"gP", F2}, {"gPs", F2}};
    lq = cat(cat(lq, RAD), {{"envTex", F2}, {"shadowAtlas", F2}});
    if (!add("liquid", make_compute("liquid", LIQUID_PASS, {C, S, L, B, K}, lq, {{"colorOut", "RGBA16F", F2, 1}}, {{"FLOAT", "oitOn"}}, 8, 8, 1, 0, err))) return false;
    std::vector<Samp> fq = cat({{"colorIn", F2}, {"gP", F2}, {"lP", F2}, {"lN", F2}, {"fogAmb", F3}, {"envTex", F2}, {"shadowAtlas", F2}}, TR);
    if (!add("fog", make_compute("fog", FOG_PASS, {C, M, S, L, T}, fq, {{"colorOut", "RGBA16F", F2, 1}}, {}, 8, 8, 1, 0, err))) return false;
  }
  if (!add("atrous", make_compute("atrous", akis::sf::ATROUS, {}, {{"colorIn", F2}, {"gA", F2}, {"gN", F2}, {"gP", F2}}, {{"colorOut", "RGBA32F", F2, 1}}, {}, 8, 8, 1, 0, err))) return false;
  if (!add("edgeaa", make_compute("edgeaa", akis::sf::EDGEAA, {}, {{"colorIn", F2}}, {{"colorOut", "RGBA32F", F2, 1}}, {}, 8, 8, 1, 0, err))) return false;
  if (!add("bdown", make_compute("bdown", BLOOM_DOWN, {}, {{"srcTex", F2}}, {{"dstImg", "RGBA16F", F2, 1}}, {{"FLOAT", "divide"}}, 8, 8, 1, 0, err))) return false;
  if (!add("bup", make_compute("bup", BLOOM_UP, {}, {{"srcTex", F2}}, {{"dstImg", "RGBA16F", F2, 3}}, {{"FLOAT", "radiusMix"}}, 8, 8, 1, 0, err))) return false;
  if (!add("hairblur", make_compute("hairblur", HAIR_BLUR, {}, {{"colorIn", F2}, {"gN", F2}, {"gP", F2}}, {{"colorOut", "RGBA32F", F2, 1}}, {{"FLOAT", "blurAmt"}}, 8, 8, 1, 0, err))) return false;
  {
    const std::vector<Push> DP = {{"FLOAT", "dofK"}, {"FLOAT", "dofFocus"}, {"FLOAT", "dofMax"}, {"VEC4", "camFwd"}};
    if (!add("dofcoc", make_compute("dofcoc", DOF_COC, {}, {{"colorIn", F2}, {"gP", F2}}, {{"cocOut", "RGBA16F", F2, 1}}, DP, 8, 8, 1, 0, err))) return false;
    if (!add("doftile", make_compute("doftile", DOF_TILE, {}, {{"cocTex", F2}}, {{"tileOut", "RGBA16F", F2, 1}}, {}, 4, 4, 1, 0, err))) return false;
    std::string Lh = L.substr(0, L.find("int cubeFace"));
    if (!add("dofgather", make_compute("dofgather", kDofGatherFix, {C, Lh}, {{"cocTex", F2}, {"tileTex", F2}, {"colorIn", F2}, {"shadowAtlas", F2}}, {{"outImg", "RGBA32F", F2, 1}}, DP, 8, 8, 1, 0, err))) return false;
  }
  if (!add("envpack", make_compute("envpack", ENV_PACK, {}, {{"sharp", F2}}, {{"atlas", "RGBA16F", F2, 1}}, {}, 8, 8, 1, 0, err))) return false;
  // GI (renderer.py shaders())
  {
    const std::string M = MEDIUM;
    if (!add("medium", make_compute("medium", MEDIUM_BUILD, {C, M}, {{"liqTex", F3}}, {{"medOut", "RGBA16F", F3, 1}}, {}, 4, 4, 4, 0, err))) return false;
    if (!add("trans", make_compute("trans", TRANS_BUILD, {C, L}, {{"medTex", F3}, {"shadowAtlas", F2}}, {{"transOut", "RGBA16F", F3, 1}}, {{"INT", "lightIdx"}}, 4, 4, 4, 0, err))) return false;
    if (!add("inject", make_compute("inject", INJECT, {C, M, L, T}, cat({{"albTex", F3}, {"norTex", F3}, {"emiTex", F3}, {"liqTex", F3}, {"shadowAtlas", F2}}, TR),
                                    {{"directOut", "RGBA16F", F3, 1}, {"radOut", "RGBA16F", F3, 1}}, {}, 4, 4, 4, 0, err))) return false;
    if (!add("mip", make_compute("mip", MIP, {}, {{"srcTex", F3}}, {{"dstImg", "RGBA16F", F3, 1}}, {}, 4, 4, 4, 0, err))) return false;
    if (!add("bounce", make_compute("bounce", BOUNCE, {C, M, S, K}, cat(cat({{"directTex", F3}, {"albTex", F3}, {"norTex", F3}, {"liqTex", F3}, {"emiTex", F3}}, RAD), {{"envTex", F2}}),
                                    {{"radOut", "RGBA16F", F3, 1}}, {}, 4, 4, 4, 0, err))) return false;
    if (!add("fogamb", make_compute("fogamb", FOGAMB, {C, S, K}, cat(cat({{"albTex", F3}}, RAD), {{"envTex", F2}}), {{"ambOut", "RGBA16F", F3, 1}}, {}, 4, 4, 4, 0, err))) return false;
    std::vector<Samp> vs;
    for (const char* n : {"vT0", "vT1", "vT2", "vT3", "vT4", "vT5", "vL0", "vL1"}) vs.push_back({n, U3});
    if (!add("voxres", make_compute("voxres", VOX_RESOLVE, {}, vs, {{"albOut", "RGBA16F", F3, 1}, {"norOut", "RGBA16F", F3, 1}, {"emiOut", "RGBA16F", F3, 1}, {"liqOut", "RGBA16F", F3, 1}},
                                    {}, 4, 4, 4, 0, err))) return false;
    if (!add("liqfill", make_compute("liqfill", LIQ_FILL, {}, {}, {{"liqImg", "RGBA16F", F3, 3}}, {}, 8, 8, 1, 0, err))) return false;
    GLuint vb = vox_program(nullptr, err);
    if (!add("vox_basic", vb)) return false;
  }
  // gölge (raster): iface yok, baseTex yok
  {
    std::string vs = head(0) + decl_push({{"MAT4", "model"}, {"MAT4", "lightVP"}}) + kVsAdapter + rename_main(SHADOW_VS) +
                     "void main(){ va = vec4(0.0); vb = vec4(0.0); vc = vec4(0.0); akObjLoc = vec3(0.0); main_py(); }\n";
    std::string fs = head(0) + decl_push({{"MAT4", "model"}, {"MAT4", "lightVP"}}) + "layout(location = 0) out vec4 out0;\n" + SHADOW_FS;
    GLuint v = compile_stage(GL_VERTEX_SHADER, vs, "shadow_vs", err), f = v ? compile_stage(GL_FRAGMENT_SHADER, fs, "shadow_fs", err) : 0;
    if (!f || !add("shadow", link({v, f}, "shadow", err))) return false;
  }
  // önizleme malzemeli G-tamponu
  {
    std::vector<Push> gp = {{"MAT4", "model"}, {"VEC4", "mBase"}, {"VEC4", "mPar"}, {"VEC4", "mEmit"}, {"FLOAT", "mode"}};
    std::string vs = head(0) + decl_push(gp) + kVsAdapter + iface("out") + rename_main(GBUF_VS) +
                     "void main(){ va = vec4(mBase.rgb, mPar.x); vb = vec4(mEmit.rgb, mPar.y); vc = vec4(akSpec, akRand(), 0.0, 0.0);"
                     " akObjLoc = instModel()[3].xyz; main_py(); }\n";
    std::string fs = head(0) + decl_push(gp) + "layout(binding = 0) uniform sampler2D baseTex;\nlayout(binding = 1) uniform sampler2D emitTex;\n" + iface("in") +
                     "layout(location = 0) out vec4 out0;\nlayout(location = 1) out vec4 out1;\nlayout(location = 2) out vec4 out2;\nlayout(location = 3) out vec4 out3;\n" + GBUF_FS;
    GLuint v = compile_stage(GL_VERTEX_SHADER, vs, "gbuf_vs", err), f = v ? compile_stage(GL_FRAGMENT_SHADER, fs, "gbuf_fs", err) : 0;
    if (!f || !add("gbuf", link({v, f}, "gbuf", err))) return false;
  }
  { GLuint hp = hair_program(nullptr, err); if (!add("hgbuf", hp)) return false; }
  {
    std::vector<Push> hp = hair_push(true);
    std::string vs = head(0) + decl_push(hp) + kHairSamp + kHairIn + HAIR_VS_SHADOW;
    std::string fs = head(0) + decl_push(hp) + "layout(location = 0) out vec4 out0;\n" + SHADOW_FS;
    GLuint v = compile_stage(GL_VERTEX_SHADER, vs, "hshadow_vs", err), f = v ? compile_stage(GL_FRAGMENT_SHADER, fs, "hshadow_fs", err) : 0;
    if (!f || !add("hshadow", link({v, f}, "hshadow", err))) return false;
  }
  glGenVertexArrays(1, &I.vao_empty);
  float one[4] = {1, 1, 1, 1}, zero[4] = {0, 0, 0, 0};
  I.white2 = Impl::tex2d(1, 1, GL_RGBA16F, false);
  glBindTexture(GL_TEXTURE_2D, I.white2); glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, 1, 1, GL_RGBA, GL_FLOAT, one);
  I.black3 = Impl::tex3d(1, 1, 1, GL_RGBA16F, true, zero);
  I.white3 = Impl::tex3d(1, 1, 1, GL_RGBA16F, true, one);
  glGenBuffers(1, &I.ssbo_inst); glGenBuffers(1, &I.ssbo_ids);
  return true;
}

namespace {
// düğüm malzemesinin G-tamponu programı (renderer.py material_shader): GLOBALS + LIB + CLEMIT + src + SURFACE_FS
// saç G-tamponu programı: HAIR_VS_GBUF + (HAIR_BASIC_FS | GLOBALS + LIB + CLEMIT + src + HAIR_SURFACE_FS)
GLuint hair_program(const Material* m, std::string* err) {
  int np = 0, nt = 0;
  if (m) { np = std::max(8, int((m->glsl_params.size() / 4 + 7) / 8 * 8)); nt = int(m->glsl_tex.size()); }
  std::vector<Push> hp = hair_push(false);
  std::string vs = head(np) + decl_push(hp) + kHairSamp + kHairIn + iface("out") + HAIR_VS_GBUF;
  std::string samp = "layout(binding = 0) uniform sampler2D baseTex;\n";
  for (int k = 0; k < nt; ++k) samp += "layout(binding = " + std::to_string(1 + k) + ") uniform sampler2D mtex" + std::to_string(k) + ";\n";
  std::string fs = head(np) + decl_push(hp) + samp + kHairSamp + iface("in") +
                   "layout(location = 0) out vec4 out0;\nlayout(location = 1) out vec4 out1;\nlayout(location = 2) out vec4 out2;\nlayout(location = 3) out vec4 out3;\n";
  if (m) fs += std::string(NG_GLOBALS) + NG_LIB + NG_CLEMIT + m->glsl + NG_HAIR_SURFACE_FS;
  else fs += HAIR_BASIC_FS;
  GLuint v = compile_stage(GL_VERTEX_SHADER, vs, "hair_vs", err), f = v ? compile_stage(GL_FRAGMENT_SHADER, fs, m ? "hmat" : "hgbuf", err) : 0;
  return f ? link({v, f}, "hair", err) : 0;
}
GLuint material_program(const Material& m, std::string* err) {
  int np = int((m.glsl_params.size() / 4 + 7) / 8 * 8);
  if (np < 8) np = 8;
  int nt = int(m.glsl_tex.size());
  std::vector<Push> gp = {{"MAT4", "model"}, {"VEC4", "mBase"}, {"VEC4", "mPar"}, {"VEC4", "mEmit"}, {"FLOAT", "mode"}};
  std::string vs = head(np) + decl_push(gp) + kVsAdapter + iface("out") + rename_main(GBUF_VS) +
                   "void main(){ va = vec4((pos - akGenMin) * akGenInv + akGenOff, 0.0); vb = akAttrA; vc = vec4(akSpec, akRand(), akAttrB);"
                   " akObjLoc = instModel()[3].xyz; main_py(); }\n";
  std::string samp = "layout(binding = 0) uniform sampler2D baseTex;\n";
  for (int k = 0; k < nt; ++k) samp += "layout(binding = " + std::to_string(1 + k) + ") uniform sampler2D mtex" + std::to_string(k) + ";\n";
  std::string surf = NG_SURFACE_FS;
  // G_objloc: Python'da model[3].xyz (nesne başına çizim); örnekli çizimde örneğin konumu
  size_t q = surf.find("G_objloc = model[3].xyz;");
  if (q != std::string::npos) surf.replace(q, std::strlen("G_objloc = model[3].xyz;"), "G_objloc = akObjLoc;");
  std::string fs = head(np) + decl_push(gp) + samp + iface("in") + "flat in vec3 akObjLoc;\n" +
                   "layout(location = 0) out vec4 out0;\nlayout(location = 1) out vec4 out1;\nlayout(location = 2) out vec4 out2;\nlayout(location = 3) out vec4 out3;\n" +
                   NG_GLOBALS + NG_LIB + NG_CLEMIT + m.glsl + surf;
  GLuint v = compile_stage(GL_VERTEX_SHADER, vs, "mat_vs", err), f = v ? compile_stage(GL_FRAGMENT_SHADER, fs, "mat_" + m.name.substr(m.name.rfind('/') + 1), err) : 0;
  return f ? link({v, f}, "mat", err) : 0;
}

M4 py_look_at(const V3& eye, V3 fwd, V3 up) {   // renderer.py look_at(eye, fwd, up)
  fwd = normalize(fwd);
  if (std::fabs(dot(fwd, normalize(up))) > 0.999f) up = std::fabs(fwd.x) < 0.9f ? V3(1, 0, 0) : V3(0, 1, 0);
  V3 r = normalize(cross(fwd, up)), u = cross(r, fwd);
  M4 R = M4::identity();
  R.at(0, 0) = r.x; R.at(0, 1) = r.y; R.at(0, 2) = r.z;
  R.at(1, 0) = u.x; R.at(1, 1) = u.y; R.at(1, 2) = u.z;
  R.at(2, 0) = -fwd.x; R.at(2, 1) = -fwd.y; R.at(2, 2) = -fwd.z;
  M4 Tm = M4::identity(); Tm.at(0, 3) = -eye.x; Tm.at(1, 3) = -eye.y; Tm.at(2, 3) = -eye.z;
  return R * Tm;
}
M4 py_persp(float fov, float n, float f, float aspect = 1.0f) {
  float c = 1.0f / std::tan(fov * 0.5f);
  M4 m; std::memset(m.m, 0, sizeof m.m);
  m.at(0, 0) = c / aspect; m.at(1, 1) = c; m.at(2, 2) = (f + n) / (n - f); m.at(2, 3) = 2 * f * n / (n - f); m.at(3, 2) = -1;
  return m;
}
M4 py_ortho(float half, float n, float f) {
  M4 m = M4::identity();
  m.at(0, 0) = 1 / half; m.at(1, 1) = 1 / half; m.at(2, 2) = -2 / (f - n); m.at(2, 3) = -(f + n) / (f - n);
  return m;
}
double halton(int i, int b) { double f = 1, r = 0; while (i > 0) { f /= b; r += f * (i % b); i /= b; } return r; }

struct PyLight { int type = 2; V3 pos, dir; V3 col; float radius = 0, cos_outer = -1, blend = 0, spec = 1, diff = 1, power = 0; bool shadow = true; int stile = -1, fslot = -1; V3 ax, ay; };

// renderer.py frustum_mask / make_plan için kırpma düzlemleri
struct Planes { float p[6][4]; };
Planes planes_of(const M4& VP) {
  Planes P;
  for (int k = 0; k < 6; ++k) {
    int row = k / 2; float s = (k & 1) ? -1.f : 1.f;
    for (int c = 0; c < 4; ++c) P.p[k][c] = VP.at(3, c) + s * VP.at(row, c);
    float n = std::sqrt(P.p[k][0] * P.p[k][0] + P.p[k][1] * P.p[k][1] + P.p[k][2] * P.p[k][2]);
    for (int c = 0; c < 4; ++c) P.p[k][c] /= std::max(n, 1e-12f);
  }
  return P;
}
bool sphere_in(const Planes& P, const V3& c, float r) {
  for (int k = 0; k < 6; ++k) if (P.p[k][0] * c.x + P.p[k][1] * c.y + P.p[k][2] * c.z + P.p[k][3] < -r) return false;
  return true;
}
}  // namespace

bool Renderer::render(Scene& sc, const RenderSettings& s, std::vector<uint8_t>& rgba8, std::string* err) {
  Impl& I = *d_;
  if (!I.ctx && !init(err, s.verbose)) return false;
  gl::bind();
  struct Unbind { ~Unbind() { gl::unbind(); } } ub_;
  stats_ = RenderStats();
  const double t0 = now_s();
  const int W = s.width, H = s.height;
  const int samples = s.superfast ? 1 : std::max(1, s.iterations);
  const int dbg = s.debug_view;   // 1 albedo, 2 normal, 3 doğrudan ışık, 4 dolaylı ışık, 5 AO
  const bool denoise = s.denoiser == RenderSettings::Denoiser::Native;
  I.alloc_screen(W, H);
  I.tex_cap = s.low_vram ? 1024 : 0;
  Ubo& u = I.ubo;

  // ---------------------------------------------- kamera (Blender kamerası: -Z'ye bakar, Z-yukarı dünya)
  Camera cam = sc.camera;
  const float aspect = float(W) / float(H);
  if (cam.aperture_h > 0 && !cam.ortho && aspect >= 1.0f) {   // yatay sensör sığdırma
    float focal = cam.aperture_v / (2 * std::tan(cam.fov_y * 0.5f));
    cam.fov_y = 2 * std::atan(cam.aperture_h / aspect / (2 * focal));
  }
  const M4 view = inverse(cam.xform);
  const V3 cam_pos = cam.xform.translation();
  const V3 cam_fwd = normalize(cam.xform.dir(V3(0, 0, -1)));
  const float n_ = std::max(cam.near_, 1e-4f), f_ = std::max(cam.far_, n_ * 2);
  const M4 proj = cam.ortho ? ortho(-cam.ortho_h * aspect * 0.5f, cam.ortho_h * aspect * 0.5f, -cam.ortho_h * 0.5f, cam.ortho_h * 0.5f, n_, f_)
                            : perspective(cam.fov_y, aspect, n_, f_);
  const float focal_px = std::fabs(proj.at(1, 1)) * H * 0.5f;

  // ---------------------------------------------- örnekler: dünya kutuları (Python snap.boxes / inst_info)
  const size_t NI = sc.instances.size();
  std::vector<V3> ic(NI); std::vector<float> ir(NI);
  V3 bmin(1e30f, 1e30f, 1e30f), bmax(-1e30f, -1e30f, -1e30f);
  for (size_t i = 0; i < NI; ++i) {
    const Instance& in = sc.instances[i];
    if (in.mesh < 0 || size_t(in.mesh) >= sc.meshes.size()) { ir[i] = -1; continue; }
    const Mesh& m = sc.meshes[size_t(in.mesh)];
    V3 c = (m.bmin + m.bmax) * 0.5f;
    float r = length(m.bmax - m.bmin) * 0.5f;
    float scl = 0;
    for (int k = 0; k < 3; ++k) scl = std::max(scl, length(V3(in.xform.at(0, k), in.xform.at(1, k), in.xform.at(2, k))));
    ic[i] = in.xform.point(c); ir[i] = r * scl;
    for (int k = 0; k < 8; ++k) {
      V3 q = in.xform.point(V3((k & 1) ? m.bmax.x : m.bmin.x, (k & 2) ? m.bmax.y : m.bmin.y, (k & 4) ? m.bmax.z : m.bmin.z));
      bmin = vmin(bmin, q); bmax = vmax(bmax, q);
    }
  }
  if (bmin.x > bmax.x) { bmin = V3(-1, -1, -1); bmax = V3(1, 1, 1); }
  // sis kutuları sahne sınırına girer (renderer.py: hacim köşeleri)
  for (auto& v : sc.volumes) for (int k = 0; k < 8; ++k) {
    V3 q = v.xform.point(V3((k & 1) ? 1.f : -1.f, (k & 2) ? 1.f : -1.f, (k & 4) ? 1.f : -1.f));
    bmin = vmin(bmin, q); bmax = vmax(bmax, q);
  }
  // Python sahne sınırına yayıcı mesh'ler de girer (burada ışığa çevrildiler: konum ± yarıçap)
  for (auto& L : sc.lights) {
    if (L.type != Light::Sphere) continue;
    float scl = (length(L.xform.dir(V3(1, 0, 0))) + length(L.xform.dir(V3(0, 1, 0)))) * 0.5f, r = L.radius * scl;
    if (r <= 1.0f) continue;
    V3 c = L.xform.translation();
    bmin = vmin(bmin, c - V3(r, r, r)); bmax = vmax(bmax, c + V3(r, r, r));
  }

  // ---------------------------------------------- çizim listesi: (mesh, malzeme) grupları + örnek matrisleri
  std::vector<float> inst_m(NI * 16);
  for (size_t i = 0; i < NI; ++i) std::memcpy(&inst_m[i * 16], sc.instances[i].xform.m, 64);
  glBindBuffer(GL_SHADER_STORAGE_BUFFER, I.ssbo_inst);
  glBufferData(GL_SHADER_STORAGE_BUFFER, GLsizeiptr(std::max<size_t>(inst_m.size() * 4, 64)), inst_m.data(), GL_STATIC_DRAW);
  struct Draw { int mesh, mat, base, count, lv = 0; };
  // örnek grupları: birden çok kopyası olan mesh'ler (Python snap.inst); LOD yalnızca bunlara uygulanır
  std::vector<int> mesh_uses(sc.meshes.size(), 0);
  for (auto& in : sc.instances) if (in.mesh >= 0 && size_t(in.mesh) < mesh_uses.size()) ++mesh_uses[size_t(in.mesh)];
  const bool no_lod = false;
  const float lod_scale = 1.0f;
  std::vector<uint32_t> ids;
  // plan: kırpma (VP) + ekran boyutu sınırı (min_px); LOD 1. aşamada yok
  // renderer.py make_plan: frustum + ekran çapına göre LOD (LOD_PX 256/64/16), min_lv ile sınırlanır; tekil nesneler tam çizilir
  auto make_plan = [&](const M4* VP, float min_px, bool shadow_pass, std::vector<Draw>& out, const V3& lcam, float lfocal, int min_lv) {
    out.clear();
    std::map<std::tuple<int, int, int>, std::vector<uint32_t>> buck;
    Planes P; if (VP) P = planes_of(*VP);
    for (size_t i = 0; i < NI; ++i) {
      if (ir[i] < 0) continue;
      const Instance& in = sc.instances[i];
      if (shadow_pass ? !in.shadow : !in.camera) continue;
      if (VP && !sphere_in(P, ic[i], ir[i])) continue;
      const bool grp = in.mesh >= 0 && size_t(in.mesh) < mesh_uses.size() && mesh_uses[size_t(in.mesh)] > 1;
      float dist = std::max(length(ic[i] - lcam), 1e-3f);
      float px = 2.0f * ir[i] * lfocal / dist;
      if (grp && min_px > 0 && px < min_px) continue;
      int lv = 0;
      if (grp && !no_lod) {
        // kamera geçişinde eşikler lod_scale ile ölçeklenir (Python 1: karo sınırında LOD geçişi dikdörtgen olarak görünüyordu)
        const float sc_ = (!shadow_pass && min_lv == 0) ? lod_scale : 1.0f;
        lv = px * sc_ > 256.f ? 0 : px * sc_ > 64.f ? 1 : px * sc_ > 16.f ? 2 : 3; lv = std::max(lv, min_lv);
      }
      buck[{in.mesh, in.material, lv}].push_back(uint32_t(i));
    }
    for (auto& kv : buck) { Draw d{std::get<0>(kv.first), std::get<1>(kv.first), int(ids.size()), int(kv.second.size()), std::get<2>(kv.first)}; out.push_back(d); ids.insert(ids.end(), kv.second.begin(), kv.second.end()); }
  };
  auto upload_ids = [&]() {
    glBindBuffer(GL_SHADER_STORAGE_BUFFER, I.ssbo_ids);
    glBufferData(GL_SHADER_STORAGE_BUFFER, GLsizeiptr(std::max<size_t>(ids.size() * 4, 16)), ids.data(), GL_DYNAMIC_DRAW);
    glBindBufferBase(GL_SHADER_STORAGE_BUFFER, 0, I.ssbo_inst);
    glBindBufferBase(GL_SHADER_STORAGE_BUFFER, 1, I.ssbo_ids);
  };
  static const Material def_mat;
  auto matr = [&](int i) -> const Material& { return i >= 0 && size_t(i) < sc.materials.size() ? sc.materials[size_t(i)] : def_mat; };
  auto draw_one = [&](GLuint p, const Draw& d) {
    Impl::GMesh* gm = d.lv > 0 ? I.lod(sc, d.mesh, d.lv) : I.mesh(sc, d.mesh);
    if (!gm) return;
    const Mesh& me = sc.meshes[size_t(d.mesh)];
    V3 ext = me.bmax - me.bmin;
    glUniform3f(Impl::U(p, "akGenMin"), me.bmin.x, me.bmin.y, me.bmin.z);
    glUniform3f(Impl::U(p, "akGenInv"), ext.x > 1e-9f ? 1 / ext.x : 0, ext.y > 1e-9f ? 1 / ext.y : 0, ext.z > 1e-9f ? 1 / ext.z : 0);
    glUniform3f(Impl::U(p, "akGenOff"), ext.x > 1e-9f ? 0.0f : 0.5f, ext.y > 1e-9f ? 0.0f : 0.5f, ext.z > 1e-9f ? 0.0f : 0.5f);
    Impl::ui(p, "akBase", d.base);
    glBindVertexArray(gm->vao);
    glDrawElementsInstanced(GL_TRIANGLES, GLsizei(gm->nidx), GL_UNSIGNED_INT, nullptr, d.count);
    ++stats_.draws;
  };

  // ---------------------------------------------- odak (renderer.py scene_focus): ekran ortası ve çevresindeki 7 noktanın derinlik medyanı
  V3 focus_pt = cam_pos + cam_fwd * 14.0f;
  bool have_focus = false;
  {
    glBindFramebuffer(GL_FRAMEBUFFER, I.g.fb);
    glViewport(0, 0, W, H);
    glClearDepthf(1.0f); glClear(GL_DEPTH_BUFFER_BIT);
    glEnable(GL_DEPTH_TEST); glDepthFunc(GL_LEQUAL); glDepthMask(GL_TRUE); glDisable(GL_CULL_FACE);
    GLuint sp = I.prog("shadow");
    glUseProgram(sp);
    const M4 VPf = proj * view;
    Impl::um(sp, "lightVP", VPf);
    std::vector<Draw> fd;
    ids.clear();
    make_plan(&VPf, 2.0f, false, fd, cam_pos, focal_px, 0);
    upload_ids();
    for (auto& d : fd) { const Instance& in0 = sc.instances[ids[size_t(d.base)]]; if (!in0.shadow || matr(d.mat).kind != 0) continue; draw_one(sp, d); }
    glBindVertexArray(0);
    glFinish();
    const M4 inv = inverse(VPf);
    const float uv[7][2] = {{0, 0}, {-0.35f, 0}, {0.35f, 0}, {0, -0.35f}, {0, 0.35f}, {-0.25f, -0.25f}, {0.25f, -0.25f}};
    std::vector<float> dists;
    for (auto& q : uv) {
      int px = std::min(W - 1, int((0.5f + 0.5f * q[0]) * W)), py = std::min(H - 1, int((0.5f + 0.5f * q[1]) * H));
      float dz = 1.0f;
      glReadPixels(px, py, 1, 1, GL_DEPTH_COMPONENT, GL_FLOAT, &dz);
      if (dz >= 1.0f) continue;
      float nx = (px + 0.5f) / W * 2 - 1, ny = (py + 0.5f) / H * 2 - 1, nz = dz * 2 - 1;
      float v4[4] = {nx, ny, nz, 1}, w4[4] = {0, 0, 0, 0};
      for (int r = 0; r < 4; ++r) for (int c = 0; c < 4; ++c) w4[r] += inv.at(r, c) * v4[c];
      if (std::fabs(w4[3]) < 1e-12f) continue;
      V3 wp(w4[0] / w4[3], w4[1] / w4[3], w4[2] / w4[3]);
      dists.push_back(length(wp - cam_pos));
    }
    glDisable(GL_DEPTH_TEST);
    if (!dists.empty()) {
      std::sort(dists.begin(), dists.end());
      size_t n = dists.size();
      float med = n % 2 ? dists[n / 2] : 0.5f * (dists[n / 2 - 1] + dists[n / 2]);
      focus_pt = cam_pos + cam_fwd * med;
      have_focus = true;
    }
    if (s.verbose) std::fprintf(stderr, "AKIŞ-py odak: %s (%.2f %.2f %.2f)\n", have_focus ? "derinlik" : "varsayılan", focus_pt.x, focus_pt.y, focus_pt.z);
  }

  // ---------------------------------------------- ızgara yerleşimi (renderer.py prepare): menzil 40, çözünürlük 128
  {
    const double rng = 40.0;
    const int N = s.gi_res > 0 ? s.gi_res : (s.low_vram ? 64 : 128);
    // odak: scene_focus yerine kameranın baktığı mesafe (ön çizim derinliğinin medyanı) — 1. aşamada kamera + ileri*menzil*0.35
    V3 f = have_focus ? focus_pt : cam_pos + cam_fwd * float(rng * 0.35);
    double q = rng / 8.0;
    double fp[3] = {std::round(f.x / q) * q, std::round(f.y / q) * q, std::round(f.z / q) * q};
    double lo[3] = {bmin.x, bmin.y, bmin.z}, hi[3] = {bmax.x, bmax.y, bmax.z};
    double b0[3] = {bmin.x, bmin.y, bmin.z}, b1[3] = {bmax.x, bmax.y, bmax.z};
    for (int ax = 0; ax < 3; ++ax)
      if (b1[ax] - b0[ax] > rng) { double l0 = std::min(std::max(fp[ax] - rng * 0.5, b0[ax]), b1[ax] - rng); lo[ax] = l0; hi[ax] = l0 + rng; }
    double ext[3], emax = 0;
    for (int ax = 0; ax < 3; ++ax) { ext[ax] = std::max(hi[ax] - lo[ax], 1e-2); emax = std::max(emax, ext[ax]); }
    double pad = emax * 0.04;
    emax = 0;
    for (int ax = 0; ax < 3; ++ax) { lo[ax] -= pad; hi[ax] += pad; ext[ax] = hi[ax] - lo[ax]; emax = std::max(emax, ext[ax]); }
    double vs = emax / N;
    for (int ax = 0; ax < 3; ++ax) I.g_dims[ax] = int(std::max(16.0, std::ceil(ext[ax] / vs / 16.0) * 16.0));
    I.g_vs = float(vs);
    I.g_origin = V3(float((lo[0] + hi[0]) * 0.5 - I.g_dims[0] * vs * 0.5), float((lo[1] + hi[1]) * 0.5 - I.g_dims[1] * vs * 0.5), float((lo[2] + hi[2]) * 0.5 - I.g_dims[2] * vs * 0.5));
  }
  if (s.verbose) std::fprintf(stderr, "AKIŞ-py ızgara: köken (%.3f %.3f %.3f) voksel %.4f boyut %d %d %d\n", I.g_origin.x, I.g_origin.y, I.g_origin.z, I.g_vs, I.g_dims[0], I.g_dims[1], I.g_dims[2]);
  const V3 gmin = I.g_origin, gmax = I.g_origin + V3(float(I.g_dims[0]), float(I.g_dims[1]), float(I.g_dims[2])) * I.g_vs;
  const V3 gctr = (gmin + gmax) * 0.5f;
  const float grad = length(gmax - gmin) * 0.5f;

  // ---------------------------------------------- ışıklar (renderer.py setup_lights)
  std::vector<PyLight> lights;
  for (auto& L : sc.lights) {
    PyLight p;
    p.pos = L.xform.translation();
    p.dir = normalize(L.xform.dir(V3(0, 0, -1)));
    float scl = (length(L.xform.dir(V3(1, 0, 0))) + length(L.xform.dir(V3(0, 1, 0)))) * 0.5f;
    if (L.type == Light::Distant) {
      p.type = 2; p.col = L.color * L.intensity; p.radius = std::tan(L.angle * kPI / 180.0f * 0.5f);
      p.power = std::max(p.col.x, std::max(p.col.y, p.col.z)) * 30.0f;
    } else if (L.type == Light::Sphere || L.type == Light::Disk) {
      float r = L.radius * scl;
      p.type = L.cone < 179.f ? 1 : 0;
      p.col = L.color * (L.intensity * kPI * r * r);   // nokta eşdeğeri I = L * pi r^2 (Blender: güç / 4 pi)
      p.radius = r;
      if (p.type == 1) { p.cos_outer = std::cos(L.cone * kPI / 180.f); p.blend = (1 - p.cos_outer) * L.softness; }
      p.power = std::max(p.col.x, std::max(p.col.y, p.col.z));
    } else {
      float w = L.width * length(L.xform.dir(V3(1, 0, 0))), h = L.height * length(L.xform.dir(V3(0, 1, 0)));
      p.type = 3; p.col = L.color * (L.intensity * w * h); p.radius = 0.5f * std::sqrt(w * h);
      p.ax = normalize(L.xform.dir(V3(1, 0, 0))) * (w * 0.5f); p.ay = normalize(L.xform.dir(V3(0, 1, 0))) * (h * 0.5f);
      p.power = std::max(p.col.x, std::max(p.col.y, p.col.z));
    }
    p.shadow = L.shadow;
    p.spec = L.specular; p.diff = L.diffuse;
    // kameraya görünmez yayıcı mesh'ten türetilen ışık (dışa aktarıcı gölgesini kapatıyordu): Python'da gölgelidir
    if ((L.type == Light::Sphere) && p.radius > 1.0f) p.shadow = true;
    lights.push_back(p);
  }
  std::stable_sort(lights.begin(), lights.end(), [](const PyLight& a, const PyLight& b) { return a.power > b.power; });
  if (s.verbose) for (auto& l : lights) std::fprintf(stderr, "AKIŞ-py ışık tip %d konum (%.2f %.2f %.2f) yön (%.2f %.2f %.2f) renk (%.3f %.3f %.3f) yarıçap %.3f gölge %d güç %.2f\n",
      l.type, l.pos.x, l.pos.y, l.pos.z, l.dir.x, l.dir.y, l.dir.z, l.col.x, l.col.y, l.col.z, l.radius, int(l.shadow), l.power);
  if (lights.size() > 16) lights.resize(16);
  int tiles = 0;
  for (auto& l : lights) {
    if (!l.shadow) continue;
    int n = l.type == 0 ? 6 : l.type == 2 ? 2 : 1;
    if (tiles + n <= MAX_SHADOW) { l.stile = tiles; tiles += n; }
  }
  const int sres = s.shadow_res ? s.shadow_res : (s.low_vram ? 1024 : 2048);
  int gg = std::max(1, int(std::ceil(std::sqrt(double(std::max(tiles, 1))))));
  int atlas = gg <= 2 ? sres : std::min(8192, sres * gg / 2);
  atlas = std::min(atlas, 8192);
  I.tile_grid = gg;
  if (I.atlas_res != atlas) {
    Impl::del(I.atlas); Impl::del(I.atlas_depth); if (I.atlas_fb) glDeleteFramebuffers(1, &I.atlas_fb);
    I.atlas = Impl::tex2d(atlas, atlas, GL_R32F, false);
    I.atlas_depth = Impl::tex2d(atlas, atlas, GL_DEPTH_COMPONENT32F, false);
    glGenFramebuffers(1, &I.atlas_fb); glBindFramebuffer(GL_FRAMEBUFFER, I.atlas_fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, I.atlas, 0);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_TEXTURE_2D, I.atlas_depth, 0);
    I.atlas_res = atlas;
  }
  struct SMat { int tile; M4 VP; float ortho, rng, upu, lsz; };
  std::vector<SMat> smats;
  const float far_default = std::max(grad * 3.0f, 20.0f);
  const V3 cube_d[6] = {V3(1, 0, 0), V3(-1, 0, 0), V3(0, 1, 0), V3(0, -1, 0), V3(0, 0, 1), V3(0, 0, -1)};
  const V3 cube_u[6] = {V3(0, 0, 1), V3(0, 0, 1), V3(0, 0, 1), V3(0, 0, 1), V3(0, 1, 0), V3(0, 1, 0)};
  for (auto& l : lights) {
    if (l.stile < 0) continue;
    if (l.type == 0) {
      for (int k = 0; k < 6; ++k) smats.push_back({l.stile + k, py_persp(90.0f * kPI / 180.f, 0.02f, far_default) * py_look_at(l.pos, cube_d[k], cube_u[k]), 0.0f, far_default, 0.5f, l.radius});
    } else if (l.type == 1 || l.type == 3) {
      float spot = l.type == 1 ? 2.0f * std::acos(std::max(std::min(l.cos_outer, 1.0f), -1.0f)) : 150.0f * kPI / 180.f;
      float fov = std::min(spot + 0.05f, 170.0f * kPI / 180.f);
      smats.push_back({l.stile, py_persp(fov, 0.02f, far_default) * py_look_at(l.pos, l.dir, V3(0, 0, 1)), 0.0f, far_default, 0.5f / std::tan(fov * 0.5f), l.radius});
    } else {
      for (int k = 0; k < 2; ++k) {
        float rr = k == 0 ? grad : grad * 5.0f;
        V3 eye = gctr - l.dir * (rr * 2.0f);
        smats.push_back({l.stile + k, py_ortho(rr, 0.0f, rr * 4.0f) * py_look_at(eye, l.dir, V3(0, 0, 1)), 1.0f, rr * 4.0f, 1.0f / (2.0f * rr), l.radius});
      }
      l.blend = 2.0f;
    }
  }

  // ---------------------------------------------- saç (renderer.py prepare_hair / draw_hair)
  V3 hlight_d(0, 0, 1); float hlight_w = -1.0f;
  {
    float best = -1;
    for (auto& l : lights) {
      if (l.power <= 0) continue;
      bool virt = l.type == 0 && l.radius > 1.0f;   // yayıcı mesh'ten türetilen sanal ışık (Python 'virtual') dahil edilmez
      if (virt) continue;
      float pw = std::max(l.col.x, std::max(l.col.y, l.col.z)) * (l.type == 2 ? 100.0f : 1.0f);
      if (pw > best) { best = pw; if (l.type == 2) { hlight_d = l.dir * -1.0f; hlight_w = 0.0f; } else { hlight_d = l.pos; hlight_w = 1.0f; } }
    }
  }
  std::map<int, GLuint> hairprog;   // saç malzemesi -> program
  std::map<int, GLuint> hairubo;
  auto draw_hair = [&](const M4& VP, const V3& eye, float eye_w, float focal, bool shadow, GLuint shadow_prog) {
    if (sc.curves.empty()) return 0;
    Planes Pl = planes_of(VP);
    int drawn = 0;
    for (size_t ci = 0; ci < sc.curves.size(); ++ci) {
      const Curves* cvp = I.hair_curve(sc, int(ci));
      if (!cvp || (shadow && !cvp->shadow)) continue;
      const Curves& cv = *cvp;
      Impl::GHair* gh = I.hair(sc, int(ci));
      if (!gh) continue;
      const float* u_ = cv.hu.data();
      const int mode = int(u_[3] + 0.5f), count = std::max(1, int(u_[16 * 4 + 2] + 0.5f));
      // kutu: kılavuz noktaları + pay (hair.collect 'box')
      float pad = (mode == 1 ? u_[2 * 4 + 0] : 0.0f);
      pad = std::max({pad, u_[4 * 4 + 1], u_[3 * 4 + 0], u_[3 * 4 + 2]}) + 1e-3f;
      V3 lo = gh->lo - V3(pad, pad, pad), hi = gh->hi + V3(pad, pad, pad);
      V3 c = (lo + hi) * 0.5f;
      if (!sphere_in(Pl, c, length(hi - lo) * 0.5f)) continue;
      // hair.lod: kök kalınlığı < 1 px ise tel sayısı azalır, kalanlar aynı oranda kalınlaşır
      float dist = std::max(length(c - cam_pos) - 0.5f * length(hi - lo), 0.05f);
      float px = std::max(u_[1 * 4 + 0], 1e-6f) * focal_px / dist;
      float keep = std::min(1.0f, std::max(px, 0.0f));
      keep = std::max(keep, std::min(1.0f, 2000.0f / float(count)));
      int n = std::max(1, int(std::ceil(count * keep)));
      float mult = float(count) / float(n);
      if (!shadow) { n = std::min(count, int(std::ceil(n / 0.8f))); mult = float(count) / float(std::max(n, 1)); }
      else n = std::max(1, int(n * 0.35f));
      const Material& m = matr(cv.material);
      GLuint p = shadow_prog;
      if (!shadow) {
        auto it = hairprog.find(cv.material);
        if (it == hairprog.end()) {
          GLuint hp = 0;
          if (!m.glsl.empty()) {
            std::string key = "hmat_" + std::to_string(std::hash<std::string>()(m.glsl)) + "_" + std::to_string(m.glsl_params.size()) + "_" + std::to_string(m.glsl_tex.size());
            hp = I.prog(key);
            if (!hp) { std::string e2; hp = hair_program(&m, &e2); if (!hp) std::fprintf(stderr, "AKIŞ-py: saç malzemesi derlenemedi (%s)\n%.300s\n", m.name.c_str(), e2.c_str()); I.progs[key] = hp ? hp : I.prog("hgbuf"); hp = I.progs[key]; }
          } else hp = I.prog("hgbuf");
          it = hairprog.emplace(cv.material, hp).first;
        }
        p = it->second;
      }
      glUseProgram(p);
      float o0 = float(0), o1 = float(gh->n * gh->K), o2 = float(gh->n * gh->K + gh->n * 4);
      Impl::u4(p, "hA", u_[0], u_[1], u_[2], u_[3]);
      Impl::u4(p, "hC", u_[4], u_[5], u_[6], mult);
      Impl::u4(p, "hD", u_[8], u_[9], u_[10], u_[11]);
      Impl::u4(p, "hH", u_[20], u_[21], u_[22], u_[23]);
      Impl::u4(p, "hI", u_[24], u_[25], u_[26], u_[27]);
      Impl::u4(p, "hE", u_[12], u_[13], u_[14], u_[15]);
      Impl::u4(p, "hF", u_[16], u_[17], u_[18], 1.0f / std::max(focal, 1.0f));
      Impl::u4(p, "hG", eye.x, eye.y, eye.z, eye_w);
      Impl::u4(p, "hK", u_[28], u_[29], u_[30], u_[31]);
      Impl::u4(p, "hL", u_[32], u_[33], u_[34], u_[35]);
      Impl::u4(p, "hM", u_[36], u_[37], u_[38], u_[39]);
      Impl::u4(p, "hN", u_[40], u_[41], u_[42], 0.0f);
      Impl::u4(p, "hP", u_[44], u_[45], u_[46], u_[47]);
      Impl::u4(p, "hS0a", u_[48], u_[49], u_[50], u_[51]);
      Impl::u4(p, "hS0b", u_[52], u_[53], u_[54], u_[55]);
      Impl::u4(p, "hS1a", u_[56], u_[57], u_[58], u_[59]);
      Impl::u4(p, "hS1b", u_[60], u_[61], u_[62], u_[63]);
      Impl::u4(p, "hO", shadow ? 1.0f : 0.8f, 0, 0, 0);
      Impl::u4(p, "hQ", float(gh->off_surf), float(gh->T), float(gh->off_attr), 0);
      M4 gm; for (int r = 0; r < 4; ++r) for (int cc = 0; cc < 4; ++cc) gm.at(r, cc) = cv.hgenm[r * 4 + cc];
      Impl::um(p, "hGM", gm);
      Impl::u4(p, "hJ", hlight_d.x, hlight_d.y, hlight_d.z, hlight_w);
      Impl::um(p, "model", M4::identity());
      if (shadow) Impl::um(p, "lightVP", VP);
      else {
        Impl::uf(p, "mode", 0.0f);
        Impl::u4(p, "mBase", m.base[0], m.base[1], m.base[2], m.base[3]);
        Impl::u4(p, "mPar", m.rough, m.metal, 0.0f, m.ior);
        Impl::u4(p, "mEmit", m.emit[0], m.emit[1], m.emit[2], 0.0f);
        if (!m.glsl.empty() && p != I.prog("hgbuf")) {
          GLuint& b = hairubo[cv.material];
          if (!b) {
            int np = std::max(8, int((m.glsl_params.size() / 4 + 7) / 8 * 8));
            std::vector<float> pp(size_t(np) * 4, 0.0f);
            std::memcpy(pp.data(), m.glsl_params.data(), std::min(pp.size(), m.glsl_params.size()) * 4);
            glGenBuffers(1, &b); glBindBuffer(GL_UNIFORM_BUFFER, b); glBufferData(GL_UNIFORM_BUFFER, GLsizeiptr(pp.size() * 4), pp.data(), GL_STATIC_DRAW);
          }
          glBindBufferBase(GL_UNIFORM_BUFFER, 1, b);
          for (size_t k = 0; k < m.glsl_tex.size(); ++k) I.bind_sampler(1 + int(k), m.glsl_tex[k] >= 0 ? I.texture(sc, m.glsl_tex[k]) : I.white2);
        }
        I.bind_sampler(0, I.white2);
      }
      I.bind_sampler(12, gh->tex);
      I.bind_sampler(13, cv.hmask[0] >= 0 ? I.texture(sc, cv.hmask[0]) : I.white2);
      I.bind_sampler(14, cv.hmask[1] >= 0 ? I.texture(sc, cv.hmask[1]) : I.white2);
      const int Kd = gh->K + int(u_[42] + 0.5f);
      glBindVertexArray(I.strip(Kd));
      const int per = std::max(1, 8000000 / (2 * Kd));
      for (int s0 = 0; s0 < n; s0 += per) {
        Impl::u4(p, "hB", o0, o1, o2, float(s0));
        glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 2 * Kd, std::min(per, n - s0));
        ++stats_.draws;
      }
      drawn += n;
      stats_.hair_strands += size_t(n);
    }
    glBindVertexArray(0);
    return drawn;
  };

  // ---------------------------------------------- dünya: GLSL derlenir, aydınlatma dalı ortam atlasına pişirilir
  float envmode = 0;
  GLuint light_prog = I.prog("light");
  if (!sc.world_glsl.empty()) {
    std::string sig = std::to_string(std::hash<std::string>()(sc.world_glsl));
    int np = std::max(8, int((sc.world_params.size() / 4 + 7) / 8 * 8));
    std::string key = "world_" + sig;
    if (!I.prog("light_" + key)) {
      std::vector<Samp> mt;
      for (size_t k = 0; k < sc.world_tex.size(); ++k) mt.push_back({"mtex" + std::to_string(k), F2});
      const std::vector<Samp> RAD = {{"rad0", F3}, {"rad1", F3}, {"rad2", F3}, {"rad3", F3}, {"rad4", F3}};
      const std::vector<Samp> TR = {{"trans0", F3}, {"trans1", F3}, {"trans2", F3}, {"trans3", F3}};
      std::vector<Samp> ls = {{"gA", F2}, {"gN", F2}, {"gE", F2}, {"gP", F2}};
      ls.insert(ls.end(), RAD.begin(), RAD.end()); ls.push_back({"envTex", F2}); ls.push_back({"shadowAtlas", F2});
      ls.insert(ls.end(), TR.begin(), TR.end()); ls.insert(ls.end(), mt.begin(), mt.end());
      std::string wsrc = std::string(NG_GLOBALS) + NG_LIB + NG_CLEMIT + sc.world_glsl + NG_WORLD_SKYBG;
      std::vector<Img> lo = {{"colorOut", "RGBA16F", F2, 1}, {"specOut", "RGBA16F", F2, 1}, {"specW", "RGBA16F", F2, 1}};
      GLuint lp = make_compute("light_w", LIGHT_PASS, {COMMON, SKY, wsrc, LIGHTS, BRDF, CONE, TRANS}, ls, lo, {}, 8, 8, 1, np, err);
      GLuint bp = lp ? make_compute("wbake", WORLD_BAKE, {COMMON, wsrc}, mt, {{"envOut", "RGBA16F", F2, 1}}, {}, 8, 8, 1, np, err) : 0;
      if (!lp || !bp) return false;
      I.progs["light_" + key] = lp; I.progs["bake_" + key] = bp;
      I.progs["light_" + key + "_nt"] = GLuint(ls.size() - mt.size());
    }
    light_prog = I.prog("light_" + key);
    // dünya parametreleri: UBO bağlama 1
    static GLuint wubo = 0;
    if (!wubo) glGenBuffers(1, &wubo);
    std::vector<float> wp(size_t(np) * 4, 0.0f);
    std::memcpy(wp.data(), sc.world_params.data(), std::min(wp.size(), sc.world_params.size()) * 4);
    glBindBuffer(GL_UNIFORM_BUFFER, wubo); glBufferData(GL_UNIFORM_BUFFER, GLsizeiptr(wp.size() * 4), wp.data(), GL_STATIC_DRAW);
    glBindBufferBase(GL_UNIFORM_BUFFER, 1, wubo);
    I.progs["_wubo"] = wubo;
    // pişirme anahtarı: GLSL + parametreler (animasyonlu dünya) + pencere koordinatı kullanıyorsa kamera
    std::string bsig = sig + "_" + std::to_string(std::hash<std::string>()(std::string(reinterpret_cast<const char*>(sc.world_params.data()), sc.world_params.size() * 4)));
    const bool uses_win = sc.world_glsl.find("G_win") != std::string::npos;
    const M4 vp_bake = proj * view;
    if (uses_win) bsig += "_" + std::to_string(std::hash<std::string>()(std::string(reinterpret_cast<const char*>(vp_bake.m), 64)));
    if (I.world_sig != bsig) {
      if (!I.env_sharp) { I.env_sharp = Impl::tex2d(1024, 512, GL_RGBA16F, true); I.env_atlas = Impl::tex2d(1024, 1024, GL_RGBA16F, true); }
      for (size_t k = 0; k < sc.world_tex.size(); ++k) I.texture(sc, sc.world_tex[k]);
      u.set3("gOrigin", I.g_origin, I.g_vs);
      u.setm("viewProj", vp_bake); u.setm("invViewProj", inverse(vp_bake));   // pencere koordinatı için (örnekler bunu titreşimle yeniden yazar)
      u.set3("camPos", cam_pos, cam.ortho ? 1.0f : 0.0f);
      u.upload();
      GLuint bp = I.prog("bake_" + key);
      glUseProgram(bp);
      for (size_t k = 0; k < sc.world_tex.size(); ++k) I.bind_sampler(int(k), I.texture(sc, sc.world_tex[k]));
      I.bind_image(0, I.env_sharp, GL_RGBA16F, GL_WRITE_ONLY);
      Impl::dispatch2(1024, 512);
      GLuint pk = I.prog("envpack");
      glUseProgram(pk);
      I.bind_sampler(0, I.env_sharp);
      I.bind_image(0, I.env_atlas, GL_RGBA16F, GL_WRITE_ONLY);
      Impl::dispatch2(1024, 1024);
      I.world_sig = bsig;
    }
    I.env_tex = I.env_atlas;
    envmode = 2.0f;
  } else {
    I.env_tex = sc.env.tex >= 0 ? I.texture(sc, sc.env.tex) : I.white2;
    envmode = sc.env.tex >= 0 ? 1.0f : 0.0f;
  }

  // ---------------------------------------------- vokselleme (renderer.py gpu_voxelize)
  const double tv0 = now_s();
  I.alloc_gi(I.g_dims);
  bool has_liq = false;
  {
    const int* dims = I.g_dims;
    u.set3("gOrigin", I.g_origin, I.g_vs);
    u.set("gDim", float(dims[0]), float(dims[1]), float(dims[2]), 5);
    u.set("misc", 1.0f, 1.0f, 0.0f, 120.0f);
    u.upload();
    const GLuint zero = 0;
    for (GLuint t : I.vacc) glClearTexImage(t, 0, GL_RED_INTEGER, GL_UNSIGNED_INT, &zero);
    // ızgaraya kırpılan örnekler (gölge ya da dolaylı görünürlük)
    std::vector<Draw> vd;
    {
      std::map<std::tuple<int, int, int>, std::vector<uint32_t>> buck;
      for (size_t i = 0; i < NI; ++i) {
        if (ir[i] < 0) continue;
        const Instance& in = sc.instances[i];
        if (!in.shadow) continue;
        V3 c = ic[i]; float r = ir[i];
        if (c.x + r < gmin.x || c.y + r < gmin.y || c.z + r < gmin.z || c.x - r > gmax.x || c.y - r > gmax.y || c.z - r > gmax.z) continue;
        int k = matr(in.material).kind;
        if (k != 0 && k != 1) continue;
        const bool grp = in.mesh >= 0 && size_t(in.mesh) < mesh_uses.size() && mesh_uses[size_t(in.mesh)] > 1;
        buck[{in.mesh, in.material, (grp && !no_lod) ? 3 : 0}].push_back(uint32_t(i));
      }
      ids.clear();
      for (auto& kv : buck) { Draw d{std::get<0>(kv.first), std::get<1>(kv.first), int(ids.size()), int(kv.second.size()), std::get<2>(kv.first)}; vd.push_back(d); ids.insert(ids.end(), kv.second.begin(), kv.second.end()); }
      upload_ids();
    }
    for (auto& d : vd) { const Material& m = matr(d.mat); for (int t : m.glsl_tex) I.texture(sc, t); }
    glFinish();
    std::map<int, GLuint> voxprog;
    for (auto& d : vd) {
      const Material& m = matr(d.mat);
      if (voxprog.count(d.mat)) continue;
      GLuint p = I.prog("vox_basic");
      if (!m.glsl.empty()) {
        std::string key = "vox_" + std::to_string(std::hash<std::string>()(m.glsl)) + "_" + std::to_string(m.glsl_params.size()) + "_" + std::to_string(m.glsl_tex.size());
        GLuint q = I.prog(key);
        if (!q && !I.progs.count(key)) { std::string e2; q = vox_program(&m, &e2); if (!q) std::fprintf(stderr, "AKIŞ-py: vokselleme shader'ı derlenemedi (%s)\n%.300s\n", m.name.c_str(), e2.c_str()); I.progs[key] = q; }
        if (q) p = q;
      }
      voxprog[d.mat] = p;
    }
    std::map<int, GLuint> vubo;
    glBindFramebuffer(GL_FRAMEBUFFER, I.vfb);
    GLenum db0 = GL_COLOR_ATTACHMENT0; glDrawBuffers(1, &db0);
    glDisable(GL_DEPTH_TEST); glDepthMask(GL_FALSE); glDisable(GL_CULL_FACE); glDisable(GL_BLEND);
    const int axes[3][2] = {{1, 2}, {2, 0}, {0, 1}};
    const int S = 2;
    for (int ax = 0; ax < 3; ++ax) {
      glViewport(0, 0, dims[axes[ax][0]] * S, dims[axes[ax][1]] * S);
      GLuint curp = 0;
      for (auto& d : vd) {
        const Material& m = matr(d.mat);
        GLuint p = voxprog[d.mat];
        if (p != curp) {
          glUseProgram(p); curp = p;
          for (int k = 0; k < 8; ++k) I.bind_image(k, I.vacc[k], GL_R32UI, GL_READ_WRITE);
          Impl::uf(p, "mode2", float(ax));
        }
        Impl::um(p, "model", M4::identity());
        Impl::uf(p, "mode", m.kind == 1 ? 1.0f : 0.0f);
        Impl::uf(p, "useUni", 1.0f);
        Impl::u4(p, "mBase", m.base[0], m.base[1], m.base[2], m.base[3]);
        Impl::u4(p, "mPar", m.rough, m.metal, m.transmission, m.ior);
        Impl::u4(p, "mEmit", m.emit[0], m.emit[1], m.emit[2], 0.0f);
        Impl::uf(p, "akSpec", m.spec);
        Impl::uf(p, "akObjRand", float(std::hash<int>()(d.mat) % 1000) / 1000.0f);
        if (p != I.prog("vox_basic")) {
          GLuint& b = vubo[d.mat];
          if (!b) {
            int np = std::max(8, int((m.glsl_params.size() / 4 + 7) / 8 * 8));
            std::vector<float> pp(size_t(np) * 4, 0.0f);
            std::memcpy(pp.data(), m.glsl_params.data(), std::min(pp.size(), m.glsl_params.size()) * 4);
            glGenBuffers(1, &b); glBindBuffer(GL_UNIFORM_BUFFER, b); glBufferData(GL_UNIFORM_BUFFER, GLsizeiptr(pp.size() * 4), pp.data(), GL_STATIC_DRAW);
          }
          glBindBufferBase(GL_UNIFORM_BUFFER, 1, b);
          for (size_t k = 0; k < m.glsl_tex.size(); ++k) I.bind_sampler(1 + int(k), m.glsl_tex[k] >= 0 ? I.texture(sc, m.glsl_tex[k]) : I.white2);
        }
        I.bind_sampler(0, I.white2);
        has_liq = has_liq || m.kind == 1;
        draw_one(p, d);
      }
      glFinish();
    }
    glBindVertexArray(0);
    Impl::barrier();
    glUseProgram(I.prog("voxres"));
    for (int k = 0; k < 8; ++k) I.bind_sampler(k, I.vacc[k], GL_TEXTURE_3D);
    I.bind_image(0, I.v_alb, GL_RGBA16F, GL_WRITE_ONLY, true); I.bind_image(1, I.v_nor, GL_RGBA16F, GL_WRITE_ONLY, true);
    I.bind_image(2, I.v_emi, GL_RGBA16F, GL_WRITE_ONLY, true); I.bind_image(3, I.v_liq, GL_RGBA16F, GL_WRITE_ONLY, true);
    Impl::dispatch3(dims[0], dims[1], dims[2]);
    if (has_liq) {
      glUseProgram(I.prog("liqfill"));
      I.bind_image(0, I.v_liq, GL_RGBA16F, GL_READ_WRITE, true);
      Impl::dispatch2(dims[0], dims[1]);
    }
    for (int k = 0; k < 8; ++k) I.bind_sampler(k, 0, GL_TEXTURE_3D);
  }
  // ortam: sis, hacimler, dünya sisi ya da sıvı (renderer.py setup_lights has_medium)
  const int nvol = int(std::min<size_t>(sc.volumes.size(), 8));
  const bool gfog = sc.fog.density > 0.0f;   // küresel sis (dünya hacmi)
  const bool has_medium = sc.world_fog > 0.0f || has_liq || nvol > 0 || gfog;
  { int fs_ = 0; for (auto& l : lights) { l.fslot = -1; if (has_medium && fs_ < 4) l.fslot = fs_++; } }
  stats_.t_upload = now_s() - tv0;

  // ---------------------------------------------- sabit UBO (renderer.py setup_static_ubo)
  u.set3("gOrigin", I.g_origin, I.g_vs);
  u.set("gDim", float(I.g_dims[0]), float(I.g_dims[1]), float(I.g_dims[2]), 5);
  u.set("gi", 1.0f, I.g_vs * float(std::max(I.g_dims[0], std::max(I.g_dims[1], I.g_dims[2]))) * 1.2f, 1.0f, 0.0f);
  u.set3("sky", sc.world_color, envmode);
  u.set("aoP", 1.0f, 0.5f, 12.0f, 0.0f);
  u.set("skyVis", 1, 1, 1, 1);
  u.set3("skyZen", sc.world_color, 0.0f);
  u.set("dfog", 0, 0, 0, 0);
  u.set("skyParam", 0.0f, 1.0f, 8.0f, sc.world_fog);
  {
    // saçılım anizotropisi: küresel sis varsa onun, yoksa ilk sis kutusunun (FOG_PASS tek g kullanır)
    const float g_ = gfog ? sc.fog.anisotropy : (nvol > 0 ? sc.volumes[0].anisotropy : 0.35f);
    u.set("fog", gfog ? sc.fog.density : 0.0f, gfog ? sc.fog.height_falloff : 0.15f, gfog ? sc.fog.base : 0.0f, g_);
  }
  u.set3("fogColor", gfog ? sc.fog.color : V3(1, 1, 1), 0.0f);
  for (int i = 0; i < nvol; ++i) {   // renderer.py: birim küp [-1,1]^3 -> dünya
    const FogVolume& v = sc.volumes[size_t(i)];
    u.setm("Vinv", inverse(v.xform), i);
    u.set3("Vcol", v.color, v.density, i);
    u.set("Vabs", 0, 0, 0, 0, i);
    u.set3("Vemit", v.emission, 0.03f, i);   // kenar yumuşaklığı (Cycles hacim sınırı keskin)
    u.set("Vpar", 0, 0, 0, 0, i);
  }
  u.set("fogNoise", 0.35f, 0.4f, 0.0f, 48.0f);
  u.set("misc", 1.0f, 1.0f, 0.0f, 120.0f);
  u.set("counts", float(lights.size()), float(nvol), has_medium ? 1.0f : 0.0f, gfog ? 1.0f : 0.0f);
  u.set("shadowInfo", float(I.atlas_res), 1.0f, 1.0f, 16.0f);
  u.set("frame", 0, float(samples), 0, float(dbg));
  for (size_t i = 0; i < lights.size(); ++i) {
    const PyLight& l = lights[i];
    int k = int(i);
    u.set3("Lpos", l.pos, float(l.type), k);
    u.set3("Lcol", l.col, l.radius, k);
    u.set3("Ldir", l.dir, l.cos_outer, k);
    u.set("Lpar", l.blend, float(l.stile), float(l.fslot), l.spec, k);
    u.set("Lext", 0.0f, 1.0f, l.diff, 0.0f, k);
    u.set3("Lax", l.ax, 0.0f, k);
    u.set3("Lay", l.ay, 0.0f, k);
  }
  for (auto& m : smats) {
    u.setm("Smat", m.VP, m.tile);
    u.set("Srect", float(m.tile % gg) / gg, float(m.tile / gg) / gg, 1.0f / gg, 1.0f / gg, m.tile);
    u.set("Spar", m.ortho, m.rng, m.upu, m.lsz, m.tile);
  }
  u.upload();

  // ---------------------------------------------- gölge atlası (renderer.py render_shadows)
  {
    const double ts = now_s();
    glBindFramebuffer(GL_FRAMEBUFFER, I.atlas_fb);
    GLenum db0 = GL_COLOR_ATTACHMENT0; glDrawBuffers(1, &db0);
    glViewport(0, 0, I.atlas_res, I.atlas_res);
    float one4[4] = {1, 0, 0, 0};
    glClearColor(one4[0], one4[1], one4[2], one4[3]); glClearDepthf(1.0f);
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
    glEnable(GL_DEPTH_TEST); glDepthFunc(GL_LEQUAL); glDepthMask(GL_TRUE); glDisable(GL_CULL_FACE); glDisable(GL_BLEND);
    GLuint sp = I.prog("shadow");
    glUseProgram(sp);
    const int T = I.atlas_res / gg;
    std::vector<Draw> sd;
    for (auto& m : smats) {
      glViewport((m.tile % gg) * T, (m.tile / gg) * T, T, T);
      Impl::um(sp, "lightVP", m.VP);
      ids.clear();
      make_plan(&m.VP, 0.75f, true, sd, cam_pos, float(std::max(W, H)), 1);
      upload_ids();
      for (auto& d : sd) { if (matr(d.mat).kind != 0) continue; draw_one(sp, d); }
      // saç gölgesi: yön ışığında göz = ışığa doğru yön (w 0), yerelde ışık konumu (w 1)
      const PyLight* lp_ = nullptr;
      for (auto& l : lights) if (l.stile >= 0 && m.tile >= l.stile && m.tile < l.stile + (l.type == 0 ? 6 : l.type == 2 ? 2 : 1)) lp_ = &l;
      if (lp_ && !sc.curves.empty()) {
        if (m.ortho > 0.5f) draw_hair(m.VP, lp_->dir * -1.0f, 0.0f, float(std::max(W, H)), true, I.prog("hshadow"));
        else draw_hair(m.VP, lp_->pos, 1.0f, float(std::max(W, H)), true, I.prog("hshadow"));
        glUseProgram(sp);
      }
    }
    glDisable(GL_DEPTH_TEST);
    stats_.t_shadow = now_s() - ts;
    stats_.shadow_layers = int(smats.size());
  }

  // ---------------------------------------------- GI (renderer.py build_gi)
  {
    const double tg = now_s();
    const int* dims = I.g_dims;
    const int hx = std::max(1, dims[0] / 2), hy = std::max(1, dims[1] / 2), hz = std::max(1, dims[2] / 2);
    for (int k = 0; k < 4; ++k) I.trans[k] = I.white3;
    if (has_medium) {
      glUseProgram(I.prog("medium"));
      I.bind_sampler(0, I.v_liq, GL_TEXTURE_3D);
      I.bind_image(0, I.med, GL_RGBA16F, GL_WRITE_ONLY, true);
      Impl::dispatch3(dims[0], dims[1], dims[2]);
      GLuint tp = I.prog("trans");
      glUseProgram(tp);
      I.bind_sampler(0, I.med, GL_TEXTURE_3D); I.bind_sampler(1, I.atlas);
      for (size_t li = 0; li < lights.size(); ++li) {
        if (lights[li].fslot < 0) continue;
        Impl::ui(tp, "lightIdx", int(li));
        I.bind_image(0, I.gtrans[lights[li].fslot], GL_RGBA16F, GL_WRITE_ONLY, true);
        Impl::dispatch3(hx, hy, hz);
        I.trans[lights[li].fslot] = I.gtrans[lights[li].fslot];
      }
    }
    auto build_mips = [&](GLuint* lv) {
      glUseProgram(I.prog("mip"));
      for (int i = 1; i < 5; ++i) {
        I.bind_sampler(0, lv[i - 1], GL_TEXTURE_3D);
        I.bind_image(0, lv[i], GL_RGBA16F, GL_WRITE_ONLY, true);
        Impl::dispatch3(I.lvd[i][0] * 6, I.lvd[i][1], I.lvd[i][2]);
      }
    };
    auto bind_rad = [&](int unit0, GLuint* lv) { for (int i = 0; i < 5; ++i) I.bind_sampler(unit0 + i, lv[i], GL_TEXTURE_3D); };
    // doğrudan ışık enjeksiyonu
    glUseProgram(I.prog("inject"));
    I.bind_sampler(0, I.v_alb, GL_TEXTURE_3D); I.bind_sampler(1, I.v_nor, GL_TEXTURE_3D); I.bind_sampler(2, I.v_emi, GL_TEXTURE_3D); I.bind_sampler(3, I.v_liq, GL_TEXTURE_3D);
    I.bind_sampler(4, I.atlas);
    for (int k = 0; k < 4; ++k) I.bind_sampler(5 + k, I.trans[k], GL_TEXTURE_3D);
    I.bind_image(0, I.direct, GL_RGBA16F, GL_WRITE_ONLY, true);
    I.bind_image(1, I.pyr[0][0], GL_RGBA16F, GL_WRITE_ONLY, true);
    Impl::dispatch3(dims[0], dims[1], dims[2]);
    I.cur = 0;
    build_mips(I.pyr[0]);
    const int nb = 2;   // sekme sayısı (Python varsayılanı)
    for (int b = 0; b < nb; ++b) {
      GLuint* src = I.pyr[I.cur]; GLuint* dst = I.pyr[1 - I.cur];
      glUseProgram(I.prog("bounce"));
      I.bind_sampler(0, I.direct, GL_TEXTURE_3D); I.bind_sampler(1, I.v_alb, GL_TEXTURE_3D); I.bind_sampler(2, I.v_nor, GL_TEXTURE_3D);
      I.bind_sampler(3, I.v_liq, GL_TEXTURE_3D); I.bind_sampler(4, I.v_emi, GL_TEXTURE_3D);
      bind_rad(5, src);
      I.bind_sampler(10, I.env_tex);
      I.bind_image(0, dst[0], GL_RGBA16F, GL_WRITE_ONLY, true);
      Impl::dispatch3(dims[0], dims[1], dims[2]);
      I.cur = 1 - I.cur;
      build_mips(dst);
    }
    if (has_medium) {
      glUseProgram(I.prog("fogamb"));
      I.bind_sampler(0, I.v_alb, GL_TEXTURE_3D);
      bind_rad(1, I.pyr[I.cur]);
      I.bind_sampler(6, I.env_tex);
      I.bind_image(0, I.fogamb, GL_RGBA16F, GL_WRITE_ONLY, true);
      Impl::dispatch3(hx, hy, hz);
    }
    for (int k = 0; k < 5; ++k) I.rad[k] = I.pyr[I.cur][k];
    glFinish();
    stats_.t_gi = now_s() - tg;
  }

  // ---------------------------------------------- örnekler (renderer.py draw_sample)
  std::vector<Draw> cam_draws;
  ids.clear();
  const M4 vp0 = proj * view;
  make_plan(&vp0, 0.0f, false, cam_draws, cam_pos, focal_px, 0);
  upload_ids();
  std::map<int, GLuint> matprog;
  bool has_liq_cam = false, has_thin_cam = false;
  for (auto& in : sc.instances) { int k = matr(in.material).kind; has_liq_cam |= (k == 1 || k == 2); has_thin_cam |= k == 2; }
  const bool fog_on = sc.world_fog > 0.0f || !sc.volumes.empty() || sc.fog.density > 0.0f;
  for (auto& d : cam_draws) {
    const Material& m = matr(d.mat);
    if (m.kind > 2 || m.glsl.empty() || matprog.count(d.mat)) continue;
    std::string key = "mat_" + std::to_string(std::hash<std::string>()(m.glsl)) + "_" + std::to_string(m.glsl_params.size()) + "_" + std::to_string(m.glsl_tex.size());
    GLuint p = I.prog(key);
    if (!p) {
      std::string e2;
      p = material_program(m, &e2);
      if (!p) std::fprintf(stderr, "AKIŞ-py: malzeme derlenemedi (%s), önizleme yüzeyine dönülüyor\n%.400s\n", m.name.c_str(), e2.c_str());
      I.progs[key] = p ? p : I.prog("gbuf");
      p = I.progs[key];
    }
    matprog[d.mat] = p;
  }
  // malzeme parametre tamponları
  std::map<int, GLuint> matubo;
  auto bind_mat = [&](GLuint p, int mi, const Material& m, float mode) {
    Impl::um(p, "model", M4::identity());
    Impl::uf(p, "mode", mode);
    Impl::u4(p, "mBase", m.base[0], m.base[1], m.base[2], m.base[3] * m.opacity);
    Impl::u4(p, "mPar", m.rough, m.metal, m.transmission, m.ior);
    Impl::u4(p, "mEmit", m.emit[0], m.emit[1], m.emit[2], m.tex_emit >= 0 ? 2.0f : (m.tex_base >= 0 ? 1.0f : 0.0f));   // 2: emisyon dokusu
    Impl::uf(p, "akSpec", m.spec);
    Impl::uf(p, "akObjRand", float(std::hash<int>()(mi) % 1000) / 1000.0f);
    if (!m.glsl.empty() && p != I.prog("gbuf")) {
      GLuint& b = matubo[mi];
      if (!b) {
        int np = std::max(8, int((m.glsl_params.size() / 4 + 7) / 8 * 8));
        std::vector<float> pp(size_t(np) * 4, 0.0f);
        std::memcpy(pp.data(), m.glsl_params.data(), std::min(pp.size(), m.glsl_params.size()) * 4);
        glGenBuffers(1, &b); glBindBuffer(GL_UNIFORM_BUFFER, b); glBufferData(GL_UNIFORM_BUFFER, GLsizeiptr(pp.size() * 4), pp.data(), GL_STATIC_DRAW);
      }
      glBindBufferBase(GL_UNIFORM_BUFFER, 1, b);
      for (size_t k = 0; k < m.glsl_tex.size(); ++k) I.bind_sampler(1 + int(k), m.glsl_tex[k] >= 0 ? I.texture(sc, m.glsl_tex[k]) : I.white2);
      I.bind_sampler(0, I.white2);
    } else {
      I.bind_sampler(0, m.tex_base >= 0 ? I.texture(sc, m.tex_base) : I.white2);
      I.bind_sampler(1, m.tex_emit >= 0 ? I.texture(sc, m.tex_emit) : I.white2);   // emisyon dokusu (GBUF_FS, mEmit.w == 2)
    }
  };
  // ön yükleme: dokular kare başında (geçiş ortasında oluşturma sürücüde bozuluyor)
  for (auto& d : cam_draws) { const Material& m = matr(d.mat); for (int t : m.glsl_tex) I.texture(sc, t); if (m.tex_base >= 0) I.texture(sc, m.tex_base); if (m.tex_emit >= 0) I.texture(sc, m.tex_emit); }
  glFinish();

  const double tr0 = now_s();
  for (int si = 0; si < samples; ++si) {
    if (si > 0) glFinish();
    // alt piksel titreşimi (Halton 2,3); NG takımı yerine her örnekte yeniden raster (sonuç aynı)
    double set_bytes = double(W) * H * 44;
    int NG = int(std::max(1.0, std::min(8.0, (384.0 * 1024 * 1024) / std::max(set_bytes, 1.0))));
    int kj = samples > 1 ? (sc.curves.empty() ? si % NG : si) : 0;
    double jx = samples > 1 ? halton(kj + 1, 2) - 0.5 : 0, jy = samples > 1 ? halton(kj + 1, 3) - 0.5 : 0;
    M4 J = M4::identity(); J.at(0, 3) = float(2.0 * jx / W); J.at(1, 3) = float(2.0 * jy / H);
    M4 VP = J * proj * view;
    u.setm("viewProj", VP); u.setm("invViewProj", inverse(VP));
    u.set3("camPos", cam_pos, cam.ortho ? 1.0f : 0.0f);
    u.set("res", float(W), float(H), 1.0f / W, 1.0f / H);
    u.set("frame", float(si), float(samples), 0.0f, float(dbg));
    u.upload();
    // --- G-tamponu (opak)
    glBindFramebuffer(GL_FRAMEBUFFER, I.g.fb);
    GLenum db[4] = {GL_COLOR_ATTACHMENT0, GL_COLOR_ATTACHMENT0 + 1, GL_COLOR_ATTACHMENT0 + 2, GL_COLOR_ATTACHMENT0 + 3};
    glDrawBuffers(4, db);
    glViewport(0, 0, W, H);
    glClearColor(0, 0, 0, 0); glClearDepthf(1.0f);
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
    glEnable(GL_DEPTH_TEST); glDepthFunc(GL_LEQUAL); glDepthMask(GL_TRUE); glDisable(GL_CULL_FACE);
    GLuint cur = 0;
    for (auto& d : cam_draws) {
      const Material& m = matr(d.mat);
      if (m.kind != 0) continue;
      auto it = matprog.find(d.mat);
      GLuint p = it != matprog.end() ? it->second : I.prog("gbuf");
      if (p != cur) { glUseProgram(p); cur = p; }
      bind_mat(p, d.mat, m, 0.0f);
      draw_one(p, d);
    }
    if (!sc.curves.empty()) {
      V3 eye = cam.ortho ? V3(view.at(2, 0), view.at(2, 1), view.at(2, 2)) : cam_pos;
      draw_hair(proj * view, eye, cam.ortho ? 0.0f : 1.0f, focal_px, false, 0);
    }
    // sıvı ön (arka yüz kırpılır) ve arka (ön yüz kırpılır) katmanları; ince yüzeyler de bu tamponlara yazılır
    auto mat_draw = [&](const Draw& d, float mode, bool thin_pass_l, bool thin_pass_b, GLenum cull) {
      const Material& m = matr(d.mat);
      auto it = matprog.find(d.mat);
      GLuint p = it != matprog.end() ? it->second : I.prog("gbuf");
      glUseProgram(p);
      bind_mat(p, d.mat, m, mode);
      if (m.kind == 2) {
        if (thin_pass_l) glDisable(GL_CULL_FACE); else { glEnable(GL_CULL_FACE); glCullFace(GL_FRONT); }
        (void)thin_pass_b;
        Impl::u4(p, "mBase", m.base[0], m.base[1], m.base[2], 1.0f);
        Impl::u4(p, "mPar", m.rough, -1.0f - (m.glsl.empty() ? float(m.facing) : 0.0f), 2.0f, 1.0f - m.opacity);
      } else {
        if (cull == GL_NONE) glDisable(GL_CULL_FACE); else { glEnable(GL_CULL_FACE); glCullFace(cull); }
      }
      draw_one(p, d);
    };
    for (int pass = 0; pass < 2; ++pass) {
      Impl::GSet& gs = pass == 0 ? I.l : I.b;
      glBindFramebuffer(GL_FRAMEBUFFER, gs.fb);
      glDrawBuffers(4, db);
      glClearColor(0, 0, 0, 0); glClearDepthf(1.0f);
      glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
      if (!has_liq_cam) continue;
      glEnable(GL_DEPTH_TEST); glDepthFunc(GL_LEQUAL); glDepthMask(GL_TRUE);
      for (auto& d : cam_draws) {
        int k = matr(d.mat).kind;
        if (k != 1 && k != 2) continue;
        mat_draw(d, 1.0f, pass == 0, pass == 1, pass == 0 ? GL_BACK : GL_FRONT);
      }
      glDisable(GL_CULL_FACE);
    }
    // ince yüzeyler: toplamsal emisyon + çarpımsal geçirgenlik (renderer.py thin_oit)
    bool oit_on = false;
    if (has_thin_cam) {
      for (int pass = 0; pass < 2; ++pass) {
        glBindFramebuffer(GL_FRAMEBUFFER, pass == 0 ? I.oitFE : I.oitFT);
        GLenum d0 = GL_COLOR_ATTACHMENT0; glDrawBuffers(1, &d0);
        if (pass == 0) glClearColor(0, 0, 0, 0); else glClearColor(1, 1, 1, 1);
        glClear(GL_COLOR_BUFFER_BIT);
        glEnable(GL_DEPTH_TEST); glDepthFunc(GL_LEQUAL); glDepthMask(GL_FALSE); glDisable(GL_CULL_FACE);
        glEnable(GL_BLEND);
        if (pass == 0) glBlendFunc(GL_ONE, GL_ONE); else glBlendFunc(0x0306 /* GL_DST_COLOR */, GL_ZERO);
        for (auto& d : cam_draws) {
          const Material& m = matr(d.mat);
          if (m.kind != 2) continue;
          auto it = matprog.find(d.mat);
          GLuint p = it != matprog.end() ? it->second : I.prog("gbuf");
          glUseProgram(p);
          bind_mat(p, d.mat, m, pass == 0 ? 2.0f : 3.0f);
          Impl::u4(p, "mBase", m.base[0], m.base[1], m.base[2], 1.0f);
          Impl::u4(p, "mPar", m.rough, -1.0f - (m.glsl.empty() ? float(m.facing) : 0.0f), 2.0f, 1.0f - m.opacity);
          I.bind_sampler(0, I.white2);
          draw_one(p, d);
        }
        glDisable(GL_BLEND); glDepthMask(GL_TRUE);
      }
      oit_on = true;
    }
    glDisable(GL_DEPTH_TEST);
    glBindVertexArray(0);
    // --- aydınlatma
    GLuint lp = light_prog;
    glUseProgram(lp);
    I.bind_sampler(0, I.g.A); I.bind_sampler(1, I.g.N); I.bind_sampler(2, I.g.E); I.bind_sampler(3, I.g.P);
    for (int k = 0; k < 5; ++k) I.bind_sampler(4 + k, I.rad[k], GL_TEXTURE_3D);
    I.bind_sampler(9, I.env_tex); I.bind_sampler(10, I.atlas);
    for (int k = 0; k < 4; ++k) I.bind_sampler(11 + k, I.trans[k], GL_TEXTURE_3D);
    if (!sc.world_glsl.empty()) {
      glBindBufferBase(GL_UNIFORM_BUFFER, 1, I.prog("_wubo"));
      for (size_t k = 0; k < sc.world_tex.size(); ++k) I.bind_sampler(15 + int(k), I.texture(sc, sc.world_tex[k]));
    }
    I.bind_image(0, I.c0, GL_RGBA16F, GL_WRITE_ONLY); I.bind_image(1, I.spec, GL_RGBA16F, GL_WRITE_ONLY); I.bind_image(2, I.specw, GL_RGBA16F, GL_WRITE_ONLY);
    Impl::dispatch2(W, H);
    // --- yansımalar
    glUseProgram(I.prog("reflect"));
    I.bind_sampler(0, I.c0); I.bind_sampler(1, I.specw); I.bind_sampler(2, I.spec); I.bind_sampler(3, I.g.P); I.bind_sampler(4, I.g.N); I.bind_sampler(5, I.g.P); I.bind_sampler(6, I.c0);
    I.bind_image(0, I.c1, GL_RGBA16F, GL_WRITE_ONLY);
    Impl::dispatch2(W, H);
    GLuint curc = I.c1, othc = I.c0;
    // --- sıvılar (renderer.py LIQUID_PASS)
    if (has_liq_cam && dbg == 0) {
      GLuint lp2 = I.prog("liquid");
      glUseProgram(lp2);
      I.bind_sampler(0, curc); I.bind_sampler(1, curc);
      I.bind_sampler(2, I.l.A); I.bind_sampler(3, I.l.N); I.bind_sampler(4, I.l.E); I.bind_sampler(5, I.l.P);
      I.bind_sampler(6, I.b.P); I.bind_sampler(7, I.b.N); I.bind_sampler(8, I.b.A); I.bind_sampler(9, I.b.E);
      I.bind_sampler(10, oit_on ? I.oitE : I.white2); I.bind_sampler(11, oit_on ? I.oitT : I.white2);
      Impl::uf(lp2, "oitOn", oit_on ? 1.0f : 0.0f);
      I.bind_sampler(12, I.g.P); I.bind_sampler(13, I.g.P);
      for (int k = 0; k < 5; ++k) I.bind_sampler(14 + k, I.rad[k], GL_TEXTURE_3D);
      I.bind_sampler(19, I.env_tex); I.bind_sampler(20, I.atlas);
      I.bind_image(0, othc, GL_RGBA16F, GL_WRITE_ONLY);
      Impl::dispatch2(W, H);
      std::swap(curc, othc);
    }
    // --- sis / hacimler (renderer.py FOG_PASS)
    if (fog_on && (dbg == 0 || dbg == 7)) {
      glUseProgram(I.prog("fog"));
      I.bind_sampler(0, curc); I.bind_sampler(1, I.g.P); I.bind_sampler(2, I.l.P); I.bind_sampler(3, I.l.N);
      I.bind_sampler(4, I.fogamb, GL_TEXTURE_3D); I.bind_sampler(5, I.env_tex); I.bind_sampler(6, I.atlas);
      for (int k = 0; k < 4; ++k) I.bind_sampler(7 + k, I.trans[k], GL_TEXTURE_3D);
      I.bind_image(0, othc, GL_RGBA16F, GL_WRITE_ONLY);
      Impl::dispatch2(W, H);
      std::swap(curc, othc);
    }
    // --- biriktirme
    glUseProgram(I.prog("accum"));
    I.bind_sampler(0, curc);
    I.bind_image(0, I.accum, GL_RGBA32F, GL_READ_WRITE);
    Impl::dispatch2(W, H);
  }
  // ---------------------------------------------- resolve (renderer.py resolve): parlama, saç birleştirme, alan derinliği
  u.set("frame", 0.0f, float(samples), 0.0f, float(dbg)); u.upload();
  // deneme (deneme/iki_asama): biriktirilmiş renk G-tamponu yönlendirmeli à-trous ile süzülür
  GLuint acc_tex = I.accum;
  if (denoise && dbg == 0) {
    GLuint ap = I.prog("atrous");
    glUseProgram(ap);
    GLuint a = I.accum, b2 = I.atr;
    for (int it = 0; it < 3; ++it) {   // 1, 2, 4 px: tek yinelemenin gürültüsü ince tanelidir; büyük adımlar düşük frekanslı ışığı (sis, ışık havuzu) siler
      Impl::ui(ap, "stepw", 1 << it);
      Impl::uf(ap, "sigL", it == 0 ? 4.0f : 1.0f);
      Impl::uf(ap, "edgeMix", it == 0 ? 1.0f : 0.0f);
      I.bind_sampler(0, a); I.bind_sampler(1, I.g.A); I.bind_sampler(2, I.g.N); I.bind_sampler(3, I.g.P);
      I.bind_image(0, b2, GL_RGBA32F, GL_WRITE_ONLY);
      Impl::dispatch2(W, H);
      std::swap(a, b2);
    }
    acc_tex = a;
  }
  const bool bloom_on = I.bloom.size() > 1 && dbg == 0;
  if (bloom_on) {
    GLuint bp = I.prog("bdown");
    glUseProgram(bp);
    GLuint src = acc_tex;
    for (size_t i = 0; i < I.bloom.size(); ++i) {
      I.bind_sampler(0, src);
      Impl::uf(bp, "divide", i == 0 ? 1.0f : 0.0f);
      I.bind_image(0, I.bloom[i], GL_RGBA16F, GL_WRITE_ONLY);
      Impl::dispatch2(I.bloom_wh[i].first, I.bloom_wh[i].second);
      src = I.bloom[i];
    }
    GLuint up_ = I.prog("bup");
    glUseProgram(up_);
    for (int i = int(I.bloom.size()) - 2; i >= 0; --i) {
      I.bind_sampler(0, I.bloom[size_t(i) + 1]);
      Impl::uf(up_, "radiusMix", 0.75f);
      I.bind_image(0, I.bloom[size_t(i)], GL_RGBA16F, GL_READ_WRITE);
      Impl::dispatch2(I.bloom_wh[size_t(i)].first, I.bloom_wh[size_t(i)].second);
    }
  }
  glUseProgram(I.prog("resolve"));
  I.bind_sampler(0, acc_tex); I.bind_sampler(1, I.bloom.empty() ? acc_tex : I.bloom[0]);
  Impl::uf(I.prog("resolve"), "bloomOn", bloom_on ? 1.0f : 0.0f); Impl::uf(I.prog("resolve"), "bloomAmt", 0.04f);
  I.bind_image(0, I.out, GL_RGBA32F, GL_WRITE_ONLY);
  Impl::dispatch2(W, H);
  GLuint final_tex = I.out;
  // deneme: tek örnekte alt piksel titreşimi yok; ince geometri (çim, saç kenarı) kenar yumuşatmayla düzeltilir
  if (samples == 1 && dbg == 0) {
    glUseProgram(I.prog("edgeaa"));
    glBindTexture(GL_TEXTURE_2D, I.out); glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR); glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    I.bind_sampler(0, I.out);
    I.bind_image(0, I.atr, GL_RGBA32F, GL_WRITE_ONLY);
    Impl::dispatch2(W, H);
    final_tex = I.atr;
  }
  const float hair_blur = s.hair_blur;
  if (!sc.curves.empty() && dbg == 0 && hair_blur > 0.0f) {
    GLuint hp = I.prog("hairblur");
    glUseProgram(hp);
    I.bind_sampler(0, final_tex); I.bind_sampler(1, I.g.N); I.bind_sampler(2, I.g.P);
    Impl::uf(hp, "blurAmt", hair_blur);
    I.bind_image(0, I.hb, GL_RGBA32F, GL_WRITE_ONLY);
    Impl::dispatch2(W, H);
    final_tex = I.hb;
  }
  // DOF (renderer.py set_dof/apply_dof): USD odak uzaklığı ve açıklıkları sahne biriminin onda biri (m*10)
  if (!cam.ortho && sc.camera.fstop > 0 && dbg == 0 && s.dof) {
    const Camera& c0 = sc.camera;
    float f = c0.aperture_v / (2 * std::tan(c0.fov_y * 0.5f)) / 10.0f;   // m
    float zf = std::max(c0.focus, f * 1.01f);
    float A = f / std::max(c0.fstop, 1e-3f);
    bool horiz = W >= H;
    float sensor = (horiz ? (c0.aperture_h > 0 ? c0.aperture_h : c0.aperture_v * aspect) : c0.aperture_v) / 10.0f;
    float px_per_m = float(horiz ? W : H) / sensor;
    float K = A * f / (zf - f) * px_per_m;
    float maxc = std::min(48.0f, 0.04f * float(std::max(W, H)));
    auto setdp = [&](GLuint p) { Impl::uf(p, "dofK", K); Impl::uf(p, "dofFocus", zf); Impl::uf(p, "dofMax", maxc); Impl::u4(p, "camFwd", cam_fwd.x, cam_fwd.y, cam_fwd.z, 0.0f); };
    GLuint p = I.prog("dofcoc"); glUseProgram(p); setdp(p);
    I.bind_sampler(0, final_tex); I.bind_sampler(1, I.g.P);
    I.bind_image(0, I.coc, GL_RGBA16F, GL_WRITE_ONLY);
    Impl::dispatch2(W, H);
    p = I.prog("doftile"); glUseProgram(p);
    I.bind_sampler(0, I.coc);
    I.bind_image(0, I.doft, GL_RGBA16F, GL_WRITE_ONLY);
    glDispatchCompute(GLuint(((W + 15) / 16 + 3) / 4), GLuint(((H + 15) / 16 + 3) / 4), 1); Impl::barrier();
    p = I.prog("dofgather"); glUseProgram(p); setdp(p);
    I.bind_sampler(0, I.coc); I.bind_sampler(1, I.doft); I.bind_sampler(2, final_tex); I.bind_sampler(3, I.white2);
    I.bind_image(0, I.dofo, GL_RGBA32F, GL_WRITE_ONLY);
    Impl::dispatch2(W, H);
    final_tex = I.dofo;
    if (s.verbose) std::fprintf(stderr, "AKIŞ-py DOF: K %.2f odak %.3f f %.4f sensör %.4f maks %.1f\n", K, zf, f, sensor, maxc);
  }
  glFinish();
  stats_.t_render = now_s() - tr0;
  // ---------------------------------------------- geri okuma + renk yönetimi (Blender'dan pişirilmiş LUT)
  std::vector<float> lin(size_t(W) * H * 4);
  glBindTexture(GL_TEXTURE_2D, final_tex);
  glPixelStorei(GL_PACK_ALIGNMENT, 4);
  glGetTexImage(GL_TEXTURE_2D, 0, GL_RGBA, GL_FLOAT, lin.data());
  if (s.linear_out) *s.linear_out = lin;   // alt satır önce (Blender düzeni)
  if (s.aux_out) {   // harici süzgeç yardımcıları: normal (xyz) + albedo (rgb), alt satır önce
    std::vector<float> nn(size_t(W) * H * 4), aa(size_t(W) * H * 4);
    glBindTexture(GL_TEXTURE_2D, I.g.N); glGetTexImage(GL_TEXTURE_2D, 0, GL_RGBA, GL_FLOAT, nn.data());
    glBindTexture(GL_TEXTURE_2D, I.g.A); glGetTexImage(GL_TEXTURE_2D, 0, GL_RGBA, GL_FLOAT, aa.data());
    s.aux_out->resize(size_t(W) * H * 6);
    for (size_t k = 0; k < size_t(W) * H; ++k) for (int c = 0; c < 3; ++c) { (*s.aux_out)[k * 6 + c] = nn[k * 4 + c]; (*s.aux_out)[k * 6 + 3 + c] = aa[k * 4 + c]; }
  }
  rgba8.assign(size_t(W) * H * 4, 255);
  const Texture* lt = sc.view_lut >= 0 && size_t(sc.view_lut) < sc.textures.size() ? &sc.textures[size_t(sc.view_lut)] : nullptr;
  const int N = 33;
  const uint8_t* lp8 = nullptr; size_t ln = 0;
  if (lt && s.use_lut && lt->w == N * N && lt->h == N && !lt->hdr) lp8 = sc.store.lock(lt->data, &ln);
  const float lo = sc.lut_lo != 0 ? sc.lut_lo : -12.0f, hi = sc.lut_hi != 0 ? sc.lut_hi : 10.0f;
  auto lut_at = [&](int r, int g2, int b2, int c) { return float(lp8[((size_t(N - 1 - g2) * (N * N)) + size_t(b2) * N + r) * 4 + c]); };
  for (int y = 0; y < H; ++y)
    for (int x = 0; x < W; ++x) {
      const float* c = &lin[(size_t(H - 1 - y) * W + x) * 4];
      uint8_t* o = &rgba8[(size_t(y) * W + x) * 4];
      if (lp8) {
        float idx[3]; int i0[3]; float fr[3];
        for (int k = 0; k < 3; ++k) {
          float v = std::max(c[k], 0.0f), e0 = std::exp2(lo);
          idx[k] = v <= e0 ? v / e0 : 1.0f + (std::log2(v) - lo) / (hi - lo) * (N - 2);
          idx[k] = std::min(std::max(idx[k], 0.0f), float(N - 1));
          i0[k] = std::min(int(idx[k]), N - 2); fr[k] = idx[k] - i0[k];
        }
        for (int ch = 0; ch < 3; ++ch) {
          float acc = 0;
          for (int cb = 0; cb < 2; ++cb) for (int cg = 0; cg < 2; ++cg) for (int cr = 0; cr < 2; ++cr) {
            float w = (cb ? fr[2] : 1 - fr[2]) * (cg ? fr[1] : 1 - fr[1]) * (cr ? fr[0] : 1 - fr[0]);
            acc += w * lut_at(i0[0] + cr, i0[1] + cg, i0[2] + cb, ch);
          }
          o[ch] = uint8_t(std::min(255.0f, acc + 0.5f));
        }
      } else {
        for (int k = 0; k < 3; ++k) { float v = std::min(std::max(c[k], 0.0f), 1.0f); v = v <= 0.0031308f ? v * 12.92f : 1.055f * std::pow(v, 1 / 2.4f) - 0.055f; o[k] = uint8_t(v * 255 + 0.5f); }
      }
    }
  if (lp8) sc.store.unlock(lt->data);
  stats_.t_total = now_s() - t0;
  GLenum ge = glGetError();
  if (ge) { if (err) *err = "GL hatası 0x" + std::to_string(ge); return false; }
  return true;
}

}  // namespace akis
