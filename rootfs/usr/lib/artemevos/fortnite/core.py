"""Logic of the Fortnite setup app, without any GUI (tested in tests/test_fortnite.py).

- Easy Anti-Cheat readiness: read the JSON that artemevos-eac-status.service writes.
- Epic Games Launcher: download the official Linux AppImage, add a menu entry.
- Steam: add the launcher as a non-Steam shortcut, so it starts from game mode too.
"""

import binascii
import json
import os
import stat
import struct
import urllib.request

LAUNCHER_URL = ("https://launcher-public-service-prod06.ol.epicgames.com/launcher/api/installer/"
                "download/EpicGamesLauncher-x86_64.AppImage")
LAUNCHER_PAGE = "https://launcher.epicgames.com/"
STATUS_FILE = os.environ.get("ARTEMEVOS_EAC_STATUS", "/run/artemevos/eac-status.json")
APP_NAME = "Epic Games Launcher"
DESKTOP_ID = "artemevos-epic-games-launcher.desktop"
ICON = "applications-games"


def home():
    return os.path.expanduser("~")


def launcher_path():
    return os.path.join(home(), "Applications", "EpicGamesLauncher.AppImage")


def desktop_path():
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(home(), ".local", "share")
    return os.path.join(data, "applications", DESKTOP_ID)


# --- Easy Anti-Cheat status ------------------------------------------------

def read_status(path=None):
    """The last artemevos-eac check, or None if it never ran."""
    try:
        with open(path or STATUS_FILE) as f:
            data = json.load(f)
        return data if isinstance(data, dict) and "checks" in data else None
    except (OSError, ValueError):
        return None


def check_state(status, cid):
    for c in (status or {}).get("checks", []):
        if c.get("id") == cid:
            return c.get("state")
    return None


def secure_boot_step(status):
    """What the user has to do next about Secure Boot.

    enroll   - firmware is in Setup Mode: write the keys from artemevOS
    clear    - keys are set, but without the CachyOS EAC CA: reset them in the firmware first
    enable   - CA is enrolled, Secure Boot is off: switch it on in the firmware
    done     - Secure Boot is on with the CA
    unknown  - no status yet
    """
    if not status:
        return "unknown"
    setup, ca, sb = (check_state(status, x) for x in ("setup_mode", "ca", "secure_boot"))
    if setup == "fail":
        return "enroll"
    if ca != "ok":
        return "clear"
    if sb != "ok":
        return "enable"
    return "done"


# --- Epic Games Launcher ------------------------------------------------------

def is_appimage(path):
    """ELF executable with the AppImage magic ("AI" + type byte at offset 8)."""
    try:
        with open(path, "rb") as f:
            head = f.read(11)
    except OSError:
        return False
    return head[:4] == b"\x7fELF" and head[8:10] == b"AI" and head[10:11] in (b"\x01", b"\x02")


def launcher_installed():
    return is_appimage(launcher_path())


