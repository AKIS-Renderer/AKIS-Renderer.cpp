// AKIŞ — OpenEXR okuyucu (tarama satırlı; NONE, RLE, ZIPS, ZIP, PIZ). CC0 1.0 — kamu malı.
// Dosya düzeni (başlık öznitelikleri, kanal listesi, satır bloğu tablosu) ve sıkıştırma yöntemleri
// (bayt öngörücü + iç içe geçirme, PIZ: bit eşlemli arama tablosu + kanonik Huffman + 2B Haar benzeri dalgacık)
// biçimin gözlemlenen yapısından kendi uygulamamızdır; OpenEXR kitaplığından kod içermez.
#include <algorithm>
#include <cmath>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>
#include "akis/image.h"

namespace akis {
namespace {

struct Bad : std::runtime_error { using std::runtime_error::runtime_error; };

float half2f(uint16_t h) {
  uint32_t s = (h >> 15) & 1, e = (h >> 10) & 31, m = h & 1023, f;
  if (e == 0) {
    if (m == 0) f = s << 31;
    else { e = 1; while (!(m & 1024)) { m <<= 1; --e; } m &= 1023; f = (s << 31) | ((e + 112) << 23) | (m << 13); }
  } else if (e == 31) f = (s << 31) | 0x7F800000u | (m << 13);
  else f = (s << 31) | ((e + 112) << 23) | (m << 13);
  float r;
  std::memcpy(&r, &f, 4);
  return r;
}

template <class T> T rd(const uint8_t* p, size_t n, size_t off) {
  if (off > n || sizeof(T) > n - off) throw Bad("EXR: dosya sınırı");
  T v;
  std::memcpy(&v, p + off, sizeof(T));
  return v;
}

// ZIP/RLE ortak son işlem: fark öngörücüsünü geri al, iki yarıyı iç içe geçir
void unpredict(std::vector<uint8_t>& t) {
  for (size_t i = 1; i < t.size(); ++i) t[i] = uint8_t(t[i - 1] + t[i] - 128);
  std::vector<uint8_t> o(t.size());
  size_t half = (t.size() + 1) / 2;
  for (size_t i = 0, a = 0, b = half; i < t.size(); ++i) o[i] = (i & 1) ? t[b++] : t[a++];
  t.swap(o);
}

void rle_decode(const uint8_t* s, size_t n, std::vector<uint8_t>& out, size_t expect) {
  size_t i = 0;
  while (i < n && out.size() < expect) {
    int c = int8_t(s[i++]);
    if (c < 0) {
      size_t k = size_t(-c);
      if (i + k > n) throw Bad("EXR RLE taşması");
      out.insert(out.end(), s + i, s + i + k);
      i += k;
    } else {
      if (i >= n) throw Bad("EXR RLE taşması");
      out.insert(out.end(), size_t(c) + 1, s[i++]);
    }
  }
}

// ---------------------------------------------------------------- PIZ
struct Bits {   // en anlamlı bit önce
  const uint8_t* p; size_t n; size_t pos = 0;   // bit konumu
  uint32_t get(int k) {
    uint32_t v = 0;
    for (int i = 0; i < k; ++i) {
      size_t b = pos >> 3;
      if (b >= n) throw Bad("EXR Huffman: veri bitti");
      v = (v << 1) | ((p[b] >> (7 - (pos & 7))) & 1u);
      ++pos;
    }
    return v;
  }
};

// kanonik Huffman: kod uzunlukları tablosu (6 bit/simge, sıfır koşu kodları 59..63) -> çözme
void huf_decode(const uint8_t* s, size_t n, std::vector<uint16_t>& out, size_t count) {
  if (n < 20) throw Bad("EXR Huffman başlığı");
  uint32_t im = rd<uint32_t>(s, n, 0), iM = rd<uint32_t>(s, n, 4), nbits = rd<uint32_t>(s, n, 12);
  const uint32_t ENC = 65537;
  if (im >= ENC || iM >= ENC || im > iM) throw Bad("EXR Huffman aralığı");
  std::vector<uint8_t> len(ENC, 0);
  Bits tb{s + 20, n - 20};
  for (uint32_t i = im; i <= iM; ++i) {
    uint32_t l = tb.get(6);
    if (l == 63) {   // uzun sıfır koşusu
      uint32_t z = tb.get(8) + 6;
      if (i + z > iM + 1) throw Bad("EXR Huffman tablo koşusu");
      i += z - 1;
    } else if (l >= 59) {   // kısa sıfır koşusu
      uint32_t z = l - 59 + 2;
      if (i + z > iM + 1) throw Bad("EXR Huffman tablo koşusu");
      i += z - 1;
    } else len[i] = uint8_t(l);
  }
  size_t table_bytes = (tb.pos + 7) / 8;
  // kanonik kod başlangıçları: en uzun uzunluk 0'dan başlar, kısalara doğru (c + n) / 2
  uint64_t cnt[59] = {0}, start[59] = {0};
  for (uint32_t i = 0; i < ENC; ++i) if (len[i]) ++cnt[len[i]];
  uint64_t c = 0;
  for (int L = 58; L > 0; --L) { start[L] = c; c = (c + cnt[L]) >> 1; }
  std::vector<std::vector<uint32_t>> sym(59);   // uzunluk başına simgeler (artan sırada)
  for (uint32_t i = 0; i < ENC; ++i) if (len[i]) sym[len[i]].push_back(i);
  int minL = 59, maxL = 0;
  for (int L = 1; L <= 58; ++L) if (cnt[L]) { minL = std::min(minL, L); maxL = std::max(maxL, L); }
  Bits db{s + 20 + table_bytes, n - 20 - std::min(n - 20, table_bytes)};
  if (nbits > db.n * 8) throw Bad("EXR Huffman bit sayısı");
  out.clear();
  out.reserve(count);
  const uint32_t rlc = iM;   // koşu simgesi: ardından 8 bit tekrar sayısı
  while (out.size() < count && db.pos < nbits) {
    uint64_t v = 0;
    int L = 0;
    uint32_t symb = 0;
    bool ok = false;
    while (L < maxL) {
      v = (v << 1) | db.get(1);
      ++L;
      if (L >= minL && cnt[L] && v >= start[L] && v - start[L] < cnt[L]) { symb = sym[L][size_t(v - start[L])]; ok = true; break; }
    }
    if (!ok) throw Bad("EXR Huffman: geçersiz kod");
    if (symb == rlc) {
      uint32_t k = db.get(8);
      if (out.empty()) throw Bad("EXR Huffman: koşu başta");
      uint16_t last = out.back();
      if (out.size() + k > count) throw Bad("EXR Huffman: taşma");
      out.insert(out.end(), k, last);
    } else out.push_back(uint16_t(symb));
  }
  if (out.size() != count) throw Bad("EXR Huffman: eksik veri");
}

// 2B dalgacık tersine dönüşüm (yerinde). 14 bit: işaretli ortalama/fark; 16 bit: modüler
inline void dec14(uint16_t l, uint16_t h, uint16_t& a, uint16_t& b) {
  int16_t ls = int16_t(l), hs = int16_t(h);
  int ai = ls + (hs & 1) + (hs >> 1);
  a = uint16_t(int16_t(ai));
  b = uint16_t(int16_t(ai - hs));
}
inline void dec16(uint16_t l, uint16_t h, uint16_t& a, uint16_t& b) {
  int m = l, d = h;
  int bb = (m - (d >> 1)) & 0xFFFF;
  int aa = (d + bb - 0x8000) & 0xFFFF;
  b = uint16_t(bb);
  a = uint16_t(aa);
}
void wavelet_decode(uint16_t* buf, int nx, int ox, int ny, int oy, uint16_t maxv) {
  bool w14 = maxv < (1 << 14);
  auto dec = [&](uint16_t l, uint16_t h, uint16_t& a, uint16_t& b) { if (w14) dec14(l, h, a, b); else dec16(l, h, a, b); };
  int n = std::min(nx, ny);
  int p = 1;
  while (p <= n) p <<= 1;
  p >>= 1;
  int p2 = p;
  p >>= 1;
  while (p >= 1) {   // kaba seviyeden ince seviyeye
    int ox1 = ox * p, oy1 = oy * p, ox2 = ox * p2, oy2 = oy * p2;
    uint16_t* py = buf;
    uint16_t* ey = buf + ptrdiff_t(oy) * (ny - p2);
    for (; py <= ey; py += oy2) {
      uint16_t* px = py;
      uint16_t* ex = py + ptrdiff_t(ox) * (nx - p2);
      for (; px <= ex; px += ox2) {
        uint16_t *p01 = px + ox1, *p10 = px + oy1, *p11 = p10 + ox1;
        uint16_t i00, i01, i10, i11;
        dec(*px, *p10, i00, i10);
        dec(*p01, *p11, i01, i11);
        dec(i00, i01, *px, *p01);
        dec(i10, i11, *p10, *p11);
      }
      if (nx & p) {   // tek sütun
        uint16_t* p10 = px + oy1;
        uint16_t i00;
        dec(*px, *p10, i00, *p10);
        *px = i00;
      }
    }
    if (ny & p) {   // tek satır
      uint16_t* px = py;
      uint16_t* ex = py + ptrdiff_t(ox) * (nx - p2);
      for (; px <= ex; px += ox2) {
        uint16_t* p01 = px + ox1;
        uint16_t i00;
        dec(*px, *p01, i00, *p01);
        *px = i00;
      }
    }
    p2 = p;
    p >>= 1;
  }
}

struct Chan { std::string name; int type; int size; };   // type: 0 uint, 1 half, 2 float; size: 16 bit birim sayısı

// PIZ bloğu -> satır düzenli ham bayt (satır başına kanallar sırayla)
void piz_block(const uint8_t* s, size_t n, const std::vector<Chan>& ch, int width, int lines, std::vector<uint8_t>& out) {
  size_t units = 0;
  for (auto& c : ch) units += size_t(width) * lines * c.size;
  if (n < 4) throw Bad("EXR PIZ kısa");
  uint16_t minNZ = rd<uint16_t>(s, n, 0), maxNZ = rd<uint16_t>(s, n, 2);
  std::vector<uint8_t> bitmap(8192, 0);
  size_t off = 4;
  if (minNZ <= maxNZ) {
    if (maxNZ >= 8192) throw Bad("EXR PIZ bit eşlemi");
    size_t k = size_t(maxNZ) - minNZ + 1;
    if (off + k > n) throw Bad("EXR PIZ bit eşlemi");
    std::memcpy(bitmap.data() + minNZ, s + off, k);
    off += k;
  }
  // ters arama tablosu: bit eşlemindeki değerler sıralı (0 her zaman dahil)
  std::vector<uint16_t> lut;
  lut.reserve(65536);
  for (uint32_t i = 0; i < 65536; ++i) if (i == 0 || (bitmap[i >> 3] & (1 << (i & 7)))) lut.push_back(uint16_t(i));
  uint16_t maxv = uint16_t(lut.size() - 1);
  int32_t hl = rd<int32_t>(s, n, off);
  off += 4;
  if (hl < 0 || off + size_t(hl) > n) throw Bad("EXR PIZ Huffman boyu");
  std::vector<uint16_t> buf;
  huf_decode(s + off, size_t(hl), buf, units);
  // kanal başına dalgacık (float/uint: 2 ayrı 16 bit düzlem)
  size_t base = 0;
  for (auto& c : ch) {
    for (int j = 0; j < c.size; ++j) wavelet_decode(buf.data() + base + j, width, c.size, lines, width * c.size, maxv);
    base += size_t(width) * lines * c.size;
  }
  for (auto& v : buf) v = v <= maxv ? lut[v] : 0;
  // kanal düzenli -> satır düzenli
  out.resize(units * 2);
  std::vector<size_t> cp(ch.size());
  base = 0;
  for (size_t k = 0; k < ch.size(); ++k) { cp[k] = base; base += size_t(width) * lines * ch[k].size; }
  size_t o = 0;
  for (int y = 0; y < lines; ++y)
    for (size_t k = 0; k < ch.size(); ++k) {
      size_t cnt = size_t(width) * ch[k].size;
      std::memcpy(out.data() + o, buf.data() + cp[k], cnt * 2);
      cp[k] += cnt;
      o += cnt * 2;
    }
}

}  // namespace

bool load_exr(const uint8_t* d, size_t n, Image& img, std::string* err) {
  try {
    if (n < 8 || rd<uint32_t>(d, n, 0) != 20000630u) throw Bad("EXR imzası yok");
    uint32_t ver = rd<uint32_t>(d, n, 4);
    if (ver & 0x200) throw Bad("döşemeli (tiled) EXR henüz desteklenmiyor");
    if (ver & 0x1800) throw Bad("çok parçalı/derin EXR desteklenmiyor");
    size_t p = 8;
    std::vector<Chan> ch;
    int comp = 0, xmin = 0, ymin = 0, xmax = -1, ymax = -1;
    auto cstr = [&](size_t& q) { size_t s = q; while (q < n && d[q]) ++q; if (q >= n) throw Bad("EXR başlığı"); std::string r(reinterpret_cast<const char*>(d + s), q - s); ++q; return r; };
    for (;;) {
      std::string name = cstr(p);
      if (name.empty()) break;
      std::string type = cstr(p);
      int32_t sz = rd<int32_t>(d, n, p);
      p += 4;
      if (sz < 0 || p + size_t(sz) > n) throw Bad("EXR öznitelik boyu");
      size_t q = p;
      if (name == "channels") {
        while (q < p + size_t(sz) && d[q]) {
          Chan c;
          c.name = cstr(q);
          c.type = rd<int32_t>(d, n, q);
          int xs = rd<int32_t>(d, n, q + 8), ys = rd<int32_t>(d, n, q + 12);
          if (xs != 1 || ys != 1) throw Bad("alt örneklemeli EXR kanalları desteklenmiyor");
          q += 16;
          c.size = c.type == 1 ? 1 : 2;
          ch.push_back(c);
        }
      } else if (name == "compression") comp = d[p];
      else if (name == "dataWindow") { xmin = rd<int32_t>(d, n, p); ymin = rd<int32_t>(d, n, p + 4); xmax = rd<int32_t>(d, n, p + 8); ymax = rd<int32_t>(d, n, p + 12); }
      p += size_t(sz);
    }
    int W = xmax - xmin + 1, H = ymax - ymin + 1;
    if (W <= 0 || H <= 0 || W > 32768 || H > 32768 || ch.empty()) throw Bad("EXR boyutları geçersiz");
    int lpb;
    switch (comp) {
      case 0: case 1: case 2: lpb = 1; break;
      case 3: lpb = 16; break;
      case 4: lpb = 32; break;
      default: throw Bad("EXR sıkıştırması desteklenmiyor (" + std::to_string(comp) + "): NONE/RLE/ZIPS/ZIP/PIZ kullanın");
    }
    size_t line_bytes = 0;
    for (auto& c : ch) line_bytes += size_t(W) * c.size * 2;
    int nblocks = (H + lpb - 1) / lpb;
    // hangi kanal hangi RGBA bileşeni (katman öneki: "Combined.R" gibi)
    int map[4] = {-1, -1, -1, -1};
    for (size_t k = 0; k < ch.size(); ++k) {
      std::string b = ch[k].name.substr(ch[k].name.rfind('.') == std::string::npos ? 0 : ch[k].name.rfind('.') + 1);
      int slot = b == "R" || b == "r" ? 0 : b == "G" || b == "g" ? 1 : b == "B" || b == "b" ? 2 : b == "A" || b == "a" ? 3 : b == "Y" ? 4 : -1;
      if (slot == 4) { for (int s2 = 0; s2 < 3; ++s2) if (map[s2] < 0) map[s2] = int(k); }
      else if (slot >= 0 && map[slot] < 0) map[slot] = int(k);
    }
    if (map[0] < 0) for (int s2 = 0; s2 < 3 && s2 < int(ch.size()); ++s2) map[s2] = s2;
    img.w = W; img.h = H; img.hdr = true;
    img.rgbaf.assign(size_t(W) * H * 4, 0.0f);
    for (size_t i = 0; i < size_t(W) * H; ++i) img.rgbaf[i * 4 + 3] = 1.0f;
    std::vector<size_t> choff(ch.size());
    { size_t o = 0; for (size_t k = 0; k < ch.size(); ++k) { choff[k] = o; o += size_t(W) * ch[k].size * 2; } }
    std::vector<uint8_t> raw;
    for (int b = 0; b < nblocks; ++b) {
      uint64_t off = rd<uint64_t>(d, n, p + size_t(b) * 8);
      int32_t y = rd<int32_t>(d, n, size_t(off));
      int32_t ds = rd<int32_t>(d, n, size_t(off) + 4);
      if (ds < 0 || off + 8 + uint64_t(ds) > n) throw Bad("EXR blok boyu");
      const uint8_t* src = d + off + 8;
      int y0 = y - ymin;
      if (y0 < 0 || y0 >= H) throw Bad("EXR blok satırı");
      int lines = std::min(lpb, H - y0);
      size_t expect = line_bytes * size_t(lines);
      raw.clear();
      if (size_t(ds) == expect && comp != 4) raw.assign(src, src + ds);   // sıkıştırma kazanç vermediyse ham
      else if (comp == 0) raw.assign(src, src + ds);
      else if (comp == 1) { rle_decode(src, size_t(ds), raw, expect); unpredict(raw); }
      else if (comp == 2 || comp == 3) {
        if (!inflate(src, size_t(ds), raw, false, expect)) throw Bad("EXR zlib");
        unpredict(raw);
      } else piz_block(src, size_t(ds), ch, W, lines, raw);
      if (raw.size() < expect) throw Bad("EXR blok kısa");
      for (int l = 0; l < lines; ++l) {
        const uint8_t* line = raw.data() + size_t(l) * line_bytes;
        float* dst = img.rgbaf.data() + size_t(y0 + l) * W * 4;
        for (int s2 = 0; s2 < 4; ++s2) {
          int k = map[s2];
          if (k < 0) continue;
          const uint8_t* cp = line + choff[k];
          for (int x = 0; x < W; ++x) {
            float v;
            if (ch[k].type == 1) { uint16_t h; std::memcpy(&h, cp + x * 2, 2); v = half2f(h); }
            else if (ch[k].type == 2) std::memcpy(&v, cp + x * 4, 4);
            else { uint32_t u; std::memcpy(&u, cp + x * 4, 4); v = float(u); }
            if (!std::isfinite(v)) v = v != v ? 0.0f : (v > 0 ? 65504.0f : -65504.0f);   // bozuk piksel SH/mip'i zehirlemesin
            dst[x * 4 + s2] = v;
          }
        }
      }
    }
    return true;
  } catch (const std::exception& e) {
    if (err) *err = e.what();
    return false;
  }
}

}  // namespace akis
