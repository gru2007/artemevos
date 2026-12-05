#!/bin/bash
# End-to-end test: automated install from the ISO into a QEMU VM, then boot it.
#   tests/qemu-install-test.sh <artemevos.iso> [workdir]
# Needs: qemu, KVM, edk2-ovmf, bsdtar. For SSH checks build the ISO with tests/authorized_keys.
# PHASE=install|boot|all (default all). PHASE=boot runs the installed VM in the foreground.
# EAC=1: a machine like the ones Easy Anti-Cheat wants — Secure Boot capable OVMF (starts in
# Setup Mode, no keys), a TPM 2.0 (swtpm) and an Intel IOMMU. Needs swtpm.
set -euo pipefail
ISO=$(realpath "$1")
W=${2:-$(mktemp -d /tmp/artemevos-vm.XXXX)}
mkdir -p "$W"
first() { for f in "$@"; do [ -e "$f" ] && { echo "$f"; return; }; done; }
OVMF_CODE=$(first /usr/share/edk2/x64/OVMF_CODE.4m.fd /usr/share/edk2-ovmf/x64/OVMF_CODE.4m.fd /usr/share/edk2-ovmf/x64/OVMF_CODE.fd)
OVMF_VARS=$(first /usr/share/edk2/x64/OVMF_VARS.4m.fd /usr/share/edk2-ovmf/x64/OVMF_VARS.4m.fd /usr/share/edk2-ovmf/x64/OVMF_VARS.fd)
[ -n "$OVMF_CODE" ] || { echo "OVMF not found (install edk2-ovmf)"; exit 1; }

machine=(-machine q35)
eac=()
if [ "${EAC:-0}" = 1 ]; then
	OVMF_CODE=$(first /usr/share/edk2/x64/OVMF_CODE.secboot.4m.fd /usr/share/edk2-ovmf/x64/OVMF_CODE.secboot.4m.fd)
	[ -n "$OVMF_CODE" ] || { echo "Secure Boot OVMF not found"; exit 1; }
	machine=(-machine q35,smm=on,kernel-irqchip=split -global driver=cfi.pflash01,property=secure,value=on)
	mkdir -p "$W/tpm"
	if ! [ -S "$W/swtpm.sock" ] || ! pgrep -f "swtpm.*$W/swtpm.sock" >/dev/null; then
		rm -f "$W/swtpm.sock"
		swtpm socket --tpm2 --tpmstate dir="$W/tpm" --ctrl type=unixio,path="$W/swtpm.sock" --daemon
		sleep 1
	fi
	eac=(-chardev socket,id=chrtpm,path="$W/swtpm.sock" -tpmdev emulator,id=tpm0,chardev=chrtpm
		-device tpm-tis,tpmdev=tpm0 -device intel-iommu,intremap=on,caching-mode=on)
fi

common=(-enable-kvm -cpu host -smp 4 -m 6G "${machine[@]}" "${eac[@]}"
	-drive if=pflash,format=raw,readonly=on,file="$OVMF_CODE"
	-drive if=pflash,format=raw,file="$W/vars.fd"
	-drive file="$W/disk.qcow2",if=virtio,format=qcow2
	-nic user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:2222-:22)

PHASE=${PHASE:-all}
if [ "$PHASE" != boot ]; then
cp "$OVMF_VARS" "$W/vars.fd"
rm -f "$W/disk.qcow2"
qemu-img create -q -f qcow2 "$W/disk.qcow2" 80G
bsdtar -xf "$ISO" -C "$W" arch/boot/x86_64/vmlinuz-linux arch/boot/x86_64/initramfs-linux.img

echo "== install (log: $W/install.log)"
timeout 3600 qemu-system-x86_64 "${common[@]}" \
	-cdrom "$ISO" \
	-kernel "$W/arch/boot/x86_64/vmlinuz-linux" -initrd "$W/arch/boot/x86_64/initramfs-linux.img" \
	-append "archisobasedir=arch archisolabel=ARTEMEVOS copytoram=n console=ttyS0 artemevos.auto=/dev/vda" \
	-display none -serial file:"$W/install.log" -no-reboot
grep -a "INSTALL RESULT: 0" "$W/install.log" || { echo "install failed"; tail -40 "$W/install.log"; exit 1; }
fi
[ "$PHASE" = install ] && exit 0

echo "== boot installed system"
boot=(qemu-system-x86_64 "${common[@]}" -device virtio-vga,xres=1920,yres=1080 \
	-display none -qmp unix:"$W/qmp.sock",server,nowait -serial file:"$W/boot.log")
if [ "$PHASE" = boot ]; then exec "${boot[@]}"; fi
"${boot[@]}" &
QPID=$!
echo $QPID > "$W/qemu.pid"
echo "VM pid $QPID — ssh -p 2222 <user>@127.0.0.1 ; screenshot: tests/qemu-screenshot.sh $W"
