// AKIŞ — USDZ (zip) okuyucu ve dizin arşivi. CC0 1.0 — kamu malı.
// Zip yerel/merkezi dizin yapısı PKWARE APPNOTE belgesindeki açık biçimden uygulanmıştır.
#include <cstring>
#include <fstream>
#include "akis/image.h"
#include "akis/usd.h"

namespace akis::usd {
namespace {
uint16_t le16(const uint8_t* p) { return uint16_t(p[0] | (p[1] << 8)); }
uint32_t le32(const uint8_t* p) { return uint32_t(p[0]) | (uint32_t(p[1]) << 8) | (uint32_t(p[2]) << 16) | (uint32_t(p[3]) << 24); }

std::string norm(std::string p) {
  while (p.rfind("./", 0) == 0) p = p.substr(2);
  // "a/b/../c" -> "a/c"
  std::vector<std::string> parts;
  size_t s = 0;
  while (s <= p.size()) {
    size_t e = p.find('/', s);
    if (e == std::string::npos) e = p.size();
    std::string t = p.substr(s, e - s);
    if (t == "..") { if (!parts.empty()) parts.pop_back(); }
    else if (!t.empty() && t != ".") parts.push_back(t);
    s = e + 1;
  }
  std::string r;
  for (size_t i = 0; i < parts.size(); ++i) r += (i ? "/" : "") + parts[i];
  return r;
}

struct ZipArchive : Archive {
  std::vector<uint8_t> data;
  struct Ent { size_t off, csize, usize; int method; };
  std::map<std::string, Ent> ents;
  std::vector<std::string> order;
  bool read(const std::string& path, std::vector<uint8_t>& out) override {
    auto it = ents.find(norm(path));
    if (it == ents.end()) return false;
    const Ent& e = it->second;
    if (e.off + 30 > data.size()) return false;
    const uint8_t* lh = data.data() + e.off;
    size_t start = e.off + 30 + le16(lh + 26) + le16(lh + 28);
    if (start + e.csize > data.size()) return false;
    if (e.method == 0) { out.assign(data.begin() + start, data.begin() + start + e.csize); return true; }
    if (e.method == 8) return inflate(data.data() + start, e.csize, out, true, e.usize);
    return false;
  }
};

struct DirArchive : Archive {
  std::string dir;
  bool read(const std::string& path, std::vector<uint8_t>& out) override {
    std::string p = path.size() && path[0] == '/' ? path : dir + "/" + path;
    std::ifstream f(p, std::ios::binary);
    if (!f) return false;
    auto rd = [&](std::ifstream& f, std::vector<uint8_t>& o) { f.seekg(0, std::ios::end); std::streamoff n = f.tellg(); f.seekg(0); o.resize(size_t(n > 0 ? n : 0)); if (n > 0) f.read(reinterpret_cast<char*>(o.data()), n); };
    rd(f, out);   // tek seferde (bayt bayt yineleyici çok yavaştı)
    return true;
  }
};
}  // namespace

std::unique_ptr<Archive> open_usdz(const std::string& file, std::string* root, std::string* err) {
  auto z = std::make_unique<ZipArchive>();
  std::ifstream f(file, std::ios::binary);
  if (!f) { if (err) *err = "açılamadı: " + file; return nullptr; }
  auto rd = [&](std::ifstream& f, std::vector<uint8_t>& o) { f.seekg(0, std::ios::end); std::streamoff n = f.tellg(); f.seekg(0); o.resize(size_t(n > 0 ? n : 0)); if (n > 0) f.read(reinterpret_cast<char*>(o.data()), n); };
  rd(f, z->data);
  const auto& d = z->data;
  // merkezi dizin sonu kaydı
  if (d.size() < 22) { if (err) *err = "zip çok kısa"; return nullptr; }
  size_t eocd = std::string::npos;
  for (size_t i = d.size() - 22 + 1; i-- > 0 && d.size() - i < 70000;) {
    if (le32(&d[i]) == 0x06054b50) { eocd = i; break; }
  }
  if (eocd == std::string::npos) { if (err) *err = "zip dizini bulunamadı"; return nullptr; }
  size_t n = le16(&d[eocd + 10]);
  size_t cd = le32(&d[eocd + 16]);
  for (size_t k = 0; k < n && cd + 46 <= d.size(); ++k) {
    if (le32(&d[cd]) != 0x02014b50) break;
    int method = le16(&d[cd + 10]);
    size_t csz = le32(&d[cd + 20]), usz = le32(&d[cd + 24]);
    size_t nl = le16(&d[cd + 28]), xl = le16(&d[cd + 30]), cl = le16(&d[cd + 32]);
    size_t off = le32(&d[cd + 42]);
    std::string name(reinterpret_cast<const char*>(&d[cd + 46]), nl);
    z->ents[norm(name)] = {off, csz, usz, method};
    z->order.push_back(norm(name));
    cd += 46 + nl + xl + cl;
  }
  // varsayılan katman: arşivdeki ilk USD dosyası (USDZ kuralı)
  for (auto& nm : z->order) {
    std::string low = nm;
    for (auto& c : low) c = char(std::tolower(c));
    if (low.size() > 4 && (low.rfind(".usda") == low.size() - 5 || low.rfind(".usdc") == low.size() - 5 || low.rfind(".usd") == low.size() - 4)) {
      if (root) *root = nm;
      return z;
    }
  }
  if (err) *err = "USDZ içinde USD katmanı yok";
  return nullptr;
}

std::unique_ptr<Archive> open_dir(const std::string& dir) {
  auto a = std::make_unique<DirArchive>();
  a->dir = dir.empty() ? "." : dir;
  return a;
}

}  // namespace akis::usd
