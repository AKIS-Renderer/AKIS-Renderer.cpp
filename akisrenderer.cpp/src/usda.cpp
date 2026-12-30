// AKIŞ — USDA (USD metin biçimi) ayrıştırıcı. CC0 1.0 — kamu malı.
// Biçim, USD'nin açık metin dilbilgisinden kendi uygulamamızdır (alt küme: prim/özellik/meta veri/varlık/yol).
#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <utility>
#include "akis/usd.h"

namespace akis::usd {

const Property* Prim::prop(const std::string& n) const {
  for (auto& p : props) if (p.name == n) return &p;
  return nullptr;
}
const Prim* Prim::child(const std::string& n) const {
  for (auto& c : children) if (c->name == n) return c.get();
  return nullptr;
}

namespace {
bool lerp_into(Value& a, const Value& b, double w) {   // a = a*(1-w) + b*w; uyumsuzsa false
  if (a.kind == Value::Number && b.kind == Value::Number) { a.num += (b.num - a.num) * w; return true; }
  if (a.tuple && a.tuple == b.tuple && a.flat.size() == b.flat.size()) {
    for (size_t i = 0; i < a.flat.size(); ++i) a.flat[i] += float((b.flat[i] - a.flat[i]) * w);
    return true;
  }
  if (a.is_list() && b.is_list() && a.items.size() == b.items.size()) {
    std::vector<Value> keep = a.items;
    for (size_t i = 0; i < a.items.size(); ++i) if (!lerp_into(a.items[i], b.items[i], w)) { a.items = keep; return false; }
    return true;
  }
  return false;
}
}  // namespace

Value sample_at(std::vector<std::pair<double, Value>>& s, double t) {
  if (s.empty()) return Value();
  if (t != t || s.size() == 1) return std::move(s.front().second);
  std::sort(s.begin(), s.end(), [](const std::pair<double, Value>& a, const std::pair<double, Value>& b) { return a.first < b.first; });
  if (t <= s.front().first) return std::move(s.front().second);
  if (t >= s.back().first) return std::move(s.back().second);
  size_t i = 1;
  while (s[i].first < t) ++i;
  Value a = std::move(s[i - 1].second);
  double w = (t - s[i - 1].first) / std::max(s[i].first - s[i - 1].first, 1e-12);
  lerp_into(a, s[i].second, w);   // uyumsuz türde önceki örnek kalır
  return a;
}

namespace {
enum TokType { T_EOF, T_IDENT, T_NUM, T_STR, T_ASSET, T_PATH, T_PUNCT };
struct Tok { TokType t = T_EOF; std::string s; double num = 0; int line = 0; };

struct Lexer {
  std::string src;   // kopya: çağıran geçici dizge verebilir
  size_t p = 0;
  int line = 1;
  explicit Lexer(std::string s) : src(std::move(s)) {}
  void skip_ws() {
    for (;;) {
      while (p < src.size() && std::isspace(static_cast<unsigned char>(src[p]))) { if (src[p] == '\n') ++line; ++p; }
      if (p < src.size() && src[p] == '#') { while (p < src.size() && src[p] != '\n') ++p; continue; }
      break;
    }
  }
  Tok next() {
    skip_ws();
    Tok t;
    t.line = line;
    if (p >= src.size()) return t;
    char c = src[p];
    if (c == '"' || c == '\'') {
      bool triple = src.compare(p, 3, std::string(3, c)) == 0;
      size_t q = p + (triple ? 3 : 1);
      std::string s;
      while (q < src.size()) {
        if (triple ? src.compare(q, 3, std::string(3, c)) == 0 : src[q] == c) break;
        if (src[q] == '\\' && q + 1 < src.size()) { char e = src[q + 1]; s += e == 'n' ? '\n' : e == 't' ? '\t' : e; q += 2; continue; }
        if (src[q] == '\n') ++line;
        s += src[q++];
      }
      p = q + (triple ? 3 : 1);
      t.t = T_STR; t.s = s;
      return t;
    }
    if (c == '@') {
      bool triple = src.compare(p, 3, "@@@") == 0;
      size_t q = p + (triple ? 3 : 1);
      size_t e = src.find(triple ? "@@@" : "@", q);
      if (e == std::string::npos) e = src.size();
      t.t = T_ASSET; t.s = src.substr(q, e - q);
      p = e + (triple ? 3 : 1);
      return t;
    }
    if (c == '<') {
      size_t e = src.find('>', p + 1);
      if (e == std::string::npos) e = src.size();
      t.t = T_PATH; t.s = src.substr(p + 1, e - p - 1);
      p = e + 1;
      return t;
    }
    if (std::isdigit(static_cast<unsigned char>(c)) || ((c == '-' || c == '+' || c == '.') && p + 1 < src.size() &&
        (std::isdigit(static_cast<unsigned char>(src[p + 1])) || src[p + 1] == '.' || src.compare(p + 1, 3, "inf") == 0))) {
      const char* b = src.c_str() + p;
      char* e = nullptr;
      if (src.compare(p, 4, "-inf") == 0) { t.num = -1e30; p += 4; }
      else { t.num = std::strtod(b, &e); p += size_t(e - b); }
      t.t = T_NUM;
      return t;
    }
    if (std::isalpha(static_cast<unsigned char>(c)) || c == '_') {
      size_t q = p;
      while (q < src.size() && (std::isalnum(static_cast<unsigned char>(src[q])) || src[q] == '_' || src[q] == ':' || src[q] == '.' ||
                                (src[q] == '[' && q + 1 < src.size() && src[q + 1] == ']')))
        q += src[q] == '[' ? 2 : 1;
      t.t = T_IDENT; t.s = src.substr(p, q - p);
      p = q;
      if (t.s == "inf" || t.s == "nan") { t.t = T_NUM; t.num = t.s == "inf" ? 1e30 : 0; }
      return t;
    }
    t.t = T_PUNCT; t.s = std::string(1, c);
    ++p;
    return t;
  }
};

struct Parser {
  Lexer lx;
  Tok cur;
  double time = __builtin_nan("");
  const VariantSel* vsel = nullptr;
  // seçili varyantları prim'e birleştir: seçim önce geçersiz kılmadan, sonra prim'in "variants" meta verisinden
  void compose(Prim& p) {
    if (p.variants.empty()) return;
    auto vm = p.meta.find("variants");
    for (auto& set : p.variants) {
      std::string sel;
      if (vsel) { auto o = vsel->find(set.first); if (o != vsel->end()) sel = o->second; }
      if (sel.empty() && vm != p.meta.end())
        for (auto& kv : vm->second.dict) if (kv.first == set.first) sel = kv.second.str;
      auto it = set.second.find(sel);
      if (it != set.second.end()) merge_weak(p, *it->second);
    }
    p.variants.clear();
  }
  std::string err;
  explicit Parser(std::string s, size_t start = 0) : lx(std::move(s)) { lx.p = start; cur = lx.next(); }
  void adv() { cur = lx.next(); }
  bool is(const char* s) const { return (cur.t == T_PUNCT || cur.t == T_IDENT) && cur.s == s; }
  bool expect(const char* s) {
    if (!is(s)) { if (err.empty()) err = "satır " + std::to_string(cur.line) + ": '" + s + "' bekleniyordu, '" + cur.s + "' bulundu"; return false; }
    adv();
    return true;
  }

