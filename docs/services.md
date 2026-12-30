# Сеть и службы

## SSH

Работает как на прежней CachyOS: вход **по паролю и по ключу**, root — только по ключу.
Настройка: `/etc/ssh/sshd_config.d/10-artemevos.conf`.

```bash
ssh ruslan@artemevos.local          # имя через mDNS (Avahi)
ssh-copy-id ruslan@artemevos.local  # добавить свой ключ
```

Хотите только ключи: `PasswordAuthentication no` в том же файле, затем `sudo systemctl reload sshd`.

## Брандмауэр (ufw)

Входящие соединения закрыты, кроме:

| Порт | Зачем |
|---|---|
| 22/tcp | SSH |
| 5353/udp | mDNS (`artemevos.local`) |
| 27031–27036/udp, 27036–27037/tcp | Steam Remote Play, передача игр по локальной сети |
| 1714–1764/tcp+udp | GSConnect / KDE Connect |
| интерфейс `waydroid0` | сеть Android |
| 7390/tcp, только из домашних сетей | веб-панель [tvOS](tvos.md), пока работает режим |
| 5000, 7000, 7100, 7010–7089/tcp и 7010–7089/udp, только из домашних сетей | AirPlay на [tvOS](tvos.md), пока работает режим |

```bash
sudo ufw allow 8080/tcp comment 'мой сервер'
sudo ufw status numbered
```

Правила хранятся в `/etc/ufw` и переживают обновления.

## playit.gg

Служба `playit` включена. Перенесите ключ со старой системы:

```bash
sudo install -Dm600 playit.toml /etc/playit/playit.toml && sudo systemctl restart playit
```

## Cloudflare Tunnel

Токен больше не хранится прямо в unit-файле. Положите его в отдельный файл:

```bash
echo 'TUNNEL_TOKEN=<токен из панели Cloudflare>' | sudo install -Dm600 /dev/stdin /etc/cloudflared/token.env
sudo systemctl restart artemevos-cloudflared
```

Служба `artemevos-cloudflared` включена и стартует, как только файл появится. Отдельный
таймер обновления cloudflared не нужен — он обновляется вместе с системой.

## mihomo / Koala Clash

- **Koala Clash** (графический клиент) — в меню приложений.
- **Системный mihomo с TUN** — служба `koala-mihomo`, как раньше. Она стартует, если есть
  `/etc/mihomo/config.yaml`:

```bash
sudo cp -r backup/mihomo /etc/mihomo && sudo systemctl restart koala-mihomo
```

## Docker

Запускается по первому обращению (`docker.socket`), поэтому не замедляет загрузку.
Данные — в `/var/lib/docker`.

## Waydroid

Образ Android задан в `/etc/artemevos/waydroid.conf` (сейчас — Android TV 16 с GApps от waydroid-atv).
При первой загрузке `artemevos-waydroid-init` скачивает его сам.

Сменить образ:

```bash
sudoedit /etc/artemevos/waydroid.conf
sudo rm /var/lib/waydroid/waydroid.cfg
sudo systemctl start artemevos-waydroid-init
```

Сертификация Google Play (если Play Маркет пишет, что устройство не сертифицировано):

```bash
sudo waydroid shell
# внутри Android:
ANDROID_RUNTIME_ROOT=/apex/com.android.runtime ANDROID_DATA=/data ANDROID_TZDATA_ROOT=/apex/com.android.tzdata ANDROID_I18N_ROOT=/apex/com.android.i18n \
  sqlite3 /data/data/com.google.android.gsf/databases/gservices.db "select * from main where name = 'android_id';"
```

Полученный номер зарегистрируйте на https://www.google.com/android/uncertified и перезапустите режим.

## Удалённый доступ

- **GNOME:** Настройки → Общий доступ → Удалённый рабочий стол (RDP).
- **Remmina:** клиент RDP/VNC.
- **Steam Link / Remote Play:** порты уже открыты.
