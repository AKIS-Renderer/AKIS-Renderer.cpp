// AKIŞ — USD katmanından AKIŞ sahnesi kurma. CC0 1.0 — kamu malı.
#include <cctype>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <cstdio>
#include <fstream>
#include <functional>
#include <set>
#include <unordered_map>
#if defined(__GLIBC__)
#include <malloc.h>
#endif
#include "akis/image.h"
#include "akis/usd.h"

namespace akis::usd {
namespace {

double num(const Value& v, double d = 0) {
  if (v.kind == Value::Number) return v.num;
  if (v.is_list() && !v.items.empty()) return num(v.items[0], d);
  return d;
}
V3 vec3(const Value& v, V3 d = {}) {
  if (v.is_list() && v.items.size() >= 3) return {float(num(v.items[0])), float(num(v.items[1])), float(num(v.items[2]))};
  if (v.kind == Value::Number) return {float(v.num), float(v.num), float(v.num)};
  return d;
}
// i. öğenin k. bileşeni (düz ya da ağaç biçimi)
double comp(const Value& v, size_t i, int k, double d = 0) {
  if (v.tuple) { size_t j = i * size_t(v.tuple) + size_t(k); return k < v.tuple && j < v.flat.size() ? v.flat[j] : d; }
  if (i >= v.items.size()) return d;
  const Value& e = v.items[i];
  if (e.is_list()) return size_t(k) < e.items.size() ? num(e.items[k], d) : d;
  return k == 0 ? num(e, d) : d;
}
void list_v3(const Value& v, std::vector<V3>& out) {
  out.clear();
  if (!v.is_list()) return;
  size_t n = v.count();
  out.resize(n);
  for (size_t i = 0; i < n; ++i) out[i] = V3(float(comp(v, i, 0)), float(comp(v, i, 1)), float(comp(v, i, 2)));
}
void list_v2(const Value& v, std::vector<float>& out) {
  out.clear();
  if (!v.is_list()) return;
  size_t n = v.count();
  out.resize(n * 2);
  for (size_t i = 0; i < n; ++i) { out[i * 2] = float(comp(v, i, 0)); out[i * 2 + 1] = float(comp(v, i, 1)); }
}
void list_int(const Value& v, std::vector<int>& out) {
  out.clear();
  if (!v.is_list()) return;
  size_t n = v.count();
  out.resize(n);
  for (size_t i = 0; i < n; ++i) out[i] = int(comp(v, i, 0));
}
std::string str(const Value& v) { return v.kind == Value::String || v.kind == Value::Token || v.kind == Value::Asset ? v.str : std::string(); }

const Property* P(const Prim& p, const char* a, const char* b = nullptr) {
  const Property* r = p.prop(a);
  if (!r && b) r = p.prop(b);
  return r;
}

M4 quat_matrix(double w, double x, double y, double z) {
  double n = std::sqrt(w * w + x * x + y * y + z * z);
  if (n < 1e-12) return M4::identity();
  w /= n; x /= n; y /= n; z /= n;
  M4 r = M4::identity();
  r.at(0, 0) = float(1 - 2 * (y * y + z * z)); r.at(0, 1) = float(2 * (x * y - z * w)); r.at(0, 2) = float(2 * (x * z + y * w));
  r.at(1, 0) = float(2 * (x * y + z * w)); r.at(1, 1) = float(1 - 2 * (x * x + z * z)); r.at(1, 2) = float(2 * (y * z - x * w));
  r.at(2, 0) = float(2 * (x * z - y * w)); r.at(2, 1) = float(2 * (y * z + x * w)); r.at(2, 2) = float(1 - 2 * (x * x + y * y));
  return r;
}

M4 op_matrix(const std::string& op, const Value& v) {
  std::string kind = op.substr(8);   // "xformOp:" sonrası
  size_t c = kind.find(':');
  if (c != std::string::npos) kind = kind.substr(0, c);
  auto rot1 = [](int axis, float deg) { V3 r; (axis == 0 ? r.x : axis == 1 ? r.y : r.z) = deg; return rotate_xyz_deg(r); };
  if (kind == "translate") return translate(vec3(v));
  if (kind == "scale") return scale(vec3(v, V3(1, 1, 1)));
  if (kind == "rotateXYZ") return rotate_xyz_deg(vec3(v));
  if (kind == "rotateX") return rot1(0, float(num(v)));
  if (kind == "rotateY") return rot1(1, float(num(v)));
  if (kind == "rotateZ") return rot1(2, float(num(v)));
  if (kind == "rotateZYX") { V3 r = vec3(v); return rot1(0, r.x) * rot1(1, r.y) * rot1(2, r.z); }
  if (kind == "rotateXZY") { V3 r = vec3(v); return rot1(1, r.y) * rot1(2, r.z) * rot1(0, r.x); }
  if (kind == "rotateYXZ") { V3 r = vec3(v); return rot1(2, r.z) * rot1(0, r.x) * rot1(1, r.y); }
  if (kind == "rotateYZX") { V3 r = vec3(v); return rot1(0, r.x) * rot1(2, r.z) * rot1(1, r.y); }
  if (kind == "rotateZXY") { V3 r = vec3(v); return rot1(1, r.y) * rot1(0, r.x) * rot1(2, r.z); }
  if (kind == "orient" && v.is_list() && v.items.size() >= 4) return quat_matrix(num(v.items[0]), num(v.items[1]), num(v.items[2]), num(v.items[3]));
  if (kind == "transform" && v.is_list() && v.items.size() >= 4) {
    // USD: satır vektörü, öteleme 4. satırda -> sütun-öncelikli GL matrisine doğrudan kopya
    M4 r = M4::identity();
    for (int i = 0; i < 4; ++i)
      for (int j = 0; j < 4; ++j) r.m[i * 4 + j] = float(v.items[i].is_list() && v.items[i].items.size() > size_t(j) ? num(v.items[i].items[j]) : (i == j));
    return r;
  }
  return M4::identity();
}

struct Builder {
  Scene& sc;
  Archive& ar;
  std::string layer_dir;
  const LoadOptions& opt;
  std::vector<std::unique_ptr<Layer>> layers;   // referans verilen dış katmanlar
  SeqCache local_cache;
  SeqCache& C;   // kare dizisinde kalıcı, tek karede yerel
  std::map<std::string, int>& mat_cache = C.mats;
  std::map<std::string, int>& tex_cache = C.texs;
  std::set<std::string> proto_roots;
  std::string err;
  int& default_mat = C.default_mat;

  Builder(Scene& s, Archive& a, const LoadOptions& o) : sc(s), ar(a), opt(o), C(o.cache ? *o.cache : local_cache) {}
  static bool any_animated(const Prim& p, const std::vector<std::pair<const Prim*, const Layer*>>& refs) {
    for (auto& pr : p.props) if (pr.animated) return true;
    for (auto& r : refs) for (auto& pr : r.first->props) if (pr.animated) return true;
    return false;
  }

  // ---- yardımcı: bir prim'in bileşik (referanslar dahil) özellikleri ve çocukları
  void collect_refs(const Prim& p, const Layer& L, std::vector<std::pair<const Prim*, const Layer*>>& out, int depth = 0) {
    if (depth > 8) return;
    for (const char* key : {"references", "payload"}) {
      auto it = p.meta.find(key);
      if (it == p.meta.end()) continue;
      std::vector<const Value*> refs;
      if (it->second.is_list()) for (auto& x : it->second.items) refs.push_back(&x); else refs.push_back(&it->second);
      for (const Value* r : refs) {
        // biçimler: </Yol>  @dosya@  @dosya@</Yol> (son ikisi Asset + Path; ayrıştırıcıda ardışık değer)
        std::string asset, path;
        if (r->kind == Value::Path) path = r->str;
        else if (r->kind == Value::Asset) { asset = r->str; if (!r->items.empty() && r->items[0].kind == Value::Path) path = r->items[0].str; }
        const Layer* tl = &L;
        if (!asset.empty()) tl = load_layer(asset);
        if (!tl) continue;
        const Prim* tp = nullptr;
        if (!path.empty()) { auto f = tl->by_path.find(path); if (f != tl->by_path.end()) tp = f->second; }
        else {
          auto dp = tl->meta.find("defaultPrim");
          if (dp != tl->meta.end()) { auto f = tl->by_path.find("/" + str(dp->second)); if (f != tl->by_path.end()) tp = f->second; }
          if (!tp && !tl->root.children.empty()) tp = tl->root.children[0].get();
        }
        if (tp && tp != &p) { out.push_back({tp, tl}); collect_refs(*tp, *tl, out, depth + 1); }
      }
    }
  }

