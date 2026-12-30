// AKIŞ — C arayüzü uygulaması. CC0 1.0 — kamu malı.
#include "akis/akis.h"
#include <cstring>
#include <string>
#include "akis/renderer.h"
#include "akis/usd.h"

struct akis_scene { akis::Scene sc; };
struct akis_renderer { akis::Renderer r; };

namespace {
void set_err(char* e, int n, const std::string& m) { if (e && n > 0) { std::strncpy(e, m.c_str(), size_t(n - 1)); e[n - 1] = 0; } }
akis::M4 m4(const float* p) { akis::M4 m = akis::M4::identity(); if (p) std::memcpy(m.m, p, 64); return m; }
void bounds(const float* pos, uint32_t n, akis::V3& lo, akis::V3& hi) {
  lo = akis::V3(1e30f, 1e30f, 1e30f); hi = akis::V3(-1e30f, -1e30f, -1e30f);
  for (uint32_t i = 0; i < n; ++i) { akis::V3 p(pos[i * 3], pos[i * 3 + 1], pos[i * 3 + 2]); lo = akis::vmin(lo, p); hi = akis::vmax(hi, p); }
  if (!n) lo = hi = akis::V3();
}
void fill_mesh(akis::Scene& sc, akis::Mesh& m, const float* pos, const float* nor, const float* uv, uint32_t nv, const uint32_t* idx, uint32_t ni) {
  std::vector<float> zn, zu;
  if (!nor) zn.assign(size_t(nv) * 3, 0.f), nor = zn.data();
  if (!uv) zu.assign(size_t(nv) * 2, 0.f), uv = zu.data();
  bool same = m.pos != akis::Store::kNone && m.nverts == nv && m.nidx == ni;
  if (same) {   // yerinde: kareler arası ek ayırma yok
    sc.store.update(m.pos, pos, size_t(nv) * 12);
    sc.store.update(m.nor, nor, size_t(nv) * 12);
    sc.store.update(m.uv, uv, size_t(nv) * 8);
    sc.store.update(m.idx, idx, size_t(ni) * 4);
  } else {
    sc.store.drop(m.pos); sc.store.drop(m.nor); sc.store.drop(m.uv); sc.store.drop(m.idx);
    m.pos = sc.store.put(pos, size_t(nv) * 12, true);
    m.nor = sc.store.put(nor, size_t(nv) * 12, true);
    m.uv = sc.store.put(uv, size_t(nv) * 8, true);
    m.idx = sc.store.put(idx, size_t(ni) * 4, true);
  }
  m.nverts = nv; m.nidx = ni;
  bounds(pos, nv, m.bmin, m.bmax);
  ++m.version;
}
akis::Material conv(const akis_material* c) {
  akis::Material m;
  std::memcpy(m.base, c->base, 16);
  m.rough = c->rough; m.metal = c->metal; m.ior = c->ior; m.opacity = c->opacity;
  std::memcpy(m.emit, c->emit, 12);
  m.tex_base = c->tex_base; m.tex_rough = c->tex_rough; m.tex_metal = c->tex_metal;
  m.tex_normal = c->tex_normal; m.tex_emit = c->tex_emit; m.tex_occl = c->tex_occl;
  m.rough_channel = c->rough_channel; m.metal_channel = c->metal_channel;
  m.transmission = c->transmission; m.absorb_dist = c->absorb_dist > 0 ? c->absorb_dist : 1.0f;
  if (m.transmission > 0.5f) m.kind = 1;   // kırılan cisim (cam/sıvı): motorun sıvı geçişleri
  return m;
}
}  // namespace

