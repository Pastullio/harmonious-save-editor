#!/bin/sh
# The browser traveller builder (WebAssembly) for the gallery site's test page, service/gallery/public/lab/.
set -e
cd "$(dirname "$0")/../desktop"
GOOS=js GOARCH=wasm go build -ldflags="-s -w" -o ../service/gallery/public/lab/hse.wasm .
cp "$(go env GOROOT)/lib/wasm/wasm_exec.js" ../service/gallery/public/lab/ 2>/dev/null || cp "$(go env GOROOT)/misc/wasm/wasm_exec.js" ../service/gallery/public/lab/
ls -la ../service/gallery/public/lab/hse.wasm
