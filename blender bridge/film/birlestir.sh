#!/bin/sh
# Parçaları birleştir, 2.39:1 görüntüyü 1920x1080'e sinemaskop bantlarla yerleştir, sesi ekle.
cd "$(dirname "$0")" || exit 1
PARCA=${PARCA_DIR:-parcalar}; CIK=${CIKTI:-son_sinyal.mp4}; mkdir -p "$PARCA"
for f in $PARCA/p_*.mp4; do echo "file '$PWD/$f'"; done > $PARCA/liste.txt
ffmpeg -y -loglevel error -f concat -safe 0 -i $PARCA/liste.txt -c copy /tmp/son_sinyal_goruntu.mp4 || exit 1
ffmpeg -y -loglevel error -i /tmp/son_sinyal_goruntu.mp4 -i ses.wav -filter_complex "[0:v]pad=1920:1080:0:138:black[v]" \
  -map "[v]" -map 1:a -c:v libx264 -preset slow -crf 16 -pix_fmt yuv420p -c:a aac -b:a 256k -shortest -movflags +faststart $CIK || exit 1
ffprobe -v error -show_entries format=duration:stream=codec_name,width,height,r_frame_rate -of default=nw=1 $CIK
echo "BİRLEŞTİRME TAMAM"
