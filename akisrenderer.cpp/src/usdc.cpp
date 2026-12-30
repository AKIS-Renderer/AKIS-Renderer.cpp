// AKIŞ — USDC ("crate") ikili USD okuyucu. CC0 1.0 — kamu malı.
//
// Biçim, dosya düzeninin (önyükleme başlığı, içindekiler, TOKENS/STRINGS/FIELDS/FIELDSETS/PATHS/SPECS bölümleri,
// LZ4 blok sıkıştırma, 2 bitlik kodlu fark tamsayı sıkıştırması, ValueRep) gözlemlenen yapısından kendi
// uygulamamızdır. Pixar USD kitaplığından kod içermez. Çıktı, USDA ayrıştırıcısıyla aynı Layer ağacıdır;
// böylece sahne kurucu (usd_scene.cpp) iki biçimi aynı şekilde işler.
#include <algorithm>
#include <cstring>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>
#include "akis/usd.h"

namespace akis::usd {
namespace {

struct Bad : std::runtime_error { using std::runtime_error::runtime_error; };

// ---------------------------------------------------------------- LZ4 blok açıcı (biçim: belirteç, değişmezler, 16 bit uzaklık, eşleşme)
void lz4_block(const uint8_t* s, size_t n, std::vector<uint8_t>& out, size_t cap) {
  size_t i = 0;
  while (i < n) {
    uint8_t tok = s[i++];
    size_t lit = tok >> 4;
    if (lit == 15) { uint8_t b; do { if (i >= n) throw Bad("lz4: taşma"); b = s[i++]; lit += b; } while (b == 255); }
    if (i + lit > n) throw Bad("lz4: değişmez taşması");
    if (out.size() + lit > cap) throw Bad("lz4: çıktı sınırı aşıldı");
    out.insert(out.end(), s + i, s + i + lit);
    i += lit;
    if (i >= n) break;   // son dizi yalnızca değişmez
    if (i + 2 > n) throw Bad("lz4: uzaklık");
    size_t off = size_t(s[i]) | (size_t(s[i + 1]) << 8);
    i += 2;
    size_t ml = tok & 15;
    if (ml == 15) { uint8_t b; do { if (i >= n) throw Bad("lz4: taşma"); b = s[i++]; ml += b; } while (b == 255); }
    ml += 4;
    if (off == 0 || off > out.size()) throw Bad("lz4: geçersiz uzaklık");
    if (out.size() + ml > cap) throw Bad("lz4: çıktı sınırı aşıldı");
    size_t from = out.size() - off;
    out.reserve(out.size() + ml);
    for (size_t k = 0; k < ml; ++k) out.push_back(out[from + k]);   // örtüşen kopya
  }
}
// Parçalı sarmalayıcı: ilk bayt parça sayısı (0 = tek blok); parçalar int32 boy + blok
std::vector<uint8_t> fast_decompress(const uint8_t* s, size_t n, size_t hint) {
  std::vector<uint8_t> out;
  if (hint > (size_t(1) << 32)) throw Bad("sıkıştırılmış boyut makul değil");
  out.reserve(hint);
  if (n < 1) throw Bad("sıkıştırılmış blok boş");
  int chunks = s[0];
  size_t cap = hint + 64;
  if (chunks == 0) { lz4_block(s + 1, n - 1, out, cap); return out; }
  size_t i = 1;
  for (int c = 0; c < chunks; ++c) {
    if (i + 4 > n) throw Bad("lz4 parça başlığı");
    int32_t cs;
    std::memcpy(&cs, s + i, 4);
    i += 4;
    if (cs < 0 || i + size_t(cs) > n) throw Bad("lz4 parça boyu");
    lz4_block(s + i, size_t(cs), out, cap);
    i += size_t(cs);
  }
  return out;
}

// 2 bitlik kodlar: 0 = ortak fark, 1/2/3 = küçük/orta/büyük işaretli fark; değer = önceki + fark
template <class T> void decode_ints(const uint8_t* b, size_t n, size_t count, std::vector<T>& out) {
  out.resize(count);
  if (count == 0) return;
  const size_t W = sizeof(T);
  if (n < W) throw Bad("tamsayı kodu kısa");
  T common;
  std::memcpy(&common, b, W);
  size_t codes = (count * 2 + 7) / 8;
  const uint8_t* cp = b + W;
  const uint8_t* vp = cp + codes;
  const uint8_t* end = b + n;
  if (vp > end) throw Bad("tamsayı kodu kısa");
  T prev = 0;
  for (size_t i = 0; i < count; ++i) {
    int code = (cp[i / 4] >> (2 * (i % 4))) & 3;
    int64_t d = 0;
    if (code == 0) d = int64_t(common);
    else if (W == 4) {
      if (code == 1) { if (vp + 1 > end) throw Bad("taşma"); d = int8_t(*vp); vp += 1; }
      else if (code == 2) { if (vp + 2 > end) throw Bad("taşma"); int16_t v; std::memcpy(&v, vp, 2); d = v; vp += 2; }
      else { if (vp + 4 > end) throw Bad("taşma"); int32_t v; std::memcpy(&v, vp, 4); d = v; vp += 4; }
    } else {
      if (code == 1) { if (vp + 2 > end) throw Bad("taşma"); int16_t v; std::memcpy(&v, vp, 2); d = v; vp += 2; }
      else if (code == 2) { if (vp + 4 > end) throw Bad("taşma"); int32_t v; std::memcpy(&v, vp, 4); d = v; vp += 4; }
      else { if (vp + 8 > end) throw Bad("taşma"); int64_t v; std::memcpy(&v, vp, 8); d = v; vp += 8; }
    }
    prev = T(int64_t(prev) + d);
    out[i] = prev;
  }
}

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

// veri türleri (ValueRep 48..55. bitleri)
enum T : int {
  tBool = 1, tUChar, tInt, tUInt, tInt64, tUInt64, tHalf, tFloat, tDouble, tString, tToken, tAsset,
  tM2d, tM3d, tM4d, tQd, tQf, tQh, tV2d, tV2f, tV2h, tV2i, tV3d, tV3f, tV3h, tV3i, tV4d, tV4f, tV4h, tV4i,
  tDict, tTokenLO, tStringLO, tPathLO, tRefLO, tIntLO, tInt64LO, tUIntLO, tUInt64LO, tPathVec, tTokenVec,
  tSpecifier, tPermission, tVariability, tVarSel, tTimeSamples, tPayload, tDoubleVec, tLayerOffVec, tStringVec,
  tValueBlock, tValue, tUnreg, tUnregLO, tPayloadLO, tTimeCode
};

struct Crate : LazySource {
  std::vector<uint8_t> bytes;
  const uint8_t* d = nullptr;
  double time = __builtin_nan("");
  mutable uint64_t last_ns = 0;   // son açılan zaman örneği sayısı
  size_t n = 0;
  int ver[3] = {0, 0, 0};
  std::vector<std::string> tokens;
  std::vector<uint32_t> strings;
  std::vector<uint32_t> ftok;
  std::vector<uint64_t> frep;
  std::vector<uint32_t> fsets;
  std::vector<std::string> paths;
  struct Spec { uint32_t path, fset, type; };
  size_t visits = 0;
  std::vector<Spec> specs;

