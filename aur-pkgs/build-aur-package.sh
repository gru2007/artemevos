#!/bin/bash
# Build one AUR package into aur-pkgs/*.pkg.tar.zst. Runs inside the builder container.
set -euo pipefail
pkg="$1"
sudo chown -R build:build /workdir/aur-pkgs
work=$(mktemp -d)
git clone --depth=1 "https://aur.archlinux.org/${pkg}.git" "$work/$pkg"
cd "$work/$pkg"
PKGDEST=/workdir/aur-pkgs makepkg --noconfirm --syncdeps --cleanbuild --force
find /workdir/aur-pkgs -maxdepth 1 -name '*:*.pkg.tar*' -execdir bash -c 'mv "$1" "${1//:/--}"' _ {} \;