  const Layer* load_layer(const std::string& asset) {
    std::vector<uint8_t> d;
    std::string p = asset;
    if (!ar.read(p, d) && !ar.read(layer_dir + p, d)) return nullptr;
    auto L = std::make_unique<Layer>();
    std::string e;
    if (d.size() >= 8 && std::memcmp(d.data(), "PXR-USDC", 8) == 0) {
      if (!parse_usdc(std::move(d), *L, &e, opt.time, &opt.variants)) { std::fprintf(stderr, "AKIŞ: %s: %s\n", asset.c_str(), e.c_str()); return nullptr; }
    } else {
      if (d.size() < 5 || std::memcmp(d.data(), "#usda", 5) != 0) return nullptr;
      if (!parse_usda(std::string(d.begin(), d.end()), *L, &e, opt.time, &opt.variants)) return nullptr;
    }
    layers.push_back(std::move(L));
    return layers.back().get();
  }

  const Property* prop_c(const Prim& p, const std::vector<std::pair<const Prim*, const Layer*>>& refs, const char* a, const char* b = nullptr) {
    if (auto r = P(p, a, b)) return r;
    for (auto& rp : refs) if (auto r = P(*rp.first, a, b)) return r;
    return nullptr;
  }

  // ---- dokular
  int texture(const std::string& file, bool srgb) {
    std::string key = file + (srgb ? "#s" : "#l");
    auto it = tex_cache.find(key);
    if (it != tex_cache.end()) return it->second;
    std::vector<uint8_t> d;
    int id = -1;
    if (ar.read(file, d) || ar.read(layer_dir + file, d)) {
      Image img;
      std::string e;
      if (load_image(d.data(), d.size(), img, &e)) {
        Texture t;
        t.w = img.w; t.h = img.h; t.srgb = srgb; t.hdr = img.hdr; t.name = file;
        if (img.hdr) t.data = sc.store.put(img.rgbaf.data(), img.rgbaf.size() * 4, true);
        else t.data = sc.store.put(std::move(img.rgba8), false);
        sc.textures.push_back(t);
        id = int(sc.textures.size()) - 1;
      } else std::fprintf(stderr, "AKIŞ: doku okunamadı %s: %s\n", file.c_str(), e.c_str());
    } else std::fprintf(stderr, "AKIŞ: doku bulunamadı %s\n", file.c_str());
    tex_cache[key] = id;
    return id;
  }

  const Prim* find(const Layer& L, const std::string& path) {
    auto f = L.by_path.find(path);
    if (f != L.by_path.end()) return f->second;
    for (auto& l : layers) { auto g = l->by_path.find(path); if (g != l->by_path.end()) return g->second; }
    return nullptr;
  }

  // shader girişi: değer ya da bağlantı (malzeme arayüzü üzerinden zincir)
  struct Input { bool has = false; Value v; const Prim* tex = nullptr; std::string channel; };
  Input input(const Layer& L, const Prim& sh, const std::string& name, int depth = 0) {
    Input in;
    const Property* pr = sh.prop("inputs:" + name);
    if (!pr) return in;
    if (!pr->connections.empty() && depth < 8) {
      std::string c = pr->connections[0];
      size_t dot = c.rfind('.');
      std::string prim_path = c.substr(0, dot), attr = dot == std::string::npos ? "" : c.substr(dot + 1);
      const Prim* tp = find(L, prim_path);
      if (tp) {
        const Property* id = tp->prop("info:id");
        std::string sid = id ? str(id->v()) : "";
        if (sid == "UsdUVTexture") { in.has = true; in.tex = tp; in.channel = attr.size() > 8 ? attr.substr(8) : "rgb"; return in; }
        if (attr.rfind("inputs:", 0) == 0) return input(L, *tp, attr.substr(7), depth + 1);   // malzeme/NodeGraph arayüzü
        if (sid.rfind("UsdPrimvarReader", 0) == 0) return in;
      }
    }
    if (pr->has_value) { in.has = true; in.v = pr->v(); }
    return in;
  }

  int tex_from(const Layer& L, const Input& in, bool srgb_default) {
    if (!in.tex) return -1;
    const Property* f = in.tex->prop("inputs:file");
    if (!f || !f->has_value) return -1;
    bool srgb = srgb_default;
    if (const Property* cs = in.tex->prop("inputs:sourceColorSpace")) {
      std::string s = str(cs->v());
      if (s == "raw") srgb = false; else if (s == "sRGB") srgb = true;
    }
    (void)L;
    return texture(str(f->v()), srgb);
  }

