#!/bin/sh
# bekle.sh AD [SANIYE]: log/AD.log içinde TAMAM/SONA ya da hata görünceye kadar bekler (kendi kabuğunu eşlemez).
F="log/$1.log"; E="log/$1.err"; T="${2:-300}"; i=0
while [ $i -lt $T ]; do
  if grep -qE "TAMAM|SONA|KAYDET|Traceback|Error" "$F" "$E" 2>/dev/null; then break; fi
  i=$((i+2)); sleep 2
done
grep -hE "TAMAM|SONA|KAYDET|Traceback|Error" "$F" "$E" 2>/dev/null | head -5
[ $i -lt $T ] || echo "ZAMAN AŞIMI ($T s)"