  bool at_least(int a, int b, int c) const { return ver[0] != a ? ver[0] > a : ver[1] != b ? ver[1] > b : ver[2] >= c; }
  void need(size_t off, size_t k) const { if (off > n || k > n - off) throw Bad("dosya sınırı aşıldı"); }
  template <class X> X rd(size_t off) const { need(off, sizeof(X)); X v; std::memcpy(&v, d + off, sizeof(X)); return v; }
  const std::string& tok(uint32_t i) const { static const std::string e; return i < tokens.size() ? tokens[i] : e; }
  const std::string& str(uint32_t i) const { static const std::string e; return i < strings.size() ? tok(strings[i]) : e; }
  const std::string& path(uint32_t i) const { static const std::string e; return i < paths.size() ? paths[i] : e; }

  // u64 sıkıştırılmış boy + veri -> count tamsayı; *pos ilerletilir
  template <class X> void comp_ints(size_t* pos, size_t count, std::vector<X>& out) const {
    uint64_t cs = rd<uint64_t>(*pos);
    *pos += 8;
    need(*pos, cs);
    if (count > n * 8 + 1024) throw Bad("tamsayı sayısı dosyayla uyumsuz");
    size_t bound = sizeof(X) + (count * 2 + 7) / 8 + count * sizeof(X);
    std::vector<uint8_t> raw = fast_decompress(d + *pos, cs, bound);
    *pos += cs;
    decode_ints<X>(raw.data(), raw.size(), count, out);
  }

