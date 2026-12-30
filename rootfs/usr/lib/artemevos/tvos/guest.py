"""What artemevOS adds to Apple's real tvOS firmware, and the service that runs there.

x86Sim starts the Apple TV firmware without iDroid's guest parts (it adds them on an iPhone only).
The image carries them (manifest: IDROID_*), and they go into the device's own layer while it is off:
idroid-daemon installs and starts apps, answers DNS; iDroidAudio.driver is the sound output.
ikernel, the program that runs the firmware, is x86Sim's with tvos-ikernel/airplay-lan.patch.
"""
import filecmp
import glob
import http.client
import json
import os
import shutil
import subprocess

import common

PARTS = os.environ.get("ARTEMEVOS_TVOS_GUEST", "/usr/lib/artemevos/tvos/guest")
DAEMON = "usr/libexec/idroid-daemon"
DRIVER = "Library/Audio/Plug-Ins/HAL/iDroidAudio.driver"
UPLOAD = "/private/var/mobile/Media/artemevos-install.ipa"
# the errors people meet; the others are shown as the service words them
ERRORS = (
    ("encrypted", "Приложение зашифровано (из App Store). Нужен расшифрованный .ipa"),
    ("did not install it", "Это приложение поставлено другим способом, обновить его нельзя"),
)


# --------------------------------------------------------------------------
# files
# --------------------------------------------------------------------------

def overlay_path(lower, upper, path):
    """`path` in the device's own layer, with its folders made as they are in the shared system."""
    parts = path.split("/")
    for i in range(1, len(parts)):
        folder = os.path.join(*parts[:i])
        if not os.path.isdir(os.path.join(upper, folder)):
            os.makedirs(os.path.join(upper, folder))
            if os.path.isdir(os.path.join(lower, folder)):
                shutil.copymode(os.path.join(lower, folder), os.path.join(upper, folder))
    return os.path.join(upper, path)


def put(src, dst, mode):
    """Copy when it differs; the old file stays until the new one is whole."""
    if os.path.isfile(dst) and filecmp.cmp(src, dst, shallow=False):
        return
    shutil.copyfile(src, dst + ".new")
    os.chmod(dst + ".new", mode)
    os.replace(dst + ".new", dst)


def install_parts(sim, lower, upper):
    """While the Apple TV is off. The parts of a newer image replace the old ones."""
    if not os.path.isdir(PARTS):
        raise common.SimError("Не найдены файлы режима: %s" % PARTS)
    bins = glob.glob(os.path.join(sim.data, "app", "*", "bin"))
    for folder in bins:
        put(os.path.join(PARTS, "ikernel"), os.path.join(folder, "ikernel"), 0o755)
    put(os.path.join(PARTS, "idroid-daemon"), overlay_path(lower, upper, DAEMON), 0o755)
    driver = overlay_path(lower, upper, DRIVER + "/iDroidAudio")
    source = os.path.join(PARTS, "iDroidAudio.driver")
    # x86Sim's tool marks the iPhone's driver as one for tvOS; kept beside the device to see a newer one
    kept = os.path.join(sim.device_dir, "artemevos-audio")
    if not os.path.isfile(driver) or not os.path.isfile(kept) or \
            not filecmp.cmp(kept, os.path.join(source, "iDroidAudio"), shallow=False):
        tools = [f for f in (os.path.join(b, "fwprep") for b in bins) if os.path.isfile(f)]
        if not tools:
            raise common.SimError("В x86Sim нет программы fwprep")
        try:
            subprocess.run([tools[-1], "tv-binary", os.path.join(source, "iDroidAudio"), driver + ".new"],
                           check=True, capture_output=True, timeout=60)
        except subprocess.SubprocessError as e:
            raise common.SimError("Не удалось подготовить звук tvOS: %s" % e) from None
        os.chmod(driver + ".new", 0o755)
        os.replace(driver + ".new", driver)
        shutil.copyfile(os.path.join(source, "iDroidAudio"), kept)
    with open(os.path.join(source, "Info.plist"), encoding="utf-8") as f:
        info = f.read().replace("<string>iPhoneOS</string>", "<string>AppleTVOS</string>")
    with open(os.path.join(os.path.dirname(driver), "Info.plist"), "w", encoding="utf-8") as f:
        f.write(info)


# --------------------------------------------------------------------------
# the service in tvOS: JSON over HTTP on a Unix socket beside the device
# --------------------------------------------------------------------------

class _Connection(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = common.unix_socket(self.path, self.timeout)


def _request(sim, method, url, body, headers, timeout):
    conn = _Connection(os.path.join(sim.device_dir, "idroid-daemon.sock"), timeout)
    try:
        conn.request(method, url, body, headers)
        answer = json.loads(conn.getresponse().read())
    except (OSError, http.client.HTTPException, ValueError):
        raise common.SimError("tvOS не запущена или ещё загружается") from None
    finally:
        conn.close()
    if "error" in answer:
        error = answer["error"]
        text = str(error.get("message") if isinstance(error, dict) else error)
        raise common.SimError(next((ru for en, ru in ERRORS if en in text), text))
    return answer.get("result") or {}


def call(sim, method, timeout=30, **params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    return _request(sim, "POST", "/v1/rpc", body, {"Content-Type": "application/json"}, timeout)


def apps(sim):
    return [{"id": a["bundle_id"], "name": a.get("name") or a["bundle_id"], "version": str(a.get("version") or "")}
            for a in call(sim, "apps.list", filter="user")["apps"]]


def install(sim, path):
    """A decrypted .ipa, signed or not. Installing it again updates it and keeps its data."""
    with open(path, "rb") as f:
        _request(sim, "PUT", "/v1/files/content?path=" + UPLOAD, f,
                 {"Content-Type": "application/octet-stream", "Content-Length": str(os.fstat(f.fileno()).st_size)}, 600)
    return call(sim, "apps.install", timeout=900, path=UPLOAD)
