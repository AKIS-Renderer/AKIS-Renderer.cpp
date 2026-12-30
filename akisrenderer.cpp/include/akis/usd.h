// AKIŞ — USD okuyucu: USDZ (zip), USDA (metin). CC0 1.0 — kamu malı.
// USD/USDZ dosya biçimleri açık belgelerden uygulanmıştır; Pixar'ın USD kitaplığından kod içermez.
#pragma once
#include <map>
#include <set>
#include <memory>
#include <string>
#include <vector>
#include "akis/scene.h"

namespace akis::usd {

// ---- genel değer
struct Value {
  enum Kind { None, Number, String, Token, Asset, Path, Tuple, Array, Dict } kind = None;
  double num = 0;
  std::string str;
  std::vector<Value> items;                 // Tuple / Array
  std::vector<std::pair<std::string, Value>> dict;
  // sayısal dizi hızlı yolu: [1, 2, 3] ya da [(x,y,z), ...] -> düz float dizisi (öğe başına 4 bayt)
  std::vector<float> flat;
  int tuple = 0;               // flat doluysa öğe başına bileşen sayısı
  bool is_list() const { return kind == Tuple || kind == Array; }
  size_t count() const { return tuple ? flat.size() / size_t(tuple) : items.size(); }
};

// tembel değer kaynağı (USDC): büyük diziler erişilene dek açılmaz; release() ile yeniden bırakılır
struct LazySource {
  virtual ~LazySource() = default;
  virtual Value get(uint64_t rep) const = 0;
};

struct Property {
  std::string type;        // float3[], token, rel ...
  std::string name;        // xformOp:translate, inputs:diffuseColor ...
  bool uniform = false;
  mutable Value value;     // atanmış değer (doğrudan okumayın: v() tembel değerleri de açar)
  std::vector<std::string> connections;   // .connect = </a.b>
  std::vector<std::string> targets;       // rel hedefleri
  std::map<std::string, Value> meta;      // interpolation, elementSize ...
  bool has_value = false;
  bool animated = false;       // birden çok zaman örneği var (kareler arası değişir)
  mutable bool lazy = false;
  uint64_t rep = 0;
  const LazySource* src = nullptr;
  const Value& v() const;      // değer (gerekirse açılır)
  void release() const;        // açılmış büyük diziyi bırak (tekrar istenirse yeniden açılır)
};

struct Prim {
  std::string spec;        // def / over / class
  std::string type;        // Mesh, Xform, Material ...
  std::string name;
  std::string path;        // /World/Cube
  std::map<std::string, Value> meta;
  std::vector<Property> props;
  std::vector<std::unique_ptr<Prim>> children;
  Prim* parent = nullptr;
  // varyant kümeleri: küme -> varyant adı -> içerik (yalnızca seçilen birleştirilir)
  std::map<std::string, std::map<std::string, std::unique_ptr<Prim>>> variants;
  const Property* prop(const std::string& n) const;
  const Prim* child(const std::string& n) const;
};

struct Layer {
  std::map<std::string, Value> meta;   // upAxis, metersPerUnit, defaultPrim ...
  Prim root;                           // path "/"
  std::map<std::string, const Prim*> by_path;
  std::shared_ptr<LazySource> lazy_src;   // USDC: dosya baytlarını ve tabloları tutar
};

using VariantSel = std::map<std::string, std::string>;   // küme adı -> seçim (tüm prim'lerde geçerli geçersiz kılma)
// time: zaman örnekli nitelikler için istenen zaman kodu (NaN = ilk örnek); örnekler arası doğrusal ara değer
bool parse_usda(std::string text, Layer& out, std::string* err, double time = __builtin_nan(""), const VariantSel* vsel = nullptr);
// varyantı prim'e zayıf görüş olarak birleştir (yerel özellik/çocuk önceliklidir)
void merge_weak(Prim& dst, Prim& src);
// ikili USDC ("PXR-USDC" crate biçimi) -> aynı Layer ağacı
bool parse_usdc(std::vector<uint8_t> data, Layer& out, std::string* err, double time = __builtin_nan(""), const VariantSel* vsel = nullptr);   // baytlar katmana taşınır
// zaman örneklerinden t anındaki değer (sayısal türlerde doğrusal ara değer, diğerlerinde önceki örnek)
Value sample_at(std::vector<std::pair<double, Value>>& samples, double t);

// Dosya sistemi soyutlaması: USDZ içinden ya da diskten varlık okuma
struct Archive {
  virtual ~Archive() = default;
  virtual bool read(const std::string& path, std::vector<uint8_t>& out) = 0;
};
std::unique_ptr<Archive> open_usdz(const std::string& file, std::string* root_layer, std::string* err);
std::unique_ptr<Archive> open_dir(const std::string& dir);

struct Archive;
// kare dizisi önbelleği: statik mesh/eğri/malzeme/doku kareler arasında yeniden kurulmaz (fark motoru)
struct SeqCache {
  std::map<std::string, std::vector<std::pair<int, int>>> meshes;
  std::set<std::string> animated;
  std::map<std::string, int> mats, texs, curves;
  std::map<std::string, std::vector<Instance>> instancers;   // animasyonsuz PointInstancer örnekleri
  std::map<std::string, std::vector<std::vector<uint32_t>>> mesh_reps;   // deforme mesh: çıktı köşesi -> kaynak köşe (yalnız konum/normal güncellemesi)
  std::shared_ptr<Archive> archive;   // kare dizisinde dosya bir kez okunur
  std::string archive_file, root;
  std::vector<uint8_t> root_bytes;
  int default_mat = -1;
  bool used = false;
  uint64_t version = 1;
};

struct LoadOptions {
  double time = __builtin_nan("");  // zaman kodu (NaN = ilk örnek)
  std::string camera;               // boşsa ilk kamera
  VariantSel variants;              // varyant seçimi geçersiz kılma (küme=değer)
  SeqCache* cache = nullptr;        // kare dizisi: aynı Scene ile tekrar çağrılır
  bool profile = false;             // yükleme sürelerini stderr'e yaz
};

// .usda / .usdz yükle ve sahneye çevir
bool load(const std::string& file, Scene& scene, const LoadOptions& opt, std::string* err);

}  // namespace akis::usd
