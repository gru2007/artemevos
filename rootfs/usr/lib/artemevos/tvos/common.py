"""Shared parts of the tvOS mode: settings, x86Sim's command line, the device's screen and input.

x86Sim (https://github.com/x86sim/x86sim) runs Apple's tvOS on this PC and draws it on the GPU.
Its protocols used here are docs/protocols/SIMFB.md (frames) and SIMHID.md (input).
"""
import configparser
import ctypes
import json
import mmap
import os
import secrets
import socket
import struct
import subprocess
import threading
import time

SYSTEM_CONF = os.environ.get("ARTEMEVOS_TVOS_CONF", "/etc/artemevos/tvos.conf")
APPIMAGE = os.environ.get("ARTEMEVOS_TVOS_APPIMAGE", "/usr/lib/artemevos/tvos/x86sim.AppImage")
HOME = os.path.expanduser("~")
USER_CONF = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"), "artemevos", "tvos.ini")
RUNTIME_DIR = os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()

DEFAULTS = {
    "data_dir": "", "system": "retail", "resolution": "1080p", "build": "24K310",
    "gamepad": "remote", "airplay": "true", "web": "true", "web_port": "7390",
}
DEVICES = {"simulator": "tvos", "retail": "tvos-retail"}
RETAIL_MODEL = "AppleTV14,1"
# ports of tvOS's AirPlay receiver besides its fixed 5000, 7000 and 7100 (tvos-firewall opens them)
AIRPLAY_PORTS = "7010-7089"
GB = 1000 ** 3


# --------------------------------------------------------------------------
# settings
# --------------------------------------------------------------------------

def load_config():
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read_dict({"tvos": DEFAULTS})
    cfg.read([SYSTEM_CONF, USER_CONF])
    return cfg["tvos"]


def save_setting(key, value):
    """Remember a choice made on screen (the user's file, not /etc)."""
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read(USER_CONF)
    if not cfg.has_section("tvos"):
        cfg.add_section("tvos")
    cfg["tvos"][key] = value
    os.makedirs(os.path.dirname(USER_CONF), exist_ok=True)
    tmp = USER_CONF + ".tmp"
    with open(tmp, "w") as f:
        cfg.write(f)
    os.replace(tmp, USER_CONF)


# --------------------------------------------------------------------------
# web panel address
# --------------------------------------------------------------------------

def web_key():
    """The panel's key: made once, kept in the user's settings folder."""
    path = os.path.join(os.path.dirname(USER_CONF), "tvos-web-key")
    try:
        with open(path) as f:
            key = f.read().strip()
        if len(key) >= 12:
            return key
    except OSError:
        pass
    key = secrets.token_hex(8)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key + "\n")
    return key


