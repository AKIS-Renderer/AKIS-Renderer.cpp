# AKIŞ çekirdeği (C++) — CC0 1.0

GTX 1650 4 GB sınıfı donanım için hafif, hızlı GPU görüntüleme motoru. Blender gerekmez: `akis-render` USD sahnesini
(`.usda`, `.usdc`, `.usdz`) doğrudan çizer. Blender köprüsü ayrıdır (`../blender bridge`, GPL) ve çekirdeği yalnızca C arayüzüyle çağırır.

## Derleme
```
cmake -S . -B build/rel -DCMAKE_BUILD_TYPE=Release && cmake --build build/rel -j
```
Bağımlılık yok: OpenGL/EGL başlıkları bile gerekmez (libEGL çalışma anında `dlopen` edilir, pencere/ekran gerekmez).
Çıktılar: `akis-render` (CLI), `libakis.so` (C API), `libakis_core.a`. `.mp4` çıktısı için çalışma anında `ffmpeg` gerekir.

## Komut satırı
```
akis-render -p sahne.usdc -o kare.png                          # 1920x1080, 32 yineleme
akis-render -p sahne.usdc -s -f 2400-2473 -o film.mp4          # süper hızlı, kare aralığı, doğrudan video
akis-render -p sahne.usdz -d 1280x720 -i 64 --low-vram -o k_%04d.png -f 1-100 --fps 12
```
| bayrak | etki |
|---|---|
| `-p, --project YOL` | sahne dosyası (bayraksız ilk argüman da kabul edilir) |
| `-o, --output YOL` | `.png` (varsayılan `akis.png`), `.pfm` (doğrusal HDR) ya da `.mp4`; kare aralığında görüntü adı `%d` biçimi içerir |
| `-d, --dimensions GxY` | çözünürlük (varsayılan `1920x1080`; `--dimentions` da kabul edilir) |
| `-i, --iterations N` | biriktirilen yineleme sayısı (varsayılan 32) |
| `-s, --superfast` | iki aşamalı kip: tek yineleme + yerel süzgeç + kenar yumuşatma |
| `--denoiser none\|native\|blender` | süzgeç (varsayılan: süper hızlıda `native`, değilse `none`; `blender` yalnızca köprüde) |
| `-f, --frame N` ya da `A-B` | tek kare ya da aralık (zaman kodu; varsayılan sahnenin ilk karesi) |
| `--fps N` | aralığı bu hızla örnekler (sahnenin `timeCodesPerSecond` değerine göre) ve `.mp4` hızı olur |
| `--camera /Yol`, `--variant küme=değer` | kamera prim'i, USD varyant seçimi (tekrarlanabilir) |
| `--low-ram` | RAM'in %20'si ham; aşan bloklar AKZ ile sıkıştırılır (zram benzeri, LRU) |
| `--low-vram` | gölge karosu 1024, GI 64³, doku kenarı en çok 1024 |
| `--no-dof` | kameranın alan derinliğini kapatır |
| `--aov albedo\|normal\|direct\|indirect\|ao` | ara çıktı görünümü |
| `-v, --verbose`, `-h, --help`, `--version` | |

## Boru hattı
Kare başına:
* **Hazırlık:** odak (7 noktalı derinlik ön geçişi) → voksel ızgarası yerleşimi (40 m menzil, 128³) → ışıklar ve gölge atlası
  (nokta ışık 6 küp yüzü, güneş 2 kademe, spot/alan 1 karo) → dünya (düğüm ağacından üretilen GLSL ortama pişirilir) →
  vokselleme (3 eksenden atomik toplama) → GI: doğrudan ışık enjeksiyonu, 2 sekme, anizotropik mip; sıvı/sis geçirgenliği.
* **Yineleme (× N):** G-tamponu (opak mesh + saç) → sıvı ön/arka katmanları ve ince yüzeyler (sırasız saydamlık) →
  aydınlatma (yumuşak gölge, koni izlemeli dolaylı ışık, AO) → yansıma (ekran uzayı + koni) → sıvı → sis → biriktirme.
