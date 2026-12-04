# Видеокарта и производительность

## LACT вместо `performance-on`

Раньше скрипт `performance-on` при каждом запуске делал три вещи:

1. `powerprofilesctl set performance` — профиль питания CPU;
2. `cpupower frequency-set -g performance` — governor CPU;
3. `echo high > power_dpm_force_performance_level` — заставлял RX 5700 XT держать
   максимальные частоты.

В artemevOS это делают постоянные настройки, которые применяются сами при загрузке.

### LACT (Linux AMDGPU Control Tool)

Графическая программа (**LACT** в меню GNOME) и служба `lactd`, которая применяет настройки
при каждой загрузке. Настройки хранятся в `/etc/lact/config.yaml` и переживают обновления
системы.

Что можно сделать в LACT:

| Вкладка | Что | Аналог в `performance-on` |
|---|---|---|
| OC → Performance level | `auto` / `high` / `low` / `manual` | `power_dpm_force_performance_level=high` |
| OC → Power profile mode | `3D_FULL_SCREEN`, `VR`, `COMPUTE`… | — |
| OC → Clocks | частоты GPU/VRAM, смещение напряжения (**андервольт**) | — |
| OC → Power limit | лимит мощности | — |
| Thermals | своя кривая вентиляторов, нулевые обороты в простое | — |
| Профили | автопереключение настроек, когда запущена конкретная игра | — |

Разгон и андервольт работают, потому что в параметрах ядра включён
`amdgpu.ppfeaturemask=0xffffffff` (`/usr/lib/frzr.d/bootconfig.conf`). Без него у RDNA-карт
доступен только лимит мощности.

**Чтобы получить старое поведение `performance-on`:** LACT → OC → Performance level → **High** → Apply.
Настройка сохранится и будет применяться при загрузке.

Лучше, чем «всегда high»: оставить `auto` и в «Профилях» включить `high` только для нужных игр —
в простое карта не будет греться и шуметь.

### Профиль CPU

- В GNOME: быстрые настройки → «Режим питания» → **Производительность**.
- В игровом режиме: меню «…» → Производительность.
- В терминале: `powerprofilesctl set performance`.

Частотой процессора управляет драйвер `intel_pstate` (на i5-9400F) или `amd-pstate` (на Ryzen),
а ими — профиль power-profiles-daemon. Отдельно переключать governor через `cpupower` не нужно
(проверить драйвер: `cpupower frequency-info | grep driver`).

## Другое

- **MangoHud:** `mangohud %command%` в параметрах запуска Steam или оверлей из меню «…» в игровом режиме.
- **lsfg-vk** (Lossless Scaling frame generation): настройки в `~/.config/lsfg-vk/`.
- **amdgpu_top**, **btop**, `sensors` — мониторинг.
- **OpenCL** (rusticl) для radeonsi включён: `RUSTICL_ENABLE=radeonsi` (`/etc/environment.d/30-opencl.conf`).
