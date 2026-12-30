// AKIŞ — USD/USDZ sahne görüntüleme komut satırı aracı (Blender gerekmez). CC0 1.0 — kamu malı.
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include "akis/image.h"
#include "akis/renderer.h"
#include "akis/usd.h"

static void usage() {
  std::puts(
      "kullanım: akis-render -p SAHNE.usdc|.usda|.usdz [seçenekler]\n"
      "\n"
      "  -p, --project YOL      sahne dosyası (bayraksız ilk argüman da kabul edilir)\n"
      "  -o, --output YOL       çıktı: .png (varsayılan akis.png), .pfm (doğrusal HDR) ya da .mp4 (ffmpeg gerekir)\n"
      "                         kare aralığında görüntü adı %d biçimi içermeli: kare_%04d.png\n"
      "  -d, --dimensions GxY   çözünürlük, örn. 1920x1080 (varsayılan)\n"
      "  -i, --iterations N     biriktirilen yineleme sayısı (32)\n"
      "  -s, --superfast        iki aşamalı kip: tek yineleme + yerel süzgeç + kenar yumuşatma\n"
      "      --denoiser AD      none | native | blender  (varsayılan: süper hızlıda native, değilse none;\n"
      "                         blender yalnızca Blender köprüsünden kullanılabilir)\n"
      "  -f, --frame N | A-B    tek kare ya da kare aralığı (zaman kodu; varsayılan: sahnenin ilk karesi)\n"
      "      --fps N            kare hızı: aralık bu hızla örneklenir (sahnenin zaman kodu/saniye değerine göre)\n"
      "                         ve .mp4 çıktısının hızı olur (varsayılan: sahnenin hızı)\n"
      "      --camera /Yol      kullanılacak kamera prim'i\n"
      "      --variant küme=değer  USD varyant seçimi (tekrarlanabilir)\n"
      "      --low-ram          RAM'in %20'si ham, kalanı sıkıştırılmış (AKZ)\n"
      "      --low-vram         gölge 1024, GI 64, doku kenarı en çok 1024\n"
      "      --no-dof           kameranın alan derinliğini kapat\n"
      "      --aov AD           albedo | normal | direct | indirect | ao (ara çıktı görünümü)\n"
      "  -v, --verbose          ayrıntılı çıktı (süreler, bellek)\n"
      "  -h, --help             bu yardım\n"
      "      --version          sürüm");
}

static size_t rss_bytes() {
  std::ifstream f("/proc/self/statm");
  size_t a = 0, b = 0;
  f >> a >> b;
  return b * 4096;
}

static bool ends_with(const std::string& s, const char* e) {
  size_t n = std::strlen(e);
  if (s.size() < n) return false;
  for (size_t i = 0; i < n; ++i) if (std::tolower(static_cast<unsigned char>(s[s.size() - n + i])) != e[i]) return false;
  return true;
}

// doğrusal RGB, alt satır önce (PFM düzeni)
static bool write_pfm(const std::string& path, int w, int h, const std::vector<float>& lin) {
  FILE* fp = std::fopen(path.c_str(), "wb");
  if (!fp) return false;
  std::fprintf(fp, "PF\n%d %d\n-1.0\n", w, h);
  std::vector<float> row(size_t(w) * 3);
  for (int y = 0; y < h; ++y) {
    for (int x = 0; x < w; ++x) for (int c = 0; c < 3; ++c) row[size_t(x) * 3 + c] = lin[(size_t(y) * w + x) * 4 + c];
    std::fwrite(row.data(), 4, row.size(), fp);
  }
  return std::fclose(fp) == 0;
}

