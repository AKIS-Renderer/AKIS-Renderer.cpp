#!/bin/sh
# Ağır işi ZCode'dan bağımsız, düşük öncelikli ve bellek tavanlı ayrı servis olarak başlat.
# kullanım: ayris.sh AD BELLEK KOMUT...   örn: ayris.sh doku 4G python3 dokular.py cikti
NAME="$1"; MEM="$2"; shift 2
DIR="$(pwd)"
UNIT="akis-$NAME"; : > "log/$NAME.log"; : > "log/$NAME.err"
systemd-run --user --collect --unit="$UNIT" -p MemoryMax="$MEM" -p MemorySwapMax=0 -p Nice=10 \
  -p WorkingDirectory="$DIR" -p StandardOutput=file:"$DIR/log/$NAME.log" -p StandardError=file:"$DIR/log/$NAME.err" \
  "$@" && echo "başladı: $UNIT (günlük: log/$NAME.log)"
