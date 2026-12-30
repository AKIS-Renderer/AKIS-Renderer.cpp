// AKIŞ — AKZ: çok hızlı, kayıplı olmayan LZ77 tabanlı sıkıştırma (kendi biçimi). CC0 1.0 — kamu malı.
//
// Akış biçimi (sıra dizisi):
//   token (1 bayt) = LLL MMMMM   L: literal sayısı 0..6 (7 = devam baytları), M: eşleşme uzunluğu-4 0..30 (31 = devam)
//   [devam baytları: 255'ler + son bayt]   literal uzunluğu
//   literal baytları
//   (son sıra hariç) ofset: 7 bitlik varint (1 .. 1 MB),  [devam baytları]  eşleşme uzunluğu
// Son sıra yalnızca literal içerir ve M alanı 0'dır; çözücü girdinin sonunda durur.
// Blok başlığı: "AKZ1" | u32 ham boyut | u32 sıkıştırılmış boyut | u8 bayrak (0 = sıkıştırılmış, 1 = ham, 2 = 4 bayt karıştırma + sıkıştırılmış)
#pragma once
#include <cstddef>
#include <cstdint>
#include <vector>

namespace akis::akz {

// Ham AKZ akışı: dst en az bound(n) bayt olmalı. Döner: yazılan bayt.
size_t bound(size_t n);
size_t compress_raw(const uint8_t* src, size_t n, uint8_t* dst);
// Döner: çözülen bayt (hata: SIZE_MAX).
size_t decompress_raw(const uint8_t* src, size_t n, uint8_t* dst, size_t dst_cap);

// Başlıklı blok. shuffle4: veri 4 baytlık öğelerden oluşuyorsa (float, int) bayt düzlemlerine ayrılır.
std::vector<uint8_t> pack(const void* data, size_t n, bool shuffle4 = false);
bool unpack(const uint8_t* blk, size_t n, std::vector<uint8_t>& out);
size_t unpacked_size(const uint8_t* blk, size_t n);

}  // namespace akis::akz