  void read_sections() {
    if (n < 88 || std::memcmp(d, "PXR-USDC", 8) != 0) throw Bad("USDC imzası yok");
    for (int i = 0; i < 3; ++i) ver[i] = d[8 + i];
    if (!at_least(0, 4, 0)) throw Bad("USDC sürümü çok eski (" + std::to_string(ver[0]) + "." + std::to_string(ver[1]) + ")");
    uint64_t toc = rd<uint64_t>(16);
    uint64_t ns = rd<uint64_t>(toc);
    if (ns > 64) throw Bad("içindekiler tablosu bozuk");
    std::map<std::string, std::pair<uint64_t, uint64_t>> sec;
    for (uint64_t i = 0; i < ns; ++i) {
      size_t o = toc + 8 + i * 32;
      need(o, 32);
      char name[17] = {0};
      std::memcpy(name, d + o, 16);
      sec[name] = {rd<uint64_t>(o + 16), rd<uint64_t>(o + 24)};
    }
    for (const char* s : {"TOKENS", "STRINGS", "FIELDS", "FIELDSETS", "PATHS", "SPECS"})
      if (!sec.count(s)) throw Bad(std::string("USDC bölümü eksik: ") + s);
    // TOKENS
    {
      size_t p = sec["TOKENS"].first;
      uint64_t nt = rd<uint64_t>(p), us = rd<uint64_t>(p + 8), cs = rd<uint64_t>(p + 16);
      need(p + 24, cs);
      std::vector<uint8_t> raw = fast_decompress(d + p + 24, cs, us);
      tokens.reserve(nt);
      size_t s = 0;
      for (size_t i = 0; i < raw.size() && tokens.size() < nt; ++i)
        if (raw[i] == 0) { tokens.emplace_back(reinterpret_cast<const char*>(raw.data() + s), i - s); s = i + 1; }
      while (tokens.size() < nt) tokens.emplace_back();
    }
    // STRINGS: u64 sayı + ham u32 belirteç indeksleri
    {
      size_t p = sec["STRINGS"].first;
      uint64_t c = rd<uint64_t>(p);
      need(p + 8, c * 4);
      strings.resize(c);
      if (c) std::memcpy(strings.data(), d + p + 8, c * 4);
    }
    // FIELDS: ad belirteçleri (sıkıştırılmış) + ValueRep'ler (LZ4)
    {
      size_t p = sec["FIELDS"].first;
      uint64_t nf = rd<uint64_t>(p);
      p += 8;
      comp_ints<uint32_t>(&p, nf, ftok);
      uint64_t cs = rd<uint64_t>(p);
      p += 8;
      need(p, cs);
      std::vector<uint8_t> raw = fast_decompress(d + p, cs, nf * 8);
      if (raw.size() < nf * 8) throw Bad("FIELDS kısa");
      frep.resize(nf);
      if (nf) std::memcpy(frep.data(), raw.data(), nf * 8);
    }
    // FIELDSETS: alan indeksleri, ~0 ile sonlanan kümeler
    {
      size_t p = sec["FIELDSETS"].first;
      uint64_t c = rd<uint64_t>(p);
      p += 8;
      comp_ints<uint32_t>(&p, c, fsets);
    }
    // PATHS: önce-derinlik kodlanmış ağaç (indeks, öğe belirteci, sıçrama)
    {
      size_t p = sec["PATHS"].first;
      uint64_t np = rd<uint64_t>(p);
      uint64_t ne = rd<uint64_t>(p + 8);
      p += 16;
      std::vector<uint32_t> pidx;
      std::vector<int32_t> etok, jump;
      comp_ints<uint32_t>(&p, ne, pidx);
      comp_ints<int32_t>(&p, ne, etok);
      comp_ints<int32_t>(&p, ne, jump);
      paths.assign(np, std::string());
      build_paths(pidx, etok, jump, 0, std::string(), 0);
    }
    // SPECS
    {
      size_t p = sec["SPECS"].first;
      uint64_t c = rd<uint64_t>(p);
      p += 8;
      std::vector<uint32_t> a, b, t;
      comp_ints<uint32_t>(&p, c, a);
      comp_ints<uint32_t>(&p, c, b);
      comp_ints<uint32_t>(&p, c, t);
      specs.resize(c);
      for (size_t i = 0; i < c; ++i) specs[i] = {a[i], b[i], t[i]};
    }
  }

  // jump: -2 yaprak, -1 yalnız çocuk, 0 yalnız kardeş (hemen ardından), >0 çocuk ardından + kardeş i+jump'ta
  void build_paths(const std::vector<uint32_t>& pidx, const std::vector<int32_t>& etok, const std::vector<int32_t>& jump,
                   size_t cur, std::string parent, int depth) {
    if (depth > 4096) throw Bad("yol ağacı çok derin");
    bool child, sib;
    do {
      if (cur >= pidx.size()) return;
      if (++visits > pidx.size()) throw Bad("yol ağacı tutarsız (düğüm yeniden ziyaret edildi)");
      size_t me = cur++;
      std::string here;
      if (parent.empty()) here = "/";
      else {
        int32_t t = etok[me];
        bool prop = t < 0;
        const std::string& e = tok(uint32_t(prop ? -t : t));
        if (prop) here = parent + "." + e;
        else if (!e.empty() && e[0] == '{') here = parent + e;
        else here = (parent == "/" ? "" : parent) + "/" + e;
      }
      if (pidx[me] < paths.size()) paths[pidx[me]] = here;
      int32_t j = jump[me];
      child = j > 0 || j == -1;
      sib = j >= 0;
      if (child) {
        if (sib) build_paths(pidx, etok, jump, me + size_t(j), parent, depth + 1);
        parent = here;
      }
    } while (child || sib);
  }

  // ---------------------------------------------------------------- değer açma
  static int type_of(uint64_t r) { return int((r >> 48) & 0xFF); }
  static bool is_array(uint64_t r) { return (r >> 63) & 1; }
  static bool is_inlined(uint64_t r) { return (r >> 62) & 1; }
  static bool is_comp(uint64_t r) { return (r >> 61) & 1; }
  static uint64_t payload(uint64_t r) { return r & ((uint64_t(1) << 48) - 1); }

  static Value num(double x) { Value v; v.kind = Value::Number; v.num = x; return v; }
  static Value tuple(const double* x, int k) { Value v; v.kind = Value::Tuple; for (int i = 0; i < k; ++i) v.items.push_back(num(x[i])); return v; }

