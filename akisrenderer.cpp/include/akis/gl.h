// AKIŞ — OpenGL 4.3+ çekirdek profil bildirimleri ve çalışma anında yükleyici.
// Sistem GL/EGL başlıklarına bağımlılık yoktur: sabitler ve imzalar OpenGL/EGL spesifikasyonundan
// alınmış olgulardır. CC0 1.0 — kamu malı.
#pragma once
#include <cstddef>
#include <cstdint>

typedef unsigned int GLenum;
typedef unsigned int GLuint;
typedef int GLint;
typedef int GLsizei;
typedef float GLfloat;
typedef double GLdouble;
typedef unsigned char GLboolean;
typedef unsigned int GLbitfield;
typedef char GLchar;
typedef unsigned char GLubyte;
typedef std::ptrdiff_t GLsizeiptr;
typedef std::ptrdiff_t GLintptr;
typedef uint64_t GLuint64;

// --- sabitler
#define GL_NONE 0
#define GL_NO_ERROR 0
#define GL_FALSE 0
#define GL_TRUE 1
#define GL_DEPTH_BUFFER_BIT 0x00000100
#define GL_COLOR_BUFFER_BIT 0x00004000
#define GL_TRIANGLES 0x0004
#define GL_TRIANGLE_STRIP 0x0005
#define GL_UNSIGNED_BYTE 0x1401
#define GL_UNSIGNED_SHORT 0x1403
#define GL_UNSIGNED_INT 0x1405
#define GL_FLOAT 0x1406
#define GL_HALF_FLOAT 0x140B
#define GL_DEPTH_COMPONENT 0x1902
#define GL_RED 0x1903
#define GL_RGB 0x1907
#define GL_RGBA 0x1908
#define GL_RG 0x8227
#define GL_RED_INTEGER 0x8D94
#define GL_RGBA8 0x8058
#define GL_SRGB8_ALPHA8 0x8C43
#define GL_R8 0x8229
#define GL_R16F 0x822D
#define GL_R32F 0x822E
#define GL_RG16F 0x822F
#define GL_RG32F 0x8230
#define GL_R32UI 0x8236
#define GL_RGBA16F 0x881A
#define GL_RGBA32F 0x8814
#define GL_DEPTH_COMPONENT32F 0x8CAC
#define GL_TEXTURE_2D 0x0DE1
#define GL_TEXTURE_3D 0x806F
#define GL_TEXTURE_2D_ARRAY 0x8C1A
#define GL_TEXTURE_MAG_FILTER 0x2800
#define GL_TEXTURE_MIN_FILTER 0x2801
#define GL_TEXTURE_WRAP_S 0x2802
#define GL_TEXTURE_WRAP_T 0x2803
#define GL_TEXTURE_WRAP_R 0x8072
#define GL_NEAREST 0x2600
#define GL_LINEAR 0x2601
#define GL_LINEAR_MIPMAP_LINEAR 0x2703
#define GL_REPEAT 0x2901
#define GL_CLAMP_TO_EDGE 0x812F
#define GL_TEXTURE_COMPARE_MODE 0x884C
#define GL_TEXTURE_COMPARE_FUNC 0x884D
#define GL_COMPARE_REF_TO_TEXTURE 0x884E
#define GL_LEQUAL 0x0203
#define GL_LESS 0x0201
#define GL_GREATER 0x0204
#define GL_FRONT 0x0404
#define GL_TEXTURE0 0x84C0
#define GL_FRAMEBUFFER 0x8D40
#define GL_COLOR_ATTACHMENT0 0x8CE0
#define GL_DEPTH_ATTACHMENT 0x8D00
#define GL_FRAMEBUFFER_COMPLETE 0x8CD5
#define GL_ARRAY_BUFFER 0x8892
#define GL_ELEMENT_ARRAY_BUFFER 0x8893
#define GL_UNIFORM_BUFFER 0x8A11
#define GL_SHADER_STORAGE_BUFFER 0x90D2
#define GL_STATIC_DRAW 0x88E4
#define GL_DYNAMIC_DRAW 0x88E8
#define GL_STREAM_DRAW 0x88E0
#define GL_VERTEX_SHADER 0x8B31
#define GL_FRAGMENT_SHADER 0x8B30
#define GL_COMPUTE_SHADER 0x91B9
#define GL_COMPILE_STATUS 0x8B81
#define GL_LINK_STATUS 0x8B82
#define GL_INFO_LOG_LENGTH 0x8B84
#define GL_DEPTH_TEST 0x0B71
#define GL_CULL_FACE 0x0B44
#define GL_BACK 0x0405
#define GL_READ_ONLY 0x88B8
#define GL_WRITE_ONLY 0x88B9
#define GL_READ_WRITE 0x88BA
#define GL_TEXTURE_FETCH_BARRIER_BIT 0x00000008
#define GL_SHADER_IMAGE_ACCESS_BARRIER_BIT 0x00000020
#define GL_FRAMEBUFFER_BARRIER_BIT 0x00000400
#define GL_ALL_BARRIER_BITS 0xFFFFFFFF
#define GL_BLEND 0x0BE2
#define GL_ONE 1
#define GL_ZERO 0
#define GL_SRC_ALPHA 0x0302
#define GL_ONE_MINUS_SRC_ALPHA 0x0303
#define GL_DEPTH_COMPONENT16 0x81A5
#define GL_TEXTURE_MAX_LEVEL 0x813D
#define GL_FRAMEBUFFER_DEFAULT_WIDTH 0x9310
#define GL_FRAMEBUFFER_DEFAULT_HEIGHT 0x9311
#define GL_TEXTURE_MAX_ANISOTROPY 0x84FE
#define GL_VENDOR 0x1F00
#define GL_RENDERER 0x1F01
#define GL_VERSION 0x1F02
#define GL_PACK_ALIGNMENT 0x0D05
#define GL_UNPACK_ALIGNMENT 0x0CF5
// NVX_gpu_memory_info (KB cinsinden)
#define GL_GPU_MEMORY_INFO_TOTAL_AVAILABLE_MEMORY_NVX 0x9048
#define GL_GPU_MEMORY_INFO_CURRENT_AVAILABLE_VIDMEM_NVX 0x9049

