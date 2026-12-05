# Установка

**[Скачать ISO](https://github.com/gru2007/install-media/releases/latest)** ·
[Исходники и сборка установщика](https://github.com/gru2007/install-media)

## Что нужно

- ПК с UEFI (Secure Boot выключен), процессор x86-64-v3 (Haswell / Zen 1 и новее).
- Диск от 60 ГБ — **он будет полностью стёрт**. Другие диски (Windows, игры) не трогаются.
- Флешка от 8 ГБ.
- Сетевой ISO требует интернет. Офлайн-ISO с вшитым образом системы можно собрать
  или выпустить отдельно через [install-media](https://github.com/gru2007/install-media#сборка).

## Запись флешки

```bash
sudo dd if=artemevos-*.iso of=/dev/sdX bs=4M status=progress oflag=sync
```

Подойдут также Ventoy и Fedora Media Writer.

## Перед переустановкой со старой CachyOS

Сохраните на другой диск (например, на M3 Portable):

| Что | Зачем |
|---|---|
| `~` целиком или нужные папки | документы, `.ssh`, `.config`, сохранения игр не из Steam Cloud |
| `~/homebrew` | Decky Loader с плагинами — после восстановления запустится сам |
| `/etc/playit/playit.toml` | ключ туннеля playit, иначе туннель придётся привязывать заново |
| токен из `/etc/systemd/system/cloudflared.service` | Cloudflare Tunnel (см. [services.md](services.md#cloudflare-tunnel)) |
| `/etc/mihomo/` | конфиг mihomo / Koala Clash |
| `/etc/lact/config.yaml` | разгон и андервольт видеокарты |
| `/var/lib/waydroid` и `~/.local/share/waydroid` | данные Android, если не хотите настраивать его заново |

Библиотеку Steam на отдельном диске переносить не нужно: после установки добавьте её
в Steam → Настройки → Хранилище.

## Мастер установки

Загрузитесь с флешки. Мастер запустится сам и спросит:

1. **Сеть** — если нет кабеля, откроется `nmtui` для Wi-Fi. Не нужна, если образ вшит в ISO.
2. **Диск** — флешка, с которой идёт загрузка, и диски меньше 60 ГБ в списке не показываются.
3. **Подтверждение** — после него диск стирается.
4. **Пароль** — для `sudo` и SSH. На экране выбора режима пароль **не нужен**.
5. **Логин GitHub** (необязательно) — публичные SSH-ключи с github.com/<логин>.keys
   добавятся в `~/.ssh/authorized_keys`.

Затем мастер разметит диск (1 ГБ EFI + btrfs), развернёт систему через `frzr` и
предложит перезагрузиться. Сеть из live-системы (Wi-Fi) переносится в новую систему.

Чтобы попасть в обычную консоль live-системы без мастера, добавьте `artemevos.noinstall`
к параметрам загрузки (клавиша `e` в меню загрузчика).

## Первый запуск

- Открывается экран выбора режима. Bluetooth-геймпад можно сразу сопрячь
  (см. [modes.md](modes.md#bluetooth-геймпады)).
- В фоне служба `artemevos-firstboot` настраивает брандмауэр и Flathub, а
  `artemevos-waydroid-init` скачивает образ Android TV (~1–2 ГБ). Пока он качается,
  режим Android TV показывает сообщение «ещё готовится».
- Steam при первом входе в игровой режим обновит себя — это несколько минут.

## Восстановление данных

```bash
# пример: со старого бэкапа на M3 Portable
rsync -a "/run/media/$USER/M3 Portable/backup/home/" ~/
sudo cp backup/playit.toml /etc/playit/playit.toml && sudo systemctl restart playit
```

`/etc` можно менять как обычно — изменения сохраняются между обновлениями.