  static int comps(int t) {
    switch (t) {
      case tV2d: case tV2f: case tV2h: case tV2i: return 2;
      case tV3d: case tV3f: case tV3h: case tV3i: return 3;
      case tV4d: case tV4f: case tV4h: case tV4i: case tQd: case tQf: case tQh: return 4;
      case tM2d: return 4;
      case tM3d: return 9;
      case tM4d: return 16;
      default: return 1;
    }
  }
  // bileşen biçimi: 'd' double, 'f' float, 'h' half, 'i' int32, 'I' uint32, 'l' int64, 'L' uint64, 'b' bool/uchar
  static char ctype(int t) {
    switch (t) {
      case tBool: case tUChar: return 'b';
      case tInt: case tV2i: case tV3i: case tV4i: return 'i';
      case tUInt: return 'I';
      case tInt64: return 'l';
      case tUInt64: return 'L';
      case tHalf: case tV2h: case tV3h: case tV4h: case tQh: return 'h';
      case tFloat: case tV2f: case tV3f: case tV4f: case tQf: return 'f';
      default: return 'd';   // double, vec*d, matris, quatd, timecode
    }
  }
  static size_t csize(char c) { return c == 'b' ? 1 : c == 'h' ? 2 : (c == 'd' || c == 'l' || c == 'L') ? 8 : 4; }
  double comp_at(size_t off, char c) const {
    switch (c) {
      case 'b': return rd<uint8_t>(off);
      case 'i': return rd<int32_t>(off);
      case 'I': return rd<uint32_t>(off);
      case 'l': return double(rd<int64_t>(off));
      case 'L': return double(rd<uint64_t>(off));
      case 'h': return half2f(rd<uint16_t>(off));
      case 'f': return rd<float>(off);
      default: return rd<double>(off);
    }
  }
  static bool numeric(int t) { return (t >= tBool && t <= tDouble) || (t >= tM2d && t <= tV4i) || t == tTimeCode; }

  // kuaterniyon belleği (x, y, z, w) -> USDA sırası (w, x, y, z)
  static void quat_fix(double* q) { double w = q[3]; q[3] = q[2]; q[2] = q[1]; q[1] = q[0]; q[0] = w; }

  Value scalar_numeric(int t, size_t off) const {
    int k = comps(t);
    char c = ctype(t);
    double x[16];
    for (int i = 0; i < k; ++i) x[i] = comp_at(off + size_t(i) * csize(c), c);
    if (k == 1) return num(x[0]);
    if (t == tQd || t == tQf || t == tQh) quat_fix(x);
    if (t == tM2d || t == tM3d || t == tM4d) {
      int r = t == tM2d ? 2 : t == tM3d ? 3 : 4;
      Value v; v.kind = Value::Tuple;
      for (int i = 0; i < r; ++i) v.items.push_back(tuple(x + i * r, r));
      return v;
    }
    return tuple(x, k);
  }

  Value inlined(int t, uint64_t p) const {
    uint32_t u = uint32_t(p);
    switch (t) {
      case tBool: case tUChar: case tUInt: case tSpecifier: case tPermission: case tVariability: return num(u);
      case tInt: return num(int32_t(u));
      case tInt64: return num(double(int64_t(int32_t(u))));
      case tUInt64: return num(u);
      case tHalf: return num(half2f(uint16_t(u)));
      case tFloat: case tDouble: case tTimeCode: { float f; std::memcpy(&f, &u, 4); return num(f); }
      case tToken: { Value v; v.kind = Value::Token; v.str = tok(u); return v; }
      case tString: { Value v; v.kind = Value::String; v.str = str(u); return v; }
      case tAsset: { Value v; v.kind = Value::Asset; v.str = tok(u); return v; }
      default: break;
    }
    if (numeric(t)) {   // vektör/matris: bileşenler int8 olarak gömülü (matrislerde köşegen)
      int8_t b[8];
      std::memcpy(b, &p, 6);
      double x[16] = {0};
      if (t == tM2d || t == tM3d || t == tM4d) {
        int r = t == tM2d ? 2 : t == tM3d ? 3 : 4;
        Value v; v.kind = Value::Tuple;
        for (int i = 0; i < r; ++i) { double row[4] = {0, 0, 0, 0}; row[i] = b[i]; v.items.push_back(tuple(row, r)); }
        return v;
      }
      int k = comps(t);
      for (int i = 0; i < k; ++i) x[i] = b[i];
      if (t == tQd || t == tQf || t == tQh) quat_fix(x);
      return tuple(x, k);
    }
    return Value();
  }

  size_t arr_count(size_t* off) const {
    if (at_least(0, 7, 0)) { uint64_t c = rd<uint64_t>(*off); *off += 8; return size_t(c); }
    uint32_t c = rd<uint32_t>(*off); *off += 4; return c;
  }

