// AKIŞ — matris yardımcıları. CC0 1.0 — kamu malı.
#include "akis/math.h"

namespace akis {

M4 inverse(const M4& a) {
  // kofaktör açılımı (genel 4x4)
  const float* m = a.m;
  float inv[16];
  inv[0] = m[5] * m[10] * m[15] - m[5] * m[11] * m[14] - m[9] * m[6] * m[15] + m[9] * m[7] * m[14] + m[13] * m[6] * m[11] - m[13] * m[7] * m[10];
  inv[4] = -m[4] * m[10] * m[15] + m[4] * m[11] * m[14] + m[8] * m[6] * m[15] - m[8] * m[7] * m[14] - m[12] * m[6] * m[11] + m[12] * m[7] * m[10];
  inv[8] = m[4] * m[9] * m[15] - m[4] * m[11] * m[13] - m[8] * m[5] * m[15] + m[8] * m[7] * m[13] + m[12] * m[5] * m[11] - m[12] * m[7] * m[9];
  inv[12] = -m[4] * m[9] * m[14] + m[4] * m[10] * m[13] + m[8] * m[5] * m[14] - m[8] * m[6] * m[13] - m[12] * m[5] * m[10] + m[12] * m[6] * m[9];
  inv[1] = -m[1] * m[10] * m[15] + m[1] * m[11] * m[14] + m[9] * m[2] * m[15] - m[9] * m[3] * m[14] - m[13] * m[2] * m[11] + m[13] * m[3] * m[10];
  inv[5] = m[0] * m[10] * m[15] - m[0] * m[11] * m[14] - m[8] * m[2] * m[15] + m[8] * m[3] * m[14] + m[12] * m[2] * m[11] - m[12] * m[3] * m[10];
  inv[9] = -m[0] * m[9] * m[15] + m[0] * m[11] * m[13] + m[8] * m[1] * m[15] - m[8] * m[3] * m[13] - m[12] * m[1] * m[11] + m[12] * m[3] * m[9];
  inv[13] = m[0] * m[9] * m[14] - m[0] * m[10] * m[13] - m[8] * m[1] * m[14] + m[8] * m[2] * m[13] + m[12] * m[1] * m[10] - m[12] * m[2] * m[9];
  inv[2] = m[1] * m[6] * m[15] - m[1] * m[7] * m[14] - m[5] * m[2] * m[15] + m[5] * m[3] * m[14] + m[13] * m[2] * m[7] - m[13] * m[3] * m[6];
  inv[6] = -m[0] * m[6] * m[15] + m[0] * m[7] * m[14] + m[4] * m[2] * m[15] - m[4] * m[3] * m[14] - m[12] * m[2] * m[7] + m[12] * m[3] * m[6];
  inv[10] = m[0] * m[5] * m[15] - m[0] * m[7] * m[13] - m[4] * m[1] * m[15] + m[4] * m[3] * m[13] + m[12] * m[1] * m[7] - m[12] * m[3] * m[5];
  inv[14] = -m[0] * m[5] * m[14] + m[0] * m[6] * m[13] + m[4] * m[1] * m[14] - m[4] * m[2] * m[13] - m[12] * m[1] * m[6] + m[12] * m[2] * m[5];
  inv[3] = -m[1] * m[6] * m[11] + m[1] * m[7] * m[10] + m[5] * m[2] * m[11] - m[5] * m[3] * m[10] - m[9] * m[2] * m[7] + m[9] * m[3] * m[6];
  inv[7] = m[0] * m[6] * m[11] - m[0] * m[7] * m[10] - m[4] * m[2] * m[11] + m[4] * m[3] * m[10] + m[8] * m[2] * m[7] - m[8] * m[3] * m[6];
  inv[11] = -m[0] * m[5] * m[11] + m[0] * m[7] * m[9] + m[4] * m[1] * m[11] - m[4] * m[3] * m[9] - m[8] * m[1] * m[7] + m[8] * m[3] * m[5];
  inv[15] = m[0] * m[5] * m[10] - m[0] * m[6] * m[9] - m[4] * m[1] * m[10] + m[4] * m[2] * m[9] + m[8] * m[1] * m[6] - m[8] * m[2] * m[5];
  float det = m[0] * inv[0] + m[1] * inv[4] + m[2] * inv[8] + m[3] * inv[12];
  M4 r{};
  if (std::fabs(det) < 1e-30f) return M4::identity();
  det = 1.0f / det;
  for (int i = 0; i < 16; ++i) r.m[i] = inv[i] * det;
  return r;
}

M4 perspective(float fovy, float aspect, float n, float f) {
  M4 r{};
  float t = 1.0f / std::tan(fovy * 0.5f);
  r.at(0, 0) = t / aspect;
  r.at(1, 1) = t;
  r.at(2, 2) = (f + n) / (n - f);
  r.at(2, 3) = 2.0f * f * n / (n - f);
  r.at(3, 2) = -1.0f;
  return r;
}

M4 ortho(float l, float r_, float b, float t, float n, float f) {
  M4 r = M4::identity();
  r.at(0, 0) = 2.0f / (r_ - l);
  r.at(1, 1) = 2.0f / (t - b);
  r.at(2, 2) = -2.0f / (f - n);
  r.at(0, 3) = -(r_ + l) / (r_ - l);
  r.at(1, 3) = -(t + b) / (t - b);
  r.at(2, 3) = -(f + n) / (f - n);
  return r;
}

M4 look_at(const V3& eye, const V3& target, const V3& up) {
  V3 f = normalize(target - eye);
  V3 s = normalize(cross(f, up));
  if (length(cross(f, up)) < 1e-6f) s = normalize(cross(f, V3(1, 0, 0)));
  V3 u = cross(s, f);
  M4 r = M4::identity();
  r.at(0, 0) = s.x; r.at(0, 1) = s.y; r.at(0, 2) = s.z;
  r.at(1, 0) = u.x; r.at(1, 1) = u.y; r.at(1, 2) = u.z;
  r.at(2, 0) = -f.x; r.at(2, 1) = -f.y; r.at(2, 2) = -f.z;
  r.at(0, 3) = -dot(s, eye);
  r.at(1, 3) = -dot(u, eye);
  r.at(2, 3) = dot(f, eye);
  return r;
}

M4 translate(const V3& t) { M4 r = M4::identity(); r.at(0, 3) = t.x; r.at(1, 3) = t.y; r.at(2, 3) = t.z; return r; }
M4 scale(const V3& s) { M4 r = M4::identity(); r.at(0, 0) = s.x; r.at(1, 1) = s.y; r.at(2, 2) = s.z; return r; }

M4 rotate_xyz_deg(const V3& r) {
  const float k = 3.14159265358979f / 180.0f;
  float cx = std::cos(r.x * k), sx = std::sin(r.x * k), cy = std::cos(r.y * k), sy = std::sin(r.y * k);
  float cz = std::cos(r.z * k), sz = std::sin(r.z * k);
  M4 X = M4::identity(), Y = M4::identity(), Z = M4::identity();
  X.at(1, 1) = cx; X.at(1, 2) = -sx; X.at(2, 1) = sx; X.at(2, 2) = cx;
  Y.at(0, 0) = cy; Y.at(0, 2) = sy; Y.at(2, 0) = -sy; Y.at(2, 2) = cy;
  Z.at(0, 0) = cz; Z.at(0, 1) = -sz; Z.at(1, 0) = sz; Z.at(1, 1) = cz;
  return Z * Y * X;   // vektöre önce X uygulanır
}

}  // namespace akis
