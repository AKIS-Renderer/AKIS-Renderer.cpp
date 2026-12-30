// AKIŞ — görüntü G/Ç: inflate (RFC 1951), PNG okuma/yazma, Radiance HDR okuma. CC0 1.0 — kamu malı.
#pragma once
#include <cstdint>
#include <string>
#include <vector>

namespace akis {

// zlib (RFC 1950) ya da ham deflate (RFC 1951) çözme. raw=true: zlib başlığı yok.
bool inflate(const uint8_t* src, size_t n, std::vector<uint8_t>& out, bool raw = false, size_t size_hint = 0);

struct Image {
  int w = 0, h = 0;
  bool hdr = false;
  std::vector<uint8_t> rgba8;    // hdr=false: w*h*4
  std::vector<float> rgbaf;      // hdr=true:  w*h*4
};

bool load_png(const uint8_t* data, size_t n, Image& img, std::string* err = nullptr);
bool load_hdr(const uint8_t* data, size_t n, Image& img, std::string* err = nullptr);
// OpenEXR tarama satırlı: NONE/RLE/ZIPS/ZIP/PIZ, half/float/uint kanallar -> RGBA32F
// JPEG: temel + aşamalı (Huffman), gri/YCbCr/CMYK, tüm alt örneklemeler -> RGBA8
bool load_jpeg(const uint8_t* data, size_t n, Image& img, std::string* err = nullptr);
bool load_exr(const uint8_t* data, size_t n, Image& img, std::string* err = nullptr);
// Dosya uzantısına/imzasına göre (png, hdr). JPEG henüz yok -> false.
bool load_image(const uint8_t* data, size_t n, Image& img, std::string* err = nullptr);
bool load_image_file(const std::string& path, Image& img, std::string* err = nullptr);

bool write_png(const std::string& path, int w, int h, const uint8_t* rgba8);
uint32_t crc32(const uint8_t* p, size_t n, uint32_t crc = 0);

}  // namespace akis