  Value array_numeric(int t, uint64_t r) const {
    Value v; v.kind = Value::Array;
    size_t off = payload(r);
    if (off == 0) { v.tuple = comps(t); return v; }
    size_t cnt = arr_count(&off);
    int k = comps(t);
    char c = ctype(t);
    v.tuple = k;
    if (cnt > (size_t(1) << 31) || cnt * size_t(k) > n * 8 + 1024) throw Bad("dizi boyu dosyayla uyumsuz");
    v.flat.resize(cnt * size_t(k));
    if (is_comp(r)) {
      if (c == 'i' || c == 'I') {
        std::vector<int32_t> iv;
        comp_ints<int32_t>(&off, cnt, iv);
        for (size_t i = 0; i < cnt; ++i) v.flat[i] = c == 'I' ? float(uint32_t(iv[i])) : float(iv[i]);
      } else if (c == 'l' || c == 'L') {
        std::vector<int64_t> iv;
        comp_ints<int64_t>(&off, cnt, iv);
        for (size_t i = 0; i < cnt; ++i) v.flat[i] = float(iv[i]);
      } else {   // kayan nokta: 'i' tamsayı olarak, 't' arama tablosu
        uint8_t code = rd<uint8_t>(off);
        off += 1;
        if (code == 'i') {
          std::vector<int32_t> iv;
          comp_ints<int32_t>(&off, cnt * size_t(k), iv);
          for (size_t i = 0; i < iv.size() && i < v.flat.size(); ++i) v.flat[i] = float(iv[i]);
        } else if (code == 't') {
          uint32_t lut = rd<uint32_t>(off);
          off += 4;
          size_t es = csize(c) * size_t(k);
          size_t lut_off = off;
          need(off, size_t(lut) * es);
          off += size_t(lut) * es;
          std::vector<uint32_t> ix;
          comp_ints<uint32_t>(&off, cnt, ix);
          for (size_t i = 0; i < cnt; ++i) {
            uint32_t j = ix[i] < lut ? ix[i] : 0;
            for (int q = 0; q < k; ++q) v.flat[i * k + q] = float(comp_at(lut_off + j * es + size_t(q) * csize(c), c));
          }
        } else throw Bad("bilinmeyen kayan nokta sıkıştırma kodu");
      }
    } else {
      size_t cs = csize(c);
      need(off, cnt * size_t(k) * cs);
      if (c == 'f') std::memcpy(v.flat.data(), d + off, cnt * size_t(k) * 4);
      else for (size_t i = 0; i < cnt * size_t(k); ++i) v.flat[i] = float(comp_at(off + i * cs, c));
    }
    if (t == tQd || t == tQf || t == tQh)
      for (size_t i = 0; i < cnt; ++i) { double q[4] = {v.flat[i * 4], v.flat[i * 4 + 1], v.flat[i * 4 + 2], v.flat[i * 4 + 3]}; quat_fix(q); for (int z = 0; z < 4; ++z) v.flat[i * 4 + z] = float(q[z]); }
    if (t == tM2d || t == tM3d || t == tM4d) {   // matris dizileri: ağaç biçimine çevir (nadir)
      int rr = t == tM2d ? 2 : t == tM3d ? 3 : 4;
      Value a; a.kind = Value::Array;
      for (size_t i = 0; i < cnt; ++i) {
        Value m; m.kind = Value::Tuple;
        for (int row = 0; row < rr; ++row) { double x[4]; for (int q = 0; q < rr; ++q) x[q] = v.flat[i * k + row * rr + q]; m.items.push_back(tuple(x, rr)); }
        a.items.push_back(std::move(m));
      }
      return a;
    }
    v.flat.shrink_to_fit();
    return v;
  }

  Value string_list(size_t off, bool count_u64, int kind_of, bool by_string) const {
    Value v; v.kind = Value::Array;
    size_t cnt = count_u64 ? size_t(rd<uint64_t>(off)) : arr_count(&off);
    if (count_u64) off += 8;
    if (cnt > n) throw Bad("liste boyu dosyayla uyumsuz");
    need(off, cnt * 4);
    for (size_t i = 0; i < cnt; ++i) {
      uint32_t ix = rd<uint32_t>(off + i * 4);
      Value e; e.kind = Value::Kind(kind_of);
      e.str = kind_of == Value::Path ? path(ix) : by_string ? str(ix) : tok(ix);
      v.items.push_back(std::move(e));
    }
    return v;
  }

