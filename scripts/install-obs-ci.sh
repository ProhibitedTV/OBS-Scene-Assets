#!/usr/bin/env bash
set -euo pipefail
pkg="$RUNNER_TEMP/obs-32.2.2.deb"
curl --fail --location --retry 2 --silent --show-error \
  'https://github.com/obsproject/obs-studio/releases/download/32.2.2/OBS-Studio-32.2.2-Ubuntu-24.04-x86_64.deb' -o "$pkg"
echo "b6557ca2059287210332accc94c267094050489cffffc5c832e746e3a418dab0  $pkg" | sha256sum -c -
sudo apt-get update -qq
sudo apt-get install -y "$pkg" xvfb xauth tesseract-ocr
python -m pip install 'websockets>=15,<18' 'Pillow>=11,<13'
