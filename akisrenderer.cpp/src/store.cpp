// AKIŞ — sıkıştırılmış bellek mağazası. CC0 1.0 — kamu malı.
#include "akis/store.h"
#include "akis/compress.h"
#include <algorithm>
#include <cstring>
#include <unistd.h>

namespace akis {

size_t Store::physical_memory() {
  long pages = sysconf(_SC_PHYS_PAGES), ps = sysconf(_SC_PAGESIZE);
  return pages > 0 && ps > 0 ? static_cast<size_t>(pages) * static_cast<size_t>(ps) : 0;
}

Store::Id Store::put(std::vector<uint8_t>&& data, bool shuffle4) {
  Id id;
  if (!free_.empty()) { id = free_.back(); free_.pop_back(); }
  else { id = static_cast<Id>(e_.size()); e_.emplace_back(); }
  Entry& e = e_[id];
  e.n = data.size();
  e.raw = std::move(data);
  e.raw.shrink_to_fit();
  e.cold.clear();
  e.cold.shrink_to_fit();
  e.pins = 0;
  e.shuffle = shuffle4;
  e.alive = true;
  touch(e);
  hot_ += e.n;
  raw_ += e.n;
  enforce();
  return id;
}

Store::Id Store::put(const void* data, size_t n, bool shuffle4) {
  std::vector<uint8_t> v(static_cast<const uint8_t*>(data), static_cast<const uint8_t*>(data) + n);
  return put(std::move(v), shuffle4);
}

void Store::freeze(Entry& e) {
  if (e.raw.empty() && e.n) return;
  e.cold = akz::pack(e.raw.data(), e.n, e.shuffle);
  e.cold.shrink_to_fit();
  hot_ -= e.n;
  cold_ += e.cold.size();
  std::vector<uint8_t>().swap(e.raw);   // belleği gerçekten bırak
  ++ncomp_;
}

void Store::thaw(Entry& e) {
  if (!e.raw.empty() || e.n == 0) return;
  akz::unpack(e.cold.data(), e.cold.size(), e.raw);
  cold_ -= e.cold.size();
  std::vector<uint8_t>().swap(e.cold);
  hot_ += e.n;
  ++ndecomp_;
}

void Store::enforce() {
  if (budget_ == 0 || hot_ <= budget_) return;
  // en eski, kilitsiz sıcak bloklar sıkıştırılır
  std::vector<Id> cand;
  for (Id i = 0; i < e_.size(); ++i)
    if (e_[i].alive && e_[i].pins == 0 && !e_[i].raw.empty()) cand.push_back(i);
  std::sort(cand.begin(), cand.end(), [&](Id a, Id b) { return e_[a].tick < e_[b].tick; });
  for (Id i : cand) {
    if (hot_ <= budget_) break;
    freeze(e_[i]);
  }
}

const uint8_t* Store::lock(Id id, size_t* n) {
  if (id >= e_.size() || !e_[id].alive) { if (n) *n = 0; return nullptr; }
  Entry& e = e_[id];
  thaw(e);
  ++e.pins;
  touch(e);
  if (n) *n = e.n;
  enforce();
  return e.raw.data();
}

void Store::unlock(Id id) {
  if (id >= e_.size() || !e_[id].alive) return;
  Entry& e = e_[id];
  if (e.pins > 0) --e.pins;
  enforce();
}

bool Store::update(Id id, const void* data, size_t n) {
  if (id >= e_.size() || !e_[id].alive || e_[id].n != n) return false;
  Entry& e = e_[id];
  if (e.raw.empty()) {   // soğuk blok: sıkıştırılmış hâli at, yeni veriyi sıcak yaz (aynı boyut, tek ayırma)
    cold_ -= e.cold.size();
    std::vector<uint8_t>().swap(e.cold);
    e.raw.resize(n);
    hot_ += n;
  }
  std::memcpy(e.raw.data(), data, n);
  touch(e);
  enforce();
  return true;
}

void Store::drop(Id id) {
  if (id >= e_.size() || !e_[id].alive) return;
  Entry& e = e_[id];
  if (!e.raw.empty()) hot_ -= e.n;
  cold_ -= e.cold.size();
  raw_ -= e.n;
  std::vector<uint8_t>().swap(e.raw);
  std::vector<uint8_t>().swap(e.cold);
  e = Entry();
  free_.push_back(id);
}

size_t Store::size(Id id) const { return id < e_.size() && e_[id].alive ? e_[id].n : 0; }

}  // namespace akis
