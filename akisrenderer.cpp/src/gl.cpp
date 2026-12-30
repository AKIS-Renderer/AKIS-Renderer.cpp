// AKIŞ — EGL ile başsız GL bağlamı ve fonksiyon yükleyici. CC0 1.0 — kamu malı.
// EGL sabitleri ve imzaları EGL 1.5 / EGL_EXT_device_* spesifikasyonlarından alınmış olgulardır.
#include "akis/gl.h"
#include <dlfcn.h>
#include <cstdio>
#include <cstring>
#include <initializer_list>

namespace akis::gl {
#define AKIS_DEF(ret, name, args) PFN_##name name = nullptr;
AKIS_GL_FUNCS(AKIS_DEF)
#undef AKIS_DEF

namespace {
typedef void* EGLDisplay;
typedef void* EGLContext;
typedef void* EGLConfig;
typedef void* EGLSurface;
typedef void* EGLDeviceEXT;
typedef int EGLint;
typedef unsigned int EGLBoolean;
typedef unsigned int EGLenum;

constexpr EGLint EGL_NONE_ = 0x3038;
constexpr EGLenum EGL_PLATFORM_DEVICE_EXT_ = 0x313F;
constexpr EGLenum EGL_OPENGL_API_ = 0x30A2;
constexpr EGLint EGL_RENDERABLE_TYPE_ = 0x3040;
constexpr EGLint EGL_OPENGL_BIT_ = 0x0008;
constexpr EGLint EGL_SURFACE_TYPE_ = 0x3033;
constexpr EGLint EGL_PBUFFER_BIT_ = 0x0001;
constexpr EGLint EGL_CONTEXT_MAJOR_VERSION_ = 0x3098;
constexpr EGLint EGL_CONTEXT_MINOR_VERSION_ = 0x30FB;
constexpr EGLint EGL_CONTEXT_OPENGL_PROFILE_MASK_ = 0x30FD;
constexpr EGLint EGL_CONTEXT_OPENGL_CORE_PROFILE_BIT_ = 0x0001;
constexpr EGLint EGL_EXTENSIONS_ = 0x3055;

typedef void* (*PFN_eglGetProcAddress)(const char*);
typedef EGLBoolean (*PFN_eglQueryDevicesEXT)(EGLint, EGLDeviceEXT*, EGLint*);
typedef const char* (*PFN_eglQueryDeviceStringEXT)(EGLDeviceEXT, EGLint);
typedef EGLDisplay (*PFN_eglGetPlatformDisplayEXT)(EGLenum, void*, const EGLint*);
typedef EGLBoolean (*PFN_eglInitialize)(EGLDisplay, EGLint*, EGLint*);
typedef EGLBoolean (*PFN_eglTerminate)(EGLDisplay);
typedef EGLBoolean (*PFN_eglBindAPI)(EGLenum);
typedef EGLBoolean (*PFN_eglChooseConfig)(EGLDisplay, const EGLint*, EGLConfig*, EGLint, EGLint*);
typedef EGLContext (*PFN_eglCreateContext)(EGLDisplay, EGLConfig, EGLContext, const EGLint*);
typedef EGLBoolean (*PFN_eglDestroyContext)(EGLDisplay, EGLContext);
typedef EGLBoolean (*PFN_eglMakeCurrent)(EGLDisplay, EGLSurface, EGLSurface, EGLContext);
typedef EGLint (*PFN_eglGetError)(void);
typedef EGLContext (*PFN_eglGetCurrentContext)(void);
typedef EGLDisplay (*PFN_eglGetCurrentDisplay)(void);
typedef EGLSurface (*PFN_eglGetCurrentSurface)(EGLint);

void* g_lib = nullptr;
EGLDisplay g_dpy = nullptr;
EGLContext g_ctx = nullptr;
PFN_eglGetProcAddress p_getproc = nullptr;
PFN_eglTerminate p_terminate = nullptr;
PFN_eglDestroyContext p_destroy = nullptr;
PFN_eglMakeCurrent p_makecur = nullptr;
PFN_eglGetCurrentContext p_curctx = nullptr;
PFN_eglGetCurrentDisplay p_curdpy = nullptr;
PFN_eglGetCurrentSurface p_cursurf = nullptr;
// başka bir uygulamanın (örn. Blender) bu iş parçacığındaki bağlamı: bind() kaydeder, unbind() geri yükler
EGLContext g_prev_ctx = nullptr;
EGLDisplay g_prev_dpy = nullptr;
EGLSurface g_prev_draw = nullptr, g_prev_read = nullptr;
int g_depth = 0;

template <class T> T sym(const char* n) {
  void* p = dlsym(g_lib, n);
  if (!p && p_getproc) p = p_getproc(n);
  return reinterpret_cast<T>(p);
}

bool load_gl_funcs(char* err, int errlen) {
#define AKIS_LOAD(ret, name, args)                                              \
  name = reinterpret_cast<PFN_##name>(p_getproc(#name));                        \
  if (!name) { std::snprintf(err, errlen, "GL fonksiyonu bulunamadı: %s", #name); return false; }
  AKIS_GL_FUNCS(AKIS_LOAD)
#undef AKIS_LOAD
  return true;
}

bool try_display(EGLDisplay dpy, bool verbose) {
  auto initialize = sym<PFN_eglInitialize>("eglInitialize");
  auto bind = sym<PFN_eglBindAPI>("eglBindAPI");
  auto choose = sym<PFN_eglChooseConfig>("eglChooseConfig");
  auto create = sym<PFN_eglCreateContext>("eglCreateContext");
  EGLint maj = 0, min = 0;
  if (!dpy || !initialize(dpy, &maj, &min)) return false;
  if (!bind(EGL_OPENGL_API_)) { p_terminate(dpy); return false; }
  const EGLint cfg_attr[] = {EGL_RENDERABLE_TYPE_, EGL_OPENGL_BIT_, EGL_SURFACE_TYPE_, EGL_PBUFFER_BIT_, EGL_NONE_};
  EGLConfig cfg = nullptr;
  EGLint n = 0;
  if (!choose(dpy, cfg_attr, &cfg, 1, &n) || n < 1) {
    const EGLint cfg2[] = {EGL_RENDERABLE_TYPE_, EGL_OPENGL_BIT_, EGL_NONE_};
    if (!choose(dpy, cfg2, &cfg, 1, &n) || n < 1) { p_terminate(dpy); return false; }
  }
  for (int minor : {6, 5, 3}) {
    const EGLint ctx_attr[] = {EGL_CONTEXT_MAJOR_VERSION_, 4, EGL_CONTEXT_MINOR_VERSION_, minor,
                               EGL_CONTEXT_OPENGL_PROFILE_MASK_, EGL_CONTEXT_OPENGL_CORE_PROFILE_BIT_, EGL_NONE_};
    EGLContext ctx = create(dpy, cfg, nullptr, ctx_attr);
    if (ctx && p_makecur(dpy, nullptr, nullptr, ctx)) {
      g_dpy = dpy;
      g_ctx = ctx;
      if (verbose) std::fprintf(stderr, "AKIŞ: EGL %d.%d, GL 4.%d bağlamı\n", maj, min, minor);
      return true;
    }
    if (ctx) p_destroy(dpy, ctx);
  }
  p_terminate(dpy);
  return false;
}
}  // namespace

bool create_headless_context(char* err, int errlen, bool verbose) {
  g_lib = dlopen("libEGL.so.1", RTLD_NOW | RTLD_LOCAL);
  if (!g_lib) { std::snprintf(err, errlen, "libEGL.so.1 açılamadı"); return false; }
  p_getproc = reinterpret_cast<PFN_eglGetProcAddress>(dlsym(g_lib, "eglGetProcAddress"));
  p_terminate = sym<PFN_eglTerminate>("eglTerminate");
  p_destroy = sym<PFN_eglDestroyContext>("eglDestroyContext");
  p_makecur = sym<PFN_eglMakeCurrent>("eglMakeCurrent");
  p_curctx = sym<PFN_eglGetCurrentContext>("eglGetCurrentContext");
  p_curdpy = sym<PFN_eglGetCurrentDisplay>("eglGetCurrentDisplay");
  p_cursurf = sym<PFN_eglGetCurrentSurface>("eglGetCurrentSurface");
  if (!p_getproc || !p_terminate || !p_makecur) { std::snprintf(err, errlen, "EGL çekirdek fonksiyonları eksik"); return false; }
  auto query_devices = sym<PFN_eglQueryDevicesEXT>("eglQueryDevicesEXT");
  auto query_str = sym<PFN_eglQueryDeviceStringEXT>("eglQueryDeviceStringEXT");
  auto platform_display = sym<PFN_eglGetPlatformDisplayEXT>("eglGetPlatformDisplayEXT");
  if (query_devices && platform_display) {
    EGLDeviceEXT devs[16];
    EGLint nd = 0;
    query_devices(16, devs, &nd);
    // Önce NVIDIA (ya da ayrık GPU) aygıtlarını dene: uzantı listesinde NV ifadesi geçenler
    for (int pass = 0; pass < 2; ++pass) {
      for (int i = 0; i < nd; ++i) {
        const char* ex = query_str ? query_str(devs[i], EGL_EXTENSIONS_) : "";
        bool nv = ex && std::strstr(ex, "NV") != nullptr;
        if ((pass == 0) != nv) continue;
        EGLDisplay d = platform_display(EGL_PLATFORM_DEVICE_EXT_, devs[i], nullptr);
        if (try_display(d, verbose)) {
          if (!load_gl_funcs(err, errlen)) return false;
          if (verbose) std::fprintf(stderr, "AKIŞ: GPU %s\n", reinterpret_cast<const char*>(glGetString(GL_RENDERER)));
          return true;
        }
      }
    }
  }
  std::snprintf(err, errlen, "başsız GL 4.3+ bağlamı kurulamadı (EGL device platformu)");
  return false;
}

bool bind() {
  if (!g_dpy || !g_ctx) return false;
  if (g_depth++ > 0) return true;
  g_prev_ctx = p_curctx ? p_curctx() : nullptr;
  if (g_prev_ctx == g_ctx) { g_prev_ctx = nullptr; return true; }
  if (g_prev_ctx) {
    g_prev_dpy = p_curdpy();
    g_prev_draw = p_cursurf(0x3059);   // EGL_DRAW
    g_prev_read = p_cursurf(0x305A);   // EGL_READ
  }
  return p_makecur(g_dpy, nullptr, nullptr, g_ctx) != 0;
}

void unbind() {
  if (!g_dpy || g_depth == 0) return;
  if (--g_depth > 0) return;
  if (g_prev_ctx) p_makecur(g_prev_dpy, g_prev_draw, g_prev_read, g_prev_ctx);
  else p_makecur(g_dpy, nullptr, nullptr, nullptr);
  g_prev_ctx = nullptr;
}

void destroy_context() {
  if (g_dpy) {
    p_makecur(g_dpy, nullptr, nullptr, nullptr);
    if (g_ctx) p_destroy(g_dpy, g_ctx);
    p_terminate(g_dpy);
  }
  g_dpy = g_ctx = nullptr;
}

void vram_info(int* total_mb, int* free_mb) {
  GLint t = -1, f = -1;
  while (glGetError() != GL_NO_ERROR) {}
  glGetIntegerv(GL_GPU_MEMORY_INFO_TOTAL_AVAILABLE_MEMORY_NVX, &t);
  if (glGetError() != GL_NO_ERROR) t = -1;
  glGetIntegerv(GL_GPU_MEMORY_INFO_CURRENT_AVAILABLE_VIDMEM_NVX, &f);
  if (glGetError() != GL_NO_ERROR) f = -1;
  *total_mb = t > 0 ? t / 1024 : -1;
  *free_mb = f > 0 ? f / 1024 : -1;
}
}  // namespace akis::gl
