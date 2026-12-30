#!/bin/sh
# Render bitince otomatik birleştirir (ZCode'dan bağımsız servis).
cd "$(dirname "$0")" || exit 1
while ! grep -q "SONA\|HATA" log/render.log 2>/dev/null; do sleep 60; done
if grep -q "SONA" log/render.log; then sh birlestir.sh > log/birlestir.log 2>&1; echo "BEKÇİ: birleştirildi $(date +%H:%M)" >> log/bekci.log
else echo "BEKÇİ: render hatası, birleştirilmedi $(date +%H:%M)" >> log/bekci.log; fi
