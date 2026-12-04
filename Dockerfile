# artemevOS builder container: CachyOS (x86-64-v3) userspace with arch-install-scripts.
FROM docker.io/cachyos/cachyos-v3:latest

COPY rootfs/etc/pacman.conf /etc/pacman.conf
RUN sed -i '/CheckSpace/s/^/#/g; /^\[options\]/a DisableSandboxNetwork' /etc/pacman.conf && \
    pacman-key --init && pacman-key --populate && \
    pacman --noconfirm -Syyu && \
    pacman --noconfirm -S --needed \
        arch-install-scripts btrfs-progs base-devel git sudo wget xz zstd \
        archiso grub dosfstools mtools libisoburn squashfs-tools erofs-utils \
        python jq meson npm && \
    echo "%wheel ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/wheel && \
    useradd build -G wheel -m && \
    sed -i '/BUILDENV/s/ check/ !check/g; /OPTIONS/s/ debug/ !debug/g' /etc/makepkg.conf && \
    rm -rf /var/cache/pacman/pkg/*

ENV BUILD_USER="build"
ENV OUTPUT_DIR="/output"
WORKDIR /workdir
