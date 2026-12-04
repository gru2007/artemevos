#! /bin/bash
# artemevOS installer (runs on tty1 of the live ISO).
#
# 1. network   2. disk   3. password / SSH keys   4. frzr bootstrap + deploy
#
# Non-interactive use (tests):  ARTEMEVOS_AUTO=1 ARTEMEVOS_DISK=/dev/vda \
#   ARTEMEVOS_PASSWORD=... ./install.sh

set -o pipefail

source /etc/artemevos-installer.conf   # IMAGE_REPO, DEFAULT_CHANNEL, USERNAME, OS_NAME
MOUNT_PATH=/tmp/frzr_root
MIN_DISK_SIZE_GB=60
BUNDLED_IMAGE=$(ls /opt/artemevos/image/*.img.tar.xz 2>/dev/null | head -1)
AUTO=${ARTEMEVOS_AUTO:-}
# automated install for tests: boot the ISO with  artemevos.auto=/dev/vda
for arg in $(cat /proc/cmdline); do
	case "$arg" in
		artemevos.auto=*) AUTO=1; ARTEMEVOS_DISK=${arg#*=}; CMDLINE_AUTO=1 ;;
	esac
done
if [ -n "${CMDLINE_AUTO:-}" ]; then
	# test mode: log to the serial console, use bundled test keys, power off when done
	exec > >(tee -a /var/log/artemevos-install.log /dev/ttyS0) 2>&1
	[ -f /root/authorized_keys ] && ARTEMEVOS_SSH_KEYS=$(cat /root/authorized_keys)
	trap 'sync; sleep 2; poweroff' EXIT
fi

export NEWT_COLORS='root=,black window=white,black border=cyan,black title=cyan,black button=black,cyan actbutton=black,cyan compactbutton=white,black listbox=white,black actlistbox=black,cyan actsellistbox=black,cyan entry=white,black'

msg()   { [ -n "$AUTO" ] && { echo "$1"; return 0; }; whiptail --title "$OS_NAME" --msgbox "$1" 14 72; }
ask()   { [ -n "$AUTO" ] && return 0; whiptail --title "$OS_NAME" --yesno "$1" 16 76 "${@:2}"; }

cancel_install() {
	if [ -z "$AUTO" ] && whiptail --title "$OS_NAME" --yesno --yes-button "Выключить" --no-button "Консоль" \
		"Установка прервана. Что сделать?" 10 60; then
		poweroff
	fi
	exit 1
}

# ---------------------------------------------------------------- disks ----
get_boot_disk() {
	# the USB stick we booted from — never offer it as a target
	local src
	src=$(findmnt -no SOURCE /run/archiso/bootmnt 2>/dev/null)
	[ -n "$src" ] && lsblk -no PKNAME "$src" 2>/dev/null | head -1
}

disk_desc() {
	local d=$1 size model tran
	size=$(lsblk -dno SIZE "/dev/$d" | xargs)
	model=$(lsblk -dno MODEL "/dev/$d" | xargs)
	tran=$(lsblk -dno TRAN "/dev/$d" | xargs)
	case "$tran" in
		nvme|sata|ata) tran="внутренний" ;;
		usb) tran="USB" ;;
		"") tran="диск" ;;
	esac
	local parts
	parts=$(lsblk -lno FSTYPE,LABEL "/dev/$d" | awk 'NF' | tr -s ' ' | paste -sd ',' - | cut -c1-40)
	echo "[$tran] ${model:-без названия} ($size)${parts:+  — $parts}"
}

select_disk() {
	if [ -n "$AUTO" ]; then
		DISK=${ARTEMEVOS_DISK:?ARTEMEVOS_DISK is required with ARTEMEVOS_AUTO}
		return
	fi
	local boot list=() d
	boot=$(get_boot_disk)
	for d in $(lsblk -dno NAME,TYPE | awk '$2=="disk"{print $1}' | grep -v -e '^zram' -e '^loop' -e '^sr'); do
		[ "$d" = "$boot" ] && continue
		list+=("/dev/$d" "$(disk_desc "$d")")
	done
	if [ ${#list[@]} -eq 0 ]; then
		msg "Не найдено ни одного диска для установки."
		cancel_install
	fi
	DISK=$(whiptail --title "$OS_NAME" --menu "Выберите диск для установки $OS_NAME.\nВСЕ ДАННЫЕ НА НЁМ БУДУТ УДАЛЕНЫ." 20 90 8 "${list[@]}" 3>&1 1>&2 2>&3) || cancel_install
}

# -------------------------------------------------------------- network ----
ensure_network() {
	[ -n "$BUNDLED_IMAGE" ] && return 0   # offline install possible
	local i
	for i in $(seq 10); do
		curl -fsS --max-time 5 https://ghcr.io >/dev/null 2>&1 && return 0
		sleep 1
	done
	while ! curl -fsS --max-time 5 https://ghcr.io >/dev/null 2>&1; do
		[ -n "$AUTO" ] && { echo "no network"; exit 1; }
		ask "Нет подключения к интернету.\n\nНастройте сеть (Wi-Fi) и выберите «Quit», чтобы продолжить." \
			--yes-button "Настроить" --no-button "Отмена" || cancel_install
		nmtui-connect
	done
}

# ------------------------------------------------------------ bootstrap ----
part_of() { lsblk -lnpo NAME,TYPE "$1" | awk '$2=="part"{print $1}' | sed -n "${2}p"; }

bootstrap_disk() {
	local disk=$1 user=$2
	wipefs -af "$disk"
	parted --script "$disk" \
		mklabel gpt \
		mkpart frzr_efi fat32 1MiB 1025MiB \
		set 1 esp on \
		mkpart frzr_root btrfs 1025MiB 100%
	partprobe "$disk"; udevadm settle; sleep 1
	PART_EFI=$(part_of "$disk" 1)
	PART_ROOT=$(part_of "$disk" 2)
	[ -b "$PART_EFI" ] && [ -b "$PART_ROOT" ] || { echo "partitions not found on $disk"; return 1; }

	mkfs.btrfs -f -L frzr_root "$PART_ROOT"
	mkdir -p "$MOUNT_PATH"
	mount -t btrfs -o compress=zstd:1,noatime "$PART_ROOT" "$MOUNT_PATH"

	# fstab in the image relies on these ids: var=256, home=257
	btrfs subvolume create "$MOUNT_PATH/var"
	btrfs subvolume create "$MOUNT_PATH/home"
	btrfs property set "$MOUNT_PATH/var" compression zstd
	btrfs property set "$MOUNT_PATH/home" compression zstd
	mkdir -p "$MOUNT_PATH/home/$user" "$MOUNT_PATH/deployments" "$MOUNT_PATH/etc" "$MOUNT_PATH/.etc" "$MOUNT_PATH/boot"
	chown 1000:1000 "$MOUNT_PATH/home/$user"
	chmod 700 "$MOUNT_PATH/home/$user"

	mkfs.vfat -F 32 "$PART_EFI"
	dosfslabel "$PART_EFI" frzr_efi
	mount -t vfat "$PART_EFI" "$MOUNT_PATH/boot"
	bootctl --esp-path="$MOUNT_PATH/boot" install
}

# ---------------------------------------------------------- user config ----
ask_password() {
	if [ -n "$AUTO" ]; then
		PASSWORD=${ARTEMEVOS_PASSWORD:-$USERNAME}
		return
	fi
	local p1 p2
	while true; do
		p1=$(whiptail --title "$OS_NAME" --passwordbox "Пароль пользователя «$USERNAME».\n\nОн нужен для sudo. Экран выбора режима пароль не спрашивает." 12 70 3>&1 1>&2 2>&3) || cancel_install
		p2=$(whiptail --title "$OS_NAME" --passwordbox "Повторите пароль:" 9 70 3>&1 1>&2 2>&3) || cancel_install
		if [ -z "$p1" ]; then msg "Пароль не может быть пустым."; continue; fi
		[ "$p1" = "$p2" ] && break
		msg "Пароли не совпадают."
	done
	PASSWORD=$p1
}

ask_ssh_keys() {
	SSH_KEYS=""
	if [ -n "$AUTO" ]; then
		SSH_KEYS=${ARTEMEVOS_SSH_KEYS:-}
		return
	fi
	local gh
	gh=$(whiptail --title "$OS_NAME" --inputbox "SSH-доступ только по ключам.\n\nВведите логин GitHub — его публичные ключи (github.com/<логин>.keys) будут добавлены в authorized_keys. Оставьте пустым, чтобы пропустить." 14 76 3>&1 1>&2 2>&3) || return 0
	[ -z "$gh" ] && return 0
	SSH_KEYS=$(curl -fsSL --max-time 15 "https://github.com/${gh}.keys" || true)
	if [ -z "$SSH_KEYS" ]; then
		msg "Не удалось получить ключи для «$gh». SSH-ключи можно добавить позже в ~/.ssh/authorized_keys."
	fi
}

# Write into the persistent /etc overlay (upper dir) of the installed system.
configure_system() {
	local deployment etc_upper=$MOUNT_PATH/etc merged=/tmp/etc-merged
	deployment=$(ls -1d "$MOUNT_PATH"/deployments/* | head -1)
	mkdir -p "$merged"
	mount -t overlay overlay -o "lowerdir=$deployment/etc,upperdir=$etc_upper,workdir=$MOUNT_PATH/.etc" "$merged"

	# password
	local hash
	hash=$(printf '%s' "$PASSWORD" | openssl passwd -6 -stdin)
	sed -i "s|^${USERNAME}:[^:]*:|${USERNAME}:${hash}:|" "$merged/shadow"

	# network connections configured in the live session
	if [ -d /etc/NetworkManager/system-connections ] && [ -n "$(ls -A /etc/NetworkManager/system-connections 2>/dev/null)" ]; then
		mkdir -p -m 700 "$merged/NetworkManager/system-connections"
		cp /etc/NetworkManager/system-connections/* "$merged/NetworkManager/system-connections/"
	fi
	umount "$merged"

	# SSH keys → /home/<user>/.ssh
	if [ -n "$SSH_KEYS" ]; then
		local ssh=$MOUNT_PATH/home/$USERNAME/.ssh
		mkdir -p "$ssh"
		printf '%s\n' "$SSH_KEYS" >> "$ssh/authorized_keys"
		chmod 700 "$ssh"; chmod 600 "$ssh/authorized_keys"
		chown -R 1000:1000 "$ssh"
	fi
}

# ----------------------------------------------------------------- main ----
if [ $EUID -ne 0 ]; then
	echo "$(basename "$0") must be run as root"
	exit 1
fi
dmesg --console-level 1
timedatectl set-ntp true 2>/dev/null || true

if [ -z "$AUTO" ]; then
	src="ghcr.io/${IMAGE_REPO}:${DEFAULT_CHANNEL}"
	[ -n "$BUNDLED_IMAGE" ] && src="образ на флешке: $(basename "$BUNDLED_IMAGE")"
	ask "Добро пожаловать в установщик $OS_NAME!\n\nБудет установлена неизменяемая система (frzr): Steam/Gamescope, GNOME и Android TV (Waydroid).\n\nИсточник: $src\nПользователь: $USERNAME" \
		--yes-button "Продолжить" --no-button "Отмена" || cancel_install
fi

ensure_network
select_disk

size_gb=$(( $(lsblk -bdno SIZE "$DISK") / 1024 / 1024 / 1024 ))
if [ "$size_gb" -lt "$MIN_DISK_SIZE_GB" ]; then
	msg "Диск $DISK слишком мал (${size_gb} ГБ). Нужно минимум ${MIN_DISK_SIZE_GB} ГБ."
	cancel_install
fi

if [ -z "$AUTO" ]; then
	whiptail --title "ВНИМАНИЕ" --defaultno --yesno --yes-button "Стереть и установить" --no-button "Отмена" \
		"ВСЕ ДАННЫЕ на диске будут безвозвратно удалены:\n\n  $DISK  $(disk_desc "${DISK#/dev/}")\n\nПродолжить?" 14 90 || cancel_install
fi

ask_password
ask_ssh_keys

[ -z "$AUTO" ] && whiptail --title "$OS_NAME" --infobox "Разметка диска $DISK…" 7 60
if ! bootstrap_disk "$DISK" "$USERNAME" >/tmp/bootstrap.log 2>&1; then
	msg "Не удалось разметить диск. Подробности: /tmp/bootstrap.log"
	cancel_install
fi

export SHOW_UI=1
[ -n "$AUTO" ] && unset SHOW_UI
if [ -n "$BUNDLED_IMAGE" ]; then
	frzr-deploy "$BUNDLED_IMAGE"
else
	frzr-deploy "${IMAGE_REPO}:${DEFAULT_CHANNEL}"
fi
RESULT=$?
# updates always come from the registry, even after an offline install
echo "${IMAGE_REPO}:${DEFAULT_CHANNEL}" > "$MOUNT_PATH/source"

if [ $RESULT -eq 0 ]; then
	configure_system || RESULT=$?
fi

sync
if [ $RESULT -eq 0 ]; then
	MSG="Установка завершена!\n\nПосле перезагрузки появится экран выбора режима. Bluetooth-геймпад можно подключить прямо на нём — просто переведите его в режим сопряжения."
else
	MSG="Ошибка установки (код $RESULT)."
fi
if [ -n "$AUTO" ]; then
	echo "INSTALL RESULT: $RESULT"
	exit $RESULT
fi
if whiptail --title "$OS_NAME" --yesno --yes-button "Перезагрузить" --no-button "Консоль" "$MSG" 14 72; then
	umount -R "$MOUNT_PATH" 2>/dev/null
	reboot
fi
exit $RESULT
