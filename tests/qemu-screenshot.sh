#!/bin/bash
# Take a PNG screenshot of the running test VM:  tests/qemu-screenshot.sh <workdir> [out.png]
set -eu
W=$1; OUT=${2:-$W/screen.png}
printf '{"execute":"qmp_capabilities"}\n{"execute":"screendump","arguments":{"filename":"%s","format":"png"}}\n' "$OUT" \
	| socat - UNIX-CONNECT:"$W/qmp.sock" >/dev/null
sleep 1; echo "$OUT"
