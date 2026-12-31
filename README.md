# artemevOS

**English** · [Русский](README.ru.md)

An immutable gaming OS based on **CachyOS** and built the
[ChimeraOS](https://github.com/ChimeraOS/chimeraos) way: the root is a read-only btrfs subvolume,
and updates are atomic images pulled from `ghcr.io` by [frzr](https://github.com/ChimeraOS/frzr).

Pick one of four modes on the start screen with a gamepad — **no password**:

| Mode | What runs |
|---|---|
| 🎮 Game mode | Steam Big Picture in Gamescope (CachyOS's SteamOS session) |
| 🖥 Desktop | GNOME (Wayland) |
| 📺 Android TV | Waydroid with an Android TV 16 image, fullscreen |
| 🍏 tvOS | real Apple TV firmware (experimental) through [x86Sim](https://github.com/x86sim/x86sim), gamepad as the remote, native AirPlay, .ipa installs from a phone |

## Screenshots

![Mode picker](docs/screenshots/picker.jpg)

From 15 December to 14 January the picker is in a New Year mood by itself, with a countdown:

![New Year themes](docs/screenshots/newyear.webp)

| tvOS: Apple's own firmware | Desktop (GNOME) |
|---|---|
| ![tvOS home screen](docs/screenshots/tvos.jpg) | ![GNOME](docs/screenshots/gnome.jpg) |

| Gamepad connected, "Windows" button | A simpler look: `layout = cards` in `/etc/artemevos/greeter.conf` |
|---|---|
| ![Mode picker with a gamepad](docs/screenshots/picker-gamepad.jpg) | ![Cards layout](docs/screenshots/picker-cards.jpg) |

<details>
<summary>All 18 themes</summary>

![All themes](docs/screenshots/themes.jpg)

</details>

## Features

- **Fortnite with Easy Anti-Cheat Linux v2** (since version 2). The kernel is
  `linux-cachyos-eac`: it and every module are signed by CachyOS, and so is systemd-boot.
  Lockdown, BPF LSM, IOMMU, signed-modules-only and no kexec are always on. The
  **"Fortnite setup"** app checks every EAC requirement, writes the Secure Boot keys (yours,
  Microsoft's so Windows keeps booting, and the CachyOS EAC CA) and installs the official Epic
  Games Launcher with a Steam shortcut for game mode. → [docs/fortnite.md](docs/fortnite.md) (RU)
- **Real tvOS** (experimental, since version 4). Apple's retail Apple TV firmware runs through x86Sim;
  it is downloaded from Apple the first time you open the mode. The gamepad is the remote, a phone on
  the home network can be one too and installs decrypted `.ipa` apps, and AirPlay is tvOS's own
  receiver. Signing in with an Apple Account does not work: it needs a real device.
  → [docs/tvos.md](docs/tvos.md) (RU)
- **Mode picker** (greetd + a custom pygame greeter) with 18 animated themes: anime and pixel art,
  each with its own colours, LB / RB switch them. Eight of them are for the New Year and come by
  themselves for the holidays. Works with a gamepad, keyboard or mouse and remembers the last mode.
  Reboot, power off and **"Windows"** buttons — the last one reboots straight into another OS via
  EFI `BootNext`, skipping the boot menu.
- **Bluetooth gamepads on the login screen.** While the picker is open, `artemevos-btpair`
  pairs, trusts and connects **gamepads only** (Xbox, DualShock/DualSense, Switch Pro, 8BitDo…).
  Just put the pad into pairing mode.
- **SteamOS-style mode switching.** "Switch to Desktop" in Steam brings back the mode picker; the
  "Game mode" icon in GNOME goes back to Steam. In Android TV hold **Select + Start** for 2 s to leave.
  Gamepads are re-announced to Android automatically (`ds4fix`).
- **From SteamOS:** `jupiter-hw-support`, `steamos-manager`, `steam-jupiter-stable`.
  **OS updates from inside Steam** (Settings → System) go through frzr, including the
  stable/testing channel switch.
- **CachyOS:** `linux-cachyos-eac` kernel (x86-64-v3, BORE), `cachyos-settings`, ananicy-cpp,
  GameMode, MangoHud, lsfg-vk, **LACT** for GPU overclocking and undervolting.
- **One-step rollback:** the previous version stays in the boot menu (hold Space while booting).
- **Live testing:** `artemevos-unlock` makes the root writable; `pacman` and `yay` work until
  the next update brings back a clean image.
- **Hardened:** kernel lockdown (integrity), signed kernel modules only, IOMMU DMA
  protection, no boot-menu editing, sysctl hardening (hidden kernel pointers and dmesg,
  root-only eBPF, limited SysRq, no ICMP redirects).
- **SSH** with password or key; `ufw` blocks incoming traffic except SSH, mDNS, Steam Remote
  Play and KDE Connect.
- `/home`, `/var` and your `/etc` changes survive updates.
- Also included: Decky Loader, cloudflared, mihomo / Koala Clash, playit, Hanabi (GNOME live
  wallpaper), SteamTinkerLaunch, AntiMicroX, Docker, distrobox, Flatpak/Flathub.

## Documentation

The full docs are in Russian: [docs/](docs/README.md) — installation, modes and gamepads,
updates and rollback, apps, GPU (LACT), network and services, troubleshooting, building.
On an installed system they are in `/usr/share/artemevos/docs`.

## Installation

1. Download the ISO from [install-media Releases](https://github.com/gru2007/install-media/releases/latest) and write it to a USB stick
   (`sudo dd if=artemevos-*.iso of=/dev/sdX bs=4M status=progress`, Ventoy or Fedora Media Writer).
2. Boot it in **UEFI** mode (Secure Boot off; turn it on afterwards with the Fortnite setup app).
3. The installer asks for network, target disk (**it will be wiped**), a password (for `sudo`
   and SSH) and, optionally, a GitHub login to import SSH keys from.
4. After the reboot you land on the mode picker.

Requirements: UEFI, an x86-64-v3 CPU (Intel Haswell / AMD Zen or newer), a 60 GB+ disk.
For Fortnite also TPM 2.0, Secure Boot and an IOMMU (VT-d / AMD-Vi); AMD GPU or an NVIDIA
GPU with CachyOS's signed EAC driver (not in the image yet).

## Everyday use

| Task | How |
|---|---|
| Update the system | Steam → Settings → System, or `sudo artemevos-update` |
| Automatic updates | `frzr-autoupdate.timer` daily; the new version starts on next boot |
| Roll back | hold Space while booting → "… (previous)" |
| Fortnite / EAC readiness | "Fortnite setup" app, or `sudo artemevos-eac status` |
| Install an app | GNOME Software / `flatpak install`; long-lived dev tools and AUR → `distrobox` |
| Try a package live | `artemevos-unlock`, then `sudo pacman -S` / `yay -S` (until the next update) |
| Mode picker from GNOME | "Mode picker" icon or `artemevos-session menu` |
| Configure the picker | `/etc/artemevos/greeter.conf` (`newyear = off` for no holiday themes) |
| Manage tvOS and its apps | the web panel (QR code in the tvOS menu) or `artemevos-tvos` |
| Pad not seen in Android | `ds4fix` |

## Building

### GitHub Actions

A push to `main` runs `.github/workflows/build.yml`: tests, packages and the system image.
The image is pushed to `ghcr.io/<owner>/<repo>:<version>` and tagged `stable` (the `testing`
branch → `testing`). The installer has its own builds and releases:
**[gru2007/install-media](https://github.com/gru2007/install-media)** ·
**[Download ISO](https://github.com/gru2007/install-media/releases/latest)**.

**Once, after the first build:** GitHub → Packages → `artemevos` → Package settings →
Change visibility → **Public**. Otherwise frzr can't download updates without logging in.

### Locally (Linux + Docker/Podman, x86-64-v3 CPU)

```bash
IMAGE_REPO=<owner>/<repo> ./build-local.sh          # packages + OS image → ./output
git clone https://github.com/gru2007/install-media.git ../install-media
./build-local.sh iso output/artemevos-*.img.tar.xz  # offline ISO via the adjacent install-media checkout
python3 tests/test_greeter.py && python3 tests/test_btpair.py
../install-media/tests/qemu-install-test.sh output/artemevos-*.iso     # install + boot in QEMU (KVM + OVMF)
```

## Repository layout

```
manifest          version, packages, AUR, services, post-install hook
Dockerfile        build container (cachyos-v3)
build-image.sh    pacstrap → chroot → btrfs send → .img.tar.xz (frzr format)
build-local.sh    local build wrapper
pkgs/             own PKGBUILDs: frzr, oras-bin, koala-clash-bin, hanabi
aur-pkgs/         AUR package builds (playit, mihomo, SteamTinkerLaunch, yay)
rootfs/           files layered over the system (picker, btpair, sessions, services, settings)
docs/             documentation (Russian)
tvos-ikernel/     patches and build of ikernel for the tvOS mode
tests/            picker, themes, btpair, EAC, Fortnite and tvOS tests
```

## Credits

[ChimeraOS](https://github.com/ChimeraOS) (frzr, build layout), [CachyOS](https://cachyos.org),
[Vanilla OS](https://github.com/Vanilla-OS) (settings ideas), [waydroid-atv](https://github.com/waydroid-atv),
[sddm-astronaut-theme](https://github.com/Keyitdev/sddm-astronaut-theme) (picker wallpaper and font, GPL-3.0),
[qylock](https://github.com/Darkkal44/qylock) and [SilentSDDM](https://github.com/uiriansan/SilentSDDM)
(picker wallpapers, GPL-3.0), [x86Sim](https://github.com/x86sim/x86sim) and
[iDroid](https://github.com/tiann/iDroid) (tvOS mode). The wallpapers belong to their artists; they are
downloaded while the image is built, not stored in this repository. Three New Year scenes, the snow,
the lights and the fireworks are drawn by
[newyear.py](rootfs/usr/lib/artemevos/greeter/newyear.py). tvOS and Apple TV are trademarks of Apple
Inc.; this project is not affiliated with Apple.