// --- fonksiyon listesi (ad, dönüş, parametreler)
#define AKIS_GL_FUNCS(X) \
  X(const GLubyte*, glGetString, (GLenum name)) \
  X(void, glGetIntegerv, (GLenum pname, GLint* data)) \
  X(GLenum, glGetError, (void)) \
  X(void, glViewport, (GLint x, GLint y, GLsizei w, GLsizei h)) \
  X(void, glClear, (GLbitfield mask)) \
  X(void, glClearColor, (GLfloat r, GLfloat g, GLfloat b, GLfloat a)) \
  X(void, glClearDepthf, (GLfloat d)) \
  X(void, glEnable, (GLenum cap)) \
  X(void, glDisable, (GLenum cap)) \
  X(void, glDepthFunc, (GLenum func)) \
  X(void, glDepthMask, (GLboolean flag)) \
  X(void, glCullFace, (GLenum mode)) \
  X(void, glPixelStorei, (GLenum pname, GLint param)) \
  X(void, glReadPixels, (GLint x, GLint y, GLsizei w, GLsizei h, GLenum format, GLenum type, void* data)) \
  X(void, glFinish, (void)) \
  X(void, glFlush, (void)) \
  X(void, glGenTextures, (GLsizei n, GLuint* t)) \
  X(void, glDeleteTextures, (GLsizei n, const GLuint* t)) \
  X(void, glBindTexture, (GLenum target, GLuint t)) \
  X(void, glTexParameteri, (GLenum target, GLenum pname, GLint param)) \
  X(void, glTexParameterf, (GLenum target, GLenum pname, GLfloat param)) \
  X(void, glTexStorage2D, (GLenum target, GLsizei levels, GLenum ifmt, GLsizei w, GLsizei h)) \
  X(void, glTexStorage3D, (GLenum target, GLsizei levels, GLenum ifmt, GLsizei w, GLsizei h, GLsizei d)) \
  X(void, glTexSubImage2D, (GLenum target, GLint level, GLint x, GLint y, GLsizei w, GLsizei h, GLenum format, GLenum type, const void* data)) \
  X(void, glTexSubImage3D, (GLenum target, GLint level, GLint x, GLint y, GLint z, GLsizei w, GLsizei h, GLsizei d, GLenum format, GLenum type, const void* data)) \
  X(void, glGenerateMipmap, (GLenum target)) \
  X(void, glActiveTexture, (GLenum unit)) \
  X(void, glBindImageTexture, (GLuint unit, GLuint tex, GLint level, GLboolean layered, GLint layer, GLenum access, GLenum format)) \
  X(void, glGetTexImage, (GLenum target, GLint level, GLenum format, GLenum type, void* pixels)) \
  X(void, glClearTexImage, (GLuint tex, GLint level, GLenum format, GLenum type, const void* data)) \
  X(void, glGenFramebuffers, (GLsizei n, GLuint* f)) \
  X(void, glDeleteFramebuffers, (GLsizei n, const GLuint* f)) \
  X(void, glBindFramebuffer, (GLenum target, GLuint f)) \
  X(void, glFramebufferTexture2D, (GLenum target, GLenum att, GLenum textarget, GLuint tex, GLint level)) \
  X(void, glFramebufferTextureLayer, (GLenum target, GLenum att, GLuint tex, GLint level, GLint layer)) \
  X(GLenum, glCheckFramebufferStatus, (GLenum target)) \
  X(void, glDrawBuffers, (GLsizei n, const GLenum* bufs)) \
  X(void, glCopyImageSubData, (GLuint s, GLenum st, GLint sl, GLint sx, GLint sy, GLint sz, GLuint d, GLenum dt, GLint dl, GLint dx, GLint dy, GLint dz, GLsizei w, GLsizei h, GLsizei dd)) \
  X(void, glFramebufferParameteri, (GLenum target, GLenum pname, GLint param)) \
  X(void, glGenBuffers, (GLsizei n, GLuint* b)) \
  X(void, glDeleteBuffers, (GLsizei n, const GLuint* b)) \
  X(void, glBindBuffer, (GLenum target, GLuint b)) \
  X(void, glBufferData, (GLenum target, GLsizeiptr size, const void* data, GLenum usage)) \
  X(void, glBufferSubData, (GLenum target, GLintptr off, GLsizeiptr size, const void* data)) \
  X(void, glBindBufferBase, (GLenum target, GLuint index, GLuint b)) \
  X(void, glGenVertexArrays, (GLsizei n, GLuint* a)) \
  X(void, glDeleteVertexArrays, (GLsizei n, const GLuint* a)) \
  X(void, glBindVertexArray, (GLuint a)) \
  X(void, glEnableVertexAttribArray, (GLuint idx)) \
  X(void, glVertexAttribPointer, (GLuint idx, GLint size, GLenum type, GLboolean norm, GLsizei stride, const void* ptr)) \
  X(GLuint, glCreateShader, (GLenum type)) \
  X(void, glShaderSource, (GLuint s, GLsizei n, const GLchar* const* src, const GLint* len)) \
  X(void, glCompileShader, (GLuint s)) \
  X(void, glGetShaderiv, (GLuint s, GLenum pname, GLint* v)) \
  X(void, glGetShaderInfoLog, (GLuint s, GLsizei max, GLsizei* len, GLchar* log)) \
  X(GLuint, glCreateProgram, (void)) \
  X(void, glAttachShader, (GLuint p, GLuint s)) \
  X(void, glLinkProgram, (GLuint p)) \
  X(void, glGetProgramiv, (GLuint p, GLenum pname, GLint* v)) \
  X(void, glGetProgramInfoLog, (GLuint p, GLsizei max, GLsizei* len, GLchar* log)) \
  X(void, glDeleteShader, (GLuint s)) \
  X(void, glDeleteProgram, (GLuint p)) \
  X(void, glUseProgram, (GLuint p)) \
  X(GLint, glGetUniformLocation, (GLuint p, const GLchar* name)) \
  X(void, glUniform1i, (GLint loc, GLint v)) \
  X(void, glUniform1f, (GLint loc, GLfloat v)) \
  X(void, glUniform2f, (GLint loc, GLfloat a, GLfloat b)) \
  X(void, glUniform3f, (GLint loc, GLfloat a, GLfloat b, GLfloat c)) \
  X(void, glUniform4f, (GLint loc, GLfloat a, GLfloat b, GLfloat c, GLfloat d)) \
  X(void, glUniform4fv, (GLint loc, GLsizei n, const GLfloat* v)) \
  X(void, glUniformMatrix4fv, (GLint loc, GLsizei n, GLboolean transpose, const GLfloat* m)) \
  X(void, glDrawElements, (GLenum mode, GLsizei count, GLenum type, const void* idx)) \
  X(void, glDrawArrays, (GLenum mode, GLint first, GLsizei count)) \
  X(void, glDrawArraysInstanced, (GLenum mode, GLint first, GLsizei count, GLsizei inst)) \
  X(void, glDrawElementsInstanced, (GLenum mode, GLsizei count, GLenum type, const void* idx, GLsizei n)) \
  X(void, glBlendFunc, (GLenum s, GLenum d)) \
  X(void, glBlendFuncSeparate, (GLenum sc, GLenum dc, GLenum sa, GLenum da)) \
  X(void, glUniform3fv, (GLint loc, GLsizei n, const GLfloat* v)) \
  X(void, glUniformMatrix3fv, (GLint loc, GLsizei n, GLboolean transpose, const GLfloat* m)) \
  X(void, glDispatchCompute, (GLuint x, GLuint y, GLuint z)) \
  X(void, glMemoryBarrier, (GLbitfield b))

namespace akis::gl {
#define AKIS_DECL(ret, name, args) typedef ret (*PFN_##name) args; extern PFN_##name name;
AKIS_GL_FUNCS(AKIS_DECL)
#undef AKIS_DECL

// Başsız (pencere yok) GPU bağlamı: EGL device platformu, tercihen NVIDIA. Başarısızsa false + hata metni.
bool create_headless_context(char* err, int errlen, bool verbose = false);
void destroy_context();
// bağlamı bu iş parçacığında etkinleştir / önceki bağlamı geri yükle (iç içe çağrılabilir)
bool bind();
void unbind();
// Ekran kartı belleği (MB): toplam ve şu an boş (NVX uzantısı yoksa -1)
void vram_info(int* total_mb, int* free_mb);
}  // namespace akis::gl

using namespace akis::gl;
