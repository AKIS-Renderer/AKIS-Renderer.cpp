// AKIŞ — JPEG çözücü (temel + aşamalı, Huffman). CC0 1.0 — kamu malı.
// ITU-T T.81 standardındaki yöntemlerin kendi uygulamamızdır (libjpeg vb. kod içermez):
// işaretçi ayrıştırma, kanonik Huffman (mincode/maxcode), DC/AC ilk ve iyileştirme taramaları, EOB koşuları,
// yeniden başlatma aralıkları, ayrılabilir kayan noktalı ters DCT, YCbCr/CMYK/YCCK -> RGB, çift doğrusal örnek büyütme.
#include <algorithm>
#include <atomic>
#include <thread>
#include <cmath>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>
#include "akis/image.h"

namespace akis {
namespace {

struct Bad : std::runtime_error { using std::runtime_error::runtime_error; };

const uint8_t kZigzag[64] = {0,  1,  8,  16, 9,  2,  3,  10, 17, 24, 32, 25, 18, 11, 4,  5,  12, 19, 26, 33, 40, 48,
                             41, 34, 27, 20, 13, 6,  7,  14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23,
                             30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63};

struct Huff {
  int mincode[17] = {0}, maxcode[18] = {0}, valptr[17] = {0};
  uint8_t vals[256] = {0};
  uint16_t fast[512];          // 9 bitlik öngörü: (uzunluk << 8) | değer, 0 = uzun kod
  bool ok = false;
  void build(const uint8_t* counts, const uint8_t* v, int nv) {
    std::memcpy(vals, v, size_t(std::min(nv, 256)));
    int code = 0, k = 0;
    for (int l = 1; l <= 16; ++l) {
      valptr[l] = k;
      mincode[l] = code;
      code += counts[l - 1];
      k += counts[l - 1];
      maxcode[l] = counts[l - 1] ? code - 1 : -1;
      code <<= 1;
    }
    maxcode[17] = 0x7FFFFFFF;
    std::memset(fast, 0, sizeof fast);
    for (int l = 1; l <= 9; ++l)
      for (int c = mincode[l]; maxcode[l] >= 0 && c <= maxcode[l]; ++c) {
        int i = valptr[l] + c - mincode[l];
        if (i >= 256) continue;
        int sh = 9 - l;
        for (int f = c << sh; f < ((c + 1) << sh) && f < 512; ++f) fast[f] = uint16_t((l << 8) | vals[i]);
      }
    ok = true;
  }
};

struct Comp {
  int id = 0, h = 1, v = 1, tq = 0, td = 0, ta = 0;
  int bw = 0, bh = 0;                  // blok ızgarası (MCU'ya dolgulu)
  std::vector<int16_t> coef;   // blok başına 64 katsayı (doğal sıra)
  int pred = 0;
  std::vector<uint8_t> pix;    // ters DCT sonrası düzlem (bw*8 x bh*8)
};

struct Reader {
  const uint8_t* d; size_t n; size_t p;
  uint32_t buf = 0; int bits = 0; bool marker = false;
  void fill() {
    while (bits <= 24) {
      uint32_t b = 0;
      if (!marker && p < n) {
        b = d[p];
        if (b == 0xFF) {
          uint8_t nx = p + 1 < n ? d[p + 1] : 0;
          if (nx == 0x00) p += 2;
          else { marker = true; b = 0; }   // işaretçi: sıfırla doldur
        } else ++p;
      }
      buf |= b << (24 - bits);
      bits += 8;
    }
  }
  int bit() { if (bits < 1) fill(); int r = int(buf >> 31); buf <<= 1; --bits; return r; }
  int get(int k) { if (k == 0) return 0; if (bits < k) fill(); int r = int(buf >> (32 - k)); buf <<= k; bits -= k; return r; }
  void reset() { buf = 0; bits = 0; }
  int decode(const Huff& h) {
    if (!h.ok) throw Bad("JPEG: Huffman tablosu yok");
    if (bits < 9) fill();
    uint16_t f = h.fast[buf >> 23];
    if (f) { int l = f >> 8; buf <<= l; bits -= l; return f & 0xFF; }
    int code = 0;
    for (int l = 1; l <= 16; ++l) {
      code = (code << 1) | bit();
      if (h.maxcode[l] >= 0 && code <= h.maxcode[l] && code >= h.mincode[l]) {
        int i = h.valptr[l] + code - h.mincode[l];
        return i < 256 ? h.vals[i] : 0;
      }
    }
    throw Bad("JPEG: geçersiz Huffman kodu");
  }
};

// satır aralıklarını donanım iş parçacıklarına böl
template <class F> void parallel(int n, F&& fn) {
  int nt = std::max(1, std::min(int(std::thread::hardware_concurrency()), 16));
  if (n < 64 || nt == 1) { for (int i = 0; i < n; ++i) fn(i); return; }
  std::vector<std::thread> th;
  std::atomic<int> next{0};
  for (int t = 0; t < nt; ++t) th.emplace_back([&]() { for (int i; (i = next.fetch_add(8)) < n;) for (int k = i; k < std::min(n, i + 8); ++k) fn(k); });
  for (auto& t : th) t.join();
}

inline int extend(int v, int s) { return s == 0 ? 0 : (v < (1 << (s - 1)) ? v - (1 << s) + 1 : v); }

struct Decoder {
  const uint8_t* d = nullptr;
  size_t n = 0;
  uint16_t qt[4][64] = {{0}};
  Huff dc[4], ac[4];
  std::vector<Comp> comps;
  int W = 0, H = 0, hmax = 1, vmax = 1, mcux = 0, mcuy = 0, restart = 0;
  bool progressive = false;
  int adobe = -1;   // APP14 dönüşümü: 0 = CMYK/RGB, 1 = YCbCr, 2 = YCCK
  int eobrun = 0;