  int material(const Layer& L, const std::string& path) {
    auto it = mat_cache.find(path);
    if (it != mat_cache.end()) return it->second;
    Material m;
    m.name = path;
    const Prim* mp = find(L, path);
    const Prim* sh = nullptr;
    if (mp) {   // malzeme başka bir malzemeye referans verebilir (Blender örnek prototipleri)
      std::vector<std::pair<const Prim*, const Layer*>> refs;
      collect_refs(*mp, L, refs);
      std::vector<const Prim*> cand{mp};
      for (auto& r : refs) cand.push_back(r.first);
      for (const Prim* q : cand) {
        const Property* out = P(*q, "outputs:surface", "outputs:ri:surface");
        if (out && !out->connections.empty()) {
          std::string c = out->connections[0];
          sh = find(L, c.substr(0, c.rfind('.')));
        }
        if (!sh) for (auto& ch : q->children) { const Property* id = ch->prop("info:id"); if (id && str(id->v()) == "UsdPreviewSurface") sh = ch.get(); }
        if (sh) break;
      }
    }
    if (sh) {
      Input d = input(L, *sh, "diffuseColor");
      if (d.tex) {
        m.tex_base = tex_from(L, d, true);
        if (const Property* st = d.tex->prop("inputs:st")) if (!st->connections.empty()) {
          std::string c = st->connections[0];
          const Prim* xp = find(L, c.substr(0, c.rfind('.')));
          const Property* id = xp ? xp->prop("info:id") : nullptr;
          if (id && str(id->v()) == "UsdTransform2d") {
            if (auto a = xp->prop("inputs:scale")) { m.uv_xf[0] = float(comp(a->v(), 0, 0, 1)); m.uv_xf[1] = float(comp(a->v(), 0, 1, 1)); if (a->v().kind == Value::Tuple) { m.uv_xf[0] = float(num(a->v().items[0], 1)); m.uv_xf[1] = a->v().items.size() > 1 ? float(num(a->v().items[1], 1)) : m.uv_xf[0]; } }
            if (auto a = xp->prop("inputs:translation")) { if (a->v().kind == Value::Tuple && a->v().items.size() >= 2) { m.uv_xf[2] = float(num(a->v().items[0])); m.uv_xf[3] = float(num(a->v().items[1])); } }
          }
        }
      }
      else if (d.has) { V3 c = vec3(d.v, V3(0.18f, 0.18f, 0.18f)); m.base[0] = c.x; m.base[1] = c.y; m.base[2] = c.z; }
      if (m.tex_base >= 0) { m.base[0] = m.base[1] = m.base[2] = 1.0f; }
      Input e = input(L, *sh, "emissiveColor");
      if (e.tex) m.tex_emit = tex_from(L, e, true), m.emit[0] = m.emit[1] = m.emit[2] = 1.0f;
      else if (e.has) { V3 c = vec3(e.v); m.emit[0] = c.x; m.emit[1] = c.y; m.emit[2] = c.z; }
      auto chan = [](const std::string& c) { return c == "g" ? 1 : c == "b" ? 2 : c == "a" ? 3 : 0; };
      Input r = input(L, *sh, "roughness");
      if (r.tex) { m.tex_rough = tex_from(L, r, false); m.rough_channel = chan(r.channel); m.rough = 1.0f; } else if (r.has) m.rough = float(num(r.v, 0.5));
      Input mt = input(L, *sh, "metallic");
      if (mt.tex) { m.tex_metal = tex_from(L, mt, false); m.metal_channel = chan(mt.channel); m.metal = 1.0f; } else if (mt.has) m.metal = float(num(mt.v, 0));
      Input op = input(L, *sh, "opacity");
      if (op.has && !op.tex) m.opacity = float(num(op.v, 1));
      Input io = input(L, *sh, "ior");
      if (io.has && !io.tex) m.ior = float(num(io.v, 1.5));
      // kırılma: kendi girişimiz ya da "ior yazılmış + opaklık < 1" (cam/sıvı)
      Input tr = input(L, *sh, "akis:transmission");
      Input ad = input(L, *sh, "akis:absorbDistance");
      if (tr.has && !tr.tex) m.transmission = float(num(tr.v, 0));
      else if (io.has && m.opacity < 0.999f) { m.transmission = 1.0f - m.opacity; m.opacity = 1.0f; }
      if (m.transmission > 0.0f) m.opacity = 1.0f;
      if (ad.has && !ad.tex) m.absorb_dist = std::max(float(num(ad.v, 1)), 1e-3f);
      Input nm = input(L, *sh, "normal");
      if (nm.tex) m.tex_normal = tex_from(L, nm, false);
      Input oc = input(L, *sh, "occlusion");
      if (oc.tex) m.tex_occl = tex_from(L, oc, false);
    }
    if (mp) {   // düğüm ağacı malzemesi
      if (auto g = mp->prop("akis:glsl")) if (g->has_value) m.glsl = str(g->v());
      if (!m.glsl.empty()) {
        if (auto pp = mp->prop("akis:glslParams")) { const Value& v = pp->v(); size_t n = v.count(); m.glsl_params.resize(n * 4); for (size_t i = 0; i < n; ++i) for (int c = 0; c < 4; ++c) m.glsl_params[i * 4 + c] = float(comp(v, i, c)); }
        std::vector<int> srgb;
        if (auto sp = mp->prop("akis:glslImagesSrgb")) list_int(sp->v(), srgb);
        if (auto ip = mp->prop("akis:glslImages")) {
          const Value& v = ip->v();
          for (size_t i = 0; i < v.items.size(); ++i) {
            std::string f = str(v.items[i]);
            m.glsl_tex.push_back(f.empty() ? -1 : texture(f, i < srgb.size() ? srgb[i] != 0 : true));
          }
        }
        if (auto ap = mp->prop("akis:glslAttrs")) {
          std::string a = str(ap->v());
          size_t s0 = 0;
          while (s0 < a.size()) {
            size_t e = a.find(';', s0); if (e == std::string::npos) e = a.size();
            std::string it = a.substr(s0, e - s0);
            size_t c1 = it.rfind(','), c0 = c1 == std::string::npos ? c1 : it.rfind(',', c1 - 1);
            if (c0 != std::string::npos) {
              GlslAttr ga;
              ga.name = it.substr(0, c0);
              ga.ncomp = std::atoi(it.c_str() + c0 + 1);
              ga.off = std::atoi(it.c_str() + c1 + 1);
              for (auto& ch : ga.name) if (!std::isalnum(static_cast<unsigned char>(ch)) && ch != '_') ch = '_';
              m.glsl_attrs.push_back(ga);
            }
            s0 = e + 1;
          }
        }
        if (auto hp = mp->prop("akis:glslHair")) m.glsl_hair = num(hp->v(), 0) != 0;
      }
      // malzeme sınıfı GLSL'den bağımsızdır (GLSL'siz hacim/ince yüzey malzemeleri de sınıflanır)
      if (auto kp = mp->prop("akis:kind")) { std::string k = str(kp->v()); m.kind = k == "liquid" ? 1 : k == "thin" ? 2 : k == "volume" ? 3 : 0; }
      if (auto fp = mp->prop("akis:facing")) m.facing = int(num(fp->v(), 0));
      if (auto sp2 = mp->prop("akis:sss")) m.sss = float(num(sp2->v(), 0));
      if (auto sp3 = mp->prop("akis:spec")) m.spec = float(num(sp3->v(), 0.5));
    }
    sc.materials.push_back(m);
    int id = int(sc.materials.size()) - 1;
    mat_cache[path] = id;
    return id;
  }

  int binding(const Layer& L, const Prim* p) {
    for (const Prim* q = p; q; q = q->parent) {
      const Property* b = q->prop("material:binding");
      if (b && !b->targets.empty()) return material(L, b->targets[0]);
    }
    return -1;
  }

  int default_material(const Prim& mesh, const std::vector<std::pair<const Prim*, const Layer*>>& refs) {
    Material m;
    if (const Property* dc = prop_c(mesh, refs, "primvars:displayColor")) {
      V3 c = dc->v().tuple >= 3 ? V3(float(comp(dc->v(), 0, 0)), float(comp(dc->v(), 0, 1)), float(comp(dc->v(), 0, 2)))
             : dc->v().is_list() && !dc->v().items.empty() && dc->v().items[0].is_list() ? vec3(dc->v().items[0]) : vec3(dc->v(), V3(0.18f, 0.18f, 0.18f));
      m.base[0] = c.x; m.base[1] = c.y; m.base[2] = c.z;
      sc.materials.push_back(m);
      return int(sc.materials.size()) - 1;
    }
    if (default_mat < 0) { Material d; d.base[0] = d.base[1] = d.base[2] = 0.18f; d.name = "varsayılan"; sc.materials.push_back(d); default_mat = int(sc.materials.size()) - 1; }
    return default_mat;
  }

