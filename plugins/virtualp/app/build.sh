#!/bin/sh
# Builds the web application into ppg_virtualp/web. The voice model is not carried: it is downloaded on request.
set -e
cd "$(dirname "$0")"
npm ci
npm run build -- --outDir ../ppg_virtualp/web --emptyOutDir
rm -f ../ppg_virtualp/web/models/voce-it.tar.gz
# MediaPipe copies every variant of its runtime; FilesetResolver.forVisionTasks only loads this one (the others are
# 45 MB nobody would read)
find ../ppg_virtualp/web/wasm -type f ! -name 'vision_wasm_internal.*' -delete
