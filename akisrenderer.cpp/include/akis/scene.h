// AKIŞ — sahne tanımı (Blender'dan, USD'den ya da C API'den doldurulur). CC0 1.0 — kamu malı.
// Büyük diziler (köşeler, indeksler, dokular) Store'da tutulur: --low-ram ile otomatik sıkıştırılır.
#pragma once
#include <string>
#include <vector>
#include "akis/math.h"
#include "akis/store.h"

namespace akis {

struct Texture {
  int w = 0, h = 0;
  bool srgb = true;
  bool hdr = false;            // true: RGBA32F, false: RGBA8
  Store::Id data = Store::kNone;
  std::string name;
};

struct GlslAttr { std::string name; int ncomp = 1, off = 0; };
struct Material {
  float base[4] = {0.8f, 0.8f, 0.8f, 1.0f};
  float rough = 0.5f, metal = 0.0f, ior = 1.5f;
  float emit[3] = {0, 0, 0};
  float opacity = 1.0f;
  float uv_xf[4] = {1, 1, 0, 0};
  // düğüm ağacı malzemesi (AKIŞ Python motorunun derleyicisi): Cl surf_eval() kaynağı; boşsa önizleme yüzeyi kullanılır
  std::string glsl;
  std::vector<float> glsl_params;    // vec4 x n (mp.p[])
  std::vector<int> glsl_tex;         // mtex0..7
  std::vector<GlslAttr> glsl_attrs;  // G_attr (0-3) / G_attr2 (4-5) kanalları
  bool glsl_hair = false;
  // Python motorunun malzeme sınıfı: 0 opak, 1 sıvı (kırılan), 2 ince (saydam), 3 hacim; facing: ince yüzey kenar kipi
  int kind = 0, facing = 0;
  float sss = 0.0f, spec = 0.5f;   // UsdTransform2d: uv * ölçek + öteleme
  float transmission = 0.0f;   // >0: kırılan cisim (cam/sıvı); taban rengi = absorb_dist mesafesindeki geçirgenlik
  float absorb_dist = 1.0f;
  int tex_base = -1, tex_rough = -1, tex_metal = -1, tex_normal = -1, tex_emit = -1, tex_occl = -1;
  int rough_channel = 0, metal_channel = 0;   // tek kanallı doku girişleri hangi kanaldan okunur (r,g,b,a)
  std::string name;
};

struct Mesh {
  uint32_t nverts = 0, nidx = 0;
  Store::Id pos = Store::kNone, nor = Store::kNone, uv = Store::kNone, idx = Store::kNone;
  Store::Id attr = Store::kNone;   // köşe başına 6 float (düğüm malzemesi öznitelikleri), isteğe bağlı
  V3 bmin, bmax;
  std::string name;
  uint64_t version = 0;        // içerik değişince artar (GPU önbelleği yeniden yükler)
};

struct Instance {
  int mesh = -1, material = -1;
  M4 xform = M4::identity();
  bool shadow = true, camera = true;
};

struct Light {
  enum Type { Distant = 0, Sphere = 1, Rect = 2, Disk = 3 } type = Distant;
  V3 color{1, 1, 1};
  float intensity = 1.0f;      // Distant: ışınım (W/m²); diğerleri: yüzey parlaklığı (radyans)
  float radius = 0.1f;         // Sphere/Disk
  float width = 1.0f, height = 1.0f;   // Rect
  float angle = 0.53f;         // Distant: açısal çap (derece)
  float cone = 180.0f, softness = 0.0f;  // ShapingAPI: koni açısı (derece)
  M4 xform = M4::identity();   // ışık -Z yönüne bakar
  bool shadow = true;
  float diffuse = 1.0f, specular = 1.0f;   // UsdLux inputs:diffuse / inputs:specular çarpanları
};

struct Camera {
  M4 xform = M4::identity();   // kamera -> dünya; kamera -Z yönüne bakar, +Y yukarı
  float fov_y = 0.8f;          // radyan
  float near_ = 0.05f, far_ = 1000.0f;
  float fstop = 0.0f;          // 0 = DOF yok
  float focus = 5.0f;
  float aperture_v = 24.0f;    // dikey film (mm)
  float aperture_h = 0.0f;     // >0: yatay film; çıktı en-boy oranı farklıysa yatay görüş açısı korunur (Blender sensör sığdırma)
  bool ortho = false;
  float ortho_h = 10.0f;
};

struct Environment {
  V3 color{0.05f, 0.05f, 0.06f};
  float intensity = 1.0f;
  int tex = -1;                // eş-dikdörtgen HDR
  M4 xform = M4::identity();
  bool present = false;        // sahnede açıkça tanımlı (DomeLight)
  int bg_tex = -1;             // kamera ışınlarının gördüğü arka plan (Light Path ile ayrılmış dünya)
  float bg_intensity = 1.0f;
};

// saç/tel eğrileri: noktalar (xyz + yarıçap, nesne uzayı) ve eğri başına nokta sayısı; çocuk teller GPU'da üretilir
struct Curves {
  uint32_t npts = 0, ncurves = 0;
  Store::Id pts = Store::kNone;      // float4 x npts
  Store::Id counts = Store::kNone;   // uint32 x ncurves
  int material = -1;
  M4 xform = M4::identity();
  int children = 0;                  // ana tel başına çocuk
  float child_radius = 0.0f, clump = 0.0f;
  V3 bmin, bmax;
  uint64_t version = 0;
  bool shadow = true;
  // Blender saç sistemi (akis:hairU varsa): tüm kılavuzlar hK noktalı; çocuklar GPU'da türetilir
  std::vector<float> root_uv;        // isteğe bağlı: tel başına kök UV'si (2 float)
  std::vector<float> hattr;          // isteğe bağlı: kılavuz başına malzeme öznitelikleri (8 float: G_attr.xyzw + G_attr2.xy + 2 boş)
  std::vector<float> hu;             // 18 x vec4 parametre (Python motorundaki hA.. düzeni)
  float hgenm[16] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1};   // generated dönüşümü (satır düzeni)
  Store::Id hdata = Store::kNone;    // float4: kılavuz 5n + yüzey üçgeni 11T
  uint32_t hK = 0, hT = 0, hcount = 0;
  int hmask[2] = {-1, -1};
  bool blender_hair() const { return !hu.empty() && hK >= 2; }
};

