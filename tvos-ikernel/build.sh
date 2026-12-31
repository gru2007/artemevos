#!/bin/bash
# Build x86Sim's ikernel (GPL-3.0-or-later) with airplay-lan.patch: the program that runs Apple's
# tvOS firmware, changed so that the Apple TV's own AirPlay receiver can be reached from the home
# network, and with cpu-features.patch: apps are told only of the processor instructions that it has.
# Sources are pinned in manifest to the commits of the x86Sim release in the image.
#   build.sh OUT [WORK]   needs git, clang, lld, llvm, cmake, ninja, boost
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=/dev/null
[ -n "${IKERNEL_COMMIT:-}" ] || source "$here/../manifest"
out=$(realpath -m "$1")
work=${2:-$(mktemp -d)}

fetch() { # dir repo commit
	[ -d "$work/$1/.git" ] || git init -q "$work/$1"
	git -C "$work/$1" cat-file -e "$3^{commit}" 2>/dev/null ||
		git -C "$work/$1" fetch -q --depth=1 "https://github.com/x86sim/$2.git" "$3"
	git -C "$work/$1" checkout -qf "$3"
}
fetch idroid iDroid "$IKERNEL_COMMIT"
fetch dynarmic dynarmic "$DYNARMIC_COMMIT"
git -C "$work/dynarmic" submodule --quiet update --init --recursive --depth=1
git -C "$work/idroid" apply "$here/airplay-lan.patch" "$here/cpu-features.patch"

cmake -S "$work/idroid" -B "$work/build" -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo \
	-DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
	-DIDROID_DYNARMIC="$work/dynarmic" >"$work/cmake.log" 2>&1 || { tail -30 "$work/cmake.log"; exit 1; }
nice ninja -C "$work/build" -j"${JOBS:-$(nproc)}" ikernel
install -D -m755 "$work/build/ikernel" "$out"
strip "$out"