  uint16_t be16(size_t p) const { if (p + 2 > n) throw Bad("JPEG: kısa"); return uint16_t((d[p] << 8) | d[p + 1]); }

  int16_t* block(Comp& c, int bx, int by) { return c.coef.data() + (size_t(by) * c.bw + bx) * 64; }

  void decode_block(Reader& r, Comp& c, int16_t* b, int ss, int se, int ah, int al) {
    if (!progressive) {   // temel: DC + tüm AC tek geçişte
      int t = r.decode(dc[c.td]);
      int diff = t ? extend(r.get(t), t) : 0;
      c.pred += diff;
      b[0] = int16_t(c.pred);
      for (int k = 1; k < 64;) {
        int rs = r.decode(ac[c.ta]);
        int rr = rs >> 4, s = rs & 15;
        if (s == 0) { if (rr == 15) { k += 16; continue; } break; }
        k += rr;
        if (k > 63) break;
        b[kZigzag[k]] = int16_t(extend(r.get(s), s));
        ++k;
      }
      return;
    }
    if (ss == 0) {   // DC taramaları
      if (ah == 0) {
        int t = r.decode(dc[c.td]);
        int diff = t ? extend(r.get(t), t) : 0;
        c.pred += diff;
        b[0] = int16_t(c.pred * (1 << al));
      } else if (r.bit()) b[0] = int16_t(b[0] | (1 << al));
      return;
    }
    if (ah == 0) {   // AC ilk tarama
      if (eobrun > 0) { --eobrun; return; }
      for (int k = ss; k <= se;) {
        int rs = r.decode(ac[c.ta]);
        int rr = rs >> 4, s = rs & 15;
        if (s == 0) {
          if (rr < 15) { eobrun = (1 << rr) - 1 + r.get(rr); break; }
          k += 16;
          continue;
        }
        k += rr;
        if (k > 63) break;
        b[kZigzag[k]] = int16_t(extend(r.get(s), s) * (1 << al));
        ++k;
      }
      return;
    }
    // AC iyileştirme: sıfır olmayanlara düzeltme biti, yeni katsayılar ±1<<al
    int p1 = 1 << al, m1 = -(1 << al);
    int k = ss;
    auto refine = [&](int16_t& co) {
      if (r.bit() && (co & p1) == 0) co = int16_t(co >= 0 ? co + p1 : co + m1);
    };
    if (eobrun <= 0) {
      for (; k <= se;) {
        int rs = r.decode(ac[c.ta]);
        int rr = rs >> 4, s = rs & 15;
        int val = 0;
        if (s) val = r.bit() ? p1 : m1;
        else if (rr != 15) { eobrun = (1 << rr) + r.get(rr); break; }
        // rr adet sıfır katsayıyı atla (yoldaki sıfır olmayanları iyileştirerek)
        while (k <= se) {
          int16_t& co = b[kZigzag[k]];
          if (co != 0) refine(co);
          else { if (rr == 0) break; --rr; }
          ++k;
        }
        if (val && k <= se) b[kZigzag[k]] = int16_t(val);
        ++k;
      }
    }
    if (eobrun > 0) {
      for (; k <= se; ++k) { int16_t& co = b[kZigzag[k]]; if (co != 0) refine(co); }
      --eobrun;
    }
  }

