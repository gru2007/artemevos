#!/bin/bash
# Build artemevOS locally with Docker/Podman (Linux host, x86-64-v3 CPU).
#
#   ./build-local.sh            # packages + system image + installer ISO
#   ./build-local.sh pkgs       # only local/AUR packages
#   ./build-local.sh image      # only the system image   (needs pkgs)
#   ./build-local.sh iso [img]  # only the ISO, optionally bundling an image for offline install
#
# Output goes to ./output (or $OUTPUT_DIR). Set IMAGE_REPO=<owner>/<repo> so the
# installed system pulls updates from your ghcr.io repository.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
ENGINE=${ENGINE:-docker}
TAG=artemevos-builder
OUT=${OUTPUT_DIR:-$PWD/output}
mkdir -p "$OUT"
what=${1:-all}

$ENGINE build -t "$TAG" .

run() {
	$ENGINE run --rm --privileged \
		-v "$PWD":/workdir -v "$OUT":/output -e OUTPUT_DIR=/output \
		-e IMAGE_REPO="${IMAGE_REPO:-}" -e NO_COMPRESS="${NO_COMPRESS:-}" \
		"$TAG" "$@"
}

build_pkgs() {
	for d in pkgs/*/; do
		run su build -c "/workdir/pkgs/build-package.sh ${d%/}"
	done
	# shellcheck disable=SC1091
	aur=$(bash -c 'source ./manifest; echo $AUR_PACKAGES')
	for p in $aur; do
		run su build -c "/workdir/aur-pkgs/build-aur-package.sh $p"
	done
}

build_image() { run /workdir/build-image.sh "local$(date +%Y%m%d%H%M)"; }

build_iso() {
	local bundle=""
	if [ -n "${1:-}" ]; then
		bundle="/output/$(basename "$1")"
	fi
	run /workdir/installer/build-iso.sh $bundle
}

case "$what" in
	pkgs) build_pkgs ;;
	image) build_image ;;
	iso) build_iso "${2:-}" ;;
	all) build_pkgs; build_image; build_iso ;;
	*) echo "usage: $0 [all|pkgs|image|iso [image]]"; exit 1 ;;
esac
ls -lh "$OUT"