  Value parse_value() {
    Value v;
    if (cur.t == T_NUM) { v.kind = Value::Number; v.num = cur.num; adv(); return v; }
    if (cur.t == T_STR) { v.kind = Value::String; v.str = cur.s; adv(); return v; }
    if (cur.t == T_ASSET) { v.kind = Value::Asset; v.str = cur.s; adv(); return v; }
    if (cur.t == T_PATH) { v.kind = Value::Path; v.str = cur.s; adv(); return v; }
    if (cur.t == T_IDENT) {
      if (cur.s == "None") { adv(); return v; }
      if (cur.s == "true" || cur.s == "false") { v.kind = Value::Number; v.num = cur.s == "true"; adv(); return v; }
      v.kind = Value::Token; v.str = cur.s; adv(); return v;
    }
    if (is("(") || is("[")) {
      bool arr = is("[");
      v.kind = arr ? Value::Array : Value::Tuple;
      const char* close = arr ? "]" : ")";
      adv();
      if (arr && (cur.t == T_NUM || is("("))) {   // sayısal dizi hızlı yolu
        int tup = 0;
        bool ok = true;
        while (cur.t != T_EOF && !is("]")) {
          int k = 0;
          if (cur.t == T_NUM) { v.flat.push_back(float(cur.num)); adv(); k = 1; }
          else if (is("(")) {
            adv();
            while (cur.t == T_NUM) { v.flat.push_back(float(cur.num)); adv(); ++k; if (is(",")) adv(); }
            if (!is(")")) { ok = false; break; }
            adv();
          } else { ok = false; break; }
          if (tup == 0) tup = k; else if (tup != k) { ok = false; break; }
          if (is(",")) adv();
        }
        if (ok) { v.tuple = tup ? tup : 1; v.flat.shrink_to_fit(); adv(); return v; }
        // karışık içerik: düz diziyi öğelere çevirip genel yola devam
        std::vector<float> f;
        f.swap(v.flat);
        int t = tup ? tup : 1;
        for (size_t i = 0; i + size_t(t) <= f.size(); i += size_t(t)) {
          Value e;
          if (t == 1) { e.kind = Value::Number; e.num = f[i]; }
          else { e.kind = Value::Tuple; for (int c = 0; c < t; ++c) { Value n; n.kind = Value::Number; n.num = f[i + c]; e.items.push_back(n); } }
          v.items.push_back(std::move(e));
        }
      }
      while (cur.t != T_EOF && !is(close)) {
        v.items.push_back(parse_value());
        if (is(",")) adv();
        else if (!is(close)) { adv(); }
      }
      adv();
      return v;
    }
    if (is("{")) {   // sözlük ya da zaman örnekleri { 1: (..), 2: (..) }
      v.kind = Value::Dict;
      adv();
      while (cur.t != T_EOF && !is("}")) {
        std::string key;
        if (cur.t == T_NUM) { key = std::to_string(cur.num); adv(); }
        else if (cur.t == T_STR) { key = cur.s; adv(); }
        else if (cur.t == T_IDENT) {
          // "string key = value" ya da "key: value"
          key = cur.s; adv();
          if (cur.t == T_IDENT || cur.t == T_STR) { key = cur.s; adv(); }
        } else { adv(); continue; }
        if (is(":") || is("=")) adv();
        v.dict.emplace_back(key, parse_value());
        if (is(",") || is(";")) adv();
      }
      adv();
      return v;
    }
    adv();
    return v;
  }