  Value unpack(uint64_t r, int depth = 0) const {
    if (depth > 16) throw Bad("değer özyinelemesi çok derin");
    int t = type_of(r);
    if (t == tValueBlock) return Value();
    if (is_inlined(r)) return inlined(t, payload(r));
    size_t off = payload(r);
    if (is_array(r)) {
      if (numeric(t)) return array_numeric(t, r);
      if (off == 0) { Value v; v.kind = Value::Array; return v; }
      if (t == tToken) return string_list(off, false, Value::Token, false);
      if (t == tString) return string_list(off, false, Value::String, true);
      if (t == tAsset) return string_list(off, false, Value::Asset, true);   // varlık dizileri dize tablosundan
      return Value();
    }
    if (numeric(t)) return scalar_numeric(t, off);
    switch (t) {
      case tToken: { Value v; v.kind = Value::Token; v.str = tok(rd<uint32_t>(off)); return v; }
      case tString: { Value v; v.kind = Value::String; v.str = str(rd<uint32_t>(off)); return v; }
      case tAsset: { Value v; v.kind = Value::Asset; v.str = tok(rd<uint32_t>(off)); return v; }
      case tTokenVec: return string_list(off, true, Value::Token, false);
      case tStringVec: return string_list(off, true, Value::String, true);
      case tPathVec: return string_list(off, true, Value::Path, false);
      case tDoubleVec: {
        Value v; v.kind = Value::Array; v.tuple = 1;
        uint64_t c = rd<uint64_t>(off);
        if (c > n / 8) throw Bad("dizi boyu dosyayla uyumsuz");
        need(off + 8, c * 8);
        for (uint64_t i = 0; i < c; ++i) v.flat.push_back(float(rd<double>(off + 8 + i * 8)));
        return v;
      }
      case tTimeSamples: {   // [i64 sıçrama][zamanlar rep][i64 sıçrama][u64 sayı][değer rep'leri] -> ilk örnek
        int64_t j1 = rd<int64_t>(off);
        size_t q = size_t(int64_t(off) + j1) + 8;
        int64_t j2 = rd<int64_t>(q);
        size_t vs = size_t(int64_t(q) + j2);
        uint64_t nv = rd<uint64_t>(vs);
        if (nv == 0) return Value();
        if (nv > (n - std::min(n, vs)) / 8) throw Bad("zaman örneği sayısı dosyayla uyumsuz");
        last_ns = nv;
        if (time != time || nv == 1) return unpack(rd<uint64_t>(vs + 8), depth + 1);
        Value times = unpack(rd<uint64_t>(size_t(int64_t(off) + j1)), depth + 1);
        last_ns = nv;
        // yalnızca istenen anı çevreleyen iki örnek açılır (74 karelik dizide 74 dizi değil)
        size_t m = std::min<size_t>(nv, times.flat.size());
        if (m == 0) return Value();
        size_t hi = 0;
        while (hi < m && times.flat[hi] < time) ++hi;
        std::vector<std::pair<double, Value>> smp;
        if (hi == 0 || hi >= m) { size_t k = hi == 0 ? 0 : m - 1; smp.push_back({times.flat[k], unpack(rd<uint64_t>(vs + 8 + k * 8), depth + 1)}); }
        else {
          smp.push_back({times.flat[hi - 1], unpack(rd<uint64_t>(vs + 8 + (hi - 1) * 8), depth + 1)});
          if (times.flat[hi] != time || true) smp.push_back({times.flat[hi], unpack(rd<uint64_t>(vs + 8 + hi * 8), depth + 1)});
        }
        return sample_at(smp, time);
      }
      default: return Value();
    }
  }

  // VariantSelectionMap: u64 sayı + (u32 dize anahtar, u32 dize değer) çiftleri
  std::map<std::string, std::string> var_sel(uint64_t r) const {
    std::map<std::string, std::string> m;
    if (type_of(r) != tVarSel || is_inlined(r)) return m;
    size_t off = payload(r);
    uint64_t c = rd<uint64_t>(off);
    off += 8;
    if (c > (n - std::min(n, off)) / 8) throw Bad("varyant seçimi boyu");
    for (uint64_t i = 0; i < c; ++i, off += 8) m[str(rd<uint32_t>(off))] = str(rd<uint32_t>(off + 4));
    return m;
  }

  Value get(uint64_t rep) const override {
    try { return unpack(rep); } catch (const std::exception&) { return Value(); }
  }