  // ---- mesh: üçgenleme + öznitelik açma; yüz kümesi (GeomSubset) başına ayrı mesh
  std::map<std::string, std::vector<std::pair<int, int>>>& mesh_cache = C.meshes;   // yol -> (mesh, malzeme); prototip ve statik mesh bir kez kurulur
  std::set<std::string> seen_this_load;
  std::set<int> live_curves;
  static void release_all(const Prim& p, const std::vector<std::pair<const Prim*, const Layer*>>& refs) {
    for (auto& pr : p.props) pr.release();
    for (auto& r : refs) for (auto& pr : r.first->props) pr.release();
  }
  std::vector<std::pair<int, int>> mesh(const Layer& L, const Prim& p, const std::vector<std::pair<const Prim*, const Layer*>>& refs) {
    const std::string& key = p.path;
    auto mc = mesh_cache.find(key);
    bool anim = any_animated(p, refs);
    if (mc != mesh_cache.end() && (!anim || seen_this_load.count(key))) { release_all(p, refs); return mc->second; }
    seen_this_load.insert(key);
    if (mc != mesh_cache.end() && anim && mesh_fast_update(p, refs, mc->second)) { release_all(p, refs); return mc->second; }
    std::vector<std::pair<int, int>> out = mesh_build(L, p, refs);
    if (last_reps_ok && anim) C.mesh_reps[key] = std::move(last_reps); else C.mesh_reps.erase(key);
    last_reps.clear();
    release_all(p, refs);
    if (mc != mesh_cache.end() && mc->second.size() == out.size()) {
      // hareketli mesh: eski kimliklerin yerine yaz (GPU önbelleği sürüm artışıyla yeniler), yeni girdileri kaldır
      for (size_t k = 0; k < out.size(); ++k) {
        Mesh& dst = sc.meshes[size_t(mc->second[k].first)];
        Mesh& src = sc.meshes[size_t(out[k].first)];
        sc.store.drop(dst.pos); sc.store.drop(dst.nor); sc.store.drop(dst.uv); sc.store.drop(dst.idx); sc.store.drop(dst.attr);
        uint64_t v = dst.version + 1;
        dst = src;
        dst.version = v;
        src = Mesh();
      }
      while (!sc.meshes.empty() && sc.meshes.back().nidx == 0 && sc.meshes.back().pos == Store::kNone) sc.meshes.pop_back();
      return mc->second;
    }
    mesh_cache[key] = out;
    return out;
  }
  std::vector<std::vector<uint32_t>> last_reps;
  bool last_reps_ok = false;
  // deforme mesh, topoloji aynı: yalnız konum + normal güncellenir (tam kurulum yerine)
  bool mesh_fast_update(const Prim& p, const std::vector<std::pair<const Prim*, const Layer*>>& refs, const std::vector<std::pair<int, int>>& ids) {
    auto it = C.mesh_reps.find(p.path);
    if (it == C.mesh_reps.end() || it->second.size() != ids.size()) return false;
    auto fp = prop_c(p, refs, "faceVertexIndices");
    auto fc = prop_c(p, refs, "faceVertexCounts");
    if (!fp || fp->animated || (fc && fc->animated)) return false;
    const Property* np = prop_c(p, refs, "primvars:normals");
    if (!np) np = prop_c(p, refs, "normals");
    if (!np) return false;
    std::vector<V3> pts, nrm;
    std::vector<int> fvi;
    if (auto a = prop_c(p, refs, "points")) list_v3(a->v(), pts);
    list_v3(np->v(), nrm);
    list_int(fp->v(), fvi);
    std::string ninterp = "vertex";
    auto im = np->meta.find("interpolation");
    if (im != np->meta.end()) ninterp = str(im->second);
    bool fv = ninterp == "faceVarying";
    for (size_t k = 0; k < ids.size(); ++k) {
      const auto& rep = it->second[k];
      Mesh& m = sc.meshes[size_t(ids[k].first)];
      if (rep.size() != m.nverts) return false;
      std::vector<float> PP(rep.size() * 3), NN(rep.size() * 3);
      for (size_t i = 0; i < rep.size(); ++i) {
        uint32_t ci = rep[i];
        if (ci >= fvi.size()) return false;
        size_t pi = size_t(fvi[ci]);
        if (pi >= pts.size()) return false;
        size_t ni = fv ? ci : pi;
        V3 q = pts[pi], n = ni < nrm.size() ? nrm[ni] : V3(0, 0, 1);
        PP[i * 3] = q.x; PP[i * 3 + 1] = q.y; PP[i * 3 + 2] = q.z;
        NN[i * 3] = n.x; NN[i * 3 + 1] = n.y; NN[i * 3 + 2] = n.z;
      }
      V3 bmin(1e30f, 1e30f, 1e30f), bmax(-1e30f, -1e30f, -1e30f);
      for (auto& q : pts) { bmin = vmin(bmin, q); bmax = vmax(bmax, q); }
      sc.store.drop(m.pos); sc.store.drop(m.nor);
      m.pos = sc.store.put(PP.data(), PP.size() * 4, true);
      m.nor = sc.store.put(NN.data(), NN.size() * 4, true);
      m.bmin = bmin; m.bmax = bmax;
      ++m.version;
    }
    return true;
  }
  std::vector<std::pair<int, int>> mesh_build(const Layer& L, const Prim& p, const std::vector<std::pair<const Prim*, const Layer*>>& refs) {
    std::vector<std::pair<int, int>> out;   // (mesh, material)
    last_reps.clear(); last_reps_ok = false;
    std::vector<V3> pts, nrm;
    std::vector<int> fvc, fvi, uvidx, nidx;
    std::vector<float> uvs;
    if (auto a = prop_c(p, refs, "points")) list_v3(a->v(), pts);
    if (auto a = prop_c(p, refs, "faceVertexCounts")) list_int(a->v(), fvc);
    if (auto a = prop_c(p, refs, "faceVertexIndices")) list_int(a->v(), fvi);
    if (pts.empty() || fvi.empty()) return out;
    if (fvc.empty()) fvc.assign(fvi.size() / 3, 3);
    std::string ninterp = "vertex", uvinterp = "vertex";
    const Property* np = prop_c(p, refs, "primvars:normals");
    if (!np) np = prop_c(p, refs, "normals");
    if (np) {
      list_v3(np->v(), nrm);
      auto it = np->meta.find("interpolation");
      if (it != np->meta.end()) ninterp = str(it->second);
      if (auto ip = prop_c(p, refs, "primvars:normals:indices")) list_int(ip->v(), nidx);
    }
    const Property* uvp = nullptr;
    for (const char* nmz : {"primvars:st", "primvars:UVMap", "primvars:uv", "primvars:st0", "primvars:map1"}) if ((uvp = prop_c(p, refs, nmz))) break;
    if (!uvp) for (auto& pr : p.props) if (pr.type.rfind("texCoord2f", 0) == 0 && pr.name.rfind("primvars:", 0) == 0 && pr.name.find(":indices") == std::string::npos) { uvp = &pr; break; }
    if (uvp) {
      list_v2(uvp->v(), uvs);
      auto it = uvp->meta.find("interpolation");
      if (it != uvp->meta.end()) uvinterp = str(it->second);
      if (auto ip = prop_c(p, refs, (uvp->name + ":indices").c_str())) list_int(ip->v(), uvidx);
    }
    bool left = false;
    if (auto o = prop_c(p, refs, "orientation")) left = str(o->v()) == "leftHanded";
    bool flat = false;
    if (nrm.empty()) {
      auto sd = prop_c(p, refs, "subdivisionScheme");
      flat = sd && str(sd->v()) == "none";
    }
    // yüz -> malzeme (GeomSubset)
    size_t nf = fvc.size();
    std::vector<int> face_mat(nf, binding(L, &p));
    if (face_mat.empty() || true) {}
    for (auto& ch : p.children) {
      if (ch->type != "GeomSubset") continue;
      const Property* fam = ch->prop("familyName");
      if (fam && str(fam->v()) != "materialBind") continue;
      const Property* idx = ch->prop("indices");
      const Property* b = ch->prop("material:binding");
      if (!idx || !b || b->targets.empty()) continue;
      int mid = material(L, b->targets[0]);
      std::vector<int> fi;
      list_int(idx->v(), fi);
      for (int f : fi) if (f >= 0 && size_t(f) < nf) face_mat[f] = mid;
    }
    int fallback = -2;
    for (auto& fm : face_mat) if (fm < 0) { if (fallback == -2) fallback = default_material(p, refs); fm = fallback; }
    // köşe başına öznitelik açma
    std::map<int, std::vector<float>> P_, N_, U_, A_;
    std::map<int, std::vector<uint32_t>> RC_;   // çıktı köşesi -> kaynak köşe
    // düğüm malzemesi öznitelikleri: primvars:akis:<ad> (köşe başına float4)
    std::map<std::string, const Value*> avals;
    for (auto& pr : p.props) if (pr.name.rfind("primvars:akis:", 0) == 0 && pr.name.find(":indices") == std::string::npos) avals[pr.name.substr(14)] = &pr.v();
    auto mat_attrs = [&](int mid) -> const std::vector<GlslAttr>* {
      return mid >= 0 && size_t(mid) < sc.materials.size() && !sc.materials[size_t(mid)].glsl_attrs.empty() ? &sc.materials[size_t(mid)].glsl_attrs : nullptr;
    };
    std::map<int, std::vector<uint32_t>> I_;
    std::map<int, std::map<int, uint32_t>> vmap;   // indeksli yol: nokta -> köşe
    // köşe başına yol: aynı (nokta, normal, uv) köşeleri birleştir (düzgün yüzeyde ~4 kat daha az köşe)
    struct CK { uint32_t v[12]; bool operator==(const CK& o) const { return std::memcmp(v, o.v, sizeof v) == 0; } };
    struct CH { size_t operator()(const CK& k) const { uint64_t h = 1469598103934665603ull; for (uint32_t x : k.v) { h ^= x; h *= 1099511628211ull; } return size_t(h); } };
    std::map<int, std::unordered_map<CK, uint32_t, CH>> cmap;
    bool corner = !avals.empty() || flat || ninterp == "faceVarying" || ninterp == "uniform" || uvinterp == "faceVarying" || uvinterp == "uniform" || !nidx.empty() || !uvidx.empty();
    size_t base = 0;
    V3 bmin(1e30f, 1e30f, 1e30f), bmax(-1e30f, -1e30f, -1e30f);
    for (auto& q : pts) { bmin = vmin(bmin, q); bmax = vmax(bmax, q); }
    auto attr_n = [&](size_t corner_i, int pi, size_t face) -> V3 {
      if (nrm.empty()) return V3(0, 0, 0);
      size_t k = ninterp == "faceVarying" ? corner_i : ninterp == "uniform" ? face : ninterp == "constant" ? 0 : size_t(pi);
      if (!nidx.empty()) k = k < nidx.size() ? size_t(nidx[k]) : 0;
      return k < nrm.size() ? nrm[k] : V3(0, 0, 1);
    };
    auto attr_uv = [&](size_t corner_i, int pi, size_t face, float& u, float& v) {
      u = v = 0;
      if (uvs.empty()) return;
      size_t k = uvinterp == "faceVarying" ? corner_i : uvinterp == "uniform" ? face : uvinterp == "constant" ? 0 : size_t(pi);
      if (!uvidx.empty()) k = k < uvidx.size() ? size_t(uvidx[k]) : 0;
      if (2 * k + 1 < uvs.size()) { u = uvs[2 * k]; v = uvs[2 * k + 1]; }
    };
    for (size_t f = 0; f < nf; ++f) {
      int n = fvc[f];
      if (base + n > fvi.size()) break;
      int mid = face_mat[f];
      auto& PP = P_[mid]; auto& NN = N_[mid]; auto& UU = U_[mid]; auto& II = I_[mid]; auto& VM = vmap[mid]; auto& CM = cmap[mid];
      auto& AA = A_[mid];
      const std::vector<GlslAttr>* ML = mat_attrs(mid);
      V3 fnrm(0, 0, 0);
      if (flat || nrm.empty()) {   // Newell yüzey normali
        for (int k = 0; k < n; ++k) {
          V3 a = pts[size_t(fvi[base + k]) % pts.size()], b = pts[size_t(fvi[base + (k + 1) % n]) % pts.size()];
          fnrm.x += (a.y - b.y) * (a.z + b.z); fnrm.y += (a.z - b.z) * (a.x + b.x); fnrm.z += (a.x - b.x) * (a.y + b.y);
        }
        fnrm = normalize(left ? fnrm * -1.f : fnrm);
      }
      auto vert = [&](int k) -> uint32_t {
        size_t ci = base + k;
        int pi = fvi[ci];
        if (pi < 0 || size_t(pi) >= pts.size()) pi = 0;
        if (!corner) { auto it = VM.find(pi); if (it != VM.end()) return it->second; }
        V3 nn = flat ? fnrm : attr_n(ci, pi, f);
        float u, v;
        attr_uv(ci, pi, f, u, v);
        float a6[6] = {0, 0, 0, 0, 0, 0};
        if (ML) for (auto& ga : *ML) {
          auto it = avals.find(ga.name);
          if (it == avals.end()) continue;
          for (int c = 0; c < ga.ncomp && ga.off + c < 6; ++c) a6[ga.off + c] = float(comp(*it->second, ci, c));
        }
        CK key;
        std::memset(key.v, 0, sizeof key.v);
        if (corner) {
          std::memcpy(&key.v[6], a6, 24);
          key.v[0] = uint32_t(pi);
          std::memcpy(&key.v[1], &nn.x, 4); std::memcpy(&key.v[2], &nn.y, 4); std::memcpy(&key.v[3], &nn.z, 4);
          std::memcpy(&key.v[4], &u, 4); std::memcpy(&key.v[5], &v, 4);
          auto it = CM.find(key);
          if (it != CM.end()) return it->second;
        }
        uint32_t id = uint32_t(PP.size() / 3);
        V3 q = pts[pi];
        PP.insert(PP.end(), {q.x, q.y, q.z});
        NN.insert(NN.end(), {nn.x, nn.y, nn.z});
        UU.insert(UU.end(), {u, v});
        if (ML) AA.insert(AA.end(), a6, a6 + 6);
        RC_[mid].push_back(uint32_t(ci));
        if (!corner) VM[pi] = id; else CM.emplace(key, id);
        return id;
      };
      uint32_t v0 = vert(0);
      uint32_t prev = n > 1 ? vert(1) : v0;
      for (int k = 2; k < n; ++k) {
        uint32_t vk = vert(k);
        if (left) II.insert(II.end(), {v0, vk, prev}); else II.insert(II.end(), {v0, prev, vk});
        prev = vk;
      }
      base += n;
    }
    for (auto& kv : I_) {
      int mid = kv.first;
      auto& PP = P_[mid]; auto& NN = N_[mid]; auto& UU = U_[mid]; auto& II = kv.second;
      if (II.empty()) continue;
      size_t nv = PP.size() / 3;
      if (nrm.empty() && !flat) {   // yumuşak köşe normalleri (alan ağırlıklı)
        std::vector<V3> acc(nv, V3(0, 0, 0));
        for (size_t t = 0; t + 2 < II.size(); t += 3) {
          V3 a(PP[II[t] * 3], PP[II[t] * 3 + 1], PP[II[t] * 3 + 2]), b(PP[II[t + 1] * 3], PP[II[t + 1] * 3 + 1], PP[II[t + 1] * 3 + 2]),
             c(PP[II[t + 2] * 3], PP[II[t + 2] * 3 + 1], PP[II[t + 2] * 3 + 2]);
          V3 fn = cross(b - a, c - a);
          for (int k = 0; k < 3; ++k) acc[II[t + k]] = acc[II[t + k]] + fn;
        }
        for (size_t i = 0; i < nv; ++i) { V3 n2 = normalize(acc[i]); NN[i * 3] = n2.x; NN[i * 3 + 1] = n2.y; NN[i * 3 + 2] = n2.z; }
      }
      Mesh m;
      m.name = p.path;
      m.nverts = uint32_t(nv);
      m.nidx = uint32_t(II.size());
      m.bmin = bmin; m.bmax = bmax;
      m.pos = sc.store.put(PP.data(), PP.size() * 4, true);
      m.nor = sc.store.put(NN.data(), NN.size() * 4, true);
      m.uv = sc.store.put(UU.data(), UU.size() * 4, true);
      auto& AAo = A_[mid];
      if (AAo.size() == nv * 6) m.attr = sc.store.put(AAo.data(), AAo.size() * 4, true);
      std::vector<float>().swap(AAo);
      m.idx = sc.store.put(II.data(), II.size() * 4, true);
      std::vector<float>().swap(PP); std::vector<float>().swap(NN); std::vector<float>().swap(UU);
      sc.meshes.push_back(m);
      out.push_back({int(sc.meshes.size()) - 1, mid});
      last_reps.push_back(std::move(RC_[mid]));
    }
    // hızlı güncelleme yalnız yazılmış normallerle ve düz gölgelemesiz (normal köşeden okunabilir)
    last_reps_ok = !nrm.empty() && !flat && (ninterp == "faceVarying" || ninterp == "vertex") && nidx.empty();
    return out;
  }