  void scan(size_t& p) {
    uint16_t len = be16(p);
    size_t q = p + 2;
    int ns = d[q++];
    if (ns < 1 || ns > 4) throw Bad("JPEG: tarama bileşen sayısı");
    std::vector<Comp*> sc;
    for (int i = 0; i < ns; ++i) {
      int id = d[q], t = d[q + 1];
      q += 2;
      Comp* c = nullptr;
      for (auto& cc : comps) if (cc.id == id) c = &cc;
      if (!c) throw Bad("JPEG: bilinmeyen bileşen");
      c->td = (t >> 4) & 3;
      c->ta = t & 3;
      sc.push_back(c);
    }
    int ss = d[q], se = d[q + 1], ah = d[q + 2] >> 4, al = d[q + 2] & 15;
    if (!progressive) { ss = 0; se = 63; ah = al = 0; }
    if (ss > 63 || se > 63 || ss > se) throw Bad("JPEG: spektral aralık");
    p += len;
    Reader r{d, n, p};
    for (auto* c : sc) c->pred = 0;
    eobrun = 0;
    int todo = restart;
    auto restart_marker = [&]() {
      // bit tamponunu bırak, RSTn işaretçisini atla
      r.reset();
      r.marker = false;
      while (r.p + 1 < n && !(d[r.p] == 0xFF && d[r.p + 1] >= 0xD0 && d[r.p + 1] <= 0xD7)) ++r.p;
      if (r.p + 1 < n) r.p += 2;
      for (auto* c : sc) c->pred = 0;
      eobrun = 0;
    };
    if (ns == 1) {   // ayrık tarama: bileşenin kendi blok ızgarası (MCU dolgusu olmadan)
      Comp& c = *sc[0];
      int cw = (W * c.h + hmax - 1) / hmax, chh = (H * c.v + vmax - 1) / vmax;
      int bx_n = (cw + 7) / 8, by_n = (chh + 7) / 8;
      for (int by = 0; by < by_n; ++by)
        for (int bx = 0; bx < bx_n; ++bx) {
          if (restart && todo == 0) { restart_marker(); todo = restart; }
          decode_block(r, c, block(c, bx, by), ss, se, ah, al);
          if (restart) --todo;
        }
    } else {
      for (int my = 0; my < mcuy; ++my)
        for (int mx = 0; mx < mcux; ++mx) {
          if (restart && todo == 0) { restart_marker(); todo = restart; }
          for (auto* c : sc)
            for (int v = 0; v < c->v; ++v)
              for (int h = 0; h < c->h; ++h) decode_block(r, *c, block(*c, mx * c->h + h, my * c->v + v), ss, se, ah, al);
          if (restart) --todo;
        }
    }
    // tarama sonu: bir sonraki işaretçiye ilerle
    p = r.p;
    while (p + 1 < n && !(d[p] == 0xFF && d[p + 1] != 0x00 && !(d[p + 1] >= 0xD0 && d[p + 1] <= 0xD7))) ++p;
  }

