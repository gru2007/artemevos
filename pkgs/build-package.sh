#!/bin/bash
# Build one local PKGBUILD directory (pkgs/<name>) into pkgs/*.pkg.tar.zst.
# Runs inside the builder container as the 'build' user.
set -euo pipefail
dir="$1"
sudo chown -R build:build /workdir/pkgs
cd "/workdir/${dir}"
PKGDEST=/workdir/pkgs makepkg --noconfirm --nodeps --cleanbuild --force
# GitHub artifacts do not allow ':' (epoch) in file names
find /workdir/pkgs -maxdepth 1 -name '*:*.pkg.tar*' -execdir bash -c 'mv "$1" "${1//:/--}"' _ {} \;
