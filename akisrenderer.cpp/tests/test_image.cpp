// AKIŞ — görüntü okuyucu testi: Blender'ın yazdığı EXR'leri bilinen desenle karşılaştırır. CC0 1.0
#include <chrono>
#include <cmath>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <string>
#include "akis/image.h"

int main(int argc, char** argv) {
  if (argc > 2 && std::string(argv[1]) == "--load") {   // tek dosya: süre + boyut (bozuk dosya testi için)
    akis::Image img;
    std::string err;
    auto t0 = std::chrono::steady_clock::now();
    bool ok = akis::load_image_file(argv[2], img, &err);
    double t = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    std::printf("%s %dx%d %.3f s %s\n", ok ? "tamam" : "hata", img.w, img.h, t, err.c_str());
    return ok ? 0 : 1;
  }
  std::string dir = argc > 1 ? argv[1] : "tests/exr";
  const char* codecs[] = {"NONE", "RLE", "ZIPS", "ZIP", "PIZ"};
  int fails = 0;
  for (const char* depth : {"16", "32"})
    for (const char* c : codecs) {
      std::string f = dir + "/t_" + c + "_" + depth + ".exr";
      akis::Image img;
      std::string err;
      if (!akis::load_image_file(f, img, &err)) { std::printf("%-28s HATA: %s\n", f.c_str(), err.c_str()); ++fails; continue; }
      const int W = 173, H = 61;
      double maxe = 0;
      if (img.w != W || img.h != H) { std::printf("%s boyut %dx%d\n", f.c_str(), img.w, img.h); ++fails; continue; }
      for (int y = 0; y < H; ++y)
        for (int x = 0; x < W; ++x) {
          // Blender pikselleri alt satırdan başlar; EXR üst satırdan
          int by = H - 1 - y;
          float ref[4] = {x / float(W - 1) * 4.0f, by / float(H - 1), ((x * 7 + by * 13) % 17) / 16.0f, 0.25f + 0.5f * ((x + by) % 2)};
          for (int k = 0; k < 4; ++k) {
            double e = std::fabs(img.rgbaf[(size_t(y) * W + x) * 4 + k] - ref[k]) / std::max(1.0f, std::fabs(ref[k]));
            maxe = std::max(maxe, e);
          }
        }
      bool ok = maxe < (depth[0] == '1' ? 1e-3 : 1e-6);
      if (!ok) ++fails;
      std::printf("%-30s %s  en büyük göreli hata %.2e\n", f.c_str(), ok ? "GEÇTİ" : "KALDI", maxe);
    }
  // JPEG: başvuru çözücüsünün (ImageMagick/libjpeg) PNG çıktısıyla karşılaştır; IDCT yuvarlama farkı beklenir
  std::string jd = argc > 2 ? argv[2] : "tests/jpeg";
  for (const char* nm : {"temel_420", "temel_422", "temel_444", "asamali_420", "asamali_444", "gri", "gri_asamali", "restart", "cmyk"}) {
    akis::Image a, b;
    std::string e1, e2;
    bool ok1 = akis::load_image_file(jd + "/" + nm + ".jpg", a, &e1), ok2 = akis::load_image_file(jd + "/" + nm + "_ref.png", b, &e2);
    if (!ok1 || !ok2 || a.w != b.w || a.h != b.h) { std::printf("%-14s HATA: %s %s\n", nm, e1.c_str(), e2.c_str()); ++fails; continue; }
    double sum = 0; int mx = 0;
    for (size_t i = 0; i < a.rgba8.size(); i += 4)
      for (int k = 0; k < 3; ++k) { int dd = std::abs(int(a.rgba8[i + k]) - int(b.rgba8[i + k])); sum += dd; mx = std::max(mx, dd); }
    double mean = sum / (a.rgba8.size() / 4 * 3);
    bool ok = mean < 1.0 && mx <= (std::string(nm) == "cmyk" ? 24 : 12);
    if (!ok) ++fails;
    std::printf("%-14s %dx%d %s  ortalama fark %.3f, en büyük %d\n", nm, a.w, a.h, ok ? "GEÇTİ" : "KALDI", mean, mx);
  }
  std::printf(fails ? "%d BAŞARISIZ\n" : "HEPSİ GEÇTİ\n", fails);
  return fails ? 1 : 0;
}