def lan_address():
    """This PC's address in the home network, or None. Only real network cards count: with a VPN on,
    the default route has an address no phone can reach."""
    try:
        links = json.loads(subprocess.run(["ip", "-j", "-4", "addr", "show", "up"], capture_output=True, text=True,
                                          timeout=5).stdout or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    for link in links:
        if os.path.exists("/sys/class/net/%s/device" % link.get("ifname")):
            for a in link.get("addr_info", []):
                if a.get("scope") == "global":
                    return a["local"]
    return None


def web_url(cfg):
    address = lan_address()
    if not address or not cfg.getboolean("web", fallback=True):
        return None
    return "http://%s:%d/k/%s" % (address, cfg.getint("web_port", fallback=7390), web_key())


# --------------------------------------------------------------------------
# x86Sim's command line
# --------------------------------------------------------------------------

class SimError(Exception):
    pass


class Sim:
    """The Apple TV device and the x86Sim commands that act on it."""

    def __init__(self, cfg=None):
        self.cfg = cfg if cfg is not None else load_config()
        self.system = self.cfg["system"] if self.cfg["system"] in DEVICES else DEFAULTS["system"]
        self.device = DEVICES[self.system]
        self.retail = self.system == "retail"
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
        self.data = os.path.expanduser(self.cfg["data_dir"].strip()) or os.path.join(base, "x86sim")
        self.custom = bool(self.cfg["data_dir"].strip())

    # paths ---------------------------------------------------------------
    @property
    def device_dir(self):
        return self.dir_of(self.device)

    def dir_of(self, device):
        return os.path.join(self.data, "var", "device-a64-" + device)

    @property
    def ring_path(self):
        return os.path.join(RUNTIME_DIR, "x86sim-a64-%s-simfb.ring" % self.device)

    @property
    def hid_path(self):
        return os.path.join(self.device_dir, "data", "simhid.sock")

    @property
    def cache(self):
        if self.custom:
            return os.path.join(self.data, "cache")
        return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache"), "x86sim")

    def env(self):
        env = dict(os.environ)
        if self.custom:
            env.update(X86SIM_DATA=self.data, X86SIM_CACHE=self.cache)
        # tvOS plays through PipeWire; its microphone stays off
        env.update(X86SIM_AUDIO="1", X86SIM_AUDIO_VOLUME="1", X86SIM_AUDIO_MIC="0")
        if self.retail and self.cfg.getboolean("airplay", fallback=True):
            env["IDROID_AIRPLAY_LAN"] = AIRPLAY_PORTS  # tvos-ikernel/airplay-lan.patch
        return env

    # commands --------------------------------------------------------------
    def argv(self, *args, device=False):
        return [APPIMAGE] + (["--phone", self.device] if device else []) + list(args)

    def run(self, *args, device=False, timeout=120):
        """Run a command; its output, or SimError with the last line it printed."""
        try:
            p = subprocess.run(self.argv(*args, device=device), env=self.env(), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            raise SimError("%s: нет ответа за %d с" % (args[0], timeout)) from None
        except OSError as e:
            raise SimError("x86Sim не запускается: %s" % e) from None
        if p.returncode:
            lines = [x.strip() for x in (p.stderr + "\n" + p.stdout).splitlines() if x.strip()]
            raise SimError(lines[-1] if lines else "%s: код %d" % (args[0], p.returncode))
        return p.stdout

    def json(self, *args, **kw):
        try:
            return json.loads(self.run(*args, "--json", **kw))
        except ValueError:
            raise SimError("%s: непонятный ответ" % args[0]) from None


# --------------------------------------------------------------------------
# the screen: a ring of BGRA frames in shared memory (SIMFB.md)
# --------------------------------------------------------------------------

_libc = ctypes.CDLL(None, use_errno=True)
_SYS_FUTEX = 202  # x86-64
_FUTEX_WAIT = 0


class _Timespec(ctypes.Structure):
    _fields_ = [("sec", ctypes.c_long), ("nsec", ctypes.c_long)]


class Ring:
    """Newest frame of the running device. `frame()` gives a view into shared memory: no copy here."""
    HEADER = 4096
    WANT_NS = 3_000_000_000

    def __init__(self, path):
        self.path = path
        self.mm = None
        self.inode = None
        self.seq = 0
        self.checked = 0.0

    def close(self):
        # a frame's memoryview may still be alive: the map then goes away with it
        self.mm, self.inode, self.seq = None, None, 0

    def _open(self):
        """(Re)open the ring: every boot of the device makes a new file."""
        now = time.monotonic()
        if now - self.checked < (1.0 if self.mm is not None else 0.2):
            return self.mm is not None
        self.checked = now
        try:
            st = os.stat(self.path)
            if self.mm is not None and st.st_ino == self.inode:
                return True
            self.close()
            with open(self.path, "r+b") as f:
                mm = mmap.mmap(f.fileno(), 0)
        except (OSError, ValueError):
            self.close()
            return False
        if len(mm) < self.HEADER or mm[:4] != b"SFBR":
            return False
        self.mm, self.inode = mm, st.st_ino
        self.word = ctypes.c_uint32.from_buffer(mm, 32)
        return True

    def frame(self):
        """(seq, width, height, stride, pixels) of a frame not seen yet, or None."""
        if not self._open():
            return None
        mm = self.mm
        struct.pack_into("<Q", mm, 48, time.time_ns() + self.WANT_NS)
        seq, latest = struct.unpack_from("<QI", mm, 32)
        if seq == 0 or seq == self.seq:
            return None
        slots, slot_bytes = struct.unpack_from("<II", mm, 8)
        if latest >= slots:
            return None
        slot_seq, _t, w, h, stride, _age = struct.unpack_from("<QQIIII", mm, 64 + 32 * latest)
        start = self.HEADER + latest * slot_bytes
        if slot_seq == 0 or not w or not h or stride * h > slot_bytes or start + stride * h > len(mm):
            return None
        self.slot = latest
        self.slot_seq = slot_seq
        self.seq = seq
        return seq, w, h, stride, memoryview(mm)[start:start + stride * h]

    def intact(self):
        """False when the frame given last was overwritten while it was being used."""
        return self.mm is not None and struct.unpack_from("<Q", self.mm, 64 + 32 * self.slot)[0] == self.slot_seq

    def wait(self, timeout):
        """Sleep until a newer frame is published, at most `timeout` seconds."""
        if self.mm is None:
            time.sleep(timeout)
            return
        ts = _Timespec(int(timeout), int((timeout % 1) * 1e9))
        _libc.syscall(_SYS_FUTEX, ctypes.byref(self.word), _FUTEX_WAIT,
                      ctypes.c_uint32(self.seq & 0xFFFFFFFF), ctypes.byref(ts), None, 0)


# --------------------------------------------------------------------------
# input: text lines to the device's socket (SIMHID.md)
# --------------------------------------------------------------------------

class Hid:
    def __init__(self, path):
        self.path = path
        self.sock = None
        self.lock = threading.Lock()

    def send(self, line):
        with self.lock:
            for _ in range(2):
                try:
                    if self.sock is None:
                        self.sock = unix_socket(self.path, 0.5)
                    self.sock.sendall(line.encode() + b"\n")
                    return True
                except OSError:
                    self.close()
            return False

    def ping(self):
        """Does the device answer? The reply must be read: x86Sim's input service dies (and is away
        for 10 s) when it answers into a closed connection."""
        if not self.send("ping"):
            return False
        with self.lock:
            try:
                return self.sock.recv(64).startswith(b"pong")
            except OSError:
                return False

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None


def unix_socket(path, timeout):
    """A connected socket, also for a path longer than a Unix socket address (108 bytes)."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        _connect(sock, path)
    except OSError:
        sock.close()
        raise
    return sock


def _connect(sock, path):
    if len(os.fsencode(path)) < 108:
        return sock.connect(path)
    fd = os.open(os.path.dirname(path), os.O_PATH | os.O_DIRECTORY)
    try:
        sock.connect("/proc/self/fd/%d/%s" % (fd, os.path.basename(path)))
    finally:
        os.close(fd)
