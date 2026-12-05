# artemevOS builder container: CachyOS (x86-64-v3) userspace with arch-install-scripts.
FROM docker.io/cachyos/cachyos-v3:latest

SHELL ["/bin/bash", "-e", "-o", "pipefail", "-c"]
COPY build-tools/ /usr/local/lib/artemevos-build/
COPY rootfs/etc/pacman.conf /etc/pacman.conf
RUN sed -i '/CheckSpace/s/^/#/g; /^\[options\]/a DisableSandboxNetwork' /etc/pacman.conf && \
    pacman-key --init && pacman-key --populate && \
    source /usr/local/lib/artemevos-build/pacman.sh && \
    build_retry_repo pacman --noconfirm -Syyu --needed \
        arch-install-scripts btrfs-progs base-devel git sudo wget xz zstd \
        python jq meson npm && \
    echo "%wheel ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/wheel && \
    useradd build -G wheel -m && \
    sed -i '/BUILDENV/s/ check/ !check/g; /OPTIONS/s/ debug/ !debug/g' /etc/makepkg.conf && \
    rm -rf /var/cache/pacman/pkg/*

ENV BUILD_USER="build"
ENV OUTPUT_DIR="/output"
WORKDIR /workdir
