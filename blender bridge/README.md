# AKIŞ — Blender köprüsü (GPL-3.0-or-later)

İki parça:

* **`akis_cpp/` — görüntüleme motoru eklentisi.** Değerlendirilmiş sahneyi (mesh, Principled BSDF, ışıklar, kamera, dünya)
  CC0 çekirdeğe (`libakis.so`) ctypes ile aktarır, doğrusal HDR sonucu Blender'a geri verir (renk yönetimi Blender'da).
* **`exporter/` — USD dışa aktarıcı.** Tam kalite yolu: düğüm ağacı malzemeleri GLSL'e, parçacık saçı GPU saç verisine,
  dünya GLSL'e, renk yönetimi LUT'a çevrilir. Çıktı `akis-render` ile çizilir.
  `exporter/akis/` AKIŞ Python motorudur (CC0): dışa aktarıcı onun düğüm değerlendiricisini ve saç yardımcılarını kullanır.
  `exporter/akis/blnodes.py` (GPL): Blender düğümlerinin Blender'la sayısal olarak aynı sonucu veren GLSL karşılıkları
  (şimdilik gürültü dokusu: Jenkins karması + Perlin + fBm). Dışa aktarıcı bunları gerektiğinde malzemenin GLSL metnine ekler;
  çekirdek kendi CC0 yaklaşığını (`nk_*`) içerir, Blender kodu çekirdeğe girmez. EEVEE'ye karşı doğrulandı (fark ≤ 0.002).
  Principled Hair da buradan çevrilir (Cycles kaynağındaki dönüşümlerle): renk/melanin/soğurma → σ → motorun taban rengi,
  pürüzlülük → lob genişliği, IOR → beyaz parlama gücü (`HAIR_SPEC`, Kürk sahnesinde Cycles'a göre ayarlandı).
  B-spline / Cardinal renk rampaları Blender'ın kendi `ColorRamp.evaluate()` sonucundan 65 örnekli tabloya dökülür
  (Cycles da rampayı tabloya döker).
- Işıklar: Cycles ışın görünürlüğü ve ışık çarpanları (`visible_diffuse/glossy`, `diffuse/specular_factor`) UsdLux
  `inputs:diffuse` / `inputs:specular` olarak yazılır; parlak ışınlara görünmeyen ışık yansımaları ve saçı aydınlatmaz
  (Cycles'ta Principled Hair parlak sınıfındadır). Kameraya görünmez yayıcı mesh'ler normallerine göre en çok 6 yönlü
  dikdörtgen ışığa bölünür (düz kart tek ışık); dağınık küçük yayıcılar eşdeğer küre ışık olarak kalır.
- Saç kökü öznitelikleri (renk/vektör/değer) kılavuz köklerinde örneklenip `akis:hairAttr` olarak yazılır.

## Kurulum
```
sh install.sh        # çekirdeği derler, lib/libakis.so kopyalar, akis_cpp.zip üretir
```
Blender > Düzen > Tercihler > Eklentiler > ⌄ > Diskten yükle > `akis_cpp.zip`. Görüntüleme motoru: **AKIŞ C++**.

## Ayarlar (Görüntüleme sekmesi)
| ayar | etki |
|---|---|
| Süper hızlı | iki aşamalı kip: tek yineleme + kenar yumuşatma |
| Yineleme | biriktirilen yineleme sayısı (32) |
| Gürültü giderici | Otomatik (süper hızlıda Yerel) · Yok · Yerel (AKIŞ süzgeci) · Blender |
| Düşük RAM / Düşük VRAM | %20 ham + AKZ sıkıştırma / gölge 1024, GI 64, doku ≤ 1024 |
| Veriyi koru | kareler arasında GPU/RAM verisini koru (fark motoru) |
| GI / gölge çözünürlüğü | 0 = otomatik |

Kare hızı ve çözünürlük Blender'ın kendi Çıktı ayarlarındandır.

**Blender gürültü gidericisi:** köprü `Denoising Normal` ve `Denoising Albedo` geçişlerini yazar. Sahnede birleştirici düğüm ağacı
yoksa *Render Katmanları → Denoise → çıkış* zincirini kendisi kurar; var olan bir ağaca dokunmaz (Denoise düğümü yoksa uyarı verir).

## USD dışa aktarma (tam kalite)
```
flatpak run org.blender.Blender -b sahne.blend --python "exporter/export_usd.py" -- cikti.usdz 1 250
akis-render -p cikti_usd/cikti.usdc -f 1-250 -o film.mp4
```

## Doğrudan aktarım yolu ile USD yolu
Doğrudan aktarım (eklenti) Principled BSDF'yi, Curves/parçacık saçını (yeniden örneklenmiş teller + basit çocuklar), yerel sis
kutularını ve dünya hacmini destekler. Düğüm ağacı malzemeleri, Blender'ın tüm çocuk saç parametreleri (kümelenme eğrisi,
kıvrım, doku maskeleri) ve dünya düğüm ağacı yalnızca USD dışa aktarma yolunda tam karşılık bulur.
İç içe saydam cisimlerde (bardaktaki sıvı) motor yalnızca en öndeki katmanın ön/arka yüzünü kullanır; içteki sıvının rengi görünmez.

## Testler
`tests/test_modes.py` (yinelemeli / süper hızlı / Blender süzgeci), `tests/test_bridge.py` (3 kare), `tests/test_gi_fog.py` (oda),
`tests/test_hair.py`, `tests/test_liquid.py` (bardakta sıvı), `tests/test_anim.py` (20 kare bellek), `tests/export_usd.py`.
```
flatpak run org.blender.Blender -b --factory-startup --python "$PWD/tests/test_modes.py"
```
