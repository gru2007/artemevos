# Сборка и разработка

## Как собирается образ

```
manifest ──► Dockerfile (контейнер на cachyos-v3)
              │
              ├─ pkgs/        makepkg: frzr, oras-bin, koala-clash-bin, hanabi (исправленные копии AUR)
              ├─ aur-pkgs/    makepkg из AUR: playit-bin, mihomo-bin, steamtinkerlaunch, yay-bin
              │
              └─ build-image.sh
                   truncate + mkfs.btrfs → pacstrap → chroot: пакеты, пользователи, службы,
                   postinstallhook, mkinitcpio → rootfs/ поверх → btrfs send
                   → artemevos-<версия>.img.tar.xz   (формат frzr)
                        │
                        ├─ oras push ghcr.io/<репо>:<версия> + тег канала (CI)
                        └─ отдельный install-media → artemevos-*.iso (необязательно, офлайн)
```

## Локально

Нужны Linux, Docker (или Podman с `ENGINE=podman`) и процессор x86-64-v3.

```bash
IMAGE_REPO=<owner>/<repo> ./build-local.sh          # пакеты + образ ОС → ./output
./build-local.sh pkgs                               # только пакеты
./build-local.sh image                              # только образ
git clone https://github.com/gru2007/install-media.git ../install-media
./build-local.sh iso output/artemevos-*.img.tar.xz  # ISO через соседний install-media
```

Образ собирается 30–60 минут, нужно около 40 ГБ свободного места.

## Тесты

```bash
python3 tests/test_greeter.py     # экран выбора: навигация, greetd IPC, видеофон, рендер в tests/out/
python3 tests/test_btpair.py      # определение геймпадов по Bluetooth-классу / имени
python3 tests/test_eac.py         # проверки Easy Anti-Cheat (artemevos-eac) на поддельных /sys и /proc
python3 tests/test_fortnite.py    # приложение Fortnite: скачивание лаунчера, ярлык Steam (shortcuts.vdf)
python3 tests/test_eac_units.py   # служба EAC: сохранение её юнитов в /etc на неизменяемой системе
python3 tests/test_tvos.py        # режим tvOS на поддельном x86Sim: пульт, экран, установка, веб-панель, команды
tests/qemu-install-test.sh output/artemevos-*.iso   # установка в QEMU (KVM + OVMF) и загрузка
tests/qemu-screenshot.sh /tmp/artemevos-vm out.png  # снимок экрана запущенной ВМ
../install-media/tests/qemu-install-test.sh output/artemevos-*.iso   # установка в QEMU (KVM + OVMF) и загрузка
../install-media/tests/qemu-screenshot.sh /tmp/artemevos-vm out.png  # снимок экрана запущенной 
```

Для SSH-проверок в ВМ положите публичный ключ в `../install-media/tests/authorized_keys` до сборки ISO —
автоматическая установка добавит его пользователю.

## CI (GitHub Actions)

`.github/workflows/build.yml`:

1. **tests** — тесты экрана выбора, btpair, EAC и приложения Fortnite, синтаксис Python, shellcheck.
2. **build** — пакеты → образ → `oras push` в `ghcr.io/<owner>/<repo>` → Release с метаданными.

