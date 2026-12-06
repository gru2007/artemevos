# Приложения

Корень системы только для чтения, поэтому программы ставятся тремя способами.

## Flatpak — графические программы

GNOME Software уже подключён к Flathub. Из терминала:

```bash
flatpak install flathub com.discordapp.Discord
flatpak update
```

Flatpak-программы лежат в `/var/lib/flatpak` и переживают обновления системы.

## distrobox — консольные программы, AUR, dev-окружение

distrobox запускает любой дистрибутив в контейнере (podman) с доступом к домашней папке,
экрану, звуку и GPU. Туда переезжают `go`, `rustup`, `nodejs`/`bun`/`pnpm`, `uv`, `dotnet`,
`cmake`, `ccache`, `opencode` и всё, что раньше ставилось через pacman/AUR и должно жить долго.

`yay` есть и в самой системе — для быстрых проверок после `artemevos-unlock`
(см. [updates.md](updates.md#временно-изменить-систему-проверить-на-живую)); такие пакеты
пропадают при обновлении.

```bash
distrobox create -n arch -i archlinux:latest
distrobox enter arch
# внутри — обычный Arch:
sudo pacman -S base-devel git go nodejs npm
git clone https://aur.archlinux.org/yay-bin.git && cd yay-bin && makepkg -si
yay -S <пакет-из-AUR>
# показать программу из контейнера в меню GNOME:
distrobox-export --app <имя>
# или команду — в ~/.local/bin:
distrobox-export --bin /usr/bin/<команда>
```

`~/.local/bin` уже есть в `PATH`. Туда же кладите свои скрипты вместо `/usr/local/bin`,
который теперь только для чтения (например, `attach-vhdx`, `detach-vhdx`, `bcd-sys`).

Docker тоже есть (`docker`, `docker compose`); пользователь в группе `docker`.

## В составе системы

Уже установлено: Steam, Gamescope, MangoHud, GameMode, lsfg-vk, LACT,
SteamTinkerLaunch, AntiMicroX, Chromium, Telegram, Remmina, Transmission, GParted,
Koala Clash, playit, cloudflared, Docker, distrobox, Waydroid, расширение GNOME **Hanabi**
(живые обои: включите в «Расширения» и выберите видео — например, тот же
`/usr/share/artemevos/greeter/themes/kath/bg.mp4` или любое видео из соседних папок тем).

Не хватает пакета в самой системе — добавьте его в `PACKAGES` (или `AUR_PACKAGES`) в `manifest`
и сделайте push. Новая версия придёт обновлением.

Proton устанавливается средствами Steam. `proton-cachyos-slr` и `wine-cachyos-opt`
в базовый образ не входят; обычный Wine, Winetricks и Protontricks сохранены.

## Decky Loader

Ставится как обычно, в домашнюю папку:

```bash
curl -L https://github.com/SteamDeckHomebrew/decky-installer/releases/latest/download/install_release.sh | sh
```

Служба `plugin_loader.service` уже есть в системе и запускает Decky из `~/homebrew` при каждой
загрузке — и после обновлений системы. Если восстановили `~/homebrew` из бэкапа, Decky
заработает после перезагрузки.

## SLSsteam и другие модификации Steam

Всё, что живёт в домашней папке (`~/.local/share/SLSsteam`, user-юниты в
`~/.config/systemd/user`), переносится вместе с `~` и работает как раньше.
