![AKIŞ Renderer](logo.png)

<p align="center">
  <b>Düşük donanımlı cihazlar için hafif, hızlı GPU önizleme render motoru</b><br>
  <i>A lightweight GPU preview renderer for low-end hardware — CC0 core, GPL Blender bridge</i>
</p>

<p align="center">
  <a href="LICENSE"><img alt="Çekirdek lisansı: CC0 1.0" src="https://img.shields.io/badge/çekirdek-CC0%201.0-lightgrey"></a>
  <a href="blender%20bridge/LICENSE"><img alt="Köprü lisansı: GPL-3.0-or-later" src="https://img.shields.io/badge/köprü-GPL--3.0--or--later-blue"></a>
  <img alt="Platform: Linux" src="https://img.shields.io/badge/platform-Linux%20x64-informational">
  <img alt="OpenGL 4.6" src="https://img.shields.io/badge/OpenGL-4.6%20(EGL)-green">
</p>

---

> **Not:** AKIŞ, Blender sahnelerinden **önizleme renderı** almak ve **düşük donanımlı cihazlarda** (ör. 4 GB VRAM'li
> dizüstü GPU'ları) kabul edilebilir kalitede render alabilmek amacıyla geliştirilmiştir. Bir yol izleyici (path tracer)
> değildir ve Cycles'ın yerini alma iddiası yoktur: amaç, Cycles'a görsel olarak yakın bir sonucu onun süresinin küçük bir
> kesriyle ve sınırlı bellekle üretmektir. Proje deneysel aşamadadır; yalnızca Linux üzerinde, NVIDIA GTX 1650 Mobile 4 GB
> ve 16 GB DDR4 RAM'li bir dizüstü bilgisayarda test edilmiştir.

## İçindekiler
- [Özellikler](#özellikler)
- [Karşılaştırma](#karşılaştırma)
- [Avantajlar](#avantajlar)
- [Sınırlamalar ve teknik uyarılar](#sınırlamalar-ve-teknik-uyarılar)
- [Gereksinimler](#gereksinimler)
- [Kurulum](#kurulum)
- [Kullanım](#kullanım)
- [Proje yapısı](#proje-yapısı)
- [Geliştirme](#geliştirme)
- [Lisans](#lisans)
- [Atıflar](#atıflar)
- [Referanslar](#referanslar)

## Özellikler
- **Bağımsız çekirdek:** `akis-render`, USD sahnelerini (`.usda`, `.usdc`, `.usdz`) Blender olmadan, ekran gerektirmeden (başsız EGL) çizer.
- **İki kip:**
  - *Yinelemeli* — N yineleme biriktirir (varsayılan 32): yumuşak gölge, koni izlemeli dolaylı ışık, AO, ekran uzayı yansımalar.
  - *Süper hızlı* (`-s`) — iki aşamalı: tek yineleme + G-tamponu yönlendirmeli yerel gürültü süzgeci + kenar yumuşatma.
- **Global aydınlatma:** voksel ızgarası (128³), doğrudan ışık enjeksiyonu, 2 sekme, anizotropik mip ile koni izleme.
- **Saç ve kürk:** Blender parçacık saçı (kılavuz + parametre + yüzey dağılımı); çocuk teller GPU'da üretilir. Genel eğriler (Curves) de desteklenir.
- **Malzemeler:** Blender düğüm ağaçları GLSL'e derlenir. Gürültü dokusu, Principled Hair ve B-spline/Cardinal renk rampaları köprü üzerinden Blender'la birebir uyumludur.
- **Işıklar:** nokta, spot, güneş, alan, kubbe; kameraya görünmez yayıcı mesh'ler yönlü dikdörtgen ışıklara çevrilir. Cycles'ın ışın görünürlüğü (diffuse/glossy) taşınır.
- **Sis ve hacim:** yerel sis kutuları ve küresel sis (gölgeli tek saçılım + çok saçılım ortam ışığı); bardakta sıvı gibi basit iç içe saydamlıklar.
- **Kamera:** perspektif/ortografik, alan derinliği; Blender'ın renk yönetimi (görünüm, pozlama, eğriler) 33³ LUT'a pişirilir.
- **Bellek odaklı:** `--low-ram` (AKZ sıkıştırmalı mağaza), `--low-vram`, fark motoru (kareler arası yalnız değişenler), LOD.
- **Kendi okuyucularımız:** USDA/USDC/USDZ, PNG, Radiance HDR, OpenEXR (PIZ dahil), JPEG (aşamalı dahil); üçüncü taraf kitaplık yok.
- **Çıktı:** PNG, doğrusal HDR PFM, kare dizisi ya da doğrudan MP4 (ffmpeg ile); AOV'ler (albedo, normal, doğrudan, dolaylı, AO).

## Karşılaştırma
Test makinesi: NVIDIA GTX 1650 Mobile 4 GB, 16 GB DDR4 RAM, Linux. 960 piksel genişlik, aynı kare. Süreler saniyedir.
Cycles/EEVEE/Workbench Blender 5.2 ile, sahnelerin kendi örnekleme ayarlarıyla alınmıştır. AKIŞ 32 yineleme, AKIŞ süper hızlı tek yinelemedir.

![AKIŞ ile Cycles, EEVEE ve Workbench karşılaştırması: 7 sahne, sol üstte süreler](docs/karsilastirma.jpg)

Sütunlar soldan sağa: Mutfak, Keystone, Kedi, Kürk, Tilki, Berber, Cosmos; satırlar: Cycles, EEVEE, Workbench, AKIŞ,
AKIŞ süper hızlı. Her karenin sol üstünde render süresi yazar. Sahnelerin kaynakları ve lisansları: [Referanslar](#referanslar).

¹ **Cosmos karesi EEVEE ve Workbench ile alınamadı:** test donanımının (GTX 1650 4 GB VRAM + 16 GB DDR4 RAM) sınırları
nedeniyle iki motor da boş görüntü üretti (EEVEE 1501 s, Workbench 20.8 s sürdükten sonra). Aynı karede Cycles ve AKIŞ çıktı verdi.

Görsel kalite notları (Cycles'a göre):
- **Kedi:** genel parlaklık ≈ 1.0×; kürk ve çimen tonları yakın. Sol öndeki çimen biraz koyu.
- **Kürk:** renk yakın, yeşil/mavi kanallar ≈ 0.8×. Süre, saç malzemesindeki gürültü düğümünün tel başına hesaplanmasından kaynaklanır.
- **Mutfak:** biraz fazla parlak. **Tilki:** biraz koyu. **Berber:** zemin fazla parlak ve koyu.
- **Cosmos:** süper hızlı kipte saç seyrek olduğundan yünün altındaki örgü yer yer görünür.

Sahne dosyaları depoya eklenmemiştir; [Referanslar](#referanslar) bölümündeki bağlantılardan indirilebilir.
Aynı karşılaştırmayı kendi sahnelerinizde [`araclar/`](araclar/README.md) betikleriyle yapabilirsiniz.

## Avantajlar
- **Hız:** sahneye göre Cycles'tan yaklaşık 2–140 kat hızlı; süper hızlı kipte çoğu sahne 2 saniyenin altında.
- **Düşük donanım:** 4 GB VRAM'de 10 milyonun üzerinde saç teli; Blender motorlarının alamadığı Cosmos karesini aynı donanımda çizer.
  `--low-vram` / `--low-ram` ile daha küçük cihazlara iner.
- **Bağımsızlık:** çekirdek tek başına derlenir; derleme ya da çalışma zamanı bağımlılığı yok (libEGL çalışma anında `dlopen` edilir).
- **Animasyon:** kare aralığı doğrudan MP4'e; fark motoru sayesinde kareler arasında bellek artmaz.
- **Blender uyumu:** düğüm ağaçları, saç parametreleri, ışın görünürlüğü ve renk yönetimi Blender'daki görünüme yakın aktarılır.
- **Serbest lisans:** çekirdek CC0 (kamu malı); kendi projelerinize kısıtsız gömebilirsiniz.

## Sınırlamalar ve teknik uyarılar
- **Fiziksel olarak tam doğru değildir.** Rasterleştirme + gölge haritaları + voksel GI yaklaşımıdır. Kostik yok; yansımalar
  ekran uzayı + koni yaklaşımıdır; dolaylı ışık voksel çözünürlüğüyle sınırlıdır; iç içe saydam cisimlerde yalnız en öndeki katman çözülür.
- **Malzeme çevirisi yaklaşıktır.** Blender'la birebir aynı sonuç yalnız gürültü dokusu, Principled Hair ve B-spline/Cardinal rampalar
  için garanti edilir (köprü yolunda). Voronoi, Wave, Magic, Brick, diğer gürültü türleri ve bazı BSDF'ler çekirdeğin kendi
  yaklaşıklarıyla çizilir. Add/Mix Shader karışımları tek bir yüzey modeline indirgenir.
- **Platform:** yalnız Linux x64, OpenGL 4.6 ve EGL. Yalnızca NVIDIA GTX 1650 Mobile 4 GB + 16 GB DDR4 üzerinde test edildi;
  AMD/Intel sürücüleri denenmedi.
- **Bellek:** çok büyük sahnelerde tepe RAM 8 GB hedefini aşabilir (Cosmos ≈ 12 GB; 6.5 GB'lık USD yüklemesi).
- **Saç maliyeti:** saç malzemesindeki pahalı düğümler (ör. gürültü) her saç parçasında hesaplanır; saçlı sahnelerde süreyi belirgin artırabilir.
- **Süper hızlı kip:** tek yinelemeli olduğundan ince ayrıntı ve saç yoğunluğu azalır; süzgeç hareketsiz görüntü için ayarlıdır.
- **İki aktarım yolu farklıdır:** Blender içindeki doğrudan aktarım (`akis_cpp` eklentisi) yalnız Principled BSDF değerlerini, basit saç
  çocuklarını ve sis kutularını taşır. Düğüm ağaçları, tüm saç parametreleri, dünya düğüm ağacı ve Blender uyumlu dönüşümler yalnız
  **USD dışa aktarma yolunda** vardır. Tam kalite için USD yolunu kullanın.
- **Desteklenmeyenler:** OpenVDB hacimleri, ışık bağlama (light linking), döşemeli/çok parçalı EXR, DWAA/B44/PXR24, aritmetik kodlu JPEG.
- **Birleştirici:** CLI Blender'ın birleştirici (compositor) düğümlerini uygulamaz; yalnız renk yönetimi uygulanır.
- **Gerçek zamanlı değildir:** çevrim dışı render içindir; görüntü penceresi yoktur.

## Gereksinimler
| Bileşen | Gereksinim |
|---|---|
| İşletim sistemi | Linux x64 |
| GPU | OpenGL 4.6 destekli sürücü ve EGL (NVIDIA önerilir) |
| Derleme | CMake ≥ 3.16, C++17 derleyici (GCC/Clang), Python 3 (shader üretimi için) |
| İsteğe bağlı | `ffmpeg` (MP4 çıktısı), Blender ≥ 4.2 (köprü; 5.2 ile test edildi) |

## Kurulum
### Çekirdek
```bash
cmake -S akisrenderer.cpp -B akisrenderer.cpp/build/rel -DCMAKE_BUILD_TYPE=Release
cmake --build akisrenderer.cpp/build/rel -j
```
Çıktılar: `akis-render` (CLI), `libakis.so` (C API), `libakis_core.a`.

### Blender köprüsü
```bash
sh "blender bridge/install.sh"
```
Çekirdeği derler, `libakis.so`'yu eklentiye kopyalar ve `akis_cpp.zip` üretir. Blender'da:
*Düzen → Tercihler → Eklentiler → ⌄ → Diskten yükle → `akis_cpp.zip`*. Görüntüleme motoru: **AKIŞ C++**.

## Kullanım
### Blender sahnesini USD'ye aktarma (tam kalite yolu)
```bash
blender -b sahne.blend --python "blender bridge/exporter/export_usd.py" -- cikti.usdz 1 250
```
`cikti.usdz` ile birlikte `cikti_usd/` (`.usdc` + dokular) yazılır; 4 GB'ı aşan sahnelerde `.usdc`'yi doğrudan kullanın.
Flatpak Blender'da ev klasörüne erişim için `flatpak run --filesystem=home org.blender.Blender …` kullanın ve mutlak yol verin.

### Render
```bash
akis-render -p cikti.usdz -o kare.png                                  # 1920x1080, 32 yineleme
akis-render -p cikti.usdz -s -d 1280x720 -o kare.png                   # süper hızlı
akis-render -p cikti_usd/cikti.usdc -f 1-250 --fps 24 -o film.mp4      # animasyon
akis-render -p cikti.usdz -f 1-100 -o kare_%04d.png --low-vram         # kare dizisi, düşük VRAM
```

| Bayrak | Etki |
|---|---|
| `-p, --project YOL` | sahne dosyası |
| `-o, --output YOL` | `.png`, `.pfm` (doğrusal HDR) ya da `.mp4`; kare aralığında `%d` biçimi |
| `-d, --dimensions GxY` | çözünürlük (varsayılan 1920x1080) |
| `-i, --iterations N` | yineleme sayısı (32) |
| `-s, --superfast` | iki aşamalı süper hızlı kip |
| `--denoiser none\|native\|blender` | gürültü süzgeci (`blender` yalnız köprüde) |
| `-f, --frame N\|A-B` | kare ya da kare aralığı |
| `--fps N` | örnekleme ve video hızı |
| `--camera /Yol`, `--variant küme=değer` | kamera ve USD varyantı |
| `--low-ram`, `--low-vram` | bellek kısıtlı kipler |
| `--no-dof` | alan derinliğini kapat |
| `--aov albedo\|normal\|direct\|indirect\|ao` | ara çıktı |
| `-v, --verbose` | süre, bellek ve ışık bilgisi |

Ayrıntılar: [akisrenderer.cpp/README.md](akisrenderer.cpp/README.md) (boru hattı, bellek modeli, USD alt kümesi, C API) ve
[blender bridge/README.md](blender%20bridge/README.md) (eklenti ayarları, dışa aktarıcı, testler).

## Proje yapısı
```
.
├── akisrenderer.cpp/       CC0 — çekirdek: motor, akis-render CLI, libakis.so C API
│   ├── src/  include/  cli/
│   ├── tools/glsl_src/     shader kaynakları (gen_shaders.py → src/shaders.inc)
│   └── tests/              birim testleri ve test verileri
├── blender bridge/         GPL-3.0-or-later — Blender köprüsü
│   ├── akis_cpp/           doğrudan aktarım eklentisi (ctypes → libakis.so)
│   ├── exporter/           USD dışa aktarıcı (export_usd.py, akis/ düğüm derleyicisi, blnodes.py)
│   ├── tests/  film/       Blender testleri ve demo film betikleri
│   └── LICENSE  NOTICE  LICENSES/Apache-2.0.txt
├── araclar/                GPL-3.0-or-later — karşılaştırma ve inceleme betikleri
├── logo.png
├── LICENSE                 CC0 1.0 (çekirdek ve kök belgeler)
└── README.md
```
Derleme çıktıları (`build/`, `libakis.so`, `akis_cpp.zip`) depoda yoktur; [Kurulum](#kurulum) adımlarıyla üretilir.

## Geliştirme
- Shader'lar `akisrenderer.cpp/tools/glsl_src/` altında Python dizgileridir. Değişiklikten sonra:
  ```bash
  cd akisrenderer.cpp && python3 tools/gen_shaders.py && cmake --build build/rel -j
  cp tools/glsl_src/glsl.py tools/glsl_src/nodeglsl.py "../blender bridge/exporter/akis/"
  ```
  Malzeme üreteci (`nodeglsl.py`) değiştiyse sahneleri yeniden aktarın; malzeme GLSL'i USD'nin içindedir.
- Karşılaştırma: `araclar/karsilastir.py` (Blender motorlarıyla render + USD aktarma) ve `araclar/oran.py`
  (AKIŞ/Cycles parlaklık oranı ve fark); ayrıntılar [araclar/README.md](araclar/README.md).
- **Lisans kuralı:** çekirdeğe yalnız özgün ya da kamu malı kod girer. Blender/Cycles'tan türetilen ve Blender'la birebir uyum
  sağlayan uygulamalar yalnız köprüde (`blender bridge/exporter/akis/blnodes.py`) bulunur ve malzeme GLSL'ine veri olarak eklenir.

## Lisans
| Kısım | Lisans |
|---|---|
| `akisrenderer.cpp/`, kök belgeler, `logo.png` | [CC0 1.0 Universal](LICENSE) — kamu malı |
| `blender bridge/`, `araclar/` | [GNU GPL v3.0 ya da sonrası](blender%20bridge/LICENSE) |
| `docs/karsilastirma.jpg` | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) — üçüncü taraf sahnelerin renderlarını içerir, bkz. [Referanslar](#referanslar) |

Copyright © 2026 hvkmjij. Çekirdek Blender koduna bağlı değildir; köprü onu yalnızca C arayüzüyle (ctypes) çağırır.
Köprü, Blender'ın Python API'sini kullandığı ve Blender kaynağından türetilmiş parçalar içerdiği için GPL'dir.

## Atıflar
- **[Blender](https://www.blender.org)** (GPL-2.0-or-later) — köprü Blender'ın Python API'sini ve gömülü USD modülünü kullanır;
  gürültü dokusu uygulaması Blender'ınkini izler.
- **[Cycles](https://www.cycles-renderer.org)** (Apache-2.0) — Principled Hair dönüşümleri Cycles çekirdeğinden okunarak yeniden yazılmıştır.
- **Bob Jenkins**, lookup3 karma işlevi (kamu malı); **Ken Perlin**, "Improving Noise" (2002).
- Chiang ve ark., *A Practical and Controllable Hair and Fur Model for Production Path Tracing* (2016);
  d'Eon ve ark., *An Energy-Conserving Hair Reflectance Model* (2011).
- Ayrıntılı atıflar: [blender bridge/NOTICE](blender%20bridge/NOTICE).

Blender, Blender Foundation'ın tescilli ticari markasıdır. Bu proje Blender Foundation ile bağlantılı değildir ve onun tarafından
desteklenmez; ad yalnızca uyumluluğu belirtmek için kullanılır.

## Referanslar
Karşılaştırmada kullanılan sahneler (lisanslar [Blender demo dosyaları](https://www.blender.org/download/demo-files/)
sayfasındaki gibidir). Sahneler değiştirilmeden renderlanmıştır; Cosmos'ta yalnız sadeleştirme (Simplify) açıktır.

| Sütun | Sahne | Yazar | Lisans |
|---|---|---|---|
| Mutfak | Blender 3.5 splash — *Cozy Kitchen* | Nicole Morena | [CC BY-SA](https://creativecommons.org/licenses/by-sa/4.0/) |
| Keystone | *Keystone* tanıtım sahnesi | hvkmjij | proje sahibinin kendi eseri |
| Kedi | Blender 2.74 splash — *Fishy Cat* | Manu Järvinen | [CC0](https://creativecommons.org/publicdomain/zero/1.0/) |
| Kürk | *Animal Fur Examples* | Simon Thommes, Blender Studio | [CC0](https://creativecommons.org/publicdomain/zero/1.0/) |
| Tilki | Blender 2.90 splash — *Splash Fox* | Daniel Bystedt | [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) |
| Berber | *Agent 327 Barbershop* | Blender Animation Studio | [CC BY](https://creativecommons.org/licenses/by/4.0/) |
| Cosmos | *Cosmos Laundromat* demo dosyası | Blender Institute | [CC BY](https://creativecommons.org/licenses/by/4.0/) |

Karşılaştırma görseli bu sahnelerin renderlarından oluştuğu için [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)
ile paylaşılır; yukarıdaki yazarlar belirtilmelidir.

Kullanılan yazılımlar ve kaynaklar:
- Blender 5.2 — <https://www.blender.org>; Cycles — <https://www.cycles-renderer.org>
- OpenUSD (Pixar) — <https://openusd.org> (biçim belirtimi; kendi okuyucumuz yazıldı)
- CC0 1.0 metni — <https://creativecommons.org/publicdomain/zero/1.0/legalcode>
- GNU GPL v3 metni — <https://www.gnu.org/licenses/gpl-3.0.html>
- Chiang, Bitterli, Tappan, Burley, *A Practical and Controllable Hair and Fur Model for Production Path Tracing*,
  Computer Graphics Forum 35(2), 2016
- d'Eon, Francois, Hill, Letteri, Aubry, *An Energy-Conserving Hair Reflectance Model*, Computer Graphics Forum 30(4), 2011
- Perlin, *Improving Noise*, ACM SIGGRAPH 2002
- Jenkins, *lookup3.c*, 2006 (kamu malı) — <http://burtleburtle.net/bob/c/lookup3.c>