extern "C" {

const char* akis_version(void) { return "AKIŞ 3.0.0"; }
size_t akis_physical_memory(void) { return akis::Store::physical_memory(); }

void akis_default_settings(akis_settings* s) {
  akis::RenderSettings d;
  s->width = d.width; s->height = d.height; s->iterations = d.iterations; s->superfast = 0; s->denoiser = AKIS_DENOISER_NONE;
  s->low_vram = 0; s->gi_res = 0; s->shadow_res = 0; s->hair_blur = d.hair_blur; s->dof = 1; s->use_lut = 1;
}
void akis_default_material(akis_material* m) {
  akis::Material d;
  std::memcpy(m->base, d.base, 16);
  m->rough = d.rough; m->metal = d.metal; m->ior = d.ior; m->opacity = d.opacity;
  std::memset(m->emit, 0, 12);
  m->tex_base = m->tex_rough = m->tex_metal = m->tex_normal = m->tex_emit = m->tex_occl = -1;
  m->rough_channel = 1; m->metal_channel = 2;
  m->transmission = 0; m->absorb_dist = 1;
}

akis_scene* akis_scene_new(size_t budget) { auto* s = new akis_scene; if (budget) s->sc.store.set_budget(budget); return s; }
void akis_scene_free(akis_scene* s) { if (s) { s->sc.free_all(); delete s; } }
void akis_scene_clear(akis_scene* s) { s->sc.free_all(); s->sc.has_camera = false; s->sc.env = akis::Environment(); }
void akis_scene_set_ram_budget(akis_scene* s, size_t b) { s->sc.store.set_budget(b); }
void akis_scene_set_up_axis_z(akis_scene* s, int z) { s->sc.z_up = z != 0; }
int akis_scene_load_usd(akis_scene* s, const char* path, const char* camera, char* err, int n) {
  akis::usd::LoadOptions o;
  if (camera) o.camera = camera;
  std::string e;
  if (!akis::usd::load(path, s->sc, o, &e)) { set_err(err, n, e); return -1; }
  return 0;
}

int akis_add_mesh(akis_scene* s, const float* pos, const float* nor, const float* uv, uint32_t nv, const uint32_t* idx, uint32_t ni) {
  if (!pos || !idx) return -1;
  akis::Mesh m;
  fill_mesh(s->sc, m, pos, nor, uv, nv, idx, ni);
  s->sc.meshes.push_back(m);
  return int(s->sc.meshes.size()) - 1;
}
int akis_update_mesh(akis_scene* s, int id, const float* pos, const float* nor, const float* uv, uint32_t nv, const uint32_t* idx, uint32_t ni) {
  if (id < 0 || size_t(id) >= s->sc.meshes.size() || !pos || !idx) return -1;
  fill_mesh(s->sc, s->sc.meshes[id], pos, nor, uv, nv, idx, ni);
  return id;
}
void akis_drop_mesh(akis_scene* s, int id) {
  if (id < 0 || size_t(id) >= s->sc.meshes.size()) return;
  akis::Mesh& m = s->sc.meshes[id];
  s->sc.store.drop(m.pos); s->sc.store.drop(m.nor); s->sc.store.drop(m.uv); s->sc.store.drop(m.idx);
  m.pos = m.nor = m.uv = m.idx = akis::Store::kNone;
  m.nverts = m.nidx = 0;
  ++m.version;
}
void akis_drop_texture(akis_scene* s, int id) {
  if (id < 0 || size_t(id) >= s->sc.textures.size()) return;
  s->sc.store.drop(s->sc.textures[id].data);
  s->sc.textures[id].data = akis::Store::kNone;
  s->sc.textures[id].w = s->sc.textures[id].h = 0;
}
size_t akis_scene_ram_bytes(akis_scene* s) { return s->sc.store.hot_bytes() + s->sc.store.cold_bytes(); }
int akis_add_texture(akis_scene* s, int w, int h, const void* px, int hdr, int srgb) {
  if (w <= 0 || h <= 0 || !px) return -1;
  akis::Texture t;
  t.w = w; t.h = h; t.hdr = hdr != 0; t.srgb = srgb != 0;
  t.data = s->sc.store.put(px, size_t(w) * h * (hdr ? 16 : 4), hdr != 0);
  s->sc.textures.push_back(t);
  return int(s->sc.textures.size()) - 1;
}
int akis_add_material(akis_scene* s, const akis_material* m) { s->sc.materials.push_back(conv(m)); return int(s->sc.materials.size()) - 1; }
int akis_set_material(akis_scene* s, int id, const akis_material* m) {
  if (id < 0 || size_t(id) >= s->sc.materials.size()) return -1;
  s->sc.materials[id] = conv(m);
  return id;
}
int akis_add_instance(akis_scene* s, int mesh, int mat, const float* x, int shadow, int camera) {
  akis::Instance in;
  in.mesh = mesh; in.material = mat; in.xform = m4(x); in.shadow = shadow != 0; in.camera = camera != 0;
  s->sc.instances.push_back(in);
  return int(s->sc.instances.size()) - 1;
}
int akis_set_instance(akis_scene* s, int id, const float* x) {
  if (id < 0 || size_t(id) >= s->sc.instances.size()) return -1;
  s->sc.instances[id].xform = m4(x);
  return id;
}
void akis_clear_instances(akis_scene* s) { s->sc.instances.clear(); }
int akis_add_light(akis_scene* s, const akis_light* c) {
  akis::Light l;
  l.type = akis::Light::Type(c->type < 0 || c->type > 3 ? 0 : c->type);
  l.color = akis::V3(c->color[0], c->color[1], c->color[2]);
  l.intensity = c->intensity; l.radius = c->radius; l.width = c->width; l.height = c->height;
  l.angle = c->angle_deg; l.cone = c->cone_deg; l.softness = c->softness; l.xform = m4(c->xform); l.shadow = c->shadow != 0;
  s->sc.lights.push_back(l);
  return int(s->sc.lights.size()) - 1;
}
void akis_clear_lights(akis_scene* s) { s->sc.lights.clear(); }
void akis_set_camera(akis_scene* s, const float* x, float fov, float n, float f, float fstop, float focus, float ap, int ortho, float oh) {
  akis::Camera& c = s->sc.camera;
  c.xform = m4(x); c.fov_y = fov; c.near_ = n; c.far_ = f; c.fstop = fstop; c.focus = focus; c.aperture_v = ap; c.ortho = ortho != 0; c.ortho_h = oh;
  s->sc.has_camera = true;
}
void akis_set_environment(akis_scene* s, float r, float g, float b, float k, int tex, const float* x) {
  akis::Environment& e = s->sc.env;
  e.color = akis::V3(r, g, b); e.intensity = k; e.tex = tex; e.xform = m4(x); e.present = true;
  s->sc.world_color = akis::V3(r * k, g * k, b * k);   // dünya GLSL'i yoksa gökyüzü ve ortam ışığı bu renkten
}

int akis_add_curves(akis_scene* s, const float* p4, uint32_t np, const uint32_t* cnt, uint32_t nc, int mat, const float* x, int ch, float cr, float cl, int shadow) {
  if (!p4 || !cnt) return -1;
  int id = s->sc.add_curves(p4, np, cnt, nc, mat, m4(x));
  if (id < 0) return -1;
  auto& c = s->sc.curves[id];
  c.children = ch; c.child_radius = cr; c.clump = cl; c.shadow = shadow != 0;
  return id;
}
int akis_update_curves(akis_scene* s, int id, const float* p4, uint32_t np, const uint32_t* cnt, uint32_t nc) {
  if (id < 0 || size_t(id) >= s->sc.curves.size() || !p4 || !cnt) return -1;
  akis::Curves& c = s->sc.curves[id];
  if (c.npts == np && c.ncurves == nc) {   // fark motoru: yerinde
    s->sc.store.update(c.pts, p4, size_t(np) * 16);
    s->sc.store.update(c.counts, cnt, size_t(nc) * 4);
  } else {
    s->sc.store.drop(c.pts); s->sc.store.drop(c.counts);
    c.pts = s->sc.store.put(p4, size_t(np) * 16, true);
    c.counts = s->sc.store.put(cnt, size_t(nc) * 4, true);
    c.npts = np; c.ncurves = nc;
  }
  c.bmin = akis::V3(1e30f, 1e30f, 1e30f); c.bmax = akis::V3(-1e30f, -1e30f, -1e30f);
  for (uint32_t i = 0; i < np; ++i) { akis::V3 q(p4[i * 4], p4[i * 4 + 1], p4[i * 4 + 2]); c.bmin = akis::vmin(c.bmin, q); c.bmax = akis::vmax(c.bmax, q); }
  ++c.version;
  return id;
}
void akis_clear_curves(akis_scene* s) {
  for (auto& c : s->sc.curves) { s->sc.store.drop(c.pts); s->sc.store.drop(c.counts); }
  s->sc.curves.clear();
}

void akis_set_fog(akis_scene* s, float d, float hf, float base, float g, float r, float gg, float b, float er, float eg, float eb) {
  akis::Fog& f = s->sc.fog;
  f.density = d; f.height_falloff = hf; f.base = base; f.anisotropy = g;
  f.color = akis::V3(r, gg, b); f.emission = akis::V3(er, eg, eb);
}
int akis_add_fog_volume(akis_scene* s, const float* x, float d, float g, float r, float gg, float b, float er, float eg, float eb) {
  akis::FogVolume v;
  v.xform = m4(x); v.density = d; v.anisotropy = g; v.color = akis::V3(r, gg, b); v.emission = akis::V3(er, eg, eb);
  s->sc.volumes.push_back(v);
  return int(s->sc.volumes.size()) - 1;
}
void akis_clear_fog_volumes(akis_scene* s) { s->sc.volumes.clear(); }

akis_renderer* akis_renderer_new(char* err, int n) {
  auto* r = new akis_renderer;
  std::string e;
  if (!r->r.init(&e)) { set_err(err, n, e); delete r; return nullptr; }
  return r;
}
void akis_renderer_free(akis_renderer* r) { delete r; }
void akis_renderer_release(akis_renderer* r) { if (r) r->r.release(); }

int akis_render(akis_renderer* r, akis_scene* s, const akis_settings* st, uint8_t* rgba8, float* linear, float* aux, char* err, int n) {
  akis::RenderSettings rs;
  if (st) {
    rs.width = st->width; rs.height = st->height; rs.iterations = st->iterations; rs.superfast = st->superfast != 0;
    rs.denoiser = st->denoiser == AKIS_DENOISER_NATIVE ? akis::RenderSettings::Denoiser::Native : akis::RenderSettings::Denoiser::None;
    rs.low_vram = st->low_vram != 0; rs.gi_res = st->gi_res; rs.shadow_res = st->shadow_res; rs.hair_blur = st->hair_blur;
    rs.dof = st->dof != 0; rs.use_lut = st->use_lut != 0;
  }
  std::vector<uint8_t> px;
  std::vector<float> lin, ax;
  if (linear) rs.linear_out = &lin;
  if (aux) rs.aux_out = &ax;
  std::string e;
  if (!r->r.render(s->sc, rs, px, &e)) { set_err(err, n, e); return -1; }
  if (rgba8) std::memcpy(rgba8, px.data(), px.size());
  if (linear) std::memcpy(linear, lin.data(), lin.size() * 4);
  if (aux) std::memcpy(aux, ax.data(), ax.size() * 4);
  return 0;
}

void akis_last_stats(akis_renderer* r, akis_scene* s, double o[8]) {
  const auto& st = r->r.stats();
  o[0] = st.t_total; o[1] = st.t_shadow; o[2] = st.t_gi; o[3] = st.t_render;
  o[4] = double(st.draws); o[5] = double(st.hair_strands);
  o[6] = s ? s->sc.store.hot_bytes() / 1048576.0 : 0; o[7] = s ? s->sc.store.cold_bytes() / 1048576.0 : 0;
}

}  // extern "C"