int main(int argc, char** argv) {
  std::string in, out = "akis.png", camera, denoiser_arg;
  akis::RenderSettings rs;
  bool low_ram = false;
  double f0 = __builtin_nan(""), f1 = __builtin_nan(""), fps = 0;
  akis::usd::VariantSel vsel;
  for (int i = 1; i < argc; ++i) {
    std::string a = argv[i];
    auto next = [&]() -> const char* { if (i + 1 >= argc) { std::fprintf(stderr, "%s değer ister\n", a.c_str()); std::exit(2); } return argv[++i]; };
    if (a == "-p" || a == "--project") in = next();
    else if (a == "-o" || a == "--output") out = next();
    else if (a == "-d" || a == "--dimensions" || a == "--dimentions") {
      std::string v = next();
      int w = 0, h = 0;
      if (std::sscanf(v.c_str(), "%dx%d", &w, &h) != 2 || w < 16 || h < 16 || w > 16384 || h > 16384) { std::fprintf(stderr, "geçersiz çözünürlük: %s (örn. 1920x1080)\n", v.c_str()); return 2; }
      rs.width = w; rs.height = h;
    }
    else if (a == "-i" || a == "--iterations") { rs.iterations = std::atoi(next()); if (rs.iterations < 1) { std::fprintf(stderr, "yineleme sayısı en az 1\n"); return 2; } }
    else if (a == "-s" || a == "--superfast") rs.superfast = true;
    else if (a == "--denoiser") denoiser_arg = next();
    else if (a == "-f" || a == "--frame") {
      std::string v = next();
      size_t d = v.find('-', 1);
      if (d == std::string::npos) f0 = f1 = std::atof(v.c_str());
      else { f0 = std::atof(v.substr(0, d).c_str()); f1 = std::atof(v.substr(d + 1).c_str()); }
      if (!(f1 >= f0)) { std::fprintf(stderr, "geçersiz kare aralığı: %s\n", v.c_str()); return 2; }
    }
    else if (a == "--fps") { fps = std::atof(next()); if (!(fps > 0)) { std::fprintf(stderr, "geçersiz --fps\n"); return 2; } }
    else if (a == "--camera") camera = next();
    else if (a == "--variant") { std::string kv = next(); size_t e = kv.find('='); if (e != std::string::npos) vsel[kv.substr(0, e)] = kv.substr(e + 1); }
    else if (a == "--low-ram") low_ram = true;
    else if (a == "--low-vram") rs.low_vram = true;
    else if (a == "--no-dof") rs.dof = false;
    else if (a == "--aov") {
      std::string v = next();
      const char* names[] = {"albedo", "normal", "direct", "indirect", "ao"};
      rs.debug_view = 0;
      for (int k = 0; k < 5; ++k) if (v == names[k]) rs.debug_view = k + 1;
      if (!rs.debug_view) { std::fprintf(stderr, "bilinmeyen --aov: %s\n", v.c_str()); return 2; }
    }
    else if (a == "-v" || a == "--verbose") rs.verbose = true;
    else if (a == "-h" || a == "--help") { usage(); return 0; }
    else if (a == "--version") { std::puts("AKIŞ 3.0.0"); return 0; }
    else if (!a.empty() && a[0] == '-') { std::fprintf(stderr, "bilinmeyen seçenek: %s\n", a.c_str()); usage(); return 2; }
    else if (in.empty()) in = a;
    else { std::fprintf(stderr, "fazla argüman: %s\n", a.c_str()); return 2; }
  }
  if (in.empty()) { usage(); return 2; }
  if (denoiser_arg.empty()) rs.denoiser = rs.superfast ? akis::RenderSettings::Denoiser::Native : akis::RenderSettings::Denoiser::None;
  else if (denoiser_arg == "none") rs.denoiser = akis::RenderSettings::Denoiser::None;
  else if (denoiser_arg == "native") rs.denoiser = akis::RenderSettings::Denoiser::Native;
  else if (denoiser_arg == "blender") { std::fprintf(stderr, "--denoiser blender yalnızca Blender köprüsünden kullanılabilir (komut satırında: none | native)\n"); return 2; }
  else { std::fprintf(stderr, "bilinmeyen --denoiser: %s (none | native | blender)\n", denoiser_arg.c_str()); return 2; }

  akis::Scene sc;
  if (low_ram) sc.store.set_budget(akis::Store::physical_memory() / 5);
  akis::usd::SeqCache cache;
  akis::usd::LoadOptions lo;
  lo.camera = camera; lo.variants = vsel; lo.cache = &cache; lo.profile = rs.verbose;
  std::string err;

  // ilk yükleme: zaman aralığı ve hız sahneden okunur
  lo.time = std::isnan(f0) ? __builtin_nan("") : f0;
  auto t0 = std::chrono::steady_clock::now();
  if (!akis::usd::load(in, sc, lo, &err)) { std::fprintf(stderr, "AKIŞ: yüklenemedi: %s\n", err.c_str()); return 1; }
  double t_first_load = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
  const double tcps = sc.time_codes_per_second > 0 ? sc.time_codes_per_second : 24.0;
  if (rs.verbose && sc.has_camera)
    std::printf("kamera: fov_y %.2f°, açıklık %.3f/%.3f, fStop %.2f, odak %.3f, yakın %.3f uzak %.1f%s\n", sc.camera.fov_y * 57.2958f, sc.camera.aperture_v,
                sc.camera.aperture_h, sc.camera.fstop, sc.camera.focus, sc.camera.near_, sc.camera.far_, sc.camera.ortho ? " (ortografik)" : "");
  if (std::isnan(f0)) { f0 = f1 = std::isnan(sc.time_start) ? 0.0 : sc.time_start; }
  if (fps <= 0) fps = tcps;
  const double step = tcps / fps;   // kare başına zaman kodu
  const bool seq = f1 > f0;
  const bool mp4 = ends_with(out, ".mp4"), pfm = ends_with(out, ".pfm");
  if (seq && !mp4 && out.find('%') == std::string::npos) { std::fprintf(stderr, "kare aralığında çıktı adı %%d biçimi içermeli (örn. kare_%%04d.png) ya da .mp4 olmalı\n"); return 2; }
  if (mp4 && pfm) return 2;

  akis::Renderer r;
  if (!r.init(&err, rs.verbose)) { std::fprintf(stderr, "AKIŞ: GPU: %s\n", err.c_str()); return 1; }
  FILE* video = nullptr;
  if (mp4) {
    char cmd[2048];
    std::snprintf(cmd, sizeof cmd, "ffmpeg -y -loglevel error -f rawvideo -pix_fmt rgba -s %dx%d -r %g -i - -c:v libx264 -pix_fmt yuv420p -crf 16 \"%s\"",
                  rs.width, rs.height, fps, out.c_str());
    video = popen(cmd, "w");
    if (!video) { std::fprintf(stderr, "AKIŞ: ffmpeg başlatılamadı (.mp4 için ffmpeg gerekir)\n"); return 1; }
  }
  std::vector<uint8_t> px;
  std::vector<float> lin;
  double tot = 0;
  int nf = 0;
  for (int k = 0;; ++k) {
    const double t = f0 + k * step;
    if (t > f1 + 1e-6) break;
    auto a0 = std::chrono::steady_clock::now();
    double tl = 0;
    if (k > 0 || t != lo.time) {
      lo.time = t;
      if (!akis::usd::load(in, sc, lo, &err)) { std::fprintf(stderr, "AKIŞ: yüklenemedi (%g): %s\n", t, err.c_str()); return 1; }
      tl = std::chrono::duration<double>(std::chrono::steady_clock::now() - a0).count();
    } else tl = t_first_load;
    auto a1 = std::chrono::steady_clock::now();
    rs.linear_out = pfm ? &lin : nullptr;
    if (!r.render(sc, rs, px, &err)) { std::fprintf(stderr, "AKIŞ: çizim (%g): %s\n", t, err.c_str()); return 1; }
    auto a2 = std::chrono::steady_clock::now();
    bool ok = true;
    if (video) ok = std::fwrite(px.data(), 1, px.size(), video) == px.size();
    else {
      char name[2048];
      if (seq) std::snprintf(name, sizeof name, out.c_str(), int(std::lround(t)));
      else std::snprintf(name, sizeof name, "%s", out.c_str());
      ok = pfm ? write_pfm(name, rs.width, rs.height, lin) : akis::write_png(name, rs.width, rs.height, px.data());
    }
    if (!ok) { std::fprintf(stderr, "AKIŞ: yazılamadı\n"); return 1; }
    double tr = std::chrono::duration<double>(a2 - a1).count();
    tot += tl + tr; ++nf;
    if (seq || rs.verbose) {
      const auto& st = r.stats();
      std::printf("KARE %g: yükleme %.2f s, çizim %.2f s (gölge %.2f, GI %.2f) | saç %.2fM tel | RSS %.0f MB\n", t, tl, tr, st.t_shadow, st.t_gi,
                  st.hair_strands / 1e6, rss_bytes() / 1048576.0);
      std::fflush(stdout);
    }
  }
  if (video && pclose(video) != 0) { std::fprintf(stderr, "AKIŞ: ffmpeg hata verdi\n"); return 1; }
  if (seq) std::printf("TOPLAM %d kare, %.1f s (kare başına %.2f s)\n", nf, tot, tot / std::max(nf, 1));
  r.release();
  sc.free_all();
  return 0;
}
