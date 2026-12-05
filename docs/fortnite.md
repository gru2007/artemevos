# Fortnite и Easy Anti-Cheat

С декабря 2026 Fortnite работает на Linux (бета) через Proton под защитой
**Easy Anti-Cheat Linux v2**. EAC v2 не ставит драйвер в ядро. Вместо этого он требует,
чтобы вся загрузка была проверяемой и защищённой. artemevOS начиная со второй версии
собран под эти требования.

Всё нужное собрано в приложении **«Fortnite: подготовка»** (иконка в доке GNOME, или
`artemevos-fortnite`).

## Что требует EAC v2 и как это сделано в artemevOS

| Требование | В artemevOS |
|---|---|
| Ядро и все модули подписаны «известным» ключом | ядро `linux-cachyos-eac`, его и все модули подписал CachyOS (CachyOS EAC CA) |
| Secure Boot включён, ключи — от дистрибутива | загрузчик systemd-boot тоже подписан CachyOS; нужно **один раз** записать ключи (см. ниже) |
| TPM 2.0 и measured boot | включите fTPM (AMD) / PTT (Intel) в BIOS; systemd-boot сам пишет измерения в TPM |
| IOMMU включён, без passthrough | `iommu.passthrough=0 intel_iommu=on`; в BIOS — VT-d (Intel) / AMD-Vi (AMD) |
| Kernel lockdown в режиме integrity | `lockdown=integrity` |
| kexec запрещён | `sysctl.kernel.kexec_load_disabled=1` |
| BPF LSM активен | `lsm=landlock,lockdown,yama,integrity,bpf` |
| Только подписанные модули | `module.sig_enforce=1` |

Параметры ядра заданы в образе (`/usr/lib/frzr.d/bootconfig.conf`) и включены **всегда**.
Отдельного «режима EAC» и отдельного пункта загрузки нет.

## Шаг 1. Настройки прошивки (BIOS/UEFI)

Зайти в настройки прошивки: «Fortnite: подготовка» → «Открыть BIOS», или
`systemctl reboot --firmware-setup`.

- **TPM**: Intel PTT / AMD fTPM → Enabled.
- **IOMMU**: Intel VT-d / AMD-Vi (AMD IOMMU) → Enabled.
- **Secure Boot**: пока **выключен**. Если в прошивке есть ключи (Standard/Factory), их нужно
  удалить: «Delete all Secure Boot keys», «Clear Secure Boot keys» или «Reset to Setup Mode».
  Ключи Microsoft artemevOS запишет обратно сам, Windows продолжит загружаться.
- MSI: Secure Boot Preset → **Maximum Security** (или Image Execution Policy → Deny Execute),
  иначе прошивка запускает файлы без проверки подписи.

## Шаг 2. Записать ключи

«Fortnite: подготовка» → Secure Boot → **«Записать»**, или в терминале:

```bash
sudo artemevos-eac enroll
```

Записываются три набора ключей:

- ваши собственные PK/KEK (создаёт `sbctl`, хранятся в `/var/lib/sbctl`);
- ключи Microsoft: Windows и прошивки видеокарт (Option ROM);
- **CachyOS EAC CA**: им подписаны ядро и загрузчик artemevOS.

Если в Windows включён **BitLocker**, после этого он один раз спросит ключ восстановления.
Найдите его заранее: <https://account.microsoft.com/devices/recoverykey>.

## Шаг 3. Включить Secure Boot

Перезагрузитесь в BIOS и включите Secure Boot (режим Custom/User, ключи не сбрасывать).
Затем проверьте, что всё готово:

```bash
sudo artemevos-eac status
```

Все строки должны быть `[ OK ]`. Предупреждение «Видеокарта AMD работает мимо IOMMU» — это
нормальное поведение ядра для AMD GPU, CachyOS считает его допустимым. Та же проверка
запускается при каждой загрузке, её результат показывает приложение.

## Шаг 4. Лаунчер и Fortnite

1. «Fortnite: подготовка» → Epic Games Launcher → **«Установить»**. Скачается официальный
   AppImage с `launcher.epicgames.com` в `~/Applications`, в меню появится «Epic Games Launcher».
2. Войдите в аккаунт Epic и установите Fortnite. Лаунчер сам использует GE-Proton.
3. **Первый запуск — в рабочем столе (GNOME).** EAC попросит установить свою службу и спросит
   пароль администратора. В игровом режиме окна для пароля нет.
4. «Ярлык в Steam» → **«Добавить»** (Steam перед этим нужно закрыть). Тогда лаунчер и Fortnite
   запускаются из игрового режима: Библиотека → Не из Steam → Epic Games Launcher.

## Что не поддерживается