  void idct_all() {
    static float cosv[8][8];
    static bool init = false;
    if (!init) {
      for (int x = 0; x < 8; ++x)
        for (int u = 0; u < 8; ++u) cosv[x][u] = float((u == 0 ? std::sqrt(0.125) : 0.5) * std::cos((2 * x + 1) * u * 3.14159265358979 / 16));
      init = true;
    }
    for (auto& c : comps) {
      c.pix.assign(size_t(c.bw) * 8 * c.bh * 8, 0);
      const uint16_t* q = qt[c.tq & 3];
      size_t stride = size_t(c.bw) * 8;
      parallel(c.bh, [&](int by) {
        for (int bx = 0; bx < c.bw; ++bx) {
          const int16_t* b = block(c, bx, by);
          bool dc_only = true;
          for (int i = 1; i < 64 && dc_only; ++i) dc_only = b[i] == 0;
          if (dc_only) {   // düz blok: ters DCT gereksiz
            uint8_t v = uint8_t(std::clamp(int(std::lround(b[0] * q[0] * 0.125f + 128.0f)), 0, 255));
            for (int y = 0; y < 8; ++y) std::memset(&c.pix[(size_t(by) * 8 + y) * stride + size_t(bx) * 8], v, 8);
            continue;
          }
          float f[64], t[64];
          for (int i = 0; i < 64; ++i) f[i] = float(b[i]) * float(q[i]);
          for (int y = 0; y < 8; ++y)       // satırlar: u -> x
            for (int x = 0; x < 8; ++x) {
              float s = 0;
              for (int u = 0; u < 8; ++u) s += cosv[x][u] * f[y * 8 + u];
              t[y * 8 + x] = s;
            }
          for (int x = 0; x < 8; ++x)       // sütunlar: v -> y
            for (int y = 0; y < 8; ++y) {
              float s = 0;
              for (int v = 0; v < 8; ++v) s += cosv[y][v] * t[v * 8 + x];
              int iv = int(std::lround(s + 128.0f));
              c.pix[(size_t(by) * 8 + y) * stride + size_t(bx) * 8 + x] = uint8_t(std::clamp(iv, 0, 255));
            }
        }
      });
      std::vector<int16_t>().swap(c.coef);
    }
  }

  // bileşen düzleminden tam çözünürlükte çift doğrusal örnek
  float sample(const Comp& c, int x, int y) const {
    if (c.h == hmax && c.v == vmax) return c.pix[size_t(y) * c.bw * 8 + x];
    float fx = (x + 0.5f) * c.h / hmax - 0.5f, fy = (y + 0.5f) * c.v / vmax - 0.5f;
    int cw = (W * c.h + hmax - 1) / hmax, ch = (H * c.v + vmax - 1) / vmax;
    int x0 = std::clamp(int(std::floor(fx)), 0, cw - 1), y0 = std::clamp(int(std::floor(fy)), 0, ch - 1);
    int x1 = std::min(x0 + 1, cw - 1), y1 = std::min(y0 + 1, ch - 1);
    float ax = std::clamp(fx - x0, 0.0f, 1.0f), ay = std::clamp(fy - y0, 0.0f, 1.0f);
    size_t s = size_t(c.bw) * 8;
    float a = c.pix[y0 * s + x0], b = c.pix[y0 * s + x1], e = c.pix[y1 * s + x0], g = c.pix[y1 * s + x1];
    return (a + (b - a) * ax) + ((e + (g - e) * ax) - (a + (b - a) * ax)) * ay;
  }