  M4 local_xform(const Prim& p, const std::vector<std::pair<const Prim*, const Layer*>>& refs, bool* reset) {
    *reset = false;
    const Property* order = prop_c(p, refs, "xformOpOrder");
    M4 m = M4::identity();
    if (!order || !order->v().is_list()) return m;
    for (auto& opv : order->v().items) {
      std::string op = str(opv);
      if (op == "!resetXformStack!") { *reset = true; m = M4::identity(); continue; }
      bool inv = op.rfind("!invert!", 0) == 0;
      if (inv) op = op.substr(8);
      const Property* pr = prop_c(p, refs, op.c_str());
      if (!pr || !pr->has_value) continue;
      M4 o = op_matrix(op, pr->v());
      m = m * (inv ? inverse(o) : o);
    }
    return m;
  }

  void light(const Prim& p, const std::string& type, const M4& world, const std::vector<std::pair<const Prim*, const Layer*>>& refs) {
    auto f = [&](const char* a, const char* b, double d) { auto pr = prop_c(p, refs, a, b); return pr && pr->has_value ? num(pr->v(), d) : d; };
    V3 col(1, 1, 1);
    if (auto c = prop_c(p, refs, "inputs:color", "color")) col = vec3(c->v(), col);
    double inten = f("inputs:intensity", "intensity", 1.0) * std::pow(2.0, f("inputs:exposure", "exposure", 0.0));
    if (type == "DomeLight") {
      sc.env.color = col;
      sc.env.intensity = float(inten);
      sc.env.xform = world;
    sc.env.present = true;
      if (auto t = prop_c(p, refs, "inputs:texture:file", "texture:file")) if (t->has_value) sc.env.tex = texture(str(t->v()), false);
      if (auto t = prop_c(p, refs, "akis:bgTexture")) if (t->has_value) sc.env.bg_tex = texture(str(t->v()), false);
      if (auto t = prop_c(p, refs, "akis:bgIntensity")) if (t->has_value) sc.env.bg_intensity = float(num(t->v(), 1));
      return;
    }
    Light l;
    l.color = col;
    l.intensity = float(inten);
    l.xform = world;
    if (type == "DistantLight") { l.type = Light::Distant; l.angle = float(f("inputs:angle", "angle", 0.53)); }
    else if (type == "SphereLight") { l.type = Light::Sphere; l.radius = float(f("inputs:radius", "radius", 0.5)); }
    else if (type == "RectLight") { l.type = Light::Rect; l.width = float(f("inputs:width", "width", 1)); l.height = float(f("inputs:height", "height", 1)); }
    else if (type == "DiskLight") { l.type = Light::Disk; l.radius = float(f("inputs:radius", "radius", 0.5)); }
    else return;
    l.cone = float(f("inputs:shaping:cone:angle", "shaping:cone:angle", 180));
    l.softness = float(f("inputs:shaping:cone:softness", "shaping:cone:softness", 0));
    if (auto s = prop_c(p, refs, "inputs:shadow:enable", "shadow:enable")) l.shadow = num(s->v(), 1) != 0;
    l.diffuse = float(f("inputs:diffuse", "diffuse", 1));
    l.specular = float(f("inputs:specular", "specular", 1));
    sc.lights.push_back(l);
  }