  // liste işlemleri: başlık baytı + (açık, eklenen, öne, arkaya, silinen, sıralı) listeler; silinen/sıralı hariç birleştirilir
  template <class F> void list_op(uint64_t r, F item) const {
    if (is_inlined(r)) return;
    size_t off = payload(r);
    uint8_t h = rd<uint8_t>(off);
    off += 1;
    const uint8_t bits[6] = {2, 4, 32, 64, 8, 16};
    for (int b = 0; b < 6; ++b) {
      if (!(h & bits[b])) continue;
      uint64_t c = rd<uint64_t>(off);
      off += 8;
      if (off > n || c > (n - off) / 4) throw Bad("liste işlemi boyu dosyayla uyumsuz");   // her öğe >= 4 bayt
      for (uint64_t i = 0; i < c; ++i) { off = item(off, b < 4); need(off, 0); }
    }
  }
  std::vector<std::string> path_list(uint64_t r) const {
    std::vector<std::string> out;
    if (type_of(r) != tPathLO) return out;
    list_op(r, [&](size_t off, bool use) { if (use) out.push_back(path(rd<uint32_t>(off))); return off + 4; });
    return out;
  }
  // sözlük atlama: u64 sayı, (u32 anahtar, i64 sıçrama -> rep) çiftleri; burada yalnızca sonu bulmak için
  size_t skip_dict(size_t off) const {
    uint64_t c = rd<uint64_t>(off);
    off += 8;
    if (off > n || c > (n - off) / 12) throw Bad("sözlük boyu dosyayla uyumsuz");
    for (uint64_t i = 0; i < c; ++i) {   // anahtar (u32) + i64 sıçrama; sıçrama 8 ise rep hemen ardındadır
      int64_t j = rd<int64_t>(off + 4);
      off += 4 + 8 + (j == 8 ? 8 : 0);
    }
    return off;
  }
  Value references(uint64_t r) const {
    Value out; out.kind = Value::Array;
    int t = type_of(r);
    if (t != tRefLO && t != tPayloadLO && t != tPayload) return out;
    auto one = [&](size_t off, bool use, bool has_dict) {
      uint32_t asset = rd<uint32_t>(off), prim = rd<uint32_t>(off + 4);
      off += 8 + 16;   // + katman ofseti (2 double)
      if (has_dict) off = skip_dict(off);
      if (use) {
        Value e;
        std::string a = str(asset), p = prim < paths.size() ? path(prim) : std::string();
        if (!a.empty()) {
          e.kind = Value::Asset; e.str = a;
          if (!p.empty() && p != "/") { Value pv; pv.kind = Value::Path; pv.str = p; e.items.push_back(pv); }
        } else { e.kind = Value::Path; e.str = p; }
        out.items.push_back(std::move(e));
      }
      return off;
    };
    if (t == tPayload) { one(payload(r), true, false); return out; }
    list_op(r, [&](size_t off, bool use) { return one(off, use, t == tRefLO); });
    return out;
  }
};

}  // namespace

const Value& Property::v() const {
  if (lazy && src) { value = src->get(rep); lazy = false; }
  return value;
}
void Property::release() const {
  if (src && !lazy) { value = Value(); lazy = true; }
}

bool parse_usdc(std::vector<uint8_t> data, Layer& L, std::string* err, double time, const VariantSel* vsel) {
  try {
    auto cp = std::make_shared<Crate>();
    Crate& c = *cp;
    c.bytes = std::move(data);
    c.d = c.bytes.data();
    c.n = c.bytes.size();
    c.time = time;
    L.lazy_src = cp;
    c.read_sections();
    L.root.path = "/";
    L.root.name = "";
    std::map<std::string, Prim*> prims;
    prims["/"] = &L.root;
    // alan kümesi başlangıçları
    std::vector<size_t> set_start;
    for (size_t i = 0; i < c.fsets.size(); ++i) if (i == 0 || c.fsets[i - 1] == 0xFFFFFFFFu) set_start.push_back(i);
    auto fields = [&](uint32_t fs, auto&& fn) {
      for (size_t i = fs; i < c.fsets.size() && c.fsets[i] != 0xFFFFFFFFu; ++i) {
        uint32_t fi = c.fsets[i];
        if (fi < c.ftok.size()) fn(c.tok(c.ftok[fi]), c.frep[fi]);
      }
    };
    // yollar derinliğe göre: önce ebeveyn prim'ler kurulur
    std::vector<size_t> order(c.specs.size());
    for (size_t i = 0; i < order.size(); ++i) order[i] = i;
    auto depth = [&](size_t i) { const std::string& p = c.path(c.specs[i].path); size_t k = 0; for (char ch : p) k += ch == '/' || ch == '.'; return k; };
    std::stable_sort(order.begin(), order.end(), [&](size_t a, size_t b) { return depth(a) < depth(b); });
    std::map<Prim*, std::vector<std::string>> child_order;
    // varyant seçimleri (sahip prim yolu -> küme -> seçim); geçersiz kılma önceliklidir
    std::map<std::string, std::map<std::string, std::string>> vs;
    for (auto& sp : c.specs) {
      if (sp.type != 6) continue;
      const std::string& p = c.path(sp.path);
      if (p.find('{') != std::string::npos) continue;
      fields(sp.fset, [&](const std::string& f, uint64_t r) { if (f == "variantSelection") vs[p] = c.var_sel(r); });
    }
    // "/X{küme=seçim}/Y" -> "/X/Y" (seçili değilse boş)
    auto strip = [&](std::string p) -> std::string {
      for (;;) {
        size_t a = p.find('{');
        if (a == std::string::npos) return p;
        size_t b = p.find('}', a), e = p.find('=', a);
        if (b == std::string::npos || e == std::string::npos || e > b) return std::string();
        std::string owner = p.substr(0, a), set = p.substr(a + 1, e - a - 1), sel = p.substr(e + 1, b - e - 1);
        std::string want;
        if (vsel) { auto o = vsel->find(set); if (o != vsel->end()) want = o->second; }
        if (want.empty()) { auto oi = vs.find(owner); if (oi != vs.end()) { auto si = oi->second.find(set); if (si != oi->second.end()) want = si->second; } }
        if (want != sel) return std::string();
        std::string rest = p.substr(b + 1);
        if (!rest.empty() && rest[0] != '/' && rest[0] != '.') rest = "/" + rest;
        p = owner + rest;
      }
    };
    // weak: varyant görüşü (yerelde olanı ezmez)
    auto process = [&](size_t si, const std::string& p, bool weak) {
      const auto& sp = c.specs[si];
      if (p.empty() || p.find('[') != std::string::npos) return;   // hedef özellikleri
      if (sp.type == 7) {   // sözde kök: katman meta verisi
        fields(sp.fset, [&](const std::string& f, uint64_t r) {
          if (f == "primChildren") { Value v = c.unpack(r); for (auto& e : v.items) child_order[&L.root].push_back(e.str); }
          else if (f == "upAxis" || f == "metersPerUnit" || f == "defaultPrim" || f == "startTimeCode" || f == "endTimeCode" || f == "timeCodesPerSecond" || f == "framesPerSecond") L.meta[f] = c.unpack(r);
        });
        return;
      }
      if (sp.type == 6) {   // prim
        size_t sl = p.rfind('/');
        std::string parent = sl == 0 ? "/" : p.substr(0, sl);
        auto pit = prims.find(parent);
        if (pit == prims.end()) return;
        Prim* dst = nullptr;
        std::unique_ptr<Prim> fresh;
        auto ex = prims.find(p);
        if (ex != prims.end()) { if (!weak) return; dst = ex->second; }
        else {
          fresh = std::make_unique<Prim>();
          fresh->name = p.substr(sl + 1);
          fresh->path = p;
          fresh->parent = pit->second;
          fresh->spec = "def";
          dst = fresh.get();
        }
        fields(sp.fset, [&](const std::string& f, uint64_t r) {
          if (f == "specifier") { if (fresh) { int s2 = int(c.unpack(r).num); dst->spec = s2 == 1 ? "over" : s2 == 2 ? "class" : "def"; } }
          else if (f == "typeName") { if (dst->type.empty()) dst->type = c.unpack(r).str; }
          else if (f == "primChildren") { Value v = c.unpack(r); for (auto& e : v.items) child_order[dst].push_back(e.str); }
          else if ((f == "references" || f == "payload") && !dst->meta.count(f)) dst->meta[f] = c.references(r);
          else if ((f == "active" || f == "kind" || f == "instanceable") && !dst->meta.count(f)) dst->meta[f] = c.unpack(r);
        });
        if (fresh) { prims[p] = fresh.get(); pit->second->children.push_back(std::move(fresh)); }
        return;
      }
      if (sp.type == 1 || sp.type == 8) {   // özellik / ilişki
        size_t dot = p.rfind('.');
        if (dot == std::string::npos) return;
        auto pit = prims.find(p.substr(0, dot));
        if (pit == prims.end()) return;
        std::string pname = p.substr(dot + 1);
        if (weak && pit->second->prop(pname)) return;   // yerel görüş güçlü
        Property pr;
        pr.name = pname;
        if (sp.type == 8) pr.type = "rel";
        bool have_default = false;
        Value ts;
        fields(sp.fset, [&](const std::string& f, uint64_t r) {
          if (f == "typeName") pr.type = c.unpack(r).str;
          else if (f == "default") {
            if (Crate::is_array(r) && !Crate::is_inlined(r)) {   // büyük dizi: tembel
              pr.lazy = true; pr.rep = r; pr.src = cp.get(); pr.has_value = true;
            } else { pr.value = c.unpack(r); pr.has_value = pr.value.kind != Value::None; }
            have_default = true;
          }
          else if (f == "timeSamples") { c.last_ns = 0; ts = c.unpack(r); pr.animated = c.last_ns > 1; }
          else if (f == "variability") pr.uniform = c.unpack(r).num == 1;
          else if (f == "targetPaths") { for (auto& t : c.path_list(r)) { std::string q = strip(t); if (!q.empty()) pr.targets.push_back(q); } }
          else if (f == "connectionPaths") { for (auto& t : c.path_list(r)) { std::string q = strip(t); if (!q.empty()) pr.connections.push_back(q); } }
          else if (f == "interpolation" || f == "elementSize" || f == "colorSpace") pr.meta[f] = c.unpack(r);
        });
        // USD kuralı: zaman örnekleri varsa varsayılan değerden güçlüdür
        if (ts.kind != Value::None) { pr.value = std::move(ts); pr.has_value = true; pr.lazy = false; pr.src = nullptr; }
        (void)have_default;
        pit->second->props.push_back(std::move(pr));
      }
    };
    std::vector<std::pair<size_t, std::string>> weak;
    for (size_t si : order) {
      const std::string& p = c.path(c.specs[si].path);
      if (p.find('{') == std::string::npos) process(si, p, false);
      else if (c.specs[si].type != 10 && c.specs[si].type != 11) { std::string q = strip(p); if (!q.empty()) weak.push_back({si, q}); }
    }
    auto dq = [](const std::string& p) { size_t k = 0; for (char ch : p) k += ch == '/' || ch == '.'; return k; };
    std::stable_sort(weak.begin(), weak.end(), [&](const std::pair<size_t, std::string>& a, const std::pair<size_t, std::string>& b) { return dq(a.second) < dq(b.second); });
    for (auto& w : weak) process(w.first, w.second, true);
    // çocuk sırası primChildren alanına göre
    for (auto& kv : child_order) {
      auto& ch = kv.first->children;
      std::vector<std::unique_ptr<Prim>> sorted;
      std::map<std::string, size_t> at;
      for (size_t i = 0; i < ch.size(); ++i) at.emplace(ch[i]->name, i);
      for (auto& nm : kv.second) {
        auto it = at.find(nm);
        if (it != at.end() && ch[it->second]) sorted.push_back(std::move(ch[it->second]));
      }
      for (auto& x : ch) if (x) sorted.push_back(std::move(x));
      ch.swap(sorted);
    }
    for (auto& kv : prims) L.by_path[kv.first] = kv.second;
    return true;
  } catch (const std::exception& e) {
    if (err) *err = std::string("USDC: ") + e.what();
    return false;
  }
}

}  // namespace akis::usd