  void run(Image& img) {
    if (n < 4 || d[0] != 0xFF || d[1] != 0xD8) throw Bad("JPEG imzası yok");
    size_t p = 2;
    bool frame = false;
    while (p + 4 <= n) {
      if (d[p] != 0xFF) { ++p; continue; }
      uint8_t m = d[p + 1];
      p += 2;
      if (m == 0xD8 || (m >= 0xD0 && m <= 0xD7) || m == 0x01 || m == 0xFF) { if (m == 0xFF) --p; continue; }
      if (m == 0xD9) break;
      uint16_t len = be16(p);
      if (len < 2 || p + len > n) throw Bad("JPEG: bölüt boyu");
      const uint8_t* s = d + p + 2;
      size_t L = len - 2u;
      switch (m) {
        case 0xDB: {   // niceleme tabloları
          size_t i = 0;
          while (i < L) {
            int pq = s[i] >> 4, tq = s[i] & 3;
            ++i;
            for (int k = 0; k < 64; ++k) {
              uint16_t v = pq ? uint16_t((s[i] << 8) | s[i + 1]) : s[i];
              i += pq ? 2 : 1;
              qt[tq][kZigzag[k]] = v;
            }
          }
          break;
        }
        case 0xC4: {   // Huffman tabloları
          size_t i = 0;
          while (i + 17 <= L) {
            int tc = s[i] >> 4, th = s[i] & 3;
            const uint8_t* cnt = s + i + 1;
            int tot = 0;
            for (int k = 0; k < 16; ++k) tot += cnt[k];
            if (i + 17 + size_t(tot) > L) throw Bad("JPEG: Huffman tablosu kısa");
            (tc ? ac[th] : dc[th]).build(cnt, s + i + 17, tot);
            i += 17 + size_t(tot);
          }
          break;
        }
        case 0xC0: case 0xC1: case 0xC2: {
          if (s[0] != 8) throw Bad("JPEG: yalnızca 8 bit örnekler");
          progressive = m == 0xC2;
          H = (s[1] << 8) | s[2];
          W = (s[3] << 8) | s[4];
          int nc = s[5];
          if (W <= 0 || H <= 0 || W > 32768 || H > 32768 || nc < 1 || nc > 4) throw Bad("JPEG: çerçeve boyutu");
          comps.clear();
          for (int i = 0; i < nc; ++i) {
            Comp c;
            c.id = s[6 + i * 3];
            c.h = std::max(1, s[7 + i * 3] >> 4);
            c.v = std::max(1, s[7 + i * 3] & 15);
            c.tq = s[8 + i * 3];
            comps.push_back(c);
          }
          for (auto& c : comps) { hmax = std::max(hmax, c.h); vmax = std::max(vmax, c.v); }
          mcux = (W + 8 * hmax - 1) / (8 * hmax);
          mcuy = (H + 8 * vmax - 1) / (8 * vmax);
          for (auto& c : comps) { c.bw = mcux * c.h; c.bh = mcuy * c.v; c.coef.assign(size_t(c.bw) * c.bh * 64, 0); }
          frame = true;
          break;
        }
        case 0xC3: case 0xC5: case 0xC6: case 0xC7: case 0xC9: case 0xCA: case 0xCB: case 0xCD: case 0xCE: case 0xCF:
          throw Bad("JPEG: kayıpsız/aritmetik kodlama desteklenmiyor");
        case 0xDD: restart = (s[0] << 8) | s[1]; break;
        case 0xEE: if (L >= 12 && std::memcmp(s, "Adobe", 5) == 0) adobe = s[11]; break;
        case 0xDA:
          if (!frame) throw Bad("JPEG: çerçeve başlığı yok");
          p -= 0;
          scan(p);
          continue;   // scan() p'yi sonraki işaretçiye taşıdı
        default: break;
      }
      p += len;
    }
    if (!frame) throw Bad("JPEG: çerçeve yok");
    idct_all();
    img.w = W; img.h = H; img.hdr = false;
    img.rgba8.assign(size_t(W) * H * 4, 255);
    int nc = int(comps.size());
    bool ycc = nc == 3 ? adobe != 0 : (nc == 4 && adobe == 2);
    parallel(H, [&](int y) {
      for (int x = 0; x < W; ++x) {
        uint8_t* o = &img.rgba8[(size_t(y) * W + x) * 4];
        if (nc == 1 || nc == 2) { uint8_t g = uint8_t(std::clamp(int(sample(comps[0], x, y) + 0.5f), 0, 255)); o[0] = o[1] = o[2] = g; continue; }
        float c0 = sample(comps[0], x, y), c1 = sample(comps[1], x, y), c2 = sample(comps[2], x, y);
        float r, g, b;
        if (ycc) { r = c0 + 1.402f * (c2 - 128); g = c0 - 0.344136f * (c1 - 128) - 0.714136f * (c2 - 128); b = c0 + 1.772f * (c1 - 128); }
        else { r = c0; g = c1; b = c2; }
        if (nc == 4) {   // CMYK (Adobe: ters çevrilmiş saklanır) -> RGB; YCCK'de YCC sonucu tümleyen CMY'dir
          if (ycc) { r = 255.0f - r; g = 255.0f - g; b = 255.0f - b; }
          float k = sample(comps[3], x, y) / 255.0f;
          r = r * k; g = g * k; b = b * k;
        }
        o[0] = uint8_t(std::clamp(int(r + 0.5f), 0, 255));
        o[1] = uint8_t(std::clamp(int(g + 0.5f), 0, 255));
        o[2] = uint8_t(std::clamp(int(b + 0.5f), 0, 255));
      }
    });
    comps.clear();
  }
};

}  // namespace

bool load_jpeg(const uint8_t* d, size_t n, Image& img, std::string* err) {
  try {
    Decoder dec;
    dec.d = d;
    dec.n = n;
    dec.run(img);
    return true;
  } catch (const std::exception& e) {
    if (err) *err = e.what();
    return false;
  }
}

}  // namespace akis
