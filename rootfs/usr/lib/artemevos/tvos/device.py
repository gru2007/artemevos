"""Installing tvOS and starting the Apple TV, with progress for the screen."""
import glob
import os
import plistlib
import re
import select
import shutil
import signal
import subprocess
import sys
import threading
import time

import common
import guest

# Free space asked for before an install: the download, the unpacked system, the device and its caches
NEED = {"simulator": 16 * common.GB, "retail": 20 * common.GB}
MODEL = "Apple TV 4K (3rd generation)"
# file systems tvOS can live on (it needs symlinks and Unix permissions)
GOOD_FS = {"btrfs", "ext4", "xfs", "f2fs", "bcachefs"}
BOOT_TIMEOUT = 300
LANGUAGE = re.compile(r"[a-z]{2,3}_[A-Z]{2}")


def need_bytes(sim):
    return NEED[sim.system]


def retail_dir(sim):
    """Pattern of the prepared firmware's folder. .ready comes last: root is there while it is still being unpacked."""
    return os.path.join(sim.data, "runtimes", "retail", common.RETAIL_MODEL.replace(",", "-") + "_*")


def runtime_ready(sim):
    if sim.system == "retail":
        return bool(glob.glob(os.path.join(retail_dir(sim), ".ready")))
    found = glob.glob(os.path.join(sim.data, "runtimes", "tvos-*-%s-arm64" % sim.cfg["build"]))
    # RuntimeRoot is linked last, after the download was unpacked
    return any(os.path.isdir(os.path.join(p, "RuntimeRoot")) for p in found)


def ready(sim):
    return runtime_ready(sim) and os.path.isdir(sim.device_dir)


def running(sim):
    """The Apple TV is on: something answers on its input socket."""
    hid = common.Hid(sim.hid_path)
    try:
        return hid.ping()
    finally:
        hid.close()


def free_bytes(path):
    while path and not os.path.isdir(path):
        path = os.path.dirname(path)
    st = os.statvfs(path or "/")
    return st.f_bavail * st.f_frsize


def mounts():
    """Writable disks the user plugged in: (mount point, file system)."""
    found = []
    try:
        with open("/proc/self/mounts") as f:
            for line in f:
                _dev, target, fs = line.split()[:3]
                target = target.encode().decode("unicode_escape").encode("latin-1").decode("utf-8", "replace")
                if target.startswith(("/run/media/", "/mnt/")) and fs in GOOD_FS and os.access(target, os.W_OK):
                    found.append((target, fs))
    except OSError:
        pass
    return found


def places(sim):
    """Where tvOS can be installed; path is '' for the default folder in the home directory."""
    rows = [{"label": "Диск системы", "path": "", "free": free_bytes(common.HOME)}]
    if sim.custom:
        rows[0] = {"label": sim.data, "path": sim.data, "free": free_bytes(sim.data)}
    for target, _fs in mounts():
        path = os.path.join(target, "artemevos-tvos")
        if path != sim.data:
            rows.append({"label": os.path.basename(target), "path": path, "free": free_bytes(target)})
    return rows


SYSTEM_NAMES = {"retail": "настоящая прошивка", "simulator": "симулятор"}


def welcome_text(sim):
    if sim.retail:
        size, what = "5 ГБ", ("Система настоящей Apple TV 4K, экспериментально. Можно ставить расшифрованные .ipa "
                              "и принимать AirPlay. Геймпад работает как пульт.")
    else:
        size, what = "3,9 ГБ", ("Симулятор Apple TV: можно ставить свои приложения .ipa и играть с геймпадом, "
                                "но из программ Apple есть только «Настройки».")
    return (what + "\ntvOS скачается с серверов Apple (%s) и запустится на этом компьютере через x86Sim. "
            "Нужно около %d ГБ свободного места.\n"
            "Apple разрешает запускать tvOS только на своей технике: продолжая, вы решаете это сами."
            % (size, need_bytes(sim) / common.GB))