  void camera(const Prim& p, const M4& world, const std::vector<std::pair<const Prim*, const Layer*>>& refs) {
    if (sc.has_camera) return;
    if (!opt.camera.empty() && p.path != opt.camera) return;
    auto f = [&](const char* a, double d) { auto pr = prop_c(p, refs, a); return pr && pr->has_value ? num(pr->v(), d) : d; };
    Camera& c = sc.camera;
    c.xform = world;
    double focal = f("focalLength", 50.0), vap = f("verticalAperture", 15.2908);
    c.aperture_v = float(vap);
    c.aperture_h = float(f("horizontalAperture", 0.0));
    c.fov_y = float(2.0 * std::atan(vap / (2.0 * focal)));
    if (auto cr = prop_c(p, refs, "clippingRange")) if (cr->v().is_list() && cr->v().items.size() >= 2) { c.near_ = float(num(cr->v().items[0])); c.far_ = float(num(cr->v().items[1])); }
    c.fstop = float(f("fStop", 0.0));
    c.focus = float(f("focusDistance", 0.0));
    if (auto pj = prop_c(p, refs, "projection")) if (str(pj->v()) == "orthographic") { c.ortho = true; c.ortho_h = float(vap / 10.0); }
    sc.has_camera = true;
  }

  // Blender saç sistemi verisi (aktar.py): parametreler, kılavuz satırları, yüzey dağılımı (+ deforme köşeler), doku maskeleri
  void blender_hair(Curves& cv, const Prim& p, const std::vector<std::pair<const Prim*, const Layer*>>& refs, const std::vector<int>& cnt) {
    auto f4 = [&](const char* n, std::vector<float>& out) {
      auto pr = prop_c(p, refs, n);
      if (!pr || !pr->has_value) return false;
      const Value& v = pr->v(); size_t k = v.count();
      out.resize(k * 4);
      for (size_t i = 0; i < k; ++i) for (int c = 0; c < 4; ++c) out[i * 4 + c] = float(comp(v, i, c));
      return k > 0;
    };
    bool first = cv.hu.empty();
    if (first) {
      std::vector<float> hu;
      bool okU = f4("akis:hairU", hu);
      if (!okU || hu.size() < 17 * 4 || cnt.empty()) return;
      hu.resize(18 * 4, 0.0f);
      for (int c : cnt) if (c != cnt[0]) return;   // tüm kılavuzlar aynı nokta sayısında olmalı
      std::vector<float> gm;
      if (f4("akis:hairGenM", gm) && gm.size() == 16) std::memcpy(cv.hgenm, gm.data(), 64);
      for (int k = 0; k < 2; ++k) {
        auto mp = prop_c(p, refs, k ? "akis:hairMask1" : "akis:hairMask0");
        if (mp && mp->has_value) { std::string fn = str(mp->v()); if (!fn.empty()) cv.hmask[k] = texture(fn, false); }
      }
      cv.hu = hu;
      cv.hK = uint32_t(cnt[0]);
      cv.hcount = uint32_t(hu[16 * 4 + 2]);
    }
    std::vector<float> g, sf, sp;
    std::vector<V3> spv;
    if (auto a = prop_c(p, refs, "akis:hairSurfP")) if (a->has_value) list_v3(a->v(), spv);
    if (!first && spv.empty()) return;
    f4("akis:hairGuide", g);
    f4("akis:hairSurf", sf);
    cv.hattr.clear();
    f4("akis:hairAttr", cv.hattr);   // kökte örneklenmiş emitter öznitelikleri (köşe rengi vb.)
    uint32_t T = uint32_t(sf.size() / (11 * 4));
    if (!spv.empty() && spv.size() == size_t(T) * 3)
      for (uint32_t t = 0; t < T; ++t) for (int k = 0; k < 3; ++k) { float* d = &sf[(size_t(t) * 11 + k) * 4]; d[0] = spv[t * 3 + k].x; d[1] = spv[t * 3 + k].y; d[2] = spv[t * 3 + k].z; }
    g.insert(g.end(), sf.begin(), sf.end());
    if (g.empty()) { cv.hu.clear(); return; }
    cv.hT = T;
    if (cv.hdata != Store::kNone) sc.store.drop(cv.hdata);
    cv.hdata = sc.store.put(g.data(), g.size() * 4, true);
    ++cv.version;
    // ofset payı: kıvrım/pürüz/çocuk yarıçapı kutuyu büyütür
    const float* u = cv.hu.data();
    float pad = std::max({u[2 * 4 + 0], u[4 * 4 + 1], u[3 * 4 + 0], u[3 * 4 + 2], u[7 * 4 + 3]}) + 1e-3f;
    cv.child_radius = std::max(cv.child_radius, pad);
  }

