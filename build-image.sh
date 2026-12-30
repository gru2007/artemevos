#! /bin/bash
# Build the artemevOS system image (a read-only btrfs subvolume, sent as a
# btrfs stream and packed as <name>.img.tar.xz) — the format frzr deploys.
#
# Runs as root inside the builder container (see Dockerfile / build-local.sh).
#   ./build-image.sh [build-id]

set -e
set -x

if [ $EUID -ne 0 ]; then
	echo "$(basename "$0") must be run as root"
	exit 1
fi

cd "$(dirname "$(realpath "$0")")"
OUTPUT_DIR=${OUTPUT_DIR:-$(pwd)/output}

source ./manifest
# shellcheck source=build-tools/pacman.sh
source ./build-tools/pacman.sh

if [ -z "${SYSTEM_NAME}" ] || [ -z "${VERSION}" ]; then
	echo "SYSTEM_NAME and VERSION must be set in manifest"
	exit 1
fi

DISPLAY_VERSION=${VERSION}
VERSION_NUMBER=${VERSION}
BUILD_ID=""
if [ -n "$1" ]; then
	DISPLAY_VERSION="${VERSION} (${1})"
	VERSION="${VERSION}_${1}"
	BUILD_ID="${1}"
fi
# frzr derives the deployment name from the file name up to the first '.'
if [[ "${VERSION}" == *.* ]]; then
	echo "VERSION/build id must not contain dots: ${VERSION}"
	exit 1
fi

IMAGE_NAME="${SYSTEM_NAME}-${VERSION}"
MOUNT_PATH=/tmp/${SYSTEM_NAME}-build
BUILD_PATH=${MOUNT_PATH}/subvolume
SNAP_PATH=${MOUNT_PATH}/${IMAGE_NAME}
BUILD_IMG=${OUTPUT_DIR}/${SYSTEM_NAME}-build.img

mkdir -p "${MOUNT_PATH}" "${OUTPUT_DIR}"

cleanup() {
	umount -R "${BUILD_PATH}" 2>/dev/null || true
	umount -l "${MOUNT_PATH}" 2>/dev/null || true
	rm -f "${BUILD_IMG}"
}
trap cleanup EXIT

# containers only see the loop nodes that existed when they started
for i in $(seq 0 255); do
	[ -e /dev/loop$i ] || mknod -m 0660 /dev/loop$i b 7 $i 2>/dev/null || true
done

truncate -s "${SIZE}" "${BUILD_IMG}"
mkfs.btrfs -f "${BUILD_IMG}"
mount -t btrfs -o loop,compress-force=zstd:15 "${BUILD_IMG}" "${MOUNT_PATH}"
btrfs subvolume create "${BUILD_PATH}"

