# SON SİNYAL — 5 dakikalık yordamsal kısa film (AKIŞ Renderer · Blender köprüsü)

Terk edilmiş bir çöl kentinde küçük bir keşif robotu (**P-07**) bulduğu enerji çekirdeğini
avcı bir yürüyücüdendir (**AVCI**), kaçırıp ölü fener kulesine ulaştırır; kule yanınca kentteki
diğer robotlar uyanır. 7200 kare · 24 fps · 5:00 · 1920×804 (2.39:1, 1080p'e sinemaskop bantlarla).

Hiçbir hazır model, doku ya da ses kullanılmadı: her şey Python ile yordamsal kurulur.

## Render (Blender köprüsü)
`son_sinyal.blend` dosyasını Blender 5.2'de açın. Sahne motoru **AKIŞ C++** (akis_cpp eklentisi) olarak ayarlıdır;
`Render > Render Animation` kareleri doğrudan köprüden çizer. Ayarlar: 24 yineleme, gürültü giderici **Yerel**.

Baştan kurmak için (doku → sahne → animasyon → kamera):

```
python3 dokular.py dokular            # dokular (numpy; doğrusal gökyüzü, pas, beton, cephe...)
flatpak run --env=__NV_PRIME_RENDER_OFFLOAD=1 --env=__GLX_VENDOR_LIBRARY_NAME=nvidia --filesystem=home \
  org.blender.Blender -b --python kur.py -- /yol/son_sinyal.blend      # ~2 dk: sahne + 1,4 M anahtar kare
python3 ses.py olaylar.json ses.wav    # ses tasarımı + müzik (numpy sentezi, olaylara senkron)
sh render_tum.sh 1 240 24              # tam render: 240'ar karelik parçalar → x264
sh birlestir.sh                        # parçalar + sinemaskop bant + ses → son_sinyal.mp4
```

`ayris.sh AD BELLEK KOMUT...` ağır işleri ZCode'dan bağımsız, bellek tavanlı systemd servisi olarak başlatır
(örn. `./ayris.sh render 7G /bin/sh render_tum.sh 1 240 24`); `bekle.sh AD` günlüğü izler.

## Dosyalar
| dosya | işlev |
|---|---|
| `kopru.py` | köprü uyumlu yardımcılar: malzemeler (sabit Principled + görüntü dokusu), arazi (kumtul, kanyon, uçurum, tepe), gök kubbesi, güneş, sis kutusu, gürültü, fcurve (Blender 5) |
| `karakter.py` | P-07 (6 teker, boyun/göz, anten, kol, fener) ve AVCI (gövde, 4 bacak, top, göz), iz bulutları, mermi/patlama/moloz havuzları |
| `anim.py` | Catmull-Rom yollar, kare→yay zaman çizelgesi, araziye oturma, iki kemikli bacak IK'sı ve yürüyüş, atış/patlama/hacim olayları, kule çöküşü, fener, diğer robotlar |
| `kamera.py` | ~45 plan: sabit, takip (rover/avcı çerçevesi), karışım, el kamerası titreşimi, DOF, pozlama (karartma), jenerik |
| `kur.py` | ana kurucu (çevre + karakterler + animasyon + kamera → .blend, `olaylar.json`) |
| `oner*.py`, `planlar.py`, `tablo.py` | önizleme kareleri ve temas tabloları |
| `render_parca.py`, `render_tum.sh`, `birlestir.sh` | render zinciri ve birleştirme |
| `dokular.py`, `dokular/` | doku üretici ve çıktıları (.blend içine gömülü) |
| `ses.py` | müzik ve ses efekti sentezi |

## Köprü uyumluluğu için alınan yol
- Doğrudan aktarım yolunda düğüm ağacı malzemeleri yok: tüm yüzey detayı görüntü dokularında (taban, pürüzlülük+metal paketi, normal, emisyon).
- Çevre dokusu kameraya bulanık gelir: gökyüzü, dokulu **emisyonlu kubbe geometrisi** olarak kuruldu (küre UV'leri elle hesaplanır; güneş azimuthu 105°).
- Toz/sis: motorda en çok 8 hacim olduğundan toplam 7 kutu kullanıldı (2 pus, 2 iz bulutu, 3 olay bulutu). Yoğunluk kare başına anahtarlanır.
- Ölçek tam sıfır yapılan nesneler bozuk üçgen üretir: gizleme `K.gizle` ile yeraltında 0.001 ölçek.
- USD yolu da aynı sahneyi çizer (`export_usd.py`); fark: USD pozlamayı kare 1'de pişirir (karartma anahtarları LUT'a işlenir), sis/pozlama kalibrasyonu biraz farklıdır.

## Çekirdeğe katkı (bu film sırasında)
- `GBUF_FS`: doğrudan malzeme yolunda **emisyon dokusu** (`tex_emit`) desteği (önceden yalnız tek düze renk; köprü ve USD'nin GLSL'siz malzemeleri etkileniyordu).
  Gerileme testi: Cosmos kare 2420, eski/yeni ikili farkı 0.0.
- `export_usd.py`: hareketli ışık güç/renk zaman örnekleri.
