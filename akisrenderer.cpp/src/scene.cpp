// AKIŞ — sahne yardımcıları. CC0 1.0 — kamu malı.
#include "akis/scene.h"

namespace akis {

void Scene::bounds(V3& lo, V3& hi) const {
  lo = V3(1e30f, 1e30f, 1e30f);
  hi = V3(-1e30f, -1e30f, -1e30f);
  for (auto& in : instances) {
    if (in.mesh < 0) continue;
    const Mesh& m = meshes[in.mesh];
    for (int k = 0; k < 8; ++k) {
      V3 c((k & 1) ? m.bmax.x : m.bmin.x, (k & 2) ? m.bmax.y : m.bmin.y, (k & 4) ? m.bmax.z : m.bmin.z);
      V3 w = in.xform.point(c);
      lo = vmin(lo, w);
      hi = vmax(hi, w);
    }
  }
  if (lo.x > hi.x) { lo = V3(-1, -1, -1); hi = V3(1, 1, 1); }
}

void Scene::free_all() {
  for (auto& m : meshes) { store.drop(m.pos); store.drop(m.nor); store.drop(m.uv); store.drop(m.idx); store.drop(m.attr); }
  for (auto& t : textures) store.drop(t.data);
  for (auto& c : curves) { store.drop(c.pts); store.drop(c.counts); }
  curves.clear();
  meshes.clear(); textures.clear(); materials.clear(); instances.clear(); lights.clear();
}

int Scene::add_curves(const float* pts4, uint32_t npts, const uint32_t* counts, uint32_t ncurves, int material, const M4& xform) {
  Curves c;
  uint64_t tot = 0;
  for (uint32_t i = 0; i < ncurves; ++i) tot += counts[i];
  if (tot != npts || npts == 0) return -1;
  c.npts = npts; c.ncurves = ncurves; c.material = material; c.xform = xform;
  c.bmin = V3(1e30f, 1e30f, 1e30f); c.bmax = V3(-1e30f, -1e30f, -1e30f);
  for (uint32_t i = 0; i < npts; ++i) { V3 p(pts4[i * 4], pts4[i * 4 + 1], pts4[i * 4 + 2]); c.bmin = vmin(c.bmin, p); c.bmax = vmax(c.bmax, p); }
  c.pts = store.put(pts4, size_t(npts) * 16, true);
  c.counts = store.put(counts, size_t(ncurves) * 4, true);
  curves.push_back(c);
  return int(curves.size()) - 1;
}

}  // namespace akis
