// AKIŞ — görüntü G/Ç. CC0 1.0 — kamu malı.
// Inflate RFC 1951'in kendi uygulamasıdır; PNG (ISO/IEC 15948) ve Radiance RGBE biçimleri açık belgelerden.
#include "akis/image.h"
#include <cmath>
#include <cstdio>
#include <cstring>
#include <fstream>

namespace akis {

// ------------------------------------------------------------------ CRC32 / Adler32
uint32_t crc32(const uint8_t* p, size_t n, uint32_t crc) {
  static uint32_t table[256];
  static bool init = false;
  if (!init) {
    for (uint32_t i = 0; i < 256; ++i) {
      uint32_t c = i;
      for (int k = 0; k < 8; ++k) c = (c & 1) ? 0xEDB88320u ^ (c >> 1) : c >> 1;
      table[i] = c;
    }
    init = true;
  }
  crc = ~crc;
  for (size_t i = 0; i < n; ++i) crc = table[(crc ^ p[i]) & 0xFF] ^ (crc >> 8);
  return ~crc;
}
static uint32_t adler32(const uint8_t* p, size_t n) {
  uint32_t a = 1, b = 0;
  for (size_t i = 0; i < n; ++i) { a = (a + p[i]) % 65521; b = (b + a) % 65521; }
  return (b << 16) | a;
}

// ------------------------------------------------------------------ inflate
namespace {
struct Bits {
  const uint8_t* p; size_t n; size_t pos = 0; uint64_t buf = 0; int cnt = 0;
  bool need(int k) {
    while (cnt < k) { if (pos >= n) return false; buf |= uint64_t(p[pos++]) << cnt; cnt += 8; }
    return true;
  }
  int get(int k) { if (k == 0) return 0; if (!need(k)) return -1; int v = int(buf & ((1ull << k) - 1)); buf >>= k; cnt -= k; return v; }
  void align() { int r = cnt % 8; buf >>= r; cnt -= r; }
};
struct Huff {
  // kanonik Huffman: uzunluk başına sayılar ve sıralı semboller
  short count[16] = {0};
  short sym[320] = {0};
  bool build(const uint8_t* len, int n) {
    std::memset(count, 0, sizeof(count));
    for (int i = 0; i < n; ++i) count[len[i]]++;
    count[0] = 0;
    short offs[16];
    offs[1] = 0;
    for (int i = 1; i < 15; ++i) offs[i + 1] = offs[i] + count[i];
    for (int i = 0; i < n; ++i) if (len[i]) sym[offs[len[i]]++] = static_cast<short>(i);
    return true;
  }
  int decode(Bits& b) const {
    int code = 0, first = 0, index = 0;
    for (int l = 1; l < 16; ++l) {
      int bit = b.get(1);
      if (bit < 0) return -1;
      code |= bit;
      int c = count[l];
      if (code - c < first) return sym[index + (code - first)];
      index += c;
      first += c;
      first <<= 1;
      code <<= 1;
    }
    return -1;
  }
};
const short kLenBase[29] = {3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258};
const short kLenExtra[29] = {0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0};
const short kDistBase[30] = {1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577};
const short kDistExtra[30] = {0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13};

bool inflate_block(Bits& b, std::vector<uint8_t>& out, const Huff& lit, const Huff& dist) {
  for (;;) {
    int s = lit.decode(b);
    if (s < 0) return false;
    if (s < 256) { out.push_back(static_cast<uint8_t>(s)); continue; }
    if (s == 256) return true;
    s -= 257;
    if (s >= 29) return false;
    int e = b.get(kLenExtra[s]);
    if (e < 0) return false;
    int len = kLenBase[s] + e;
    int d = dist.decode(b);
    if (d < 0 || d >= 30) return false;
    int de = b.get(kDistExtra[d]);
    if (de < 0) return false;
    size_t off = size_t(kDistBase[d]) + de;
    if (off > out.size()) return false;
    size_t start = out.size() - off;
    for (int i = 0; i < len; ++i) out.push_back(out[start + i]);
  }
}
}  // namespace

bool inflate(const uint8_t* src, size_t n, std::vector<uint8_t>& out, bool raw, size_t hint) {
  out.clear();
  if (hint) out.reserve(hint);
  size_t start = 0;
  if (!raw) {
    if (n < 2 || ((src[0] << 8) | src[1]) % 31 != 0 || (src[0] & 0x0F) != 8) return false;
    start = 2;
  }
  Bits b{src + start, n - start};
  int final_ = 0;
  do {
    final_ = b.get(1);
    int type = b.get(2);
    if (final_ < 0 || type < 0) return false;
    if (type == 0) {
      b.align();
      int lo = b.get(16), nl = b.get(16);
      if (lo < 0 || nl < 0 || (lo ^ 0xFFFF) != nl) return false;
      for (int i = 0; i < lo; ++i) { int v = b.get(8); if (v < 0) return false; out.push_back(static_cast<uint8_t>(v)); }
    } else if (type == 1) {
      static Huff fl, fd;
      static bool done = false;
      if (!done) {
        uint8_t l[288];
        for (int i = 0; i < 144; ++i) l[i] = 8;
        for (int i = 144; i < 256; ++i) l[i] = 9;
        for (int i = 256; i < 280; ++i) l[i] = 7;
        for (int i = 280; i < 288; ++i) l[i] = 8;
        fl.build(l, 288);
        uint8_t d[30];
        for (int i = 0; i < 30; ++i) d[i] = 5;
        fd.build(d, 30);
        done = true;
      }
      if (!inflate_block(b, out, fl, fd)) return false;
    } else if (type == 2) {
      int hlit = b.get(5) + 257, hdist = b.get(5) + 1, hclen = b.get(4) + 4;
      static const int order[19] = {16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15};
      uint8_t cl[19] = {0};
      for (int i = 0; i < hclen; ++i) { int v = b.get(3); if (v < 0) return false; cl[order[i]] = static_cast<uint8_t>(v); }
      Huff ch;
      ch.build(cl, 19);
      uint8_t lens[320] = {0};
      int i = 0;
      while (i < hlit + hdist) {
        int s = ch.decode(b);
        if (s < 0) return false;
        if (s < 16) lens[i++] = static_cast<uint8_t>(s);
        else {
          int rep = 0, val = 0;
          if (s == 16) { if (i == 0) return false; val = lens[i - 1]; rep = 3 + b.get(2); }
          else if (s == 17) rep = 3 + b.get(3);
          else rep = 11 + b.get(7);
          if (i + rep > hlit + hdist) return false;
          while (rep--) lens[i++] = static_cast<uint8_t>(val);
        }
      }
      Huff hl, hd;
      hl.build(lens, hlit);
      hd.build(lens + hlit, hdist);
      if (!inflate_block(b, out, hl, hd)) return false;
    } else return false;
  } while (!final_);
  return true;
}

// ------------------------------------------------------------------ PNG
static uint32_t be32(const uint8_t* p) { return (uint32_t(p[0]) << 24) | (uint32_t(p[1]) << 16) | (uint32_t(p[2]) << 8) | p[3]; }

bool load_png(const uint8_t* d, size_t n, Image& img, std::string* err) {
  static const uint8_t sig[8] = {137, 80, 78, 71, 13, 10, 26, 10};
  if (n < 8 || std::memcmp(d, sig, 8) != 0) { if (err) *err = "PNG imzası yok"; return false; }
  size_t p = 8;
  int w = 0, h = 0, depth = 0, ctype = 0, interlace = 0;
  std::vector<uint8_t> idat, pal, trns;
  while (p + 8 <= n) {
    uint32_t len = be32(d + p);
    const uint8_t* type = d + p + 4;
    const uint8_t* body = d + p + 8;
    if (p + 12 + len > n) break;
    if (!std::memcmp(type, "IHDR", 4)) {
      w = int(be32(body)); h = int(be32(body + 4)); depth = body[8]; ctype = body[9]; interlace = body[12];
    } else if (!std::memcmp(type, "PLTE", 4)) pal.assign(body, body + len);
    else if (!std::memcmp(type, "tRNS", 4)) trns.assign(body, body + len);
    else if (!std::memcmp(type, "IDAT", 4)) idat.insert(idat.end(), body, body + len);
    else if (!std::memcmp(type, "IEND", 4)) break;
    p += 12 + len;
  }
  if (w <= 0 || h <= 0 || interlace) { if (err) *err = "PNG: desteklenmeyen (geçmeli ya da bozuk)"; return false; }
  int ch = ctype == 0 ? 1 : ctype == 2 ? 3 : ctype == 3 ? 1 : ctype == 4 ? 2 : ctype == 6 ? 4 : 0;
  if (!ch || (depth != 8 && depth != 16 && !(ctype == 3 && depth <= 8) && !(ctype == 0 && depth < 8))) { if (err) *err = "PNG: desteklenmeyen biçim"; return false; }
  size_t bpp_bits = size_t(ch) * depth;
  size_t stride = (size_t(w) * bpp_bits + 7) / 8;
  size_t bpp = std::max<size_t>(1, bpp_bits / 8);
  std::vector<uint8_t> raw;
  if (!inflate(idat.data(), idat.size(), raw, false, (stride + 1) * h) || raw.size() < (stride + 1) * size_t(h)) { if (err) *err = "PNG: sıkıştırma çözülemedi"; return false; }
  // satır filtreleri (yerinde)
  std::vector<uint8_t> prev(stride, 0);
  for (int y = 0; y < h; ++y) {
    uint8_t* row = raw.data() + y * (stride + 1);
    uint8_t f = row[0];
    uint8_t* r = row + 1;
    for (size_t x = 0; x < stride; ++x) {
      int a = x >= bpp ? r[x - bpp] : 0, b = prev[x], c = x >= bpp ? prev[x - bpp] : 0;
      int v = r[x];
      switch (f) {
        case 1: v += a; break;
        case 2: v += b; break;
        case 3: v += (a + b) >> 1; break;
        case 4: { int pp = a + b - c, pa = std::abs(pp - a), pb = std::abs(pp - b), pc = std::abs(pp - c);
                  v += (pa <= pb && pa <= pc) ? a : (pb <= pc ? b : c); break; }
        default: break;
      }
      r[x] = static_cast<uint8_t>(v);
    }
    std::memcpy(prev.data(), r, stride);
  }
  img.w = w; img.h = h; img.hdr = false;
  img.rgba8.assign(size_t(w) * h * 4, 255);
  for (int y = 0; y < h; ++y) {
    const uint8_t* r = raw.data() + y * (stride + 1) + 1;
    for (int x = 0; x < w; ++x) {
      uint8_t* o = &img.rgba8[(size_t(y) * w + x) * 4];
      auto s8 = [&](int i) -> uint8_t { return depth == 16 ? r[(size_t(x) * ch + i) * 2] : r[size_t(x) * ch + i]; };
      if (ctype == 3 || (ctype == 0 && depth < 8)) {
        int bitpos = x * depth;
        int v = (r[bitpos / 8] >> (8 - depth - bitpos % 8)) & ((1 << depth) - 1);
        if (ctype == 3) {
          if (size_t(v) * 3 + 2 < pal.size()) { o[0] = pal[v * 3]; o[1] = pal[v * 3 + 1]; o[2] = pal[v * 3 + 2]; }
          o[3] = size_t(v) < trns.size() ? trns[v] : 255;
        } else { uint8_t g = static_cast<uint8_t>(v * 255 / ((1 << depth) - 1)); o[0] = o[1] = o[2] = g; }
      } else if (ch == 1) { o[0] = o[1] = o[2] = s8(0); }
      else if (ch == 2) { o[0] = o[1] = o[2] = s8(0); o[3] = s8(1); }
      else if (ch == 3) { o[0] = s8(0); o[1] = s8(1); o[2] = s8(2); }
      else { o[0] = s8(0); o[1] = s8(1); o[2] = s8(2); o[3] = s8(3); }
    }
  }
  return true;
}

bool write_png(const std::string& path, int w, int h, const uint8_t* rgba) {
  std::vector<uint8_t> raw;
  raw.reserve(size_t(w * 4 + 1) * h);
  for (int y = 0; y < h; ++y) { raw.push_back(0); raw.insert(raw.end(), rgba + size_t(y) * w * 4, rgba + size_t(y + 1) * w * 4); }
  // zlib: sıkıştırmasız (stored) deflate blokları
  std::vector<uint8_t> z = {0x78, 0x01};
  size_t pos = 0;
  while (pos < raw.size() || raw.empty()) {
    size_t len = std::min<size_t>(65535, raw.size() - pos);
    bool last = pos + len >= raw.size();
    z.push_back(last ? 1 : 0);
    z.push_back(len & 0xFF); z.push_back(len >> 8);
    z.push_back(~len & 0xFF); z.push_back((~len >> 8) & 0xFF);
    z.insert(z.end(), raw.begin() + pos, raw.begin() + pos + len);
    pos += len;
    if (last) break;
  }
  uint32_t ad = adler32(raw.data(), raw.size());
  for (int i = 3; i >= 0; --i) z.push_back((ad >> (8 * i)) & 0xFF);
  std::FILE* f = std::fopen(path.c_str(), "wb");
  if (!f) return false;
  auto chunk = [&](const char* type, const std::vector<uint8_t>& body) {
    uint8_t hdr[8] = {uint8_t(body.size() >> 24), uint8_t(body.size() >> 16), uint8_t(body.size() >> 8), uint8_t(body.size()),
                      uint8_t(type[0]), uint8_t(type[1]), uint8_t(type[2]), uint8_t(type[3])};
    std::fwrite(hdr, 1, 8, f);
    if (!body.empty()) std::fwrite(body.data(), 1, body.size(), f);
    uint32_t c = crc32(hdr + 4, 4);
    c = crc32(body.data(), body.size(), c);
    uint8_t cb[4] = {uint8_t(c >> 24), uint8_t(c >> 16), uint8_t(c >> 8), uint8_t(c)};
    std::fwrite(cb, 1, 4, f);
  };
  static const uint8_t sig[8] = {137, 80, 78, 71, 13, 10, 26, 10};
  std::fwrite(sig, 1, 8, f);
  std::vector<uint8_t> ihdr = {uint8_t(w >> 24), uint8_t(w >> 16), uint8_t(w >> 8), uint8_t(w), uint8_t(h >> 24), uint8_t(h >> 16), uint8_t(h >> 8), uint8_t(h), 8, 6, 0, 0, 0};
  chunk("IHDR", ihdr);
  chunk("IDAT", z);
  chunk("IEND", {});
  std::fclose(f);
  return true;
}

// ------------------------------------------------------------------ Radiance HDR (RGBE)
bool load_hdr(const uint8_t* d, size_t n, Image& img, std::string* err) {
  if (n < 11 || (std::memcmp(d, "#?RADIANCE", 10) && std::memcmp(d, "#?RGBE", 6))) { if (err) *err = "HDR imzası yok"; return false; }
  size_t p = 0;
  // başlık: boş satıra kadar
  for (;;) {
    size_t e = p;
    while (e < n && d[e] != '\n') ++e;
    if (e >= n) return false;
    bool empty = e == p;
    p = e + 1;
    if (empty) break;
  }
  size_t e = p;
  while (e < n && d[e] != '\n') ++e;
  std::string res(reinterpret_cast<const char*>(d + p), e - p);
  p = e + 1;
  int w = 0, h = 0;
  char a[3], b[3];
  if (std::sscanf(res.c_str(), "%2s %d %2s %d", a, &h, b, &w) != 4 || w <= 0 || h <= 0) { if (err) *err = "HDR çözünürlük satırı"; return false; }
  bool flip = a[0] == '+';
  img.w = w; img.h = h; img.hdr = true;
  img.rgbaf.assign(size_t(w) * h * 4, 1.0f);
  std::vector<uint8_t> scan(size_t(w) * 4);
  for (int y = 0; y < h; ++y) {
    if (p + 4 <= n && d[p] == 2 && d[p + 1] == 2 && ((d[p + 2] << 8) | d[p + 3]) == w && w >= 8 && w < 32768) {
      p += 4;
      for (int c = 0; c < 4; ++c) {
        int x = 0;
        while (x < w && p < n) {
          int cnt = d[p++];
          if (cnt > 128) { cnt -= 128; uint8_t v = p < n ? d[p++] : 0; while (cnt-- && x < w) scan[size_t(x++) * 4 + c] = v; }
          else { while (cnt-- && x < w && p < n) scan[size_t(x++) * 4 + c] = d[p++]; }
        }
      }
    } else {
      if (p + size_t(w) * 4 > n) return false;
      std::memcpy(scan.data(), d + p, size_t(w) * 4);
      p += size_t(w) * 4;
    }
    int yy = flip ? h - 1 - y : y;
    for (int x = 0; x < w; ++x) {
      const uint8_t* s = &scan[size_t(x) * 4];
      float f = s[3] ? std::ldexp(1.0f, int(s[3]) - 136) : 0.0f;
      float* o = &img.rgbaf[(size_t(yy) * w + x) * 4];
      o[0] = s[0] * f; o[1] = s[1] * f; o[2] = s[2] * f; o[3] = 1.0f;
    }
  }
  return true;
}

bool load_image(const uint8_t* d, size_t n, Image& img, std::string* err) {
  if (n >= 8 && d[0] == 137 && d[1] == 'P') return load_png(d, n, img, err);
  if (n >= 6 && d[0] == '#' && d[1] == '?') return load_hdr(d, n, img, err);
  if (n >= 4 && d[0] == 0x76 && d[1] == 0x2F && d[2] == 0x31 && d[3] == 0x01) return load_exr(d, n, img, err);
  if (n >= 3 && d[0] == 0xFF && d[1] == 0xD8) return load_jpeg(d, n, img, err);
  if (err) *err = "bilinmeyen görüntü biçimi";
  return false;
}

bool load_image_file(const std::string& path, Image& img, std::string* err) {
  std::ifstream f(path, std::ios::binary);
  if (!f) { if (err) *err = "açılamadı: " + path; return false; }
  std::vector<uint8_t> d;
  f.seekg(0, std::ios::end);
  std::streamoff fn = f.tellg();
  f.seekg(0);
  d.resize(size_t(fn > 0 ? fn : 0));
  if (fn > 0) f.read(reinterpret_cast<char*>(d.data()), fn);
  return load_image(d.data(), d.size(), img, err);
}

}  // namespace akis
