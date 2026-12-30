#!/bin/sh
# Tam render zinciri: 240'er karelik parçalar -> PNG -> x264. ZCode'dan bağımsız servis olarak çalışır (ayris.sh ile).
# Var olan parça dosyalarını atlar (yeniden başlatılabilir).
cd "$(dirname "$0")" || exit 1
BL="flatpak run --env=__NV_PRIME_RENDER_OFFLOAD=1 --env=__GLX_VENDOR_LIBRARY_NAME=nvidia --filesystem=home org.blender.Blender"
KARE=${KARE_DIR:-kareler}; PARCA=${PARCA_DIR:-parcalar}; MOD=${MOD:-}
mkdir -p "$KARE" "$PARCA"
A=${1:-1}; ADIM=${2:-240}; IT=${3:-24}
while [ $A -le 7200 ]; do
  B=$((A + ADIM - 1)); [ $B -gt 7200 ] && B=7200
  P=$(printf "$PARCA/p_%05d.mp4" $A)
  if [ -f "$P" ]; then echo "ATLA $P"; A=$((B + 1)); continue; fi
  echo "PARÇA $A-$B başladı $(date +%H:%M:%S)"
  $BL -b $(pwd)/son_sinyal.blend --python $(pwd)/render_parca.py -- $(pwd)/$KARE $A $B $IT $MOD 2>&1 | grep -E "İLERLEME|PARCA|Traceback|Error|rror|No such"
  N=$(ls $KARE/k*.png 2>/dev/null | wc -l)
  if [ "$N" -eq $((B - A + 1)) ]; then
    ffmpeg -y -loglevel error -framerate 24 -start_number $A -i $KARE/k%05d.png -frames:v $((B - A + 1)) \
      -c:v libx264 -preset slow -crf 15 -pix_fmt yuv420p "$P" && rm -f $KARE/k*.png
    echo "PARÇA $A-$B kodlandı $(date +%H:%M:%S)"
  else
    echo "HATA: parça $A-$B eksik ($N kare)"; exit 2
  fi
  A=$((B + 1))
done
echo "SONA: tüm parçalar hazır $(date +%H:%M:%S)"