// küresel sis (dünya hacmi): yoğunluk (1/birim), yükseklik sönümü (0 = düzgün), taban yüksekliği (Y-yukarı dünya)
struct Fog {
  float density = 0.0f, height_falloff = 0.0f, base = 0.0f, anisotropy = 0.2f;
  V3 color{1, 1, 1}, emission{0, 0, 0};
};
// yerel sis hacmi: birim küp [-1,1]^3 -> dünya (xform), yumuşak kenarlı
struct FogVolume {
  M4 xform = M4::identity();
  float density = 1.0f, anisotropy = 0.0f;
  V3 color{1, 1, 1}, emission{0, 0, 0};
};

struct Scene {
  Store store;
  std::vector<Mesh> meshes;
  std::vector<Material> materials;
  std::vector<Texture> textures;
  std::vector<Instance> instances;
  std::vector<Light> lights;
  Camera camera;
  bool has_camera = false;
  double time_start = __builtin_nan(""), time_end = __builtin_nan("");   // sahnenin zaman aralığı (zaman kodu)
  double time_codes_per_second = 24.0;
  Environment env;
  Fog fog;
  std::vector<FogVolume> volumes;
  std::vector<Curves> curves;
  bool z_up = false;           // USD upAxis
  float meters_per_unit = 1.0f;
  int view_lut = -1;             // renk yönetimi LUT'u (33^3, log2 girişli)
  float lut_lo = -12.0f, lut_hi = 10.0f;
  std::string view_transform;    // Blender görünüm dönüşümü ("Standard" analitik uygulanır; diğerleri LUT ile)
  float view_exposure = 0.0f, view_gamma = 1.0f;

  void bounds(V3& lo, V3& hi) const;
  void free_all();
  // eğri ekle (pts4: x,y,z,yarıçap); sınırlar hesaplanır
  int add_curves(const float* pts4, uint32_t npts, const uint32_t* counts, uint32_t ncurves, int material, const M4& xform);             // tüm blokları bırak (sızıntı yok)
  // dünya düğüm ağacının GLSL'i (Python motorunun compile_world'ü): parametreler vec4 dizisi, görüntüler doku kimliği
  std::string world_glsl;
  std::vector<float> world_params;
  std::vector<int> world_tex;
  V3 world_color{0.05f, 0.05f, 0.05f};
  float world_fog = 0.0f;
};

}  // namespace akis