ISO, исходники мастера, QEMU-проверки и отдельные Releases находятся в
**[gru2007/install-media](https://github.com/gru2007/install-media)**. Этот репозиторий не требует
пересборки ОС: сетевой ISO разворачивает актуальный образ выбранного канала.
`./build-local.sh iso` — сокращение для соседнего checkout; другой путь задаётся `INSTALLER_DIR`.

| Ветка | Тег образа |
|---|---|
| `main` | `stable` |
| `testing` | `testing` |

`VERSION` в `manifest` + короткий SHA коммита дают имя версии. В версии нельзя использовать точки:
frzr берёт имя до первой точки.

**После первой сборки:** GitHub → Packages → `artemevos` → Package settings → Change visibility → **Public**.

## Как добавить…

| Что | Где |
|---|---|
| пакет из репозиториев | `PACKAGES` в `manifest` |
| пакет из AUR | `AUR_PACKAGES` в `manifest` |
| свой PKGBUILD | `pkgs/<имя>/PKGBUILD` |
| файл в систему | `rootfs/<путь>` |
| службу | unit в `rootfs/usr/lib/systemd/system/` + имя в `SERVICES` |
| параметр ядра | `rootfs/usr/lib/frzr.d/bootconfig.conf` |
| действие при обновлении | `rootfs/usr/lib/frzr.d/<имя>.migration` с функцией `post_install` |
| настройку GNOME по умолчанию | `rootfs/etc/dconf/db/local.d/00-artemevos` или `rootfs/usr/share/glib-2.0/schemas/90-artemevos.gschema.override` |
| sysctl / udev / переменные окружения | `rootfs/usr/lib/sysctl.d/`, `rootfs/usr/lib/udev/rules.d/`, `rootfs/usr/lib/environment.d/` |

## Ядро и подписи (Easy Anti-Cheat)

- Ядро — `linux-cachyos-eac` (`KERNEL_PACKAGE` в `manifest`), без headers. Его `vmlinuz` и все
  модули подписаны CachyOS. **Не переподписывайте их** (`sbctl sign` и т.п.): EAC принимает
  только одну подпись, CachyOS EAC CA. `build-image.sh` останавливает сборку, если у ядра или у
  `systemd-bootx64.efi.signed` не ровно одна подпись от этого CA.
- DKMS и любые сторонние модули не загрузятся (`module.sig_enforce=1`). Подписанные варианты:
  `linux-cachyos-eac-nvidia-open`, `-nvidia-580xx`, `-zfs`, `-r8125`.
- Подписанный systemd-boot (`systemd-boot-cachyos-signed`) кладёт на EFI-раздел миграция
  `rootfs/usr/lib/frzr.d/40-artemevos-secureboot.migration`, при установке и каждом обновлении.
- Параметры ядра для EAC — в `rootfs/usr/lib/frzr.d/bootconfig.conf`; тест
  `tests/test_eac.py` проверяет, что там есть все обязательные.

## Устройство репозитория

```
manifest                 версия, пакеты, AUR, службы, postinstall-хук
Dockerfile               контейнер-сборщик
build-image.sh           сборка образа frzr
build-local.sh           обёртка для локальной сборки
pkgs/  aur-pkgs/         пакеты, которых нет в репозиториях CachyOS
rootfs/                  файлы поверх системы
  etc/artemevos/           greeter.conf, waydroid.conf, tvos.conf
  etc/greetd, pam.d        экран выбора без пароля
  etc/bluetooth            настройки BlueZ для геймпадов
  usr/lib/artemevos/       greeter, btpair, сессии, Waydroid TV, tvos (экран, установка, веб-панель), ds4fix, bootnext
  usr/bin/                 artemevos-session/-update, steamos-*, holo-*, ds4fix
  usr/lib/frzr.d/          параметры ядра, миграции (пункт «previous» в меню загрузки)
  usr/lib/systemd/system/  службы artemevOS
docs/                    эта документация (в системе — /usr/share/artemevos/docs)
tvos-ikernel/            сборка ikernel для режима tvOS с правками (AirPlay, возможности процессора)
tests/                   тесты экрана выбора, btpair, EAC, Fortnite и tvOS
```

## Состав игрового окружения

Зависимости `cachyos-gaming-meta` и `cachyos-gaming-applications` перечислены в `manifest`
явно: сохранены все компоненты, кроме `proton-cachyos-slr` и `wine-cachyos-opt`.
Обычный Wine, Winetricks, Protontricks, Heroic, Lutris, Faugus, OpenCL и компиляторы остаются.
Настройка `kernel.split_lock_mitigate=0`, ранее поставляемая метапакетом, сохранена в `rootfs/`.
При появлении одного из исключённых пакетов сборка завершится ошибкой.
Proton можно установить средствами Steam.
