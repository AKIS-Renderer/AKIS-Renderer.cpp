# Araçlar (GPL-3.0-or-later)

Blender sahnelerini AKIŞ ile karşılaştırmak ve sorun ayıklamak için küçük betikler. Blender betikleri `blender -b … --python`
ile çalışır (flatpak Blender'da `flatpak run --filesystem=home org.blender.Blender …` ve mutlak yollar kullanın).

| Betik | İş |
|---|---|
| `karsilastir.py` | Sahneyi Blender motorlarıyla (Cycles/EEVEE/Workbench) render eder, aynı kareyi AKIŞ için USD'ye aktarır; süreleri `KARŞSONUÇ {json}` satırında verir |
| `oran.py` | İki görüntüyü (PNG/PFM) karşılaştırır: kanal başına parlaklık oranı, ortalama fark, bölge bazında |
| `incele.py` | Sahne özeti: motor, çözünürlük, kareler, kamera, saç/eğri/hacim sayıları |
| `sec.py` | Ekran noktalarına kameradan ışın atar: hangi nesne/malzeme görünüyor |
| `malz_agac.py` | Malzemenin düğüm ağacını döker |
| `usd_malzeme.py` | Aktarılmış USD'deki AKIŞ malzeme özniteliklerini ve üretilen GLSL'i gösterir |

Örnek akış:
```bash
blender -b sahne.blend --python araclar/karsilastir.py -- /mutlak/sonuc sahne 1 960 128
akisrenderer.cpp/build/rel/akis-render -p /mutlak/sonuc/usd/sahne_sacli.usdz -d 960x540 -o /mutlak/sonuc/sahne_akis.png
python3 araclar/oran.py /mutlak/sonuc/sahne_akis.png /mutlak/sonuc/sahne_sacli_cycles.png
```
`-d` değerini `karsilastir.py`'nin yazdığı `w`/`h` ile aynı verin.
