# Если что-то не работает

## Где смотреть

| Что | Команда |
|---|---|
| Экран выбора | `journalctl -u greetd -b` |
| Автосопряжение геймпадов | `journalctl -u artemevos-btpair -f` |
| Игровой режим | `journalctl --user -b \| grep -i -e gamescope -e steam` |
| Обновления | `journalctl -u frzr-autoupdate -b`, `sudo artemevos-update check` |
| Первая загрузка | `journalctl -u artemevos-firstboot -u artemevos-waydroid-init -b` |
| tvOS | `journalctl -t artemevos-tvos -b`, `artemevos-tvos status`, `artemevos-tvos x86sim check` |
| Waydroid | `waydroid log`, `journalctl -u waydroid-container -b` |

## Экран выбора не появляется / чёрный экран

- Если экран выбора падает 3 раза подряд, вместо него открывается текстовый вход (`tuigreet`) —
  войдите и посмотрите `journalctl -u greetd -b`.
- `Ctrl+Alt+F2` — текстовая консоль, по SSH система доступна всегда.
- Перезапустить экран выбора: `sudo systemctl restart greetd`.

## Геймпад не сопрягается

1. Bluetooth включён? Внизу панели не должно быть «Bluetooth выключен». Проверка: `bluetoothctl show`.
2. Геймпад точно в режиме сопряжения (быстро мигает)?
3. Геймпад раньше был сопряжён с этим ПК под другой системой — удалите старую запись:
   `bluetoothctl devices`, затем `bluetoothctl remove <MAC>` — и повторите сопряжение.
4. Посмотрите `journalctl -u artemevos-btpair -f` во время сопряжения.

## Android TV не видит геймпад

Выполните `ds4fix` (по SSH или в терминале GNOME). Если помогло, но после каждого входа
приходится повторять — пришлите вывод `journalctl -b | grep -i waydroid`.

## Обновление сломало что-то

Откатитесь на предыдущую версию: при загрузке удерживайте пробел → «… (previous)».
Подробнее — [updates.md](updates.md#откат-на-предыдущую-версию).

## Изменения в `/etc` мешают

Ваши изменения `/etc` лежат в `/frzr_root/etc`. Чтобы вернуть файл к варианту из образа,
удалите его копию оттуда и перезагрузитесь:

```bash
sudo rm /frzr_root/etc/<путь/к/файлу>
```

## Не видно системных разделов в Nautilus / Steam

Так задумано: разделы `frzr_root` и `frzr_efi` скрыты правилом udev
(`/usr/lib/udev/rules.d/99-artemevos-hide-frzr.rules`). Ваши файлы — в `/home`, он виден как обычно.

## Видеокарта зависла в игре

LACT → сбросьте разгон (Reset), проверьте температуру. Андервольт, стабильный в одной игре,
может падать в другой — уменьшите смещение напряжения.

## Steam «Перейти на рабочий стол» ничего не делает

Кнопка должна вернуть на экран выбора режима. Проверьте, что существует
`/usr/bin/steamos-session-select` и что `artemevos-session menu` из терминала возвращает на него.
