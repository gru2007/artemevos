#!/bin/bash
# Build the OS on Linux with Docker/Podman (x86-64-v3).
# The installer lives in https://github.com/gru2007/install-media.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
ENGINE=${ENGINE:-docker}
TAG=artemevos-builder
OUT=${OUTPUT_DIR:-$PWD/output}
what=${1:-all}

# Compatibility shortcut for an adjacent checkout of the standalone installer.
if [ "$what" = iso ]; then
    installer=${INSTALLER_DIR:-$PWD/../install-media}
    [ -x "$installer/build-iso-docker.sh" ] || {
        echo 'Clone https://github.com/gru2007/install-media next to artemevos, or set INSTALLER_DIR.' >&2
        exit 1
    }
    args=()
    [ -z "${2:-}" ] || args=("$(realpath "$2")")
    exec env ENGINE="$ENGINE" OUTPUT_DIR="$OUT" "$installer/build-iso-docker.sh" "${args[@]}"
fi
case "$what" in all|pkgs|image) ;; *) echo "usage: $0 [all|pkgs|image|iso [image]]" >&2; exit 1 ;; esac
mkdir -p "$OUT"
$ENGINE build -t "$TAG" .
run() {
    "$ENGINE" run --rm --privileged \
        -v "$PWD:/workdir" -v "$OUT:/output" -e OUTPUT_DIR=/output \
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
build_ikernel() { # for the tvOS mode
    run bash -c 'source /usr/local/lib/artemevos-build/pacman.sh
        build_retry_repo pacman --noconfirm -Syu --needed clang lld llvm cmake ninja boost
        /workdir/tvos-ikernel/build.sh /workdir/tvos-ikernel/ikernel'
}
build_image() { [ -x tvos-ikernel/ikernel ] || build_ikernel; run /workdir/build-image.sh "local$(date +%Y%m%d%H%M)"; }
case "$what" in
    pkgs) build_pkgs ;;
    image) build_image ;;
    all) build_pkgs; build_image ;;
esac
ls -lh "$OUT"
