// AKIŞ — zram benzeri sıkıştırılmış bellek mağazası. CC0 1.0 — kamu malı.
//
// "Sıcak" bütçe (örn. --low-ram ile fiziksel belleğin %20'si) içinde bloklar ham tutulur. Bütçe aşılınca
// en uzun süredir kullanılmayan, kilitli olmayan bloklar AKZ ile sıkıştırılır; erişimde açılır.
// Bellek hesabı formüldür: sıcak_bayt <= bütçe + (kilitli blokların toplamı). Kareler arası artış = 0:
// her blok bir kez yaratılır, yeniden kullanılır ya da drop() ile tamamen bırakılır.
#pragma once
#include <cstddef>
#include <cstdint>
#include <vector>

namespace akis {

class Store {
 public:
  using Id = uint32_t;
  static constexpr Id kNone = 0xFFFFFFFFu;

  // hot_budget = 0 -> sınırsız (sıkıştırma yok)
  explicit Store(size_t hot_budget = 0) : budget_(hot_budget) {}
  void set_budget(size_t b) { budget_ = b; enforce(); }

  // Veriyi devral; shuffle4: 4 baytlık öğeler (float/int) — daha iyi sıkışma
  Id put(std::vector<uint8_t>&& data, bool shuffle4 = true);
  Id put(const void* data, size_t n, bool shuffle4 = true);
  // Ham veriye erişim: gerekirse açar, kilitler (unlock edilene dek sıkıştırılmaz)
  const uint8_t* lock(Id id, size_t* n = nullptr);
  void unlock(Id id);
  // Veriyi yerinde değiştir (fark hesabı: aynı boyutlu güncelleme yeni ayırma yapmaz)
  bool update(Id id, const void* data, size_t n);
  void drop(Id id);
  size_t size(Id id) const;

  size_t hot_bytes() const { return hot_; }
  size_t cold_bytes() const { return cold_; }
  size_t raw_bytes() const { return raw_; }
  size_t compressions() const { return ncomp_; }
  size_t decompressions() const { return ndecomp_; }

  // Sistemin fiziksel belleği (bayt)
  static size_t physical_memory();

 private:
  struct Entry {
    std::vector<uint8_t> raw;    // sıcak hâl
    std::vector<uint8_t> cold;   // sıkıştırılmış hâl
    size_t n = 0;
    uint64_t tick = 0;
    int pins = 0;
    bool shuffle = true;
    bool alive = false;
  };
  void touch(Entry& e) { e.tick = ++clock_; }
  void enforce();
  void freeze(Entry& e);
  void thaw(Entry& e);

  std::vector<Entry> e_;
  std::vector<Id> free_;
  size_t budget_ = 0, hot_ = 0, cold_ = 0, raw_ = 0, ncomp_ = 0, ndecomp_ = 0;
  uint64_t clock_ = 0;
};

}  // namespace akis
