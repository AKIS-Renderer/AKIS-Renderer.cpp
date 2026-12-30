// AKIŞ — AKZ sıkıştırma. CC0 1.0 — kamu malı.
#include "akis/compress.h"
#include <cstring>
#include <limits>

namespace akis::akz {
namespace {
constexpr size_t kMinMatch = 4;
constexpr size_t kWindow = 1u << 20;   // 1 MB geri bakış
constexpr int kHashBits = 15;

inline uint32_t rd32(const uint8_t* p) { uint32_t v; std::memcpy(&v, p, 4); return v; }
inline uint32_t hash4(uint32_t v) { return (v * 2654435761u) >> (32 - kHashBits); }

inline uint8_t* put_len(uint8_t* o, size_t extra) {   // 255'lik devam baytları
  while (extra >= 255) { *o++ = 255; extra -= 255; }
  *o++ = static_cast<uint8_t>(extra);
  return o;
}
inline uint8_t* put_varint(uint8_t* o, size_t v) {
  while (v >= 0x80) { *o++ = static_cast<uint8_t>(v | 0x80); v >>= 7; }
  *o++ = static_cast<uint8_t>(v);
  return o;
}
uint8_t* emit(uint8_t* o, const uint8_t* lit, size_t nlit, size_t off, size_t mlen) {
  uint8_t* tok = o++;
  uint8_t L = nlit >= 7 ? 7 : static_cast<uint8_t>(nlit);
  uint8_t M = 0;
  if (mlen) { size_t m = mlen - kMinMatch; M = m >= 31 ? 31 : static_cast<uint8_t>(m); }
  *tok = static_cast<uint8_t>((L << 5) | M);
  if (L == 7) o = put_len(o, nlit - 7);
  std::memcpy(o, lit, nlit);
  o += nlit;
  if (mlen) {
    o = put_varint(o, off);
    if (M == 31) o = put_len(o, mlen - kMinMatch - 31);
  }
  return o;
}
}  // namespace

size_t bound(size_t n) { return n + n / 200 + 64; }

size_t compress_raw(const uint8_t* src, size_t n, uint8_t* dst) {
  uint8_t* o = dst;
  if (n < kMinMatch + 8) { return emit(o, src, n, 0, 0) - dst; }
  static thread_local uint32_t table[1u << kHashBits];
  std::memset(table, 0xFF, sizeof(table));
  const uint8_t* const end = src + n;
  const uint8_t* const mlimit = end - kMinMatch - 4;   // son baytlar her zaman literal
  const uint8_t* anchor = src;
  const uint8_t* ip = src;
  uint32_t miss = 0;
  while (ip < mlimit) {
    uint32_t v = rd32(ip);
    uint32_t h = hash4(v);
    uint32_t cand = table[h];
    table[h] = static_cast<uint32_t>(ip - src);
    if (cand != 0xFFFFFFFFu) {
      const uint8_t* ref = src + cand;
      size_t off = ip - ref;
      if (off > 0 && off <= kWindow && rd32(ref) == v) {
        // eşleşmeyi ileri uzat
        const uint8_t* a = ip + kMinMatch;
        const uint8_t* b = ref + kMinMatch;
        const uint8_t* lim = end - 4;
        while (a < lim && *a == *b) { ++a; ++b; }
        // geri uzat (literal tamponuna taşmadan)
        while (ip > anchor && ref > src && ip[-1] == ref[-1]) { --ip; --ref; }
        size_t mlen = a - ip;
        o = emit(o, anchor, ip - anchor, ip - ref, mlen);
        ip = a;
        anchor = ip;
        miss = 0;
        if (ip - 2 > src) table[hash4(rd32(ip - 2))] = static_cast<uint32_t>(ip - 2 - src);
        continue;
      }
    }
    // eşleşme yok: sıkışmayan veride adım büyür (hızlanma)
    ip += 1 + (miss++ >> 5);
  }
  o = emit(o, anchor, end - anchor, 0, 0);
  return o - dst;
}

size_t decompress_raw(const uint8_t* src, size_t n, uint8_t* dst, size_t cap) {
  const uint8_t* ip = src;
  const uint8_t* const iend = src + n;
  uint8_t* op = dst;
  uint8_t* const oend = dst + cap;
  const size_t bad = std::numeric_limits<size_t>::max();
  while (ip < iend) {
    uint8_t tok = *ip++;
    size_t nlit = tok >> 5;
    size_t M = tok & 31;
    if (nlit == 7) { uint8_t b; do { if (ip >= iend) return bad; b = *ip++; nlit += b; } while (b == 255); }
    if (static_cast<size_t>(iend - ip) < nlit || static_cast<size_t>(oend - op) < nlit) return bad;
    std::memcpy(op, ip, nlit);
    op += nlit;
    ip += nlit;
    if (ip >= iend) break;   // son sıra
    size_t off = 0;
    int shift = 0;
    uint8_t b;
    do { if (ip >= iend || shift > 28) return bad; b = *ip++; off |= static_cast<size_t>(b & 0x7F) << shift; shift += 7; } while (b & 0x80);
    size_t mlen = M + kMinMatch;
    if (M == 31) { do { if (ip >= iend) return bad; b = *ip++; mlen += b; } while (b == 255); }
    if (off == 0 || off > static_cast<size_t>(op - dst) || static_cast<size_t>(oend - op) < mlen) return bad;
    const uint8_t* ref = op - off;
    if (off >= mlen) { std::memcpy(op, ref, mlen); op += mlen; }
    else { for (size_t i = 0; i < mlen; ++i) op[i] = ref[i]; op += mlen; }   // örtüşen kopya (tekrar)
  }
  return op - dst;
}

std::vector<uint8_t> pack(const void* data, size_t n, bool shuffle4) {
  const uint8_t* p = static_cast<const uint8_t*>(data);
  std::vector<uint8_t> tmp;
  uint8_t flag = 0;
  if (shuffle4 && n >= 64 && n % 4 == 0) {
    // bayt düzlemleri: tüm öğelerin 0. baytları, sonra 1., 2., 3. — float'larda üst baytlar benzer, iyi sıkışır
    tmp.resize(n);
    size_t m = n / 4;
    for (size_t i = 0; i < m; ++i)
      for (int k = 0; k < 4; ++k) tmp[k * m + i] = p[i * 4 + k];
    p = tmp.data();
    flag = 2;
  }
  std::vector<uint8_t> out(13 + bound(n));
  size_t c = compress_raw(p, n, out.data() + 13);
  if (c >= n) {   // sıkışmadı: ham sakla
    out.resize(13 + n);
    std::memcpy(out.data() + 13, data, n);
    c = n;
    flag = 1;
  } else {
    out.resize(13 + c);
  }
  std::memcpy(out.data(), "AKZ1", 4);
  uint32_t a = static_cast<uint32_t>(n), b = static_cast<uint32_t>(c);
  std::memcpy(out.data() + 4, &a, 4);
  std::memcpy(out.data() + 8, &b, 4);
  out[12] = flag;
  return out;
}

size_t unpacked_size(const uint8_t* blk, size_t n) {
  if (n < 13 || std::memcmp(blk, "AKZ1", 4) != 0) return 0;
  uint32_t a;
  std::memcpy(&a, blk + 4, 4);
  return a;
}

bool unpack(const uint8_t* blk, size_t n, std::vector<uint8_t>& out) {
  if (n < 13 || std::memcmp(blk, "AKZ1", 4) != 0) return false;
  uint32_t raw, comp;
  std::memcpy(&raw, blk + 4, 4);
  std::memcpy(&comp, blk + 8, 4);
  uint8_t flag = blk[12];
  if (13 + static_cast<size_t>(comp) > n) return false;
  out.resize(raw);
  if (flag == 1) { std::memcpy(out.data(), blk + 13, raw); return true; }
  if (flag == 0) return decompress_raw(blk + 13, comp, out.data(), raw) == raw;
  if (flag == 2) {
    std::vector<uint8_t> tmp(raw);
    if (decompress_raw(blk + 13, comp, tmp.data(), raw) != raw) return false;
    size_t m = raw / 4;
    for (size_t i = 0; i < m; ++i)
      for (int k = 0; k < 4; ++k) out[i * 4 + k] = tmp[k * m + i];
    return true;
  }
  return false;
}
}  // namespace akis::akz