  // ( key = value ... ) meta veri bloğu; liste düzenleme önekleri (prepend/append/add/delete) yok sayılır
  void parse_meta(std::map<std::string, Value>& meta) {
    if (!is("(")) return;
    adv();
    while (cur.t != T_EOF && !is(")")) {
      if (cur.t == T_STR) { meta["doc"] = parse_value(); continue; }
      if (cur.t == T_IDENT && (cur.s == "prepend" || cur.s == "append" || cur.s == "add" || cur.s == "delete" || cur.s == "reorder")) adv();
      if (cur.t != T_IDENT) { adv(); continue; }
      std::string key = cur.s;
      adv();
      if (is("=")) { adv(); meta[key] = parse_value(); }
      if (is(";") || is(",")) adv();
    }
    adv();
  }

  void skip_block() {   // dengeli { } atla
    int depth = 0;
    do {
      if (is("{")) ++depth;
      else if (is("}")) --depth;
      adv();
    } while (cur.t != T_EOF && depth > 0);
  }

  bool parse_prim_body(Prim& prim, Layer& L) {
    if (!expect("{")) return false;
    while (cur.t != T_EOF && !is("}")) {
      if (cur.t == T_IDENT && (cur.s == "def" || cur.s == "over" || cur.s == "class")) {
        if (!parse_prim(prim, L)) return false;
        continue;
      }
      if (cur.t == T_IDENT && cur.s == "variantSet") {   // variantSet "küme" = { "ad" (meta) { ... } ... }
        adv();
        std::string set = cur.s;
        adv();
        if (is("=")) adv();
        if (!expect("{")) return false;
        while (cur.t != T_EOF && !is("}")) {
          if (cur.t != T_STR) { adv(); continue; }
          auto v = std::make_unique<Prim>();
          v->name = cur.s;
          v->path = prim.path;
          v->parent = prim.parent;
          v->spec = "over";
          adv();
          parse_meta(v->meta);
          if (!parse_prim_body(*v, L)) return false;
          compose(*v);
          std::string nm = v->name;
          prim.variants[set][nm] = std::move(v);
        }
        if (!expect("}")) return false;
        continue;
      }
      if (!parse_property(prim)) return false;
    }
    return expect("}");
  }

