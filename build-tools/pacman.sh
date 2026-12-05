#!/bin/bash
# Build-time helpers only: keep repository databases and package downloads on
# the same preferred CachyOS mirror, then refresh and retry if a mirror is stale.

build_prioritize_mirror() {
    local base=$1 dir=${ARTEMEVOS_MIRROR_DIR:-/etc/pacman.d} list arch tmp
    for list in cachyos-mirrorlist cachyos-v3-mirrorlist cachyos-v4-mirrorlist; do
        [ -f "$dir/$list" ] || continue
        case "$list" in
            cachyos-v3-*) arch='$arch_v3' ;;
            cachyos-v4-*) arch='$arch_v4' ;;
            *) arch='$arch' ;;
        esac
        tmp=$(mktemp "$dir/.artemevos-mirror.XXXXXX") || return 1
        {
            printf '# Preferred mirror for the current artemevOS build transaction.\n'
            printf 'Server = %s/%s/$repo\n' "$base" "$arch"
            awk -v prefix="Server = $base/" 'index($0, prefix) != 1' "$dir/$list"
        } > "$tmp" || { rm -f "$tmp"; return 1; }
        chmod 644 "$tmp" && mv "$tmp" "$dir/$list" || { rm -f "$tmp"; return 1; }
    done
}

build_retry_repo() {
    local mirror status=1 attempt=0
    for mirror in https://mirror.cachyos.org/repo https://cdn77.cachyos.org/repo https://us.cachyos.org/repo; do
        attempt=$((attempt + 1))
        build_prioritize_mirror "$mirror" || return 1
        printf 'Repository attempt %s/3: %s\n' "$attempt" "$mirror" >&2
        if "$@"; then
            return 0
        else
            status=$?
        fi
        if [ "$attempt" -lt 3 ]; then
            echo 'Repository transaction failed; refreshing databases on another mirror.' >&2
            sleep "${ARTEMEVOS_RETRY_DELAY:-10}"
        fi
    done
    return "$status"
}
