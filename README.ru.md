# artemevOS

[English](README.md) · **Русский**

Неизменяемая (immutable) игровая система на базе **CachyOS**, собранная по схеме
[ChimeraOS](https://github.com/ChimeraOS/chimeraos): корень — read-only btrfs-подтом,
обновления атомарные через [frzr](https://github.com/ChimeraOS/frzr) из `ghcr.io`.

Четыре режима выбираются с геймпада на стартовом экране — **без пароля**:

| Режим | Что запускается |
|---|---|
| 🎮 Игровой режим | Steam Big Picture в Gamescope (сессия SteamOS от CachyOS) |
| 🖥 Рабочий стол | GNOME (Wayland) |
| 📺 Android TV | Waydroid с образом Android TV 16 во весь экран |
| 🍏 tvOS | настоящая прошивка Apple TV (экспериментально) через [x86Sim](https://github.com/x86sim/x86sim), геймпад — пульт, родной AirPlay, установка .ipa с телефона |

## Скриншоты

![Экран выбора режима](docs/screenshots/picker.jpg)

С 15 декабря по 14 января экран сам становится новогодним, с отсчётом до праздника:

![Новогодние темы](docs/screenshots/newyear.webp)

| tvOS: настоящая прошивка Apple | Рабочий стол (GNOME) |
|---|---|
| ![Домашний экран tvOS](docs/screenshots/tvos.jpg) | ![GNOME](docs/screenshots/gnome.jpg) |

| Геймпад подключён, кнопка «Windows» | Вид попроще: `layout = cards` в `/etc/artemevos/greeter.conf` |
|---|---|
| ![Экран выбора с геймпадом](docs/screenshots/picker-gamepad.jpg) | ![Вид «карточки»](docs/screenshots/picker-cards.jpg) |

<details>
<summary>Все 18 тем</summary>

![Все темы](docs/screenshots/themes.jpg)

</details>

## Особенности

- **Fortnite с Easy Anti-Cheat Linux v2** (начиная со второй версии). Ядро
  `linux-cachyos-eac`: его, все модули и systemd-boot подписал CachyOS. Lockdown, BPF LSM, IOMMU,
  только подписанные модули и запрет kexec включены всегда. Приложение **«Fortnite: подготовка»**
  проверяет все требования EAC, записывает ключи Secure Boot (ваши, Microsoft — Windows
  продолжит загружаться — и CachyOS EAC CA) и ставит официальный Epic Games Launcher с ярлыком
  в Steam для игрового режима. → [docs/fortnite.md](docs/fortnite.md)
- **Настоящая tvOS** (экспериментально, с четвёртой версии). Обычная прошивка Apple TV работает через
  x86Sim; она скачивается у Apple при первом входе в режим. Пульт — геймпад или телефон в домашней
  сети, с телефона же ставятся расшифрованные `.ipa`, а AirPlay — родной приёмник самой tvOS. Вход в
  Apple Account не работает: для него нужно настоящее устройство. → [docs/tvos.md](docs/tvos.md)
- **Экран выбора режима** (greetd + свой экран на pygame) с 18 анимированными темами: аниме и
  пиксель-арт, у каждой свои цвета, переключаются LB / RB. Восемь из них новогодние и в праздники
  включаются сами. Управление геймпадом, клавиатурой или мышью, запоминает последний режим. Кнопки «Перезагрузка», «Выключение» и **«Windows»** —
  перезагрузка в другую ОС через EFI `BootNext`, без меню загрузчика.
- **Bluetooth-геймпад на экране входа.** Пока экран выбора открыт, служба `artemevos-btpair`
  сама сопрягает, доверяет и подключает **только геймпады** (Xbox, DualShock/DualSense,
  Switch Pro, 8BitDo…). Достаточно зажать кнопку сопряжения на геймпаде.
- **Переключение режимов как в SteamOS.** «Перейти на рабочий стол» в Steam возвращает на экран
  выбора режима, значок «Игровой режим» в GNOME возвращает в Steam. В Android TV зажмите **Select + Start**
  на 2 секунды, чтобы выйти. Геймпады в Android переподключаются автоматически (`ds4fix`).
- **Из SteamOS:** `jupiter-hw-support`, `steamos-manager`, `steam-jupiter-stable`.
  **Обновление системы прямо из Steam** (Настройки → Система) работает через frzr, там же
  выбор канала stable/testing.
- **CachyOS:** ядро `linux-cachyos-eac` (x86-64-v3, BORE), `cachyos-settings`, ananicy-cpp,
  GameMode, MangoHud, lsfg-vk, **LACT** для разгона и андервольта видеокарты.
- **Откат в одно действие:** предыдущая версия остаётся в меню загрузки (удерживайте пробел).
- **Проверка «на живую»:** `artemevos-unlock` делает корень доступным на запись, `pacman`
  и `yay` работают до следующего обновления.
- **Защита:** kernel lockdown (integrity), только подписанные модули ядра, защита от DMA через
  IOMMU, запрет правки параметров в меню загрузки, усиленные sysctl (скрыты адреса ядра и dmesg,
  eBPF только для root, ограничен SysRq, без ICMP-редиректов).
- **SSH** по паролю и ключу; `ufw` закрывает входящие, кроме SSH, mDNS, Steam Remote Play
  и KDE Connect.
- `/home`, `/var` и изменения `/etc` сохраняются между обновлениями.
- Также в системе: Decky Loader, cloudflared, mihomo / Koala Clash, playit, Hanabi (живые обои
  GNOME), SteamTinkerLaunch, AntiMicroX, Docker, distrobox, Flatpak/Flathub.

## Документация

[docs/](docs/README.md) — установка, режимы и геймпады, обновления и откат, приложения,
видеокарта (LACT), сеть и службы, решение проблем, сборка. На установленной системе — в
`/usr/share/artemevos/docs`.

## Установка

1. Скачайте ISO из [install-media Releases](https://github.com/gru2007/install-media/releases/latest) и запишите на флешку
   (`sudo dd if=artemevos-*.iso of=/dev/sdX bs=4M status=progress`, Ventoy или Fedora Media Writer).
2. Загрузитесь с неё в режиме **UEFI** (Secure Boot выключен; включите его потом через «Fortnite: подготовка»).
3. Мастер спросит сеть, диск (**будет полностью стёрт**), пароль (для `sudo` и SSH) и логин GitHub
   для SSH-ключей.
4. После перезагрузки — экран выбора режима.

Требования: UEFI, процессор x86-64-v3 (Intel Haswell / AMD Zen и новее), диск от 60 ГБ.
Для Fortnite ещё TPM 2.0, Secure Boot и IOMMU (VT-d / AMD-Vi); видеокарта AMD, либо NVIDIA с
подписанным драйвером CachyOS для EAC (в образ пока не добавлен).
Что сохранить перед переустановкой — в [docs/install.md](docs/install.md).

## Повседневное

| Задача | Как |
|---|---|
| Обновить систему | Steam → Настройки → Система, или `sudo artemevos-update` |
| Автообновление | `frzr-autoupdate.timer` раз в день; новая версия стартует со следующей загрузки |
| Откатиться | при загрузке удерживать пробел → «… (previous)» |
| Fortnite / готовность EAC | «Fortnite: подготовка» или `sudo artemevos-eac status` |
| Поставить приложение | GNOME Software / `flatpak install`; dev-окружение и AUR надолго — в `distrobox` |
| Проверить пакет «на живую» | `artemevos-unlock`, затем `sudo pacman -S` / `yay -S` (до следующего обновления) |
| Выбор режима из GNOME | значок «Выбор режима» или `artemevos-session menu` |
| Настроить экран выбора | `/etc/artemevos/greeter.conf` (`newyear = off` — без праздничных тем) |
| Управлять tvOS и приложениями | веб-панель (QR-код в меню режима tvOS) или `artemevos-tvos` |
| Геймпад не виден в Android | `ds4fix` |

## Сборка

### GitHub Actions

Push в `main` — `.github/workflows/build.yml` прогоняет тесты, собирает пакеты и образ системы,
публикует его в `ghcr.io/<owner>/<repo>:<версия>` с тегом `stable` (ветка `testing` → `testing`).
Установщик и ISO выпускаются отдельно: **[gru2007/install-media](https://github.com/gru2007/install-media)** ·
**[Скачать ISO](https://github.com/gru2007/install-media/releases/latest)**.

**Один раз после первой сборки:** GitHub → Packages → `artemevos` → Package settings →
Change visibility → **Public**. Иначе frzr не сможет скачивать обновления без логина.

### Локально (Linux + Docker/Podman, CPU x86-64-v3)

```bash
IMAGE_REPO=<owner>/<repo> ./build-local.sh          # пакеты + образ ОС → ./output
git clone https://github.com/gru2007/install-media.git ../install-media
./build-local.sh iso output/artemevos-*.img.tar.xz  # офлайн-ISO через соседний install-media
python3 tests/test_greeter.py && python3 tests/test_btpair.py
../install-media/tests/qemu-install-test.sh output/artemevos-*.iso     # установка и загрузка в QEMU (KVM + OVMF)
```

Подробно — [docs/development.md](docs/development.md). Сборка установщика — в
[install-media](https://github.com/gru2007/install-media#сборка).

## Устройство репозитория

```
manifest          версия, пакеты, AUR, службы, postinstall-хук
Dockerfile        контейнер-сборщик (cachyos-v3)
build-image.sh    pacstrap → chroot → btrfs send → .img.tar.xz (формат frzr)
build-local.sh    локальная сборка
pkgs/             свои PKGBUILD: frzr, oras-bin, koala-clash-bin, hanabi
aur-pkgs/         сборка пакетов из AUR (playit, mihomo, SteamTinkerLaunch, yay)
rootfs/           файлы поверх системы (экран выбора, btpair, сессии, службы, настройки)
docs/             документация
tvos-ikernel/     правки и сборка ikernel для режима tvOS
tests/            тесты экрана выбора, тем, btpair, EAC, Fortnite и tvOS
```

## Благодарности

[ChimeraOS](https://github.com/ChimeraOS) (frzr, схема сборки), [CachyOS](https://cachyos.org),
[Vanilla OS](https://github.com/Vanilla-OS) (идеи настроек), [waydroid-atv](https://github.com/waydroid-atv),
[sddm-astronaut-theme](https://github.com/Keyitdev/sddm-astronaut-theme) (обои и шрифт экрана выбора, GPL-3.0),
[qylock](https://github.com/Darkkal44/qylock) и [SilentSDDM](https://github.com/uiriansan/SilentSDDM)
(обои экрана выбора, GPL-3.0), [x86Sim](https://github.com/x86sim/x86sim) и
[iDroid](https://github.com/tiann/iDroid) (режим tvOS). Обои принадлежат их авторам; они скачиваются
при сборке образа и в репозитории не хранятся. Три новогодние сцены, снег, гирлянды и салют рисует
[newyear.py](rootfs/usr/lib/artemevos/greeter/newyear.py). tvOS и Apple TV — товарные знаки Apple
Inc.; проект с Apple не связан.
