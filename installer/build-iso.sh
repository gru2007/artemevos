#!/bin/bash
# Build the artemevOS installer ISO (archiso, based on the releng profile).
#   ./installer/build-iso.sh [path/to/artemevos-X.img.tar.xz]
# Passing an image bundles it on the ISO for an offline install (used by tests).
# Runs as root inside the builder container; local packages (frzr, oras-bin) must be built in pkgs/.
set -euo pipefail

if [ $EUID -ne 0 ]; then echo "must run as root"; exit 1; fi
here="$(cd "$(dirname "$(realpath "$0")")" && pwd)"
top="$(dirname "$here")"
source "$top/manifest"
OUTPUT_DIR=${OUTPUT_DIR:-$top/output}
BUNDLE=${1:-}
work=$(mktemp -d /tmp/artemevos-iso.XXXX)
profile=$work/profile
trap 'rm -rf "$work"' EXIT

cp -r /usr/share/archiso/configs/releng "$profile"
cp -r "$here/airootfs/." "$profile/airootfs/"
grep -v '^#' "$here/packages.x86_64" >> "$profile/packages.x86_64"
# releng uses systemd-networkd + iwd; we use NetworkManager (nmtui)
rm -f "$profile/airootfs/etc/systemd/system/multi-user.target.wants/systemd-networkd.service"

# local repository with frzr / oras-bin
repo=$work/repo
mkdir -p "$repo"
cp "$top"/pkgs/*.pkg.tar.zst "$repo/"
repo-add "$repo/artemevos.db.tar.gz" "$repo"/*.pkg.tar.zst
cat >> "$profile/pacman.conf" <<CONF

[artemevos]
SigLevel = Optional TrustAll
Server = file://$repo
CONF

cat > "$profile/airootfs/etc/artemevos-installer.conf" <<CONF
OS_NAME="${SYSTEM_DESC}"
IMAGE_REPO="${IMAGE_REPO}"
DEFAULT_CHANNEL="${DEFAULT_CHANNEL}"
USERNAME="${USERNAME}"
CONF

# test builds only: tests/authorized_keys is used by the automated QEMU install
if [ -f "$top/tests/authorized_keys" ]; then
	install -Dm600 "$top/tests/authorized_keys" "$profile/airootfs/root/authorized_keys"
fi

if [ -n "$BUNDLE" ]; then
	mkdir -p "$profile/airootfs/opt/artemevos/image"
	cp "$BUNDLE" "$profile/airootfs/opt/artemevos/image/"
fi

# branding, UEFI-only, don't copy a multi-GB squashfs to RAM
sed -i \
	-e "s/^iso_name=.*/iso_name=\"${SYSTEM_NAME}\"/" \
	-e "s/^iso_label=.*/iso_label=\"ARTEMEVOS\"/" \
	-e "s/^iso_publisher=.*/iso_publisher=\"${SYSTEM_DESC}\"/" \
	-e "s/^iso_application=.*/iso_application=\"${SYSTEM_DESC} Installer\"/" \
	"$profile/profiledef.sh"
cat >> "$profile/profiledef.sh" <<'CONF'
bootmodes=('uefi.systemd-boot')
file_permissions+=(["/root/install.sh"]="0:0:755")
CONF
bash -n "$profile/profiledef.sh"
for f in "$profile"/efiboot/loader/entries/*.conf; do
	sed -i -e 's/^title.*Arch Linux.*/title   artemevOS Installer/' \
	       -e '/^options/ s/$/ copytoram=n/' "$f"
done
sed -i 's/^timeout.*/timeout 3/' "$profile/efiboot/loader/loader.conf"

mkdir -p "$OUTPUT_DIR"
mkarchiso -v -w "$work/work" -o "$OUTPUT_DIR" "$profile"
iso=$(ls -t "$OUTPUT_DIR"/${SYSTEM_NAME}-*.iso | head -1)
( cd "$OUTPUT_DIR" && sha256sum "$(basename "$iso")" > "$(basename "$iso").sha256" )
if [ -n "${GITHUB_OUTPUT:-}" ] && [ -f "${GITHUB_OUTPUT}" ]; then
	echo "iso_file=$(basename "$iso")" >> "$GITHUB_OUTPUT"
fi
echo "Built $iso"
