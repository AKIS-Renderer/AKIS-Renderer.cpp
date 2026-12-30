// AKIŞ — küçük vektör/matris kitaplığı (sütun-öncelikli 4x4, GL ile aynı). CC0 1.0 — kamu malı.
#pragma once
#include <cmath>

namespace akis {

struct V3 {
  float x = 0, y = 0, z = 0;
  V3() = default;
  V3(float a, float b, float c) : x(a), y(b), z(c) {}
  V3 operator+(const V3& o) const { return {x + o.x, y + o.y, z + o.z}; }
  V3 operator-(const V3& o) const { return {x - o.x, y - o.y, z - o.z}; }
  V3 operator*(float s) const { return {x * s, y * s, z * s}; }
  V3 operator*(const V3& o) const { return {x * o.x, y * o.y, z * o.z}; }
  float operator[](int i) const { return i == 0 ? x : (i == 1 ? y : z); }
};
inline float dot(const V3& a, const V3& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline V3 cross(const V3& a, const V3& b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
inline float length(const V3& a) { return std::sqrt(dot(a, a)); }
inline V3 normalize(const V3& a) { float l = length(a); return l > 1e-20f ? a * (1.0f / l) : V3(0, 0, 1); }
inline V3 vmin(const V3& a, const V3& b) { return {std::fmin(a.x, b.x), std::fmin(a.y, b.y), std::fmin(a.z, b.z)}; }
inline V3 vmax(const V3& a, const V3& b) { return {std::fmax(a.x, b.x), std::fmax(a.y, b.y), std::fmax(a.z, b.z)}; }

struct M4 {
  float m[16];   // m[col*4 + row]
  static M4 identity() { M4 r{}; for (int i = 0; i < 16; ++i) r.m[i] = (i % 5 == 0) ? 1.f : 0.f; return r; }
  float& at(int row, int col) { return m[col * 4 + row]; }
  float at(int row, int col) const { return m[col * 4 + row]; }
  M4 operator*(const M4& b) const {
    M4 r{};
    for (int c = 0; c < 4; ++c)
      for (int rr = 0; rr < 4; ++rr) {
        float s = 0;
        for (int k = 0; k < 4; ++k) s += at(rr, k) * b.at(k, c);
        r.at(rr, c) = s;
      }
    return r;
  }
  V3 point(const V3& p) const {
    float x = at(0, 0) * p.x + at(0, 1) * p.y + at(0, 2) * p.z + at(0, 3);
    float y = at(1, 0) * p.x + at(1, 1) * p.y + at(1, 2) * p.z + at(1, 3);
    float z = at(2, 0) * p.x + at(2, 1) * p.y + at(2, 2) * p.z + at(2, 3);
    float w = at(3, 0) * p.x + at(3, 1) * p.y + at(3, 2) * p.z + at(3, 3);
    return std::fabs(w) > 1e-20f && w != 1.f ? V3(x / w, y / w, z / w) : V3(x, y, z);
  }
  V3 dir(const V3& d) const {
    return {at(0, 0) * d.x + at(0, 1) * d.y + at(0, 2) * d.z, at(1, 0) * d.x + at(1, 1) * d.y + at(1, 2) * d.z,
            at(2, 0) * d.x + at(2, 1) * d.y + at(2, 2) * d.z};
  }
  V3 translation() const { return {at(0, 3), at(1, 3), at(2, 3)}; }
};

M4 inverse(const M4& a);
M4 perspective(float fovy, float aspect, float n, float f);
M4 ortho(float l, float r, float b, float t, float n, float f);
M4 look_at(const V3& eye, const V3& target, const V3& up);
M4 translate(const V3& t);
M4 scale(const V3& s);
M4 rotate_xyz_deg(const V3& r);   // USD rotateXYZ: önce X, sonra Y, sonra Z (vektöre göre)

}  // namespace akis