* **Son işlem:** [yerel süzgeç] → parlama → [kenar yumuşatma: tek yinelemede] → saç birleştirme → alan derinliği → renk LUT'u.
* **LOD:** çok kopyalı mesh'ler köşe kümeleme ile 4 düzeyde çizilir (ekran çapı 256/64/16 px); gölgede en az 1., voksellemede 3. düzey.
* **Süper hızlı kip:** alt piksel titreşimi olmadığından tek yinelemenin gürültüsü G-tamponu yönlendirmeli à-trous süzgeciyle
  (1/2/4 px adımlar; ateş böceği kırpma, saç kenarı yumuşatma, saç ve pürüzsüz yüzeylerde yalnızca ince adımlar), ince geometri de kendi kenar
  yumuşatmamızla düzeltilir (`src/superfast.inc`).

Malzemeler, dünya ve saç Blender köprüsünün dışa aktarıcısından gelir: düğüm ağaçları GLSL'e çevrilir (`akis:glsl`),
parçacık saçı parametre + kılavuz + yüzey dağılımı olarak yazılır (çocuk teller GPU'da üretilir), renk yönetimi 33³ LUT'a pişirilir.
Shader kaynakları `tools/glsl_src/` altındadır; `python3 tools/gen_shaders.py` ile `src/shaders.inc` üretilir.

## Ölçümler (GTX 1650 Mobile 4 GB)
| sahne | çözünürlük | kip | kare başına |
|---|---|---|---|
| Cosmos (1.5 M örnek, 1.3 M saç teli, 14 gölge karosu), 74 kare | 1920×1080 | 32 yineleme | 14.8 s |
| aynı | 1920×1080 | süper hızlı | 7.3 s (yükleme ~3.3 s dahil) |
| Blender köprüsü, basit sahne | 960×540 | 32 yineleme / süper hızlı | 0.97 s / 0.10 s |
| Blender köprüsü, 20 karelik animasyon | 960×540 | 32 yineleme | ~0.52 s; RSS ve mağaza sabit |

Cosmos'ta tepe RSS yaklaşık 12 GB'tır (6.5 GB'lık USD'nin kare yüklemesi); 8 GB hedefi için yükleyici iyileştirmesi sürüyor.

## Bellek modeli (kareler arası artış = 0)
* `Store`: tüm büyük diziler (köşe, indeks, doku) burada. Sıcak bütçe aşılınca en eski blok **AKZ** ile sıkıştırılır
  (kendi LZ77 türevimiz, ~1.4–2.6 GB/s; float dizilerde bayt karıştırma). Erişimde açılır, kilitliyken sıkıştırılmaz.
* Fark motoru: aynı boyutta değişen mesh `update` ile yerinde yazılır (yeni ayırma yok); değişmeyen mesh GPU'ya yeniden gitmez.
* GPU: LRU önbellek, hedefler çözünürlük değişmedikçe yeniden kullanılır, tamponlar yalnızca büyür.
* USDA ayrıştırıcı sayısal dizileri düz `float` dizisi olarak tutar (öğe başına 4 bayt); metin kopyalanmaz, yükleme sonrası ağaç bırakılır.

## Görüntü okuyucular (kendi uygulamamız)
* **PNG** (tüm renk türleri), **Radiance HDR**.
* **OpenEXR** (`src/exr.cpp`): tarama satırlı; NONE / RLE / ZIPS / ZIP / **PIZ** (bit eşlemli arama tablosu + kanonik Huffman + 2B dalgacık);
  half / float / uint kanallar, katman önekli kanal adları. Blender'ın yazdığı 10 test dosyasında 32 bit: hata 0, 16 bit: half hassasiyeti.
* **JPEG** (`src/jpeg.cpp`): temel + aşamalı (DC/AC ilk ve iyileştirme taramaları, EOB koşuları), yeniden başlatma aralıkları, 4:2:0/4:2:2/4:4:4,
  gri, CMYK/YCCK (Adobe). 9 test türünde başvuru çözücüsüyle ortalama fark ≤0.4/255. 4096² JPEG: 0.22 s (9 bit Huffman öngörüsü,
  düz blokta IDCT atlama, iş parçacıkları).
* 1300 bozulmuş/kırpılmış EXR/JPEG dosyasında 0 çökme, 0 takılma.

## USDC (ikili crate) okuyucu — `src/usdc.cpp`
Blender'ın `.usdz`/`.usdc` çıktısı doğrudan okunur. Kendi uygulamamız: LZ4 blok açıcı (parçalı sarmalayıcıyla), 2 bitlik kodlu
fark tamsayı çözücü (32/64 bit), yol ağacı (önce-derinlik indeks/belirteç/sıçrama), ValueRep açma (gömülü değerler, sıkıştırılmış
tamsayı/float dizileri, arama tablolu float dizileri, half, kuaterniyon sırası), liste işlemleri (referans, payload, yol), zaman örnekleri.
* **Tembel diziler**: büyük diziler erişilene dek açılmaz, mesh kurulunca bırakılır; crate'in tekilleştirdiği dizi bir kez yer kaplar.
* **Prototip önbelleği**: örneklenen (instanceable/referans) mesh bir kez kurulur.
* **Köşe birleştirme**: köşe başına (faceVarying) normal/UV'de aynı köşeler tek köşe olur.
* Doğrulama: Blender'dan aynı sahne `.usda` ve `.usdz` olarak aktarılıp çizildi → **piksel farkı 0** (3 sahne, 3 zaman kodu).
  Ağır sahne (3.9 M üçgen): USDC yükleme 0.89 s (USDA 5.5 s), tepe RSS 379 MB.
* Dayanıklılık: 900 rastgele bozulmuş/kırpılmış dosya → 0 çökme, 0 takılma (her biri ≤0.22 s'de temiz hata ya da çizim).

## Desteklenen USD alt kümesi
`def/over/class`, iç ve dış (`@dosya@</Yol>`) referanslar/payload, xformOp'lar (translate/rotate*/scale/orient/transform, `!invert!`,
`!resetXformStack!`), Mesh (n-gon üçgenleme, vertex/faceVarying/uniform normal ve UV, `:indices`, leftHanded, GeomSubset malzeme kümeleri),
UsdPreviewSurface + UsdUVTexture (+ NodeGraph arayüz bağlantıları), displayColor, Distant/Sphere/Rect/Disk/Dome ışıklar (+ ShapingAPI konisi),
Camera (odak, açıklık, fStop, ortografik), PointInstancer, `visibility`/`purpose`/`active`, `upAxis`, `metersPerUnit`. Dokular: PNG, Radiance HDR.

USD ek olarak: **varyantlar** (USDA `variantSet` ve USDC `{küme=seçim}` yolları; yerel görüş varyanttan güçlü; `variants` meta verisi ya da
`--variant`), **BasisCurves** (saç; isteğe bağlı `akis:children`, `akis:childRadius`, `akis:clump`), kırılma için `inputs:akis:transmission`
ve `inputs:akis:absorbDistance` (ya da `ior` yazılmış + opaklık < 1).

**Henüz yok**: döşemeli/çok parçalı EXR, DWAA/B44/PXR24 sıkıştırması, aritmetik kodlu JPEG, OpenVDB hacimleri, kostikler.
Genel eğriler (`BasisCurves` / `akis_add_curves`) Blender saç düzenine çevrilerek çizilir (yeniden örnekleme + basit çocuklar);
Blender'dan aktarılan parçacık saçı (`akis:hair*`) tüm parametreleriyle desteklenir. Yerel sis kutuları ve küresel sis ortam
hacmine girer (gölgeli tek saçılım + çok saçılım ortam ışığı).

## C API
`include/akis/akis.h`: sahne kur (mesh/doku/malzeme/örnek/ışık/kamera/ortam), fark güncellemesi (`akis_update_mesh`, `akis_drop_mesh`),
USD yükleme (`akis_scene_load_usd`), `akis_render` → RGBA8, doğrusal HDR ve harici süzgeç için normal + albedo.
Ayarlar: çözünürlük, yineleme, süper hızlı, süzgeç (`AKIS_DENOISER_NONE/NATIVE`), düşük VRAM, GI/gölge çözünürlüğü.

## Dosyalar
`src/renderer.cpp` motor · `src/shaders.inc` (üretilir) · `src/superfast.inc` süzgeç + kenar yumuşatma · `src/capi.cpp` C API ·
`src/usda.cpp` / `src/usdc.cpp` / `src/usd_zip.cpp` / `src/usd_scene.cpp` USD → sahne · `src/compress.cpp` AKZ · `src/store.cpp` mağaza ·
`src/gl.cpp` başsız EGL · `src/image.cpp` inflate/PNG/HDR · `src/exr.cpp` EXR · `src/jpeg.cpp` JPEG · `cli/main.cpp` ·
`tools/gen_shaders.py` + `tools/glsl_src/` shader kaynakları · `tools/make_test_scene.py` test sahnesi · `tests/` birim testleri.
