/* AKIŞ — C arayüzü (Blender köprüsü, Python ctypes ve diğer diller için). CC0 1.0 — kamu malı.
 * Matrisler sütun-öncelikli 4x4 (OpenGL sırası), nesne -> dünya. Kamera -Z yönüne bakar, +Y yukarı.
 * Tüm işlevler 0 = başarı / >=0 kimlik, <0 = hata döndürür. */
#ifndef AKIS_H
#define AKIS_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif

typedef struct akis_scene akis_scene;
typedef struct akis_renderer akis_renderer;

typedef struct {
  float base[4];
  float rough, metal, ior, opacity;
  float emit[3];
  int tex_base, tex_rough, tex_metal, tex_normal, tex_emit, tex_occl;   /* -1 = yok */
  int rough_channel, metal_channel;
  float transmission, absorb_dist;   /* kırılma: 0..1, taban renginin geçerli olduğu mesafe */
} akis_material;

typedef struct {
  int type;              /* 0 uzak (güneş), 1 küre/nokta, 2 dikdörtgen, 3 disk */
  float color[3];
  float intensity;       /* uzak: ışınım; diğerleri: yüzey parlaklığı */
  float radius, width, height, angle_deg, cone_deg, softness;
  float xform[16];
  int shadow;
} akis_light;

typedef struct {
  int width, height;
  int iterations;          /* biriktirilen yineleme (örnek) sayısı */
  int superfast;           /* 1 = iki aşamalı kip: tek yineleme + kenar yumuşatma */
  int denoiser;            /* AKIS_DENOISER_NONE / AKIS_DENOISER_NATIVE */
  int low_vram;            /* gölge 1024, GI 64, doku kenarı <= 1024 */
  int gi_res, shadow_res;  /* 0 = otomatik */
  float hair_blur;         /* saç birleştirme (0 = kapalı) */
  int dof, use_lut;        /* alan derinliği, sahnenin renk yönetimi LUT'u */
} akis_settings;
enum { AKIS_DENOISER_NONE = 0, AKIS_DENOISER_NATIVE = 1 };

const char* akis_version(void);
void akis_default_settings(akis_settings* s);
/* toplam fiziksel RAM (bayt) — --low-ram bütçesi için */
size_t akis_physical_memory(void);

akis_scene* akis_scene_new(size_t ram_budget_bytes);   /* 0 = sınırsız; --low-ram: RAM/5 */
void akis_scene_free(akis_scene* s);
void akis_scene_clear(akis_scene* s);
void akis_scene_set_ram_budget(akis_scene* s, size_t bytes);
int akis_scene_load_usd(akis_scene* s, const char* path, const char* camera, char* err, int errlen);
void akis_scene_set_up_axis_z(akis_scene* s, int z_up);

int akis_add_mesh(akis_scene* s, const float* pos, const float* nor, const float* uv, uint32_t nverts, const uint32_t* idx, uint32_t nidx);
/* fark motoru: aynı boyutta yerinde güncelle (yeni ayırma yok); boyut değişirse yeniden kurar */
int akis_update_mesh(akis_scene* s, int mesh, const float* pos, const float* nor, const float* uv, uint32_t nverts, const uint32_t* idx, uint32_t nidx);
/* mesh belleğini tamamen bırak (silinen nesneler; kimlik yeniden kullanılabilir) */
void akis_drop_mesh(akis_scene* s, int mesh);
int akis_add_texture(akis_scene* s, int w, int h, const void* pixels, int hdr, int srgb);   /* hdr: RGBA32F, değilse RGBA8; üst satır ilk */
int akis_add_material(akis_scene* s, const akis_material* m);
int akis_set_material(akis_scene* s, int id, const akis_material* m);
void akis_default_material(akis_material* m);
int akis_add_instance(akis_scene* s, int mesh, int material, const float* xform16, int shadow, int camera);
int akis_set_instance(akis_scene* s, int id, const float* xform16);
void akis_clear_instances(akis_scene* s);
int akis_add_light(akis_scene* s, const akis_light* l);
void akis_drop_texture(akis_scene* s, int tex);
size_t akis_scene_ram_bytes(akis_scene* s);   /* mağaza: ham + sıkışık */
void akis_clear_lights(akis_scene* s);
/* aperture_v: dikey film açıklığı, USD gibi "sahne biriminin onda biri" (metre sahnede 24 mm -> 0.24) */
void akis_set_camera(akis_scene* s, const float* xform16, float fov_y, float clip_near, float clip_far, float fstop, float focus,
                     float aperture_v_mm, int ortho, float ortho_h);
void akis_set_environment(akis_scene* s, float r, float g, float b, float intensity, int tex, const float* xform16);

/* saç/tel eğrileri: pts4 = (x, y, z, yarıçap) x npts, counts = eğri başına nokta; çocuk teller GPU'da üretilir */
int akis_add_curves(akis_scene* s, const float* pts4, uint32_t npts, const uint32_t* counts, uint32_t ncurves, int material,
                    const float* xform16, int children, float child_radius, float clump, int shadow);
int akis_update_curves(akis_scene* s, int id, const float* pts4, uint32_t npts, const uint32_t* counts, uint32_t ncurves);
void akis_clear_curves(akis_scene* s);

/* küresel sis (dünya hacmi) ve yerel sis kutuları (birim küp [-1,1]^3 -> dünya) */
void akis_set_fog(akis_scene* s, float density, float height_falloff, float base, float anisotropy,
                  float r, float g, float b, float er, float eg, float eb);
int akis_add_fog_volume(akis_scene* s, const float* xform16, float density, float anisotropy,
                        float r, float g, float b, float er, float eg, float eb);
void akis_clear_fog_volumes(akis_scene* s);

akis_renderer* akis_renderer_new(char* err, int errlen);
void akis_renderer_free(akis_renderer* r);
/* rgba8: w*h*4 (üst satır ilk, sahnenin LUT'u uygulanmış) — NULL olabilir
 * linear: w*h*4 float (alt satır ilk, doğrusal HDR) — NULL olabilir
 * aux: w*h*6 float (alt satır ilk; normal xyz + albedo rgb, harici süzgeç için) — NULL olabilir */
int akis_render(akis_renderer* r, akis_scene* s, const akis_settings* st, uint8_t* rgba8, float* linear, float* aux, char* err, int errlen);
/* son çizimin istatistikleri: toplam, gölge, GI, çizim süresi (s), çizim çağrısı, saç teli, RAM ham/sıkışık (MB) */
void akis_last_stats(akis_renderer* r, akis_scene* s, double out[8]);
void akis_renderer_release(akis_renderer* r);

#ifdef __cplusplus
}
#endif
#endif
