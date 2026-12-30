#!/bin/sh
# Süper hızlı kip: ayrı klasörlere render eder, bitince birleştirir ve bridge/film'e kopyalar.
cd "$(dirname "$0")" || exit 1
export KARE_DIR=kareler_sf PARCA_DIR=parcalar_sf MOD=superfast
sh render_tum.sh 1 480 1 superfast
if ls parcalar_sf/p_*.mp4 >/dev/null 2>&1 && [ "$(ls parcalar_sf/p_*.mp4 | wc -l)" -eq 15 ]; then
  PARCA_DIR=parcalar_sf CIKTI=son_sinyal_superfast.mp4 sh birlestir.sh
  echo "SONA: süper hızlı film hazır $(date +%H:%M)"
else
  echo "HATA: süper hızlı parçalar eksik $(date +%H:%M)"
fi
