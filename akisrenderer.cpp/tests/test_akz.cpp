// AKZ gidiş-dönüş ve hız testi. CC0 1.0
#include "akis/compress.h"
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <random>
#include <vector>
using namespace akis;
static int check(const char* name, const std::vector<uint8_t>& d, bool sh) {
  auto t0 = std::chrono::steady_clock::now();
  auto p = akz::pack(d.data(), d.size(), sh);
  auto t1 = std::chrono::steady_clock::now();
  std::vector<uint8_t> o;
  bool ok = akz::unpack(p.data(), p.size(), o) && o == d;
  auto t2 = std::chrono::steady_clock::now();
  double c = std::chrono::duration<double>(t1 - t0).count(), u = std::chrono::duration<double>(t2 - t1).count();
  double mb = d.size() / 1048576.0;
  std::printf("%-28s %s oran %.3f  sıkıştır %.0f MB/s  aç %.0f MB/s\n", name, ok ? "TAMAM" : "HATA ", double(p.size()) / d.size(), mb / c, mb / u);
  return ok ? 0 : 1;
}
int main() {
  int bad = 0;
  std::mt19937 rng(7);
  std::vector<uint8_t> rnd(8 << 20); for (auto& b : rnd) b = rng();
  bad += check("rastgele 8MB", rnd, false);
  std::vector<uint8_t> txt; const char* s = "def Mesh \"Cube\" { float3[] points = [(0, 0, 0), (1, 0, 0)] }\n";
  while (txt.size() < (8 << 20)) txt.insert(txt.end(), s, s + std::strlen(s));
  bad += check("metin 8MB", txt, false);
  // köşe verisi benzeri: düzgün bir yüzeyin konumları (float)
  std::vector<float> pos; for (int i = 0; i < 700000; ++i) { float u = i * 0.001f; pos.push_back(std::sin(u)); pos.push_back(std::cos(u * 0.7f)); pos.push_back(u * 0.01f); }
  std::vector<uint8_t> pb(reinterpret_cast<uint8_t*>(pos.data()), reinterpret_cast<uint8_t*>(pos.data()) + pos.size() * 4);
  bad += check("float konum (karıştırmasız)", pb, false);
  bad += check("float konum (karıştırmalı)", pb, true);
  std::vector<uint8_t> img(2048 * 2048 * 4); for (size_t i = 0; i < img.size(); ++i) img[i] = uint8_t((i / 4 % 2048) / 8 + ((i / 4 / 2048) / 16) * 3);
  bad += check("degrade görüntü 16MB", img, false);
  for (int n : {0, 1, 5, 13, 64, 1000}) { std::vector<uint8_t> t(n, 'a'); for (int i = 0; i < n; i += 3) t[i] = rng(); bad += check(("kısa " + std::to_string(n)).c_str(), t, false); }
  std::printf(bad ? "BAŞARISIZ %d\n" : "HEPSİ GEÇTİ\n", bad);
  return bad;
}