  bool parse_property(Prim& prim) {
    Property pr;
    while (cur.t == T_IDENT && (cur.s == "custom" || cur.s == "uniform" || cur.s == "varying" || cur.s == "config")) {
      if (cur.s == "uniform") pr.uniform = true;
      adv();
    }
    if (cur.t == T_IDENT && (cur.s == "prepend" || cur.s == "append" || cur.s == "add" || cur.s == "delete")) adv();
    if (cur.t != T_IDENT) { adv(); return true; }
    pr.type = cur.s;
    adv();
    if (cur.t != T_IDENT) { if (pr.type == "rel") {} else { return true; } }
    pr.name = cur.s;
    adv();
    std::string suffix;
    size_t dot = pr.name.rfind('.');
    if (dot != std::string::npos) {
      std::string sfx = pr.name.substr(dot + 1);
      if (sfx == "connect" || sfx == "timeSamples" || sfx == "spline") { suffix = sfx; pr.name = pr.name.substr(0, dot); }
    }
    if (is("=")) {
      adv();
      Value v = parse_value();
      if (suffix == "connect" || pr.type == "rel") {
        auto add_path = [&](const Value& x) { if (x.kind == Value::Path) (pr.type == "rel" ? pr.targets : pr.connections).push_back(x.str); };
        if (v.is_list()) for (auto& x : v.items) add_path(x); else add_path(v);
      } else if (suffix == "timeSamples") {
        if (v.kind == Value::Dict && !v.dict.empty()) {
          std::vector<std::pair<double, Value>> smp;
          for (auto& kv : v.dict) smp.push_back({std::strtod(kv.first.c_str(), nullptr), std::move(kv.second)});
          pr.animated = smp.size() > 1;
          pr.value = sample_at(smp, time);
          pr.has_value = pr.value.kind != Value::None;
        }
      } else { pr.value = std::move(v); pr.has_value = pr.value.kind != Value::None; }
    }
    parse_meta(pr.meta);
    // aynı adla birden çok satır: (.connect + değer) birleştir
    for (auto& ex : prim.props) {
      if (ex.name == pr.name) {
        if (pr.has_value) { ex.value = pr.value; ex.has_value = true; }
        for (auto& c : pr.connections) ex.connections.push_back(c);
        for (auto& c : pr.targets) ex.targets.push_back(c);
        for (auto& m : pr.meta) ex.meta[m.first] = m.second;
        if (ex.type.empty() || ex.type == "rel") ex.type = pr.type;
        return true;
      }
    }
    prim.props.push_back(std::move(pr));
    return true;
  }

  bool parse_prim(Prim& parent, Layer& L) {
    auto p = std::make_unique<Prim>();
    p->spec = cur.s;
    adv();
    if (cur.t == T_IDENT) { p->type = cur.s; adv(); }
    if (cur.t != T_STR) { err = "satır " + std::to_string(cur.line) + ": prim adı bekleniyordu"; return false; }
    p->name = cur.s;
    adv();
    p->path = (parent.path == "/" ? "" : parent.path) + "/" + p->name;
    p->parent = &parent;
    parse_meta(p->meta);
    if (!parse_prim_body(*p, L)) return false;
    compose(*p);
    parent.children.push_back(std::move(p));
    return true;
  }
};

void index_paths(const Prim& p, Layer& L) {
  L.by_path[p.path] = &p;
  for (auto& c : p.children) index_paths(*c, L);
}
}  // namespace

void merge_weak(Prim& dst, Prim& src) {
  for (auto& pr : src.props) if (!dst.prop(pr.name)) dst.props.push_back(std::move(pr));
  for (auto& m : src.meta) if (m.first != "variants" && !dst.meta.count(m.first)) dst.meta[m.first] = std::move(m.second);
  if (dst.type.empty()) dst.type = src.type;
  for (auto& c : src.children) {
    Prim* ex = nullptr;
    for (auto& d : dst.children) if (d->name == c->name) ex = d.get();
    if (ex) merge_weak(*ex, *c);
    else {
      c->parent = &dst;
      std::function<void(Prim&, const std::string&)> repath = [&](Prim& q, const std::string& base) {
        q.path = (base == "/" ? "" : base) + "/" + q.name;
        for (auto& g : q.children) { g->parent = &q; repath(*g, q.path); }
      };
      repath(*c, dst.path);
      dst.children.push_back(std::move(c));
    }
  }
}

bool parse_usda(std::string text, Layer& out, std::string* err, double time, const VariantSel* vsel) {
  if (text.compare(0, 5, "#usda") != 0) { if (err) *err = "USDA başlığı yok (#usda)"; return false; }
  size_t nl = text.find('\n');
  Parser ps(std::move(text), nl == std::string::npos ? 0 : nl);   // kopya yok: metin ayrıştırıcıya taşınır
  ps.time = time;
  ps.vsel = vsel;
  out.root.path = "/";
  out.root.name = "";
  ps.parse_meta(out.meta);
  while (ps.cur.t != T_EOF) {
    if (ps.cur.t == T_IDENT && (ps.cur.s == "def" || ps.cur.s == "over" || ps.cur.s == "class")) {
      if (!ps.parse_prim(out.root, out)) { if (err) *err = ps.err; return false; }
    } else ps.adv();
  }
  index_paths(out.root, out);
  return true;   // ps (metin) burada bırakılır
}

}  // namespace akis::usd