def download(url, dest, progress=None, cancelled=None, opener=None):
    """Download to dest atomically. progress(done, total) is called along the way;
    cancelled() returning True stops it. Raises on error; returns dest."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    req = urllib.request.Request(url, headers={"User-Agent": "artemevOS-fortnite-setup"})
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(req, timeout=60) as resp, open(part, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                if cancelled and cancelled():
                    raise InterruptedError("отменено")
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        if total and done != total:
            raise IOError("скачано %d из %d байт" % (done, total))
        if not is_appimage(part):
            raise IOError("скачанный файл не похож на AppImage")
        os.chmod(part, 0o755)
        os.replace(part, dest)
    finally:
        if os.path.exists(part):
            os.unlink(part)
    return dest


def write_desktop_entry():
    path = desktop_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    exe = launcher_path()
    with open(path, "w") as f:
        f.write("[Desktop Entry]\n"
                "Type=Application\n"
                "Name=%s\n"
                "Comment=Магазин Epic Games и Fortnite (Easy Anti-Cheat Linux v2)\n"
                "Exec=\"%s\" %%U\n"
                "TryExec=%s\n"
                "Icon=%s\n"
                "Terminal=false\n"
                "Categories=Game;\n"
                "Keywords=epic;fortnite;eac;\n"
                "StartupWMClass=EpicGamesLauncher\n" % (APP_NAME, exe, exe, ICON))
    return path


def install_launcher(progress=None, cancelled=None, opener=None):
    download(LAUNCHER_URL, launcher_path(), progress, cancelled, opener)
    write_desktop_entry()
    return launcher_path()


# --- Steam non-Steam shortcuts (binary VDF) -------------------------------------

class VDFError(ValueError):
    pass


def _cstr(data, pos):
    end = data.index(b"\0", pos)
    return data[pos:end].decode("utf-8", "replace"), end + 1


def vdf_load(data):
    """Parse binary VDF into nested dicts (str -> str | int | dict | ("u64", int))."""
    def parse(pos):
        out = {}
        while True:
            if pos >= len(data):
                raise VDFError("unexpected end of file")
            t = data[pos]
            pos += 1
            if t == 0x08:
                return out, pos
            key, pos = _cstr(data, pos)
            if t == 0x00:
                out[key], pos = parse(pos)
            elif t == 0x01:
                out[key], pos = _cstr(data, pos)
            elif t == 0x02:
                out[key] = struct.unpack_from("<i", data, pos)[0]
                pos += 4
            elif t == 0x07:
                out[key] = ("u64", struct.unpack_from("<Q", data, pos)[0])
                pos += 8
            else:
                raise VDFError("unknown type 0x%02x" % t)
    if not data:
        return {}
    try:
        result, _ = parse(0)
    except (IndexError, ValueError, struct.error) as e:
        raise VDFError(str(e))
    return result


def vdf_dump(obj):
    out = bytearray()

    def emit(d):
        for k, v in d.items():
            key = k.encode() + b"\0"
            if isinstance(v, dict):
                out.extend(b"\x00" + key)
                emit(v)
            elif isinstance(v, bool) or isinstance(v, int):
                out.extend(b"\x02" + key + struct.pack("<i", int(v)))
            elif isinstance(v, tuple) and v[0] == "u64":
                out.extend(b"\x07" + key + struct.pack("<Q", v[1]))
            else:
                out.extend(b"\x01" + key + str(v).encode() + b"\0")
        out.append(0x08)
    emit(obj)
    return bytes(out)


def shortcut_appid(exe, name):
    """The id Steam gives a non-Steam game: crc32(exe + name) with the top bit set, as int32."""
    crc = binascii.crc32((exe + name).encode()) & 0xFFFFFFFF
    return struct.unpack("<i", struct.pack("<I", crc | 0x80000000))[0]


def steam_userdata_dirs():
    seen, out = set(), []
    for root in (os.path.join(home(), ".local/share/Steam"), os.path.join(home(), ".steam/steam")):
        ud = os.path.join(root, "userdata")
        if not os.path.isdir(ud):
            continue
        real = os.path.realpath(ud)
        if real in seen:
            continue
        seen.add(real)
        for uid in sorted(os.listdir(ud)):
            if uid.isdigit() and uid != "0" and os.path.isdir(os.path.join(ud, uid)):
                out.append(os.path.join(ud, uid))
    return out


def steam_running():
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open("/proc/%s/comm" % pid) as f:
                if f.read().strip() in ("steam", "steamwebhelper"):
                    return True
        except OSError:
            continue
    return False


def _get(entry, key):
    for k, v in entry.items():
        if k.lower() == key.lower():
            return v
    return None


def add_steam_shortcut(name=APP_NAME, exe=None, launch_options="", icon=""):
    """Add (once) a non-Steam shortcut to every Steam account. Returns [(file, "added"|"present")]."""
    exe = exe or launcher_path()
    quoted = '"%s"' % exe
    results = []
    for user in steam_userdata_dirs():
        path = os.path.join(user, "config", "shortcuts.vdf")
        data = {}
        if os.path.exists(path):
            with open(path, "rb") as f:
                data = vdf_load(f.read())
        shortcuts = data.setdefault("shortcuts", {})
        if any((_get(e, "Exe") or "").strip('"') == exe for e in shortcuts.values() if isinstance(e, dict)):
            results.append((path, "present"))
            continue
        index = str(max([int(k) for k in shortcuts if k.isdigit()] + [-1]) + 1)
        shortcuts[index] = {
            "appid": shortcut_appid(quoted, name),
            "AppName": name,
            "Exe": quoted,
            "StartDir": '"%s"' % os.path.dirname(exe),
            "icon": icon,
            "ShortcutPath": "",
            "LaunchOptions": launch_options,
            "IsHidden": 0,
            "AllowDesktopConfig": 1,
            "AllowOverlay": 1,
            "OpenVR": 0,
            "Devkit": 0,
            "DevkitGameID": "",
            "DevkitOverrideAppID": 0,
            "LastPlayTime": 0,
            "FlatpakAppID": "",
            "tags": {},
        }
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path) and not os.path.exists(path + ".artemevos-backup"):
            with open(path, "rb") as src, open(path + ".artemevos-backup", "wb") as dst:
                dst.write(src.read())
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(vdf_dump(data))
        os.replace(tmp, path)
        results.append((path, "added"))
    return results


def steam_shortcut_present(exe=None):
    exe = exe or launcher_path()
    for user in steam_userdata_dirs():
        path = os.path.join(user, "config", "shortcuts.vdf")
        try:
            with open(path, "rb") as f:
                data = vdf_load(f.read())
        except (OSError, VDFError):
            continue
        for e in data.get("shortcuts", {}).values():
            if isinstance(e, dict) and (_get(e, "Exe") or "").strip('"') == exe:
                return True
    return False


def file_mode_ok(path):
    try:
        return bool(os.stat(path).st_mode & stat.S_IXUSR)
    except OSError:
        return False