  // BasisCurves -> saç/tel: kontrol noktaları çoklu çizgi olarak (yoğun saçta yeterince düzgün)
  void curves(const Layer& L, const Prim& p, const M4& world, const std::vector<std::pair<const Prim*, const Layer*>>& refs) {
    auto cc = C.curves.find(p.path);
    bool anim = any_animated(p, refs);
    if (cc != C.curves.end() && size_t(cc->second) < sc.curves.size() && !anim) {
      sc.curves[size_t(cc->second)].xform = world;
      live_curves.insert(cc->second);
      release_all(p, refs);
      return;
    }
    std::vector<V3> pts;
    std::vector<int> cnt;
    std::vector<float> wid;
    if (auto a = prop_c(p, refs, "points")) list_v3(a->v(), pts);
    if (auto a = prop_c(p, refs, "curveVertexCounts")) list_int(a->v(), cnt);
    if (auto a = prop_c(p, refs, "widths")) { std::vector<int> dummy; const Value& w = a->v(); for (size_t i = 0; i < w.count(); ++i) wid.push_back(float(comp(w, i, 0))); }
    if (pts.size() < 2 || cnt.empty()) return;
    std::vector<float> p4(pts.size() * 4);
    std::vector<uint32_t> c32;
    size_t tot = 0;
    for (int c : cnt) { if (c < 0) return; tot += size_t(c); c32.push_back(uint32_t(c)); }
    if (tot != pts.size()) return;
    for (size_t i = 0; i < pts.size(); ++i) {
      float w = wid.empty() ? 0.01f : wid.size() == pts.size() ? wid[i] : wid[0];
      p4[i * 4] = pts[i].x; p4[i * 4 + 1] = pts[i].y; p4[i * 4 + 2] = pts[i].z; p4[i * 4 + 3] = w * 0.5f;   // genişlik -> yarıçap
    }
    int mat = binding(L, &p);
    if (mat < 0) {
      Material m;
      m.base[0] = 0.35f; m.base[1] = 0.22f; m.base[2] = 0.12f; m.rough = 0.4f; m.name = "saç";
      if (auto dc = prop_c(p, refs, "primvars:displayColor")) { const Value& v = dc->v(); m.base[0] = float(comp(v, 0, 0, 0.35)); m.base[1] = float(comp(v, 0, 1, 0.22)); m.base[2] = float(comp(v, 0, 2, 0.12)); }
      sc.materials.push_back(m);
      mat = int(sc.materials.size()) - 1;
    }
    int id;
    if (cc != C.curves.end() && size_t(cc->second) < sc.curves.size()) {   // hareketli: yerinde güncelle
      id = cc->second;
      Curves& cv = sc.curves[size_t(id)];
      if (cv.npts == pts.size() && cv.ncurves == c32.size()) { sc.store.update(cv.pts, p4.data(), p4.size() * 4); }
      else {
        sc.store.drop(cv.pts); sc.store.drop(cv.counts);
        cv.pts = sc.store.put(p4.data(), p4.size() * 4, true);
        cv.counts = sc.store.put(c32.data(), c32.size() * 4, true);
        cv.npts = uint32_t(pts.size()); cv.ncurves = uint32_t(c32.size());
      }
      cv.bmin = V3(1e30f, 1e30f, 1e30f); cv.bmax = V3(-1e30f, -1e30f, -1e30f);
      for (auto& q : pts) { cv.bmin = vmin(cv.bmin, q); cv.bmax = vmax(cv.bmax, q); }
      cv.xform = world; cv.material = mat;
      ++cv.version;
    } else {
      id = sc.add_curves(p4.data(), uint32_t(pts.size()), c32.data(), uint32_t(c32.size()), mat, world);
      if (id < 0) return;
      C.curves[p.path] = id;
    }
    live_curves.insert(id);
    auto f = [&](const char* n, double d) { auto pr = prop_c(p, refs, n); return pr && pr->has_value ? num(pr->v(), d) : d; };
    sc.curves[id].children = int(f("akis:children", 0));
    sc.curves[id].child_radius = float(f("akis:childRadius", 0.0));
    sc.curves[id].clump = float(f("akis:clump", 0.0));
    sc.curves[id].root_uv.clear();
    if (auto ru = prop_c(p, refs, "akis:rootUV")) {   // tel başına kök UV'si (Curves saçı: surface_uv_coordinate)
      const Value& v = ru->v();
      if (v.count() == cnt.size()) { sc.curves[id].root_uv.resize(cnt.size() * 2); for (size_t i = 0; i < cnt.size(); ++i) { sc.curves[id].root_uv[i * 2] = float(comp(v, i, 0)); sc.curves[id].root_uv[i * 2 + 1] = float(comp(v, i, 1)); } }
    }
    blender_hair(sc.curves[id], p, refs, cnt);
    release_all(p, refs);
  }

  // PointInstancer: prototip alt ağaçları bir kez kurulur, örnekler matrisle çoğaltılır
  void instancer(const Layer& L, const Prim& p, const M4& world, const std::vector<std::pair<const Prim*, const Layer*>>& refs) {
    const Property* pr = prop_c(p, refs, "prototypes");
    if (!pr) return;
    auto ic = C.instancers.find(p.path);
    if (ic != C.instancers.end() && !any_animated(p, refs)) {   // statik: büyük diziler hiç açılmaz
      sc.instances.insert(sc.instances.end(), ic->second.begin(), ic->second.end());
      return;
    }
    size_t first_inst = sc.instances.size();
    std::vector<std::vector<std::pair<int, int>>> protos;
    std::vector<std::vector<M4>> proto_x;
    for (auto& t : pr->targets) {
      const Prim* pp = find(L, t);
      std::vector<std::pair<int, int>> mm;
      std::vector<M4> xx;
      if (pp) {
        std::function<void(const Prim&, const M4&)> rec = [&](const Prim& q, const M4& m) {
          std::vector<std::pair<const Prim*, const Layer*>> r2;
          collect_refs(q, L, r2);
          bool rs;
          M4 lm = m * local_xform(q, r2, &rs);
          if (q.type == "Mesh") for (auto& x : mesh(L, q, r2)) { mm.push_back(x); xx.push_back(lm); }
          for (auto& ch : q.children) rec(*ch, lm);
          for (auto& rp : r2) for (auto& ch : rp.first->children) rec(*ch, lm);
        };
        rec(*pp, M4::identity());
      }
      protos.push_back(mm);
      proto_x.push_back(xx);
    }
    std::vector<int> pidx;
    std::vector<V3> pos, scl;
    std::vector<std::array<double, 4>> rot;
    if (auto a = prop_c(p, refs, "protoIndices")) list_int(a->v(), pidx);
    if (auto a = prop_c(p, refs, "positions")) list_v3(a->v(), pos);
    if (auto a = prop_c(p, refs, "scales")) list_v3(a->v(), scl);
    if (auto a = prop_c(p, refs, "orientations")) if (a->v().is_list())
      for (size_t i = 0; i < a->v().count(); ++i) rot.push_back({comp(a->v(), i, 0, 1), comp(a->v(), i, 1), comp(a->v(), i, 2), comp(a->v(), i, 3)});
    size_t n = std::max(pos.size(), pidx.size());
    for (size_t i = 0; i < n; ++i) {
      int pi = i < pidx.size() ? pidx[i] : 0;
      if (pi < 0 || size_t(pi) >= protos.size()) continue;
      M4 m = translate(i < pos.size() ? pos[i] : V3());
      if (i < rot.size()) m = m * quat_matrix(rot[i][0], rot[i][1], rot[i][2], rot[i][3]);
      if (i < scl.size()) m = m * scale(scl[i]);
      m = world * m;
      for (size_t k = 0; k < protos[pi].size(); ++k) {
        Instance in;
        in.mesh = protos[pi][k].first;
        in.material = protos[pi][k].second;
        in.xform = m * proto_x[pi][k];
        sc.instances.push_back(in);
      }
    }
    if (opt.cache) C.instancers[p.path].assign(sc.instances.begin() + long(first_inst), sc.instances.end());
    release_all(p, refs);
  }