- Турниры Fortnite на Linux Epic пока не поддерживает.
- Steam Deck / Steam Machine: Epic их не поддерживает.
- Сторонние модули ядра: DKMS, VirtualBox, проприетарный NVIDIA из обычных пакетов. С
  `module.sig_enforce=1` они не загрузятся. Для NVIDIA у CachyOS есть подписанные
  `linux-cachyos-eac-nvidia-open` (Turing и новее) и `linux-cachyos-eac-nvidia-580xx`. Их
  можно добавить в `manifest`, если понадобится.
- Откат на **artemevOS 1** при включённом Secure Boot: у первой версии ядро без подписи
  CachyOS, и прошивка его не запустит. Для отката сначала выключите Secure Boot.

## Если не работает

| Что видно | Что делать |
|---|---|
| `Secure Boot выключен` | включить в BIOS (после записи ключей) |
| `CachyOS EAC CA нет в базе` | `sudo artemevos-eac enroll`; если прошивка не в Setup Mode — сбросить ключи в BIOS |
| `Загрузку проверил не CachyOS EAC CA` / `прошивка не проверяла подписи` | Secure Boot выключен или прошивка «доверяет всему» (MSI — см. шаг 1) |
| `IOMMU выключен` | VT-d / AMD-Vi в BIOS |
| `TPM 2.0 не найден` | PTT / fTPM в BIOS |
| `Не хватает параметров ядра` | параметры правили при загрузке — перезагрузитесь без правок |
| `Загрузчик не подходит для EAC` | `sudo artemevos-eac repair-boot` |
| Служба EAC не ставится | см. ниже |

### Как служба EAC ставится на неизменяемую систему

При первом запуске игра через `pkexec` запускает установщик службы EAC. Он пишет:

| Что | Куда | Как это работает в artemevOS |
|---|---|---|
| сама служба | `/usr/local/bin/easyanticheat_eos` | `/usr/local` доступен на запись всегда, изменения в `/var/lib/artemevos/overlay` |
| её данные | `/var/lib/easyanticheat_eos` | `/var` и так доступен на запись |
| юниты systemd | `/usr/lib/systemd/system/easyanticheat_eos.{service,socket}`, `sockets.target.d/easyanticheat_eos.conf` | см. ниже |

`/usr/lib/systemd/system` доступен на запись **только до перезагрузки**: поверх него оверлей со
слоем в `/run` (служба `artemevos-writable-dirs`). Как только установщик записал юниты,
`artemevos-eac-units.path` копирует **только эти три файла** в `/etc/systemd/system`. `/etc`
сохраняется и при перезагрузке, и при обновлении системы. Всё остальное, записанное в
`/usr/lib/systemd/system`, пропадает при перезагрузке. Так что исключение действует только
для EAC, а `/usr` остаётся неизменяемым.

При загрузке сохранённые файлы возвращаются в `/usr/lib/systemd/system`, и установщик видит
службу там, где её оставил. Если EAC удалит службу, удалятся и копии в `/etc`.

Разблокировать систему (`artemevos-unlock`) для EAC не нужно. Если служба уже поставлена после
`artemevos-unlock`, её юниты лежат в разблокированной версии системы и пропадут при обновлении.
Перенесите их в `/etc` до обновления:

```bash
sudo /usr/lib/artemevos/eac-units sync
```

В версиях без этой команды:

```bash
sudo mkdir -p /etc/systemd/system/sockets.target.d
sudo cp /usr/lib/systemd/system/easyanticheat_eos.service /usr/lib/systemd/system/easyanticheat_eos.socket /etc/systemd/system/
sudo cp /usr/lib/systemd/system/sockets.target.d/easyanticheat_eos.conf /etc/systemd/system/sockets.target.d/
```

## Безопасность — что ещё изменилось во второй версии

- **Kernel lockdown (integrity):** даже root не может подменить код ядра: `/dev/mem`,
  неподписанные модули, kexec, гибернация в обход проверки.
- **Только подписанные модули ядра.**
- **IOMMU:** защищает от DMA-атак через Thunderbolt/PCIe.
- **В меню загрузки нельзя править параметры** (`editor no`). Иначе кто угодно с клавиатурой
  мог бы отключить защиту или получить root через `init=/bin/sh`. Выбор пункта меню (откат на
  предыдущую версию) по-прежнему работает.
- **sysctl:** `dmesg` и адреса ядра скрыты от пользователей, eBPF только для root, SysRq
  ограничен (Alt+SysRq+S/U/B работают), защита от ICMP-редиректов и SYN-флуда. Файл —
  `/usr/lib/sysctl.d/95-artemevos-hardening.conf`.

Чем пришлось пожертвовать: гибернации (сон в память работает) и сторонних модулей ядра.