# Bootstrap with our repositories, using the builder's (populated) keyring.
bootstrap() {
	# pacstrap uses -Sy, so discard only the temporary target's sync databases
	# before retrying against a different mirror. Keep verified cached packages.
	rm -f "${BUILD_PATH}"/var/lib/pacman/sync/*.db*
	pacstrap -c -C rootfs/etc/pacman.conf "${BUILD_PATH}" \
		base cachyos-keyring cachyos-mirrorlist cachyos-v3-mirrorlist
}
build_retry_repo bootstrap

# mirror lists from the builder
mkdir -p "${BUILD_PATH}/etc/pacman.d"
cp /etc/pacman.d/*mirrorlist "${BUILD_PATH}/etc/pacman.d/"

# overlay + build inputs
cp -R manifest rootfs/. "${BUILD_PATH}/"
install -Dm644 build-tools/pacman.sh "${BUILD_PATH}/artemevos-build-pacman.sh"
mkdir -p "${BUILD_PATH}/local_pkgs" "${BUILD_PATH}/aur_pkgs"
cp -v pkgs/*.pkg.tar* "${BUILD_PATH}/local_pkgs/" 2>/dev/null || true
cp -v aur-pkgs/*.pkg.tar* "${BUILD_PATH}/aur_pkgs/" 2>/dev/null || true

mount --bind "${BUILD_PATH}" "${BUILD_PATH}"
arch-chroot "${BUILD_PATH}" /bin/bash <<EOF
set -e
set -x

source /manifest
source /artemevos-build-pacman.sh

pacman-key --init
pacman-key --populate archlinux cachyos

# locales
for l in \${LOCALES}; do sed -i "/^#\${l}/s/^#//" /etc/locale.gen; done
locale-gen

sed -i '/CheckSpace/s/^/#/g' /etc/pacman.conf

# kernel first (initramfs is regenerated explicitly at the end)
build_retry_repo pacman --noconfirm -Syyu --needed --overwrite "*" "\${KERNEL_PACKAGE}" \${KERNEL_HEADERS-"\${KERNEL_PACKAGE}-headers"}

# pipewire-jack replaces jack2
pacman --noconfirm -Rdd jack2 2>/dev/null || true

build_retry_repo pacman --noconfirm -Syyu --needed --overwrite '*' --disable-download-timeout \${PACKAGES}

# local + AUR packages
shopt -s nullglob
local_pkgs=(/local_pkgs/*.pkg.tar*)
[ \${#local_pkgs[@]} -gt 0 ] && pacman --noconfirm -U --overwrite '*' "\${local_pkgs[@]}"
aur_pkgs=(/aur_pkgs/*.pkg.tar*)
[ \${#aur_pkgs[@]} -gt 0 ] && pacman --noconfirm -U --overwrite '*' "\${aur_pkgs[@]}"
shopt -u nullglob
command -v frzr-deploy >/dev/null || { echo "frzr was not installed — build pkgs/ first"; exit 1; }

yes | pacman -S iptables-nft || true
rm -rf /var/cache/pacman/pkg
rm -f /artemevos-build-pacman.sh

# re-apply our overlay on top of package files (session scripts etc.)
EOF

cp -R rootfs/. "${BUILD_PATH}/"

# documentation (also readable offline on the installed system)
mkdir -p "${BUILD_PATH}/usr/share/artemevos/docs"
cp docs/*.md "${BUILD_PATH}/usr/share/artemevos/docs/"

# mode picker font (see GREETER_THEME_* in manifest); wallpapers are built in the chroot below
theme_dir="${BUILD_PATH}/usr/share/artemevos/greeter/theme"
mkdir -p "${theme_dir}"
for f in ${GREETER_THEME_FILES}; do
	curl -fsSL --retry 3 -o "${theme_dir}/$(basename "$f")" "${GREETER_THEME_URL}/${f}" \
		|| echo "WARNING: could not download greeter theme file $f"
done

# x86Sim for the tvOS mode (pinned in manifest)
x86sim="${BUILD_PATH}/usr/lib/artemevos/tvos/x86sim.AppImage"
curl -fL --retry 3 --no-progress-meter -o "${x86sim}" "${X86SIM_URL}"
echo "${X86SIM_SHA256}  ${x86sim}" | sha256sum -c -
chmod 755 "${x86sim}"
# ... and what the real tvOS firmware needs besides it (tvos/guest.py)
guest="${BUILD_PATH}/usr/lib/artemevos/tvos/guest"
apk=$(mktemp)
curl -fL --retry 3 --no-progress-meter -o "${apk}" "${IDROID_URL}"
echo "${IDROID_SHA256}  ${apk}" | sha256sum -c -
python - "${apk}" "${guest}" <<'PY'
import os, sys, zipfile
apk, out = zipfile.ZipFile(sys.argv[1]), sys.argv[2]
for name, target in (("assets/daemons-tv/idroid-daemon", "idroid-daemon"),
                     ("assets/audio/iDroidAudio.driver/iDroidAudio", "iDroidAudio.driver/iDroidAudio"),
                     ("assets/audio/iDroidAudio.driver/Info.plist", "iDroidAudio.driver/Info.plist")):
    path = os.path.join(out, target)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(apk.read(name))
PY
rm -f "${apk}"
install -m755 tvos-ikernel/ikernel "${guest}/ikernel"

arch-chroot "${BUILD_PATH}" /bin/bash <<EOF
set -e
set -x
source /manifest

# --- users -----------------------------------------------------------------
groupadd -rf nopasswdlogin
groupadd -rf artemevos
systemd-sysusers
id greeter >/dev/null 2>&1 || useradd -r -M -d /var/lib/artemevos-greeter -s /usr/bin/nologin greeter
usermod -aG artemevos,video,input greeter
passwd --lock root

useradd -m -u 1000 -G wheel,nopasswdlogin,artemevos,docker,video,render -s /usr/bin/fish \${USERNAME}
echo "\${USERNAME}:\${USERNAME}" | chpasswd

# --- system identity ---------------------------------------------------------
echo "\${HOSTNAME_DEFAULT}" > /etc/hostname
ln -sf /usr/share/zoneinfo/\${TIMEZONE} /etc/localtime
echo "LANG=\${LANG_DEFAULT}" > /etc/locale.conf
echo "export EDITOR=/usr/bin/micro" >> /etc/bash.bashrc
sed -i "/^hosts:/ s/resolve/mdns_minimal [NOTFOUND=return] resolve/" /etc/nsswitch.conf

cat > /etc/fstab <<FSTAB
LABEL=frzr_root /var       btrfs     defaults,subvolid=256,rw,noatime,nofail                                                                                                                                0   0
LABEL=frzr_root /home      btrfs     defaults,subvolid=257,rw,noatime,nofail                                                                                                                                0   0
LABEL=frzr_root /frzr_root btrfs     defaults,subvolid=5,rw,noatime,x-initrd.mount                                                                                                                         0   2
overlay         /etc       overlay   defaults,x-systemd.requires-mounts-for=/frzr_root,x-systemd.requires-mounts-for=/sysroot/frzr_root,x-systemd.rw-only,lowerdir=/sysroot/etc,upperdir=/sysroot/frzr_root/etc,workdir=/sysroot/frzr_root/.etc,index=off,metacopy=off,comment=etcoverlay,x-initrd.mount    0   0
FSTAB

cat > /etc/lsb-release <<LSB
LSB_VERSION=1.4
DISTRIB_ID=\${SYSTEM_NAME}
DISTRIB_RELEASE="${VERSION_NUMBER}"
DISTRIB_DESCRIPTION=\${SYSTEM_DESC}
LSB

cat > /usr/lib/os-release <<OSR
NAME="\${SYSTEM_DESC}"
VERSION="${DISPLAY_VERSION}"
VERSION_ID="${VERSION_NUMBER}"
BUILD_ID="${BUILD_ID}"
PRETTY_NAME="\${SYSTEM_DESC} ${DISPLAY_VERSION}"
ID=\${SYSTEM_NAME}
ID_LIKE="cachyos arch"
ANSI_COLOR="38;2;137;180;250"
LOGO=artemevos
HOME_URL="\${WEBSITE}"
DOCUMENTATION_URL="\${DOCUMENTATION_URL}"
BUG_REPORT_URL="\${BUG_REPORT_URL}"
OSR
rm -f /etc/os-release
ln -s ../usr/lib/os-release /etc/os-release

# frzr update source used by the updater / Steam's update button
mkdir -p /usr/share/artemevos
echo "\${IMAGE_REPO}" > /usr/share/artemevos/image-repo
echo "\${DEFAULT_CHANNEL}" > /usr/share/artemevos/default-channel

# animated wallpapers of the mode picker (themes.ini): download, verify, re-encode to 1080p/30
python3 /usr/lib/artemevos/greeter/build-themes || echo "WARNING: no greeter themes were built"

# --- services ----------------------------------------------------------------
for s in \${SERVICES}; do
	systemctl enable "\$s" || echo "WARNING: could not enable \$s"
done
for s in \${USER_SERVICES}; do
	systemctl --global enable "\$s" || echo "WARNING: could not enable user unit \$s"
done
systemctl set-default graphical.target
# greetd is our display manager
systemctl disable sddm gdm 2>/dev/null || true
ln -sf /usr/lib/systemd/system/greetd.service /etc/systemd/system/display-manager.service

postinstallhook

# --- initramfs: generic (no autodetect), systemd based, built for this kernel --
KVER=\$(ls /usr/lib/modules | head -1)
mkinitcpio -k "\${KVER}" -c /etc/mkinitcpio.conf -g /boot/initramfs-linux.img
cp "/usr/lib/modules/\${KVER}/vmlinuz" /boot/vmlinuz-linux
# The EAC kernel and the systemd-boot frzr puts on the ESP must carry exactly one signature,
# CachyOS's (Easy Anti-Cheat refuses anything else). Stop the build if that is not so.
if [ -f /usr/share/cachyos-eac/cachyos-eac-ca.crt ]; then
	for f in /boot/vmlinuz-linux /usr/lib/systemd/boot/efi/systemd-bootx64.efi.signed; do
		sbverify --cert /usr/share/cachyos-eac/cachyos-eac-ca.crt "\$f" \
			|| { echo "ERROR: \$f is not signed by the CachyOS EAC CA"; exit 1; }
		n=\$(sbverify --list "\$f" | grep -c '^signature')
		[ "\$n" = 1 ] || { echo "ERROR: \$f has \$n signatures, EAC needs exactly one"; exit 1; }
	done
fi
rm -f /boot/vmlinuz-\${KERNEL_PACKAGE} /boot/initramfs-\${KERNEL_PACKAGE}*.img
# keep kernel hooks from rebuilding into the read-only root later
rm -f /etc/mkinitcpio.d/\${KERNEL_PACKAGE}.preset

# record packages, keep pacman db for frzr-unlock
for package in \${EXCLUDED_PACKAGES}; do
	if pacman -Q "\$package" >/dev/null 2>&1; then
		echo "ERROR: excluded package \$package was pulled into the system image"
		exit 1
	fi
done
pacman -Dk
pacman -Q > /manifest
mkdir -p /usr/var/lib/pacman
cp -r /var/lib/pacman/local /usr/var/lib/pacman/

rm -rf /local_pkgs /aur_pkgs /home /var
rm -rf \${FILES_TO_DELETE}
mkdir -p /home /var /frzr_root /efi
EOF

umount "${BUILD_PATH}"

btrfs filesystem defragment -r "${BUILD_PATH}" || true

echo "${IMAGE_NAME}" > "${BUILD_PATH}/build_info"
echo "" >> "${BUILD_PATH}/build_info"
cat "${BUILD_PATH}/manifest" >> "${BUILD_PATH}/build_info"
rm "${BUILD_PATH}/manifest"

btrfs subvolume snapshot -r "${BUILD_PATH}" "${SNAP_PATH}"
btrfs send -f "${OUTPUT_DIR}/${IMAGE_NAME}.img" "${SNAP_PATH}"
cp "${BUILD_PATH}/build_info" "${OUTPUT_DIR}/build_info.txt"

cd "${OUTPUT_DIR}"
IMG_FILENAME="${IMAGE_NAME}.img.tar.xz"
if [ -z "${NO_COMPRESS}" ]; then
	tar -c -I"xz -6 -T0" -f "${IMG_FILENAME}" "${IMAGE_NAME}.img"
	rm "${IMAGE_NAME}.img"
	sha256sum "${IMG_FILENAME}" > sha256sum.txt
	cat sha256sum.txt
else
	IMG_FILENAME="${IMAGE_NAME}.img"
fi

if [ -n "${GITHUB_OUTPUT}" ] && [ -f "${GITHUB_OUTPUT}" ]; then
	echo "version=${VERSION}" >> "${GITHUB_OUTPUT}"
	echo "display_version=${DISPLAY_VERSION}" >> "${GITHUB_OUTPUT}"
	echo "display_name=${SYSTEM_DESC}" >> "${GITHUB_OUTPUT}"
	echo "image_filename=${IMG_FILENAME}" >> "${GITHUB_OUTPUT}"
fi
echo "Built ${OUTPUT_DIR}/${IMG_FILENAME}"