  void visit(const Layer& L, const Prim& p, const M4& parent, int depth) {
    if (depth > 64) return;
    if (proto_roots.count(p.path)) return;
    auto act = p.meta.find("active");
    if (act != p.meta.end() && num(act->second, 1) == 0) return;
    if (p.spec == "class") return;
    std::vector<std::pair<const Prim*, const Layer*>> refs;
    collect_refs(p, L, refs);
    if (auto vis = prop_c(p, refs, "visibility")) if (str(vis->v()) == "invisible") return;
    if (auto pur = prop_c(p, refs, "purpose")) { std::string s = str(pur->v()); if (s == "guide" || s == "proxy") return; }
    bool reset;
    M4 lm = local_xform(p, refs, &reset);
    M4 world = reset ? lm : parent * lm;
    std::string type = p.type;
    if (type.empty()) for (auto& r : refs) if (!r.first->type.empty()) { type = r.first->type; break; }
    if (type == "Mesh") {
      for (auto& mm : mesh(L, p, refs)) { Instance in; in.mesh = mm.first; in.material = mm.second; in.xform = world; sc.instances.push_back(in); }
    } else if (type == "BasisCurves") {
      curves(L, p, world, refs);
    } else if (type == "PointInstancer") {
      instancer(L, p, world, refs);
      if (auto pr = prop_c(p, refs, "prototypes")) for (auto& t : pr->targets) proto_roots.insert(t);
    } else if (type == "Camera") camera(p, world, refs);
    else if (type.find("Light") != std::string::npos) light(p, type, world, refs);
    for (auto& ch : p.children) visit(L, *ch, world, depth + 1);
    for (auto& rp : refs) for (auto& ch : rp.first->children) if (!p.child(ch->name)) visit(*rp.second, *ch, world, depth + 1);
  }
};

}  // namespace

static double tnow() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
bool load(const std::string& file, Scene& scene, const LoadOptions& opt, std::string* err) {
  double T0 = tnow();
  const bool prof = opt.profile;
  std::string low = file;
  for (auto& c : low) c = char(std::tolower(c));
  std::shared_ptr<Archive> ar;
  std::string root;
  std::vector<uint8_t> d;
  if (opt.cache && opt.cache->archive && opt.cache->archive_file == file) {   // kare dizisi: diskten yeniden okuma yok
    ar = opt.cache->archive;
    root = opt.cache->root;
    d = opt.cache->root_bytes;
  } else {
    std::string dir = file.find('/') != std::string::npos ? file.substr(0, file.rfind('/')) : ".";
    if (low.size() > 5 && low.substr(low.size() - 5) == ".usdz") {
      ar = open_usdz(file, &root, err);
      if (!ar) return false;
    } else {
      ar = open_dir(dir);
      root = file.substr(file.find('/') != std::string::npos ? file.rfind('/') + 1 : 0);
    }
    if (!ar->read(root, d)) { if (err) *err = "katman okunamadı: " + root; return false; }
    if (opt.cache) { opt.cache->archive = ar; opt.cache->archive_file = file; opt.cache->root = root; opt.cache->root_bytes = d; }
  }
  double T1 = tnow();
  Layer L;
  if (d.size() >= 8 && std::memcmp(d.data(), "PXR-USDC", 8) == 0) {
    if (!parse_usdc(std::move(d), L, err, opt.time, &opt.variants)) return false;
  } else {
    std::string text(d.begin(), d.end());
    std::vector<uint8_t>().swap(d);   // ham dosyayı hemen bırak
    if (!parse_usda(std::move(text), L, err, opt.time, &opt.variants)) return false;
  }
  auto up = L.meta.find("upAxis");
  scene.z_up = up != L.meta.end() && str(up->second) == "Z";
  auto mpu = L.meta.find("metersPerUnit");
  if (mpu != L.meta.end()) scene.meters_per_unit = float(num(mpu->second, 1));
  // zaman aralığı ve hızı (kare dizisi / --fps için)
  for (auto& kv : {std::make_pair("startTimeCode", &scene.time_start), std::make_pair("endTimeCode", &scene.time_end), std::make_pair("timeCodesPerSecond", &scene.time_codes_per_second)}) {
    auto it = L.meta.find(kv.first);
    if (it != L.meta.end()) *kv.second = num(it->second, *kv.second);
  }
  double T2 = tnow();
  if (opt.cache && opt.cache->used) {   // aynı sahneye sonraki kare: kalıcı veri korunur, kare başına olanlar temizlenir
    scene.instances.clear();
    scene.lights.clear();
    scene.volumes.clear();
    scene.has_camera = false;
    scene.env = Environment();
  }
  Builder b(scene, *ar, opt);
  if (const Prim* rp = L.root.children.empty() ? nullptr : L.root.children[0].get()) {
    auto dp = L.meta.find("defaultPrim");
    if (dp != L.meta.end()) { auto f = L.by_path.find("/" + str(dp->second)); if (f != L.by_path.end()) rp = f->second; }
    if (auto g = rp->prop("akis:worldGlsl")) if (g->has_value && scene.world_glsl.empty()) {
      scene.world_glsl = str(g->v());
      if (auto pp = rp->prop("akis:worldParams")) { const Value& v = pp->v(); size_t n = v.count(); scene.world_params.resize(n * 4); for (size_t i = 0; i < n; ++i) for (int c = 0; c < 4; ++c) scene.world_params[i * 4 + c] = float(comp(v, i, c)); }
      std::vector<int> srgb;
      if (auto sp = rp->prop("akis:worldImagesSrgb")) list_int(sp->v(), srgb);
      if (auto ip = rp->prop("akis:worldImages")) { const Value& v = ip->v(); for (size_t i = 0; i < v.items.size(); ++i) { std::string f = str(v.items[i]); scene.world_tex.push_back(f.empty() ? -1 : b.texture(f, i < srgb.size() ? srgb[i] != 0 : true)); } }
      if (auto cp = rp->prop("akis:worldColor")) { const Value& v = cp->v(); scene.world_color = V3(float(comp(v, 0, 0, 0.05)), float(comp(v, 0, 1, 0.05)), float(comp(v, 0, 2, 0.05))); }
      if (auto fp = rp->prop("akis:worldFog")) scene.world_fog = float(num(fp->v(), 0));
    }
    if (auto vt = rp->prop("akis:viewTransform")) if (vt->has_value) scene.view_transform = str(vt->v());
    if (auto ve = rp->prop("akis:viewExposure")) if (ve->has_value) scene.view_exposure = float(num(ve->v(), 0));
    if (auto vg = rp->prop("akis:viewGamma")) if (vg->has_value) scene.view_gamma = float(num(vg->v(), 1));
    if (auto lt = rp->prop("akis:viewLut")) if (lt->has_value && scene.view_lut < 0) scene.view_lut = b.texture(str(lt->v()), false);
    if (auto lr = rp->prop("akis:viewLutRange")) if (lr->has_value && lr->v().is_list() && lr->v().items.size() >= 2) { scene.lut_lo = float(num(lr->v().items[0])); scene.lut_hi = float(num(lr->v().items[1])); }
  }
  b.layer_dir = root.find('/') != std::string::npos ? root.substr(0, root.rfind('/') + 1) : "";
  for (auto& ch : L.root.children) b.visit(L, *ch, M4::identity(), 0);
  if (opt.cache) {   // bu karede görünmeyen eğriler çizilmesin
    for (size_t i = 0; i < scene.curves.size(); ++i) if (!b.live_curves.count(int(i))) scene.curves[i].npts = scene.curves[i].npts;   // korunur
    opt.cache->used = true;
  }
  double T3 = tnow();
  L = Layer();   // ayrıştırma ağacını bırak
  b.layers.clear();
#if defined(__GLIBC__)
  malloc_trim(0);   // boşalan yığını işletim sistemine geri ver
#endif
  if (prof) std::fprintf(stderr, "AKIŞ yükleme: okuma %.2f s, ayrıştırma %.2f s, kurulum %.2f s, bırakma %.2f s\n", T1 - T0, T2 - T1, T3 - T2, tnow() - T3);
  return true;
}

}  // namespace akis::usd
