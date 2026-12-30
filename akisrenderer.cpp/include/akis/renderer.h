// AKIŞ — GPU görüntüleme motoru (OpenGL 4.5, başsız EGL). CC0 1.0 — kamu malı.
#pragma once
#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>
#include "akis/scene.h"

namespace akis {

struct RenderSettings {
  enum class Denoiser { None, Native };

  int width = 1920, height = 1080;
  int iterations = 32;          // biriktirilen yineleme (örnek) sayısı
  bool superfast = false;       // iki aşamalı kip: tek yineleme + kenar yumuşatma (genelde yerel süzgeçle)
  Denoiser denoiser = Denoiser::None;
  bool low_vram = false;        // gölge 1024, GI 64, doku kenarı en çok 1024
  int gi_res = 0;               // voksel ızgarası (0 = otomatik: 128, düşük VRAM 64)
  int shadow_res = 0;           // gölge karosu (0 = otomatik: 2048, düşük VRAM 1024)
  float hair_blur = 0.35f;      // saç birleştirme (0 = kapalı)
  bool dof = true;              // kameranın alan derinliği
  bool use_lut = true;          // sahnenin renk yönetimi LUT'u
  int debug_view = 0;           // 0 son görüntü; 1 albedo, 2 normal, 3 doğrudan ışık, 4 dolaylı ışık, 5 AO
  bool verbose = false;
  std::vector<float>* linear_out = nullptr;   // doluysa: doğrusal HDR RGBA32F, alt satır önce
  std::vector<float>* aux_out = nullptr;      // doluysa: piksel başına normal xyz + albedo rgb (harici süzgeç), alt satır önce
};

struct RenderStats {
  double t_upload = 0, t_shadow = 0, t_gi = 0, t_render = 0, t_total = 0;
  int draws = 0, shadow_layers = 0;
  size_t hair_strands = 0;
};

class Renderer {
 public:
  Renderer();
  ~Renderer();
  Renderer(const Renderer&) = delete;
  Renderer& operator=(const Renderer&) = delete;
  // GPU bağlamını kurar (EGL, pencere yok) ve shader'ları derler
  bool init(std::string* err, bool verbose = false);
  // rgba8 = width*height*4, üst satır ilk (sahnenin renk yönetimi LUT'u uygulanmış)
  bool render(Scene& scene, const RenderSettings& s, std::vector<uint8_t>& rgba8, std::string* err);
  void release();
  const RenderStats& stats() const { return stats_; }

 private:
  struct Impl;
  std::unique_ptr<Impl> d_;
  RenderStats stats_;
};

}  // namespace akis