def pictures_dir():
    try:
        path = subprocess.run(["xdg-user-dir", "PICTURES"], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        path = ""
    path = path or os.path.join(common.HOME, "Pictures")
    os.makedirs(path, exist_ok=True)
    return path


def model(sim):
    if sim.system == "retail":
        return MODEL
    return MODEL + ("" if sim.cfg["resolution"] == "4k" else " (at 1080p)")


class Cancelled(Exception):
    pass


class Job:
    """Brings the Apple TV up in the background: download, create, start, wait for its home screen."""

    def __init__(self, sim, install, restart=False, stop_first=None):
        self.sim = sim
        self.install = install
        self.restart = restart
        self.stop_first = stop_first  # the other system's Apple TV
        self.title, self.detail, self.part = "Запускаю tvOS", "", None
        self.error = None
        self.finished = False
        self.stopping = False
        self.proc = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def snapshot(self):
        return self.title, self.detail, self.part

    def say(self, title, detail="", part=None):
        self.title, self.detail, self.part = title, detail, part

    def cancel(self):
        self.stopping = True
        proc = self.proc
        if proc and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)  # curl and the unpackers too; a download resumes later
            except ProcessLookupError:
                pass

    def _run(self):
        try:
            self._work()
        except Cancelled:
            pass
        except (common.SimError, OSError) as e:
            self.error = str(e)
        finally:
            self.finished = True

    def _work(self):
        sim = self.sim
        if not runtime_ready(sim):
            if not self.install:
                raise common.SimError("tvOS не установлена")
            if free_bytes(sim.data) < need_bytes(sim) and not self._partial():
                raise common.SimError("Не хватает места: нужно около %d ГБ" % (need_bytes(sim) / common.GB))
            os.makedirs(sim.data, exist_ok=True)
            self._fetch()
        if self.restart:
            self.say("Перезапускаю tvOS")
            self._command("stop", sim.device)
        if self.stop_first and os.path.isdir(self.stop_first.device_dir):
            self.stop_first.run("stop", self.stop_first.device, timeout=60)
        self._ensure_device()
        self.say("Запускаю tvOS")
        self._boot()
        self._first_setup()

    def _partial(self):
        kind = "retail" if self.sim.retail else ""
        return bool(glob.glob(os.path.join(self.sim.data, "runtimes", kind, "*", "download", "*")))

    # ---- steps ------------------------------------------------------------
    def _spawn(self, *args, device=False):
        if self.stopping:
            raise Cancelled
        self.proc = subprocess.Popen(self.sim.argv(*args, device=device), env=self.sim.env(), stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        return self.proc

    def _command(self, *args, device=False, on_line=None):
        """Run to the end; the last line of its output becomes the error."""
        proc = self._spawn(*args, device=device)
        last, line = "", b""
        while True:
            # not until the pipe closes: `start` leaves the Apple TV running with this pipe as its output
            ended = proc.poll() is not None
            if not select.select([proc.stdout], [], [], 0 if ended else 0.2)[0]:
                if ended:
                    break
                continue
            chunk = os.read(proc.stdout.fileno(), 65536)
            if not chunk:
                break
            # curl redraws one line with \r
            parts = re.split(rb"[\r\n]", line + chunk)
            line = parts.pop()
            for raw in parts:
                text = raw.decode("utf-8", "replace").strip()
                if text:
                    last = text
                    if on_line:
                        on_line(text)
        last = line.decode("utf-8", "replace").strip() or last
        code = proc.wait()
        if self.stopping:
            raise Cancelled
        if code:
            raise common.SimError(last or "%s: код %d" % (args[0], code))

    def _fetch(self):
        title = "Скачиваю tvOS с серверов Apple"
        self.say(title, "", 0.0)
        speed = Eta()

        def on_line(text):
            p = parse_curl(text)
            if p:
                percent, left = p[0], p[1] or speed.left(p[0])
                if percent >= 100:
                    self.say("Распаковываю tvOS", "Несколько минут, компьютер можно не трогать")
                else:
                    self.say(title, "%d%%, осталось %s" % (percent, left or "…"), percent / 100.0)
            elif text.startswith("Building"):
                self.say("Готовлю tvOS к запуску", "Почти всё, это делается один раз")

        if self.sim.system == "retail":
            self._command("firmware", "fetch", common.RETAIL_MODEL, on_line=on_line)
        else:
            self._command("runtime", "fetch", self.sim.cfg["build"], on_line=on_line)
            # Apple's disk image stays beside the unpacked system: nothing reads it again (3.6 GB)
            for path in glob.glob(os.path.join(self.sim.data, "runtimes", "tvos-*-%s-arm64" % self.sim.cfg["build"], "bundle")):
                shutil.rmtree(path, ignore_errors=True)

    def _ensure_device(self):
        sim = self.sim
        want = model(sim)
        path = os.path.join(sim.device_dir, "model")
        if not os.path.isdir(sim.device_dir):
            self.say("Создаю Apple TV")
            kind = ["--retail"] if sim.system == "retail" else []
            self._command("device", "create", *kind, "--model", want, sim.device)
        if sim.retail:
            self._retail_setup()
        else:
            # the resolution is part of the model, which x86Sim reads at every boot: apps and data stay
            with open(path) as f:
                changed = f.read().strip() != want
            if changed:
                if running(sim):
                    self._command("stop", sim.device)
                with open(path, "w") as f:
                    f.write(want)

    def _retail_setup(self):
        """Before the firmware starts: the parts it needs here (guest.py). Before its first start also this
        PC's language and time zone: x86Sim has no commands for them on a retail Apple TV yet, so they go
        into its Data volume while it is off."""
        sim = self.sim
        if running(sim):
            return
        lower = os.path.join(glob.glob(retail_dir(sim))[0], "root")
        upper = os.path.join(sim.device_dir, "volume", "upper")
        guest.install_parts(sim, lower, upper)
        done = os.path.join(sim.device_dir, "artemevos-setup")
        if os.path.exists(done):
            return
        language = (os.environ.get("LANG") or "").split(".")[0]
        if LANGUAGE.fullmatch(language):
            path = "private/var/mobile/Library/Preferences/.GlobalPreferences.plist"
            values = {}
            for base in (lower, upper):
                try:
                    with open(os.path.join(base, path), "rb") as f:
                        values.update(plistlib.load(f))
                except (OSError, plistlib.InvalidFileException):
                    pass
            lang = language.split("_")[0]
            values.update(AppleLocale=language, AppleLanguages=[lang] if lang == "en" else [lang, "en"])
            target = guest.overlay_path(lower, upper, path)
            with open(target + ".new", "wb") as f:
                os.fchmod(f.fileno(), 0o600)
                plistlib.dump(values, f, fmt=plistlib.FMT_BINARY)
            os.replace(target + ".new", target)
        zone = os.path.realpath("/etc/localtime").partition("/zoneinfo/")[2]
        link = "private/var/db/timezone/localtime"
        if zone and os.path.islink(os.path.join(lower, link)):
            old = os.readlink(os.path.join(lower, link))
            target = guest.overlay_path(lower, upper, link)
            if "/zoneinfo/" in old:
                if os.path.lexists(target):
                    os.unlink(target)
                os.symlink(old.partition("/zoneinfo/")[0] + "/zoneinfo/" + zone, target)
        with open(done, "w"):
            pass

    def _first_setup(self):
        """Once per Apple TV: the system's language. tvOS takes it at its next boot."""
        sim = self.sim
        done = os.path.join(sim.device_dir, "artemevos-setup")
        language = (os.environ.get("LANG") or "").split(".")[0]
        if sim.retail or os.path.exists(done) or not LANGUAGE.fullmatch(language):
            return
        self.say("Настраиваю язык", "Делается один раз")
        lang = language.split("_")[0]
        # --no-wait: x86Sim waits for a SpringBoard restart here, which tvOS does not do
        args = ["locale", "--language", lang if lang == "en" else lang + ",en", "--locale", language, "--no-wait"]
        for attempt in range(20):  # its services come up a little after the picture
            try:
                self._command(*args, device=True)
                break
            except common.SimError:
                if attempt == 19:
                    return  # tvOS works without it: tried again at the next start
                time.sleep(2)
        with open(done, "w"):
            pass
        self._command("stop", sim.device)
        self._boot()

    def _boot(self):
        """Start the Apple TV and wait for its first picture. (`x86sim wait home` does not always
        recognise tvOS's home screen, and the picture is what the user waits for.)"""
        sim = self.sim
        if not running(sim):
            try:
                os.unlink(sim.ring_path)  # the last boot's picture
            except FileNotFoundError:
                pass
            self._command("start", sim.device)
        ring = common.Ring(sim.ring_path)
        started, shown = time.monotonic(), None
        while True:
            if self.stopping:
                raise Cancelled
            passed = time.monotonic() - started
            if passed > BOOT_TIMEOUT:
                raise common.SimError("tvOS не показала экран за %d минут" % (BOOT_TIMEOUT / 60))
            frame = ring.frame()
            if frame:
                # every 1021st pixel's green: black and Apple's logo (1 % of the screen) are not a picture yet
                sample = frame[4][1::4 * 1021]
                if sum(v > 12 for v in sample) < len(sample) * 0.05:
                    shown = None
                elif shown is None:
                    shown = time.monotonic()
            # the home screen is what stays
            if shown and time.monotonic() - shown > 2.5:
                return
            self.detail = "Прошло %d с. Первый запуск дольше" % passed
            time.sleep(0.2)


class Eta:
    """Time left of a download whose program tells only the percentage."""

    def __init__(self):
        self.first = None

    def left(self, percent, now=None):
        now = time.monotonic() if now is None else now
        if self.first is None:
            self.first = (percent, now)  # a resumed download does not start at 0
        done, passed = percent - self.first[0], now - self.first[1]
        if done < 0.5 or passed < 5:
            return None
        seconds = int((100 - percent) * passed / done)
        return "%d мин" % (seconds // 60) if seconds >= 60 else "меньше минуты"


def parse_curl(text):
    """(percent, time left or None) from curl's progress line or its --progress-bar, or None."""
    m = re.fullmatch(r"#*[\s#=O-]*(\d{1,3}\.\d)%", text)
    if m:
        return float(m.group(1)), None
    m = re.match(r"^(\d{1,3})\s+[\d.]+[kKMGT]?\s+\d{1,3}\s+[\d.]+[kKMGT]?\s", text)
    if not m:
        return None
    times = re.findall(r"--:--:--|\d+:\d\d:\d\d|\d\d:\d\d|\d+[dh] \d+[hm]", text)
    left = times[2] if len(times) > 2 else ""
    return int(m.group(1)), left if left and not left.startswith("-") else None


if __name__ == "__main__":
    # device.py stop: the end of the mode (tvos-session)
    apple_tv = common.Sim()
    if sys.argv[1:] == ["stop"]:
        for name in common.DEVICES.values():  # both: the system can be switched while the mode runs
            if os.path.isdir(apple_tv.dir_of(name)):
                try:
                    apple_tv.run("stop", name, timeout=30)
                except common.SimError as err:
                    print("tvOS: %s" % err, file=sys.stderr)
