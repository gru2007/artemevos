#!/usr/bin/env python3
"""artemevOS session picker — a gamepad-first greeter for greetd.

Runs as the `greeter` user inside cage. Shows the available modes
(Steam / GNOME / Waydroid TV / tvOS), lets the user pick one with a gamepad,
keyboard or mouse, then asks greetd to start it for the configured user
without a password (PAM group `nopasswdlogin`).

While this screen is visible it keeps a "pairing request" fresh in
/run/artemevos so artemevos-btpair auto-pairs any gamepad that is put
into pairing mode.
"""

import configparser
import datetime
import json
import math
import os
import pwd
import random
import socket
import struct
import subprocess
import sys
import threading
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
import pygame  # noqa: E402

RUN_DIR = os.environ.get("ARTEMEVOS_RUN_DIR", "/run/artemevos")
STATE_DIR = os.environ.get("ARTEMEVOS_STATE_DIR", "/var/lib/artemevos/greeter")
CONFIG_FILE = os.environ.get("ARTEMEVOS_GREETER_CONF", "/etc/artemevos/greeter.conf")
# Wallpaper themes: themes.ini (catalog) + <id>/bg.mp4, <id>/still.jpg made at image build time
THEMES_DIR = os.environ.get("ARTEMEVOS_GREETER_THEMES", "/usr/share/artemevos/greeter/themes")
CHANGE_SECONDS = 90  # the New Year themes change by themselves while the picker is open
SESSION_WRAPPER = "/usr/lib/artemevos/session"

SESSIONS = [
    {
        "id": "gamescope",
        "title": "Игровой режим",
        "subtitle": "Steam · Gamescope",
        "icon": "gamepad",
        "accent": (102, 192, 244),
    },
    {
        "id": "gnome",
        "title": "Рабочий стол",
        "subtitle": "GNOME",
        "icon": "desktop",
        "accent": (166, 227, 161),
    },
    {
        "id": "waydroid",
        "title": "Android TV",
        "subtitle": "Waydroid",
        "icon": "tv",
        "accent": (250, 179, 135),
    },
    {
        "id": "tvos",
        "title": "tvOS",
        "subtitle": "Apple TV",
        "icon": "appletv",
        "accent": (203, 166, 247),
    },
]

SESSION_ENV = {
    "gamescope": ["XDG_SESSION_TYPE=wayland", "XDG_SESSION_DESKTOP=gamescope", "XDG_CURRENT_DESKTOP=gamescope"],
    "gnome": ["XDG_SESSION_TYPE=wayland", "XDG_SESSION_DESKTOP=gnome", "XDG_CURRENT_DESKTOP=GNOME"],
    "waydroid": ["XDG_SESSION_TYPE=wayland", "XDG_SESSION_DESKTOP=waydroid", "XDG_CURRENT_DESKTOP=Waydroid"],
    "tvos": ["XDG_SESSION_TYPE=wayland", "XDG_SESSION_DESKTOP=tvos", "XDG_CURRENT_DESKTOP=tvOS"],
}

BG_TOP = (17, 17, 27)
BG_BOTTOM = (36, 28, 58)
FG = (230, 233, 245)
FG_DIM = (150, 155, 180)
CARD = (30, 30, 46)
CARD_FOCUS = (49, 50, 68)
ACCENT = (137, 180, 250)
DANGER = (243, 139, 168)

MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]
WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]


# --------------------------------------------------------------------------
# configuration / state
# --------------------------------------------------------------------------

def load_config():
    cfg = configparser.ConfigParser()
    cfg.read_dict({"greeter": {
        "user": "",
        "autostart_last": "false",
        "autostart_seconds": "5",
        "show_boot_entries": "true",
        # look: "cards" (centered cards) or "side" (left panel over a background, like sddm-astronaut)
        "layout": "cards",
        "theme": "",               # a theme from THEMES_DIR/themes.ini, "newyear" or "random"
        "newyear": "auto",         # auto: New Year themes from 15 December to 14 January; off
        "background": "",          # own video (mp4/webm/gif) or picture (png/jpg): overrides the theme
        "background_still": "",    # picture shown until the video starts / if ffmpeg is missing
        "title_font": "",          # font for the clock and logo (latin only is fine)
        "accent": "",              # e.g. #b4d8ff
        "panel_color": "",         # e.g. #242455
        "panel_alpha": "150",
        "panel_blur": "true",
    }})
    cfg.read(CONFIG_FILE)
    return cfg["greeter"]


def default_user(configured):
    if configured:
        return configured
    users = [p for p in pwd.getpwall() if 1000 <= p.pw_uid < 60000 and p.pw_shell not in ("/usr/bin/nologin", "/sbin/nologin")]
    users.sort(key=lambda p: p.pw_uid)
    return users[0].pw_name if users else "root"


def read_text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def write_text(path, text):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except OSError:
        pass


def take_next_session():
    """One-shot session request left by `artemevos-session <mode>` (e.g. Steam's 'Switch to Desktop')."""
    path = os.path.join(RUN_DIR, "next-session")
    value = read_text(path)
    if not value:
        return None
    try:
        age = time.time() - os.path.getmtime(path)
        os.unlink(path)
    except OSError:
        age = 0
    if age > 120:
        return None
    return value


def load_themes(base=None):
    """Installed wallpaper themes, in catalog order. A theme whose files were not built is skipped."""
    base = base or THEMES_DIR
    cat = configparser.ConfigParser(interpolation=None)
    try:
        cat.read(os.path.join(base, "themes.ini"), encoding="utf-8")
    except configparser.Error:
        return []
    themes = []
    for tid in cat.sections():
        sec = cat[tid]
        video, still = os.path.join(base, tid, "bg.mp4"), os.path.join(base, tid, "still.jpg")
        video = video if os.path.exists(video) else ""
        still = still if os.path.exists(still) else ""
        if not (video or still):
            continue
        try:
            alpha = max(0, min(255, int(sec.get("panel_alpha", ""))))
        except ValueError:
            alpha = None
        themes.append({"id": tid, "name": sec.get("name", tid).strip(), "video": video, "still": still,
                       "accent": sec.get("accent", "").strip(), "panel_color": sec.get("panel_color", "").strip(),
                       "panel_alpha": alpha, "font": sec.get("font", "").strip(),
                       "season": sec.get("season", "").strip()})
    return themes


def new_year(now):
    """The year that is met or was just met, from 15 December to 14 January (Old New Year); else None."""
    if now.month == 12 and now.day >= 15:
        return now.year + 1
    if now.month == 1 and now.day <= 14:
        return now.year
    return None


def new_year_line(now):
    """The greeting on the picker during the season."""
    year = new_year(now)
    if year is None:
        return ""
    if now.year == year:
        return "С Новым %d годом!" % year
    left = datetime.datetime(year, 1, 1) - now
    n = (datetime.date(year, 1, 1) - now.date()).days
    if n > 1:
        word = "день" if n % 10 == 1 and n != 11 else "дня" if n % 10 in (2, 3, 4) and n not in (12, 13, 14) else "дней"
        return "До Нового года %d %s" % (n, word)
    sec = int(math.ceil(left.total_seconds()))
    return "До Нового года %d:%02d:%02d" % (sec // 3600, sec // 60 % 60, sec % 60)


def touch_pair_request():
    write_text(os.path.join(RUN_DIR, "bt-pair-request"), str(int(time.time())))


def clear_pair_request():
    try:
        os.unlink(os.path.join(RUN_DIR, "bt-pair-request"))
    except OSError:
        pass


def read_bt_status():
    try:
        with open(os.path.join(RUN_DIR, "bt.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def efi_boot_entries():
    """Other OSes the firmware knows about (Windows, macOS/OpenCore, ...)."""
    try:
        out = subprocess.run(["efibootmgr"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    current = None
    entries = []
    for line in out.splitlines():
        if line.startswith("BootCurrent:"):
            current = line.split(":", 1)[1].strip()
        elif line.startswith("Boot") and line[4:8].isalnum() and len(line) > 9 and line[8] in "* ":
            num = line[4:8]
            active = line[8] == "*"
            label = line[9:].split("\t")[0].strip()
            low = label.lower()
            if not active or num == current:
                continue
            if any(k in low for k in ("windows", "opencore", "mac os", "macos", "ubuntu", "fedora", "bazzite", "steamos")):
                if "windows" in low:
                    label = "Windows"
                entries.append({"num": num, "label": label})
    return entries


# --------------------------------------------------------------------------
# greetd IPC
# --------------------------------------------------------------------------

class Greetd:
    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(30)
        self.sock.connect(path)

    def request(self, payload):
        data = json.dumps(payload).encode()
        self.sock.sendall(struct.pack("=I", len(data)) + data)
        hdr = self._recv(4)
        (length,) = struct.unpack("=I", hdr)
        return json.loads(self._recv(length))

    def _recv(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("greetd closed the connection")
            buf += chunk
        return buf

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def start_session(user, session_id, password_cb):
    """Returns None on success, or an error message."""
    path = os.environ.get("GREETD_SOCK")
    if not path:
        return "GREETD_SOCK не задан (запущено не из greetd)"
    g = Greetd(path)
    try:
        resp = g.request({"type": "create_session", "username": user})
        while resp.get("type") == "auth_message":
            kind = resp.get("auth_message_type")
            if kind in ("secret", "visible"):
                answer = password_cb(resp.get("auth_message", "Пароль:"))
                if answer is None:
                    g.request({"type": "cancel_session"})
                    return "Отменено"
            else:
                answer = None
            resp = g.request({"type": "post_auth_message_response", "response": answer})
        if resp.get("type") == "error":
            g.request({"type": "cancel_session"})
            return resp.get("description") or resp.get("error_type") or "ошибка входа"
        resp = g.request({
            "type": "start_session",
            "cmd": [SESSION_WRAPPER, session_id],
            "env": SESSION_ENV.get(session_id, []),
        })
        if resp.get("type") != "success":
            g.request({"type": "cancel_session"})
            return resp.get("description") or "не удалось запустить сессию"
        return None
    finally:
        g.close()


# --------------------------------------------------------------------------
# drawing helpers
# --------------------------------------------------------------------------

def find_font(bold=False):
    pattern = "Noto Sans:bold" if bold else "Noto Sans"
    try:
        path = subprocess.run(["fc-match", "-f", "%{file}", pattern], capture_output=True, text=True, timeout=3).stdout
        if path and os.path.exists(path):
            return path
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def parse_color(value, default):
    v = (value or "").strip().lstrip("#")
    if len(v) == 6:
        try:
            return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            pass
    return default


def cover(surface, size):
    """Scale `surface` to fill `size`, cropping the overflow (CSS object-fit: cover)."""
    sw, sh = surface.get_size()
    w, h = size
    f = max(w / sw, h / sh)
    nw, nh = max(w, int(sw * f + 0.5)), max(h, int(sh * f + 0.5))
    scaled = pygame.transform.smoothscale(surface.convert() if pygame.display.get_surface() else surface, (nw, nh))
    return scaled.subsurface(pygame.Rect((nw - w) // 2, (nh - h) // 2, w, h)).copy()


def blur(surface, factor=8):
    w, h = surface.get_size()
    small = pygame.transform.smoothscale(surface, (max(1, w // factor), max(1, h // factor)))
    return pygame.transform.smoothscale(small, (w, h))


def wrap(font, text, width):
    words, lines, cur = text.split(), [], ""
    for word in words:
        trial = (cur + " " + word).strip()
        if cur and font.size(trial)[0] > width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


VIDEO_EXT = (".mp4", ".webm", ".mkv", ".mov", ".gif", ".avi")


class VideoBackground:
    """Loops a video behind the UI: ffmpeg decodes to raw RGB frames on a pipe,
    a reader thread keeps the latest frame. Decoding is capped at 1080p and
    scaled up for bigger screens (cheap, and the pixel-art wallpapers stay crisp)."""

    def __init__(self, path, size, ffmpeg=None, panel=None):
        """panel: optional (width, (r, g, b), alpha 0-255, blur) — the side panel is blurred and
        tinted by ffmpeg itself, so the greeter only blits finished frames (cheap on the CPU)."""
        w, h = size
        f = min(1.0, 1920 / w, 1080 / h)
        self.size = (max(2, int(w * f) // 2 * 2), max(2, int(h * f) // 2 * 2))
        self.baked_panel = panel is not None
        self.screen_size = size
        self.frame = None
        self.serial = 0
        self.shown = -1
        self.surface = None
        self.alive = True
        ffmpeg = ffmpeg or os.environ.get("ARTEMEVOS_FFMPEG", "ffmpeg")
        dw, dh = self.size
        vf = "scale=%d:%d:force_original_aspect_ratio=increase:flags=bicubic,crop=%d:%d" % (dw, dh, dw, dh)
        if panel:
            pw, color, alpha, do_blur = panel
            pw = max(2, int(pw * f) // 2 * 2)
            if do_blur:
                # blur a quarter-size copy and stretch it back: looks the same behind a tinted
                # panel and costs a fraction of a full-size boxblur on every frame
                qw, qh = max(2, pw // 4), max(2, dh // 4)
                vf += (",split[bg][p];[p]crop=%d:%d:0:0,scale=%d:%d:flags=area,boxblur=%d:2,"
                       "scale=%d:%d:flags=bilinear[pb];[bg][pb]overlay=0:0") % (pw, dh, qw, qh, max(1, dh // 360), pw, dh)
            vf += ",drawbox=x=0:y=0:w=%d:h=%d:color=0x%02x%02x%02x@%.2f:t=fill" % ((pw, dh) + tuple(color) + (alpha / 255.0,))
        # Hand frames over in the screen's own byte order: then a frame is a plain memcpy into
        # a display-format surface instead of a per-pixel RGB swizzle on every blit.
        self.native = None
        disp = pygame.display.get_surface()
        pix = "rgb0"
        if disp is not None and disp.get_bitsize() == 32 and sys.byteorder == "little":
            # bgra/rgba (alpha = 255) so it is right whether or not the display has an alpha channel
            order = {(0xff0000, 0xff00, 0xff): "bgra", (0xff, 0xff00, 0xff0000): "rgba"}.get(tuple(disp.get_masks()[:3]))
            if order:
                probe = pygame.Surface(self.size, 0, disp)
                if probe.get_pitch() == self.size[0] * 4:
                    self.native, pix = probe, order
        self.pix_fmt = pix
        vf += ",format=" + pix
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-re", "-stream_loop", "-1",
               "-i", path, "-an", "-vf", vf, "-f", "rawvideo", "-"]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     stdin=subprocess.DEVNULL, preexec_fn=_die_with_parent)
        self.thread = threading.Thread(target=self._reader, daemon=True)
        self.thread.start()

    def _reader(self):
        n = self.size[0] * self.size[1] * 4
        out = self.proc.stdout
        while self.alive:
            frame = out.read(n)  # blocks until a whole frame is there (or EOF)
            if not frame or len(frame) < n:
                self.alive = False
                return
            self.frame = frame
            self.serial += 1

    def get(self):
        if self.serial != self.shown and self.frame is not None:
            self.shown = self.serial
            if self.native is not None:
                self.native.get_buffer().write(self.frame, 0)
                surf = self.native
            else:
                surf = pygame.image.frombuffer(self.frame, self.size, "RGBX")
            if self.size != self.screen_size:
                surf = pygame.transform.scale(surf, self.screen_size)
            self.surface = surf
        return self.surface

    def stop(self):
        self.alive = False
        try:
            self.proc.terminate()
            self.proc.wait(2)
        except Exception:
            pass
        try:
            self.proc.stdout.close()
        except Exception:
            pass


def _die_with_parent():
    try:
        import ctypes
        import signal
        ctypes.CDLL("libc.so.6").prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
    except Exception:
        pass


def make_background(size):
    """Smooth gradient + two soft glows, rendered small and upscaled (no banding)."""
    w, h = size
    sw, sh = 96, 54
    small = pygame.Surface((sw, sh))
    glows = (((0.82, 0.12), (137, 180, 250), 0.55), ((0.10, 0.95), (203, 166, 247), 0.45))
    for y in range(sh):
        base = lerp(BG_TOP, BG_BOTTOM, y / (sh - 1))
        for x in range(sw):
            c = list(base)
            for (gx, gy), gc, strength in glows:
                dx, dy = x / sw - gx, (y / sh - gy) * (h / w)
                f = max(0.0, 1.0 - math.hypot(dx, dy) / strength) ** 2 * 0.22
                c = [c[i] + (gc[i] - c[i]) * f for i in range(3)]
            small.set_at((x, y), tuple(int(v) for v in c))
    return pygame.transform.smoothscale(small, (w, h))


def draw_icon(surf, kind, rect, color):
    cx, cy = rect.center
    s = rect.width / 100.0
    lw = max(2, int(5 * s))
    if kind == "gamepad":
        body = pygame.Rect(0, 0, int(80 * s), int(46 * s))
        body.center = (cx, cy)
        pygame.draw.rect(surf, color, body, lw, border_radius=int(22 * s))
        # d-pad
        dx, dy = body.left + int(22 * s), cy
        pygame.draw.line(surf, color, (dx - 9 * s, dy), (dx + 9 * s, dy), lw)
        pygame.draw.line(surf, color, (dx, dy - 9 * s), (dx, dy + 9 * s), lw)
        # buttons
        bx = body.right - int(22 * s)
        for ox, oy in ((0, -8), (8, 0), (0, 8), (-8, 0)):
            pygame.draw.circle(surf, color, (int(bx + ox * s), int(cy + oy * s)), max(2, int(3.2 * s)))
    elif kind == "desktop":
        screen = pygame.Rect(0, 0, int(78 * s), int(50 * s))
        screen.center = (cx, cy - int(6 * s))
        pygame.draw.rect(surf, color, screen, lw, border_radius=int(6 * s))
        pygame.draw.line(surf, color, (cx, screen.bottom), (cx, screen.bottom + 12 * s), lw)
        pygame.draw.line(surf, color, (cx - 18 * s, screen.bottom + 13 * s), (cx + 18 * s, screen.bottom + 13 * s), lw)
        # windows inside
        pygame.draw.rect(surf, color, pygame.Rect(screen.left + 10 * s, screen.top + 10 * s, 26 * s, 18 * s), max(1, lw // 2), border_radius=int(3 * s))
        pygame.draw.rect(surf, color, pygame.Rect(screen.left + 40 * s, screen.top + 22 * s, 26 * s, 18 * s), max(1, lw // 2), border_radius=int(3 * s))
    elif kind == "tv":
        screen = pygame.Rect(0, 0, int(80 * s), int(50 * s))
        screen.center = (cx, cy + int(4 * s))
        pygame.draw.rect(surf, color, screen, lw, border_radius=int(8 * s))
        pygame.draw.line(surf, color, (cx, screen.top), (cx - 14 * s, screen.top - 16 * s), lw)
        pygame.draw.line(surf, color, (cx, screen.top), (cx + 14 * s, screen.top - 16 * s), lw)
        # play triangle
        pts = [(cx - 8 * s, cy - 6 * s), (cx - 8 * s, cy + 14 * s), (cx + 11 * s, cy + 4 * s)]
        pygame.draw.polygon(surf, color, pts)
    elif kind == "appletv":
        # the box and its remote
        box = pygame.Rect(0, 0, int(54 * s), int(34 * s))
        box.center = (cx - int(12 * s), cy + int(4 * s))
        pygame.draw.rect(surf, color, box, lw, border_radius=int(10 * s))
        pygame.draw.circle(surf, color, (box.right - int(11 * s), box.centery), max(2, int(2.6 * s)))
        remote = pygame.Rect(0, 0, int(18 * s), int(56 * s))
        remote.center = (cx + int(32 * s), cy)
        pygame.draw.rect(surf, color, remote, max(2, int(4 * s)), border_radius=int(7 * s))
        pygame.draw.circle(surf, color, (remote.centerx, remote.top + int(13 * s)), max(2, int(4 * s)))
    elif kind == "power":
        r = int(16 * s)
        pygame.draw.arc(surf, color, pygame.Rect(cx - r, cy - r, 2 * r, 2 * r), math.radians(120), math.radians(420), lw)
        pygame.draw.line(surf, color, (cx, cy - r - 2 * s), (cx, cy), lw)
    elif kind == "restart":
        r = int(16 * s)
        pygame.draw.arc(surf, color, pygame.Rect(cx - r, cy - r, 2 * r, 2 * r), math.radians(30), math.radians(330), lw)
        tip = (cx + r * math.cos(math.radians(30)), cy - r * math.sin(math.radians(30)))
        pygame.draw.polygon(surf, color, [tip, (tip[0] - 9 * s, tip[1] - 8 * s), (tip[0] + 5 * s, tip[1] - 10 * s)])
    elif kind == "palette":
        r = int(22 * s)
        pygame.draw.circle(surf, color, (cx, cy), r, lw)
        for a in (200, 270, 340):
            px, py = cx + 0.55 * r * math.cos(math.radians(a)), cy + 0.55 * r * math.sin(math.radians(a))
            pygame.draw.circle(surf, color, (int(px), int(py)), max(2, int(4 * s)))
        pygame.draw.circle(surf, color, (int(cx + 0.35 * r), int(cy + 0.5 * r)), max(2, int(5 * s)))
    elif kind == "os":
        g = int(13 * s)
        gap = max(2, int(3 * s))
        for ox in (-1, 0):
            for oy in (-1, 0):
                pygame.draw.rect(surf, color, pygame.Rect(cx + ox * (g + gap) + (gap // 2 if ox == 0 else -gap // 2),
                                                          cy + oy * (g + gap) + (gap // 2 if oy == 0 else -gap // 2), g, g))


# --------------------------------------------------------------------------
# the greeter
# --------------------------------------------------------------------------

class Greeter:
    def __init__(self, screen, cfg):
        self.screen = screen
        self.cfg = cfg
        self.w, self.h = screen.get_size()
        self.k = self.h / 1080.0
        self.user = default_user(cfg.get("user", ""))
        self.layout = cfg.get("layout", "cards").strip() or "cards"
        self.panel_alpha = self.default_panel_alpha = max(0, min(255, cfg.getint("panel_alpha", 150)))
        self.panel_blur = cfg.getboolean("panel_blur", True)
        self.video = None
        reg, bold = find_font(False), find_font(True)
        self.f_title = pygame.font.Font(bold, int(64 * self.k))
        self.f_card = pygame.font.Font(bold, int(40 * self.k))
        self.f_row = pygame.font.Font(bold, int(34 * self.k))
        self.f_sub = pygame.font.Font(reg, int(26 * self.k))
        self.f_small = pygame.font.Font(reg, int(22 * self.k))
        self.f_clock = pygame.font.Font(bold, int(48 * self.k))
        self.message_color = DANGER

        # look: an own background from the config wins; otherwise a theme (picked on this screen
        # with LB/RB and remembered, or `theme =` in the config)
        self.themes = []
        self.theme = None
        self.season = None
        self.deck = []
        own = cfg.get("background", "").strip() or cfg.get("background_still", "").strip()
        if not (own and os.path.exists(own)):
            self.themes = load_themes()
        if self.themes:
            # New Year themes come by themselves for the holidays. What is picked in that time is kept
            # apart, so the usual theme is back afterwards.
            year = new_year(datetime.datetime.now())
            auto = cfg.get("newyear", "auto").strip().lower() not in ("off", "false", "no", "0")
            self.season = year if auto and self.group("newyear") else None
            if self.season:
                self.theme_file = os.path.join(STATE_DIR, "theme-newyear-%d" % self.season)
                choice = read_text(self.theme_file) or "newyear"
            else:
                self.theme_file = os.path.join(STATE_DIR, "theme")
                choice = read_text(self.theme_file) or cfg.get("theme", "").strip()
            self.theme_choice = choice if self.group(choice) else None
            theme = next((t for t in self.themes if t["id"] == choice), None)
            if theme is None:
                theme = self.deal(read_text(os.path.join(STATE_DIR, "last-theme"))) if self.theme_choice else self.themes[0]
            self.apply_theme(theme)
        else:
            self.theme_choice = None
            self.accent = parse_color(cfg.get("accent"), ACCENT)
            self.panel_color = parse_color(cfg.get("panel_color"), CARD)
            self.bg = self.load_background(cfg.get("background", "").strip(), cfg.get("background_still", "").strip())
            self.set_title_font(cfg.get("title_font", "").strip())

        last = read_text(os.path.join(STATE_DIR, "last-session"))
        ids = [s["id"] for s in SESSIONS]
        self.focus_row = 0  # 0 = sessions, 1 = system buttons
        self.focus = ids.index(last) if last in ids else 0
        self.sys_focus = 0
        self.message = None
        self.message_until = 0
        self.launching = None
        self.controllers = {}
        self.joysticks = {}
        self.bt = {}
        self.bt_poll = 0
        self.pair_touch = 0
        self.repeat_dir = None
        self.repeat_at = 0
        self.axis_state = {}
        self.boot_entries = efi_boot_entries() if cfg.getboolean("show_boot_entries", True) else []
        self.system_buttons = [{"id": "reboot", "label": "Перезагрузка", "icon": "restart"},
                               {"id": "poweroff", "label": "Выключение", "icon": "power"}]
        if len(self.themes) > 1:
            self.system_buttons.insert(0, {"id": "theme", "label": self.theme_label(), "icon": "palette"})
        for e in self.boot_entries:
            self.system_buttons.append({"id": "boot:" + e["num"], "label": e["label"], "icon": "os"})
        self.autostart_deadline = None
        if cfg.getboolean("autostart_last", False) and last in ids:
            self.autostart_deadline = time.time() + cfg.getfloat("autostart_seconds", 5.0)
        self.card_rects = []
        self.sys_rects = []
        self.password_prompt = None
        self.status_y = 0

    def load_background(self, path, still_path):
        size = (self.w, self.h)
        still = None
        for p in (still_path, path):
            if p and os.path.exists(p) and not p.lower().endswith(VIDEO_EXT):
                try:
                    still = cover(pygame.image.load(p), size)
                    break
                except (pygame.error, OSError, ValueError):
                    pass
        if path and os.path.exists(path) and path.lower().endswith(VIDEO_EXT):
            try:
                panel = None
                if self.layout == "side":
                    panel = (self.panel_width(), self.panel_color, self.panel_alpha, self.panel_blur)
                self.video = VideoBackground(path, size, panel=panel)
            except OSError:
                self.video = None   # no ffmpeg: keep the still picture
        return still if still is not None else make_background(size)

    def set_title_font(self, path):
        if not (path and os.path.exists(path)):
            path = find_font(True)

        def fitted(px):
            # same line height whatever the font: Noto at 150 is ~205 px tall, the pixel font 150
            f = pygame.font.Font(path, px)
            h = f.size("0")[1]
            return pygame.font.Font(path, max(1, px * px // h)) if h > px else f
        self.f_bigclock = fitted(int(150 * self.k))
        self.f_logo = fitted(int(44 * self.k))
        # the text cache is keyed by id(font): a new font may get the id of a freed one
        self.__dict__.pop("_text_cache", None)

    # ---- wallpaper themes ----------------------------------------------
    def apply_theme(self, theme):
        if self.video:
            self.video.stop()
            self.video = None
        self.theme = theme
        self.change_at = time.time() + CHANGE_SECONDS
        self.accent = parse_color(theme["accent"], ACCENT)
        self.panel_color = parse_color(theme["panel_color"], CARD)
        self.panel_alpha = theme["panel_alpha"] if theme["panel_alpha"] is not None else self.default_panel_alpha
        self._panel_src = None
        self.bg = self.load_background(theme["video"], theme["still"])
        self.set_title_font(theme["font"])
        for b in getattr(self, "system_buttons", []):
            if b["id"] == "theme":
                b["label"] = self.theme_label()

    def group(self, choice):
        """The themes that `choice` changes between: "newyear", or "random" (New Year ones in season only)."""
        if choice == "newyear":
            return [t for t in self.themes if t["season"] == "newyear"]
        if choice == "random":
            return [t for t in self.themes if self.season or not t["season"]] or self.themes
        return []

    def deal(self, last):
        """The next theme of the group, shuffled: all of them come before one comes again."""
        group = self.group(self.theme_choice)
        self.deck = [t for t in self.deck if t in group]
        if not self.deck:
            self.deck = random.sample(group, len(group))
            if len(group) > 1 and self.deck[-1]["id"] == last:
                self.deck.insert(0, self.deck.pop())
        theme = self.deck.pop()
        write_text(os.path.join(STATE_DIR, "last-theme"), theme["id"])
        return theme

    def theme_label(self):
        if self.theme_choice == "newyear":
            return "Тема: новогодние (%s)" % self.theme["name"]
        if self.theme_choice == "random":
            return "Тема: случайная (%s)" % self.theme["name"]
        return "Тема: " + self.theme["name"]

    def cycle_theme(self, step):
        """LB/RB: the next theme. After the last one come "newyear" and "random", which change by themselves."""
        if len(self.themes) < 2:
            return
        self.autostart_deadline = None
        ids = [t["id"] for t in self.themes] + (["newyear"] if self.group("newyear") else []) + ["random"]
        nxt = ids[(ids.index(self.theme_choice or self.theme["id"]) + step) % len(ids)]
        if self.group(nxt):
            self.theme_choice, self.deck = nxt, []
            theme = self.deal(self.theme["id"])
        else:
            self.theme_choice = None
            theme = self.themes[ids.index(nxt)]
        write_text(self.theme_file, nxt)
        self.apply_theme(theme)
        self.notify(self.theme_label(), 3, self.accent)

    def panel_width(self):
        return int(min(self.w * 0.42, max(self.w * 0.32, 620 * self.k)))

    def stop(self):
        if self.video:
            self.video.stop()
            self.video = None

    # ---- actions -------------------------------------------------------
    def notify(self, text, seconds=4, color=None):
        self.message = text
        self.message_color = color or DANGER
        self.message_until = time.time() + seconds

    def launch(self, session_id):
        self.autostart_deadline = None
        title = next((s["title"] for s in SESSIONS if s["id"] == session_id), session_id)
        self.launching = title
        self.draw()
        pygame.display.flip()
        err = start_session(self.user, session_id, self.ask_password)
        if err is None:
            write_text(os.path.join(STATE_DIR, "last-session"), session_id)
            clear_pair_request()
            self.stop()
            return True
        self.launching = None
        self.notify("Не удалось запустить «%s»: %s" % (title, err), 8)
        return False

    def system_action(self, action):
        if action == "theme":
            self.cycle_theme(1)
            return
        if action == "reboot":
            subprocess.Popen(["systemctl", "reboot"])
        elif action == "poweroff":
            subprocess.Popen(["systemctl", "poweroff"])
        elif action.startswith("boot:"):
            num = action.split(":", 1)[1]
            r = subprocess.run(["sudo", "-n", "/usr/lib/artemevos/bootnext", num], capture_output=True, text=True)
            if r.returncode == 0:
                subprocess.Popen(["systemctl", "reboot"])
            else:
                self.notify("Не удалось выбрать загрузочную запись: " + (r.stderr.strip() or str(r.returncode)), 8)
                return
        self.launching = "Перезагрузка…" if action != "poweroff" else "Выключение…"

    def activate(self):
        if self.focus_row == 0:
            return self.launch(SESSIONS[self.focus]["id"])
        self.system_action(self.system_buttons[self.sys_focus]["id"])
        return False

    def move(self, dx, dy):
        self.autostart_deadline = None
        if self.layout == "side":
            # vertical list of modes, then a row of system buttons below it
            if self.focus_row == 0:
                if dy > 0 and self.focus == len(SESSIONS) - 1:
                    self.focus_row = 1
                elif dy:
                    self.focus = max(0, min(len(SESSIONS) - 1, self.focus + dy))
                elif dx:
                    self.focus = (self.focus + dx) % len(SESSIONS)
            else:
                if dy < 0:
                    self.focus_row = 0
                elif dx:
                    self.sys_focus = (self.sys_focus + dx) % len(self.system_buttons)
            return
        if dy:
            self.focus_row = max(0, min(1, self.focus_row + dy))
        if dx:
            if self.focus_row == 0:
                self.focus = (self.focus + dx) % len(SESSIONS)
            else:
                self.sys_focus = (self.sys_focus + dx) % len(self.system_buttons)

    # ---- password fallback (users outside nopasswdlogin) ---------------
    def ask_password(self, prompt):
        self.password_prompt = {"prompt": prompt, "text": ""}
        pygame.key.start_text_input()
        clock = pygame.time.Clock()
        try:
            while True:
                for ev in pygame.event.get():
                    if ev.type == pygame.QUIT:
                        return None
                    if ev.type == pygame.TEXTINPUT:
                        self.password_prompt["text"] += ev.text
                    elif ev.type == pygame.KEYDOWN:
                        if ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                            return self.password_prompt["text"]
                        if ev.key == pygame.K_ESCAPE:
                            return None
                        if ev.key == pygame.K_BACKSPACE:
                            self.password_prompt["text"] = self.password_prompt["text"][:-1]
                    elif ev.type == pygame.CONTROLLERBUTTONDOWN and ev.button == pygame.CONTROLLER_BUTTON_B:
                        return None
                self.draw()
                pygame.display.flip()
                clock.tick(30)
        finally:
            pygame.key.stop_text_input()
            self.password_prompt = None

    # ---- input ---------------------------------------------------------
    def handle(self, ev):
        """Returns True when a session was started and the greeter should exit."""
        if ev.type == pygame.QUIT:
            return True
        if ev.type == pygame.KEYDOWN:
            if ev.key in (pygame.K_LEFT, pygame.K_a):
                self.move(-1, 0)
            elif ev.key in (pygame.K_RIGHT, pygame.K_d):
                self.move(1, 0)
            elif ev.key in (pygame.K_UP, pygame.K_w):
                self.move(0, -1)
            elif ev.key in (pygame.K_DOWN, pygame.K_s, pygame.K_TAB):
                self.move(0, 1)
            elif ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                return self.activate()
            elif ev.key == pygame.K_ESCAPE:
                self.focus_row = 0
            elif ev.key in (pygame.K_PAGEDOWN, pygame.K_t):
                self.cycle_theme(1)
            elif ev.key == pygame.K_PAGEUP:
                self.cycle_theme(-1)
            elif pygame.K_1 <= ev.key <= pygame.K_9:
                idx = ev.key - pygame.K_1
                if idx < len(SESSIONS):
                    self.focus_row, self.focus = 0, idx
                    return self.activate()
        elif ev.type in (pygame.JOYDEVICEADDED, pygame.CONTROLLERDEVICEADDED):
            self.add_device(ev.device_index)
        elif ev.type in (pygame.JOYDEVICEREMOVED, pygame.CONTROLLERDEVICEREMOVED):
            iid = getattr(ev, "instance_id", None)
            self.controllers.pop(iid, None)
            self.joysticks.pop(iid, None)
        elif ev.type == pygame.CONTROLLERBUTTONDOWN:
            b = ev.button
            if b == pygame.CONTROLLER_BUTTON_DPAD_LEFT:
                self.move(-1, 0); self.start_repeat((-1, 0))
            elif b == pygame.CONTROLLER_BUTTON_DPAD_RIGHT:
                self.move(1, 0); self.start_repeat((1, 0))
            elif b == pygame.CONTROLLER_BUTTON_DPAD_UP:
                self.move(0, -1)
            elif b == pygame.CONTROLLER_BUTTON_DPAD_DOWN:
                self.move(0, 1)
            elif b in (pygame.CONTROLLER_BUTTON_A, pygame.CONTROLLER_BUTTON_START):
                return self.activate()
            elif b == pygame.CONTROLLER_BUTTON_B:
                self.focus_row = 0
            elif b == pygame.CONTROLLER_BUTTON_RIGHTSHOULDER:
                self.cycle_theme(1)
            elif b == pygame.CONTROLLER_BUTTON_LEFTSHOULDER:
                self.cycle_theme(-1)
        elif ev.type == pygame.CONTROLLERBUTTONUP:
            self.repeat_dir = None
        elif ev.type == pygame.CONTROLLERAXISMOTION:
            if ev.axis in (pygame.CONTROLLER_AXIS_LEFTX, pygame.CONTROLLER_AXIS_LEFTY):
                v = ev.value / 32767.0
                prev = self.axis_state.get(ev.axis, 0)
                cur = -1 if v < -0.6 else (1 if v > 0.6 else 0)
                if cur != prev:
                    self.axis_state[ev.axis] = cur
                    if cur:
                        d = (cur, 0) if ev.axis == pygame.CONTROLLER_AXIS_LEFTX else (0, cur)
                        self.move(*d)
                        if d[0]:
                            self.start_repeat(d)
                    else:
                        self.repeat_dir = None
        elif ev.type == pygame.JOYHATMOTION:
            # gamepads without an SDL mapping (mapped ones are handled above)
            if ev.instance_id in self.controllers:
                return False
            x, y = ev.value
            if x or y:
                self.move(x, -y)
        elif ev.type == pygame.JOYBUTTONDOWN:
            if ev.instance_id not in self.controllers and ev.button == 0:
                return self.activate()
        elif ev.type == pygame.MOUSEMOTION:
            self.hover(ev.pos)
        elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            if self.hover(ev.pos):
                return self.activate()
        return False

    def add_device(self, index):
        try:
            from pygame._sdl2 import controller
            if controller.is_controller(index):
                c = controller.Controller(index)
                iid = c.as_joystick().get_instance_id()
                self.controllers.setdefault(iid, c)
                return
        except Exception:
            pass
        try:
            j = pygame.joystick.Joystick(index)
            self.joysticks.setdefault(j.get_instance_id(), j)
        except Exception:
            pass

    def start_repeat(self, d):
        self.repeat_dir = d
        self.repeat_at = time.time() + 0.45

    def hover(self, pos):
        for i, r in enumerate(self.card_rects):
            if r.collidepoint(pos):
                self.focus_row, self.focus = 0, i
                self.autostart_deadline = None
                return True
        for i, r in enumerate(self.sys_rects):
            if r.collidepoint(pos):
                self.focus_row, self.sys_focus = 1, i
                self.autostart_deadline = None
                return True
        return False

    def tick(self):
        now = time.time()
        if self.repeat_dir and now >= self.repeat_at:
            self.move(*self.repeat_dir)
            self.repeat_at = now + 0.18
        if now - self.pair_touch > 10:
            touch_pair_request()
            self.pair_touch = now
        if now - self.bt_poll > 1:
            self.bt = read_bt_status()
            self.bt_poll = now
        if self.autostart_deadline and now >= self.autostart_deadline:
            return self.launch(SESSIONS[self.focus]["id"])
        if self.theme_choice == "newyear" and now >= self.change_at and not self.launching:
            self.apply_theme(self.deal(self.theme["id"]))
        return False

    # ---- drawing -------------------------------------------------------
    def text(self, font, s, color, pos, anchor="topleft"):
        # antialiased text is the most expensive part of a frame: keep the rendered strings
        cache = self.__dict__.setdefault("_text_cache", {})
        key = (id(font), s, tuple(color))
        img = cache.get(key)
        if img is None:
            if len(cache) > 300:
                cache.clear()
            img = cache[key] = font.render(s, True, color)
        r = img.get_rect(**{anchor: pos})
        self.screen.blit(img, r)
        return r

    def background(self):
        if self.video:
            frame = self.video.get()
            if frame is not None:
                return frame
        return self.bg

    def bt_lines(self):
        names = []
        for c in list(self.controllers.values()) + list(self.joysticks.values()):
            try:
                names.append(c.name if hasattr(c, "name") and isinstance(c.name, str) else c.get_name())
            except Exception:
                pass
        bt = self.bt or {}
        lines = []
        if not bt:
            lines.append(("Bluetooth: служба недоступна", FG_DIM))
        elif not bt.get("powered"):
            lines.append(("Bluetooth выключен или адаптер не найден", DANGER))
        else:
            pairing = [d for d in bt.get("devices", []) if d.get("state") == "pairing"]
            if pairing:
                lines.append(("Сопряжение: " + ", ".join(d["name"] for d in pairing) + "…", self.accent))
            else:
                lines.append(("Bluetooth: переведите геймпад в режим сопряжения — он подключится сам", FG_DIM))
        connected = [d["name"] for d in bt.get("devices", []) if d.get("connected")]
        allnames = sorted(set(names) | set(connected))
        if allnames:
            lines.append(("Геймпады: " + ", ".join(allnames), FG))
        return lines

    def draw(self):
        bg = self.background()
        self.screen.blit(bg, (0, 0))
        if self.layout == "side":
            self.draw_side(bg)
        else:
            self.draw_cards()
        self.draw_overlay()

    def draw_side(self, bg):
        """Left panel over the (video) wallpaper — the look of sddm-astronaut 'hyprland_kath'."""
        k, scr = self.k, self.screen
        pw = self.panel_width()
        panel = pygame.Rect(0, 0, pw, self.h)
        if not (self.video and self.video.baked_panel and bg is not self.bg):
            # still picture / gradient: blur + tint once and keep it
            if getattr(self, "_panel_src", None) is not bg:
                surf = blur(bg.subsurface(panel)) if self.panel_blur else bg.subsurface(panel).copy()
                veil = pygame.Surface(panel.size, pygame.SRCALPHA)
                veil.fill(self.panel_color + (self.panel_alpha,))
                surf.blit(veil, (0, 0))
                self._panel_src, self._panel_img = bg, surf
            scr.blit(self._panel_img, panel)

        pad = int(56 * k)
        inner = pw - 2 * pad
        acc = self.accent
        dark = (0, 0, 85)
        now = datetime.datetime.now()
        r = self.text(self.f_bigclock, now.strftime("%H:%M"), acc, (pad, int(40 * k)))
        r = self.text(self.f_sub, "%s, %d %s" % (WEEKDAYS[now.weekday()], now.day, MONTHS[now.month - 1]),
                      acc, (pad + int(4 * k), r.bottom - int(6 * k)))
        y = r.bottom + int(56 * k)
        self.status_y = y - int(28 * k)

        # mode list
        self.card_rects = []
        rh, rgap, rad = int(90 * k), int(12 * k), int(20 * k)  # four modes and the footer fit in 1080 lines
        t = time.time()
        for i, s in enumerate(SESSIONS):
            focused = self.focus_row == 0 and i == self.focus
            rect = pygame.Rect(pad, y, inner, rh)
            self.card_rects.append(rect)
            if focused:
                pulse = 0.6 + 0.4 * (1 + math.sin(t * 3)) / 2
                for layer in range(4, 0, -1):
                    spread = int(layer * 5 * k)
                    glow = pygame.Surface((rect.width + 2 * spread, rect.height + 2 * spread), pygame.SRCALPHA)
                    pygame.draw.rect(glow, acc + (int(16 * pulse),), glow.get_rect(), border_radius=rad + spread)
                    scr.blit(glow, (rect.x - spread, rect.y - spread))
                pygame.draw.rect(scr, acc, rect, border_radius=rad)
            else:
                box = pygame.Surface(rect.size, pygame.SRCALPHA)
                pygame.draw.rect(box, (17, 17, 17, 150), box.get_rect(), border_radius=rad)
                scr.blit(box, rect)
            fg = dark if focused else FG
            ir = pygame.Rect(0, 0, int(rh * 0.72), int(rh * 0.72))
            ir.center = (rect.left + int(rh * 0.62), rect.centery)
            draw_icon(scr, s["icon"], ir, dark if focused else acc)
            tx = ir.right + int(22 * k)
            self.text(self.f_row, s["title"], fg, (tx, rect.centery + int(4 * k)), "bottomleft")
            self.text(self.f_small, s["subtitle"], dark if focused else FG_DIM, (tx, rect.centery + int(8 * k)), "topleft")
            self.text(self.f_small, str(i + 1), dark if focused else FG_DIM, (rect.right - int(22 * k), rect.centery), "midright")
            y += rh + rgap

        # system buttons: round icons, the focused one is labelled
        self.sys_rects = []
        bs, bgap = int(72 * k), int(18 * k)
        by = y + int(22 * k)
        for i, b in enumerate(self.system_buttons):
            focused = self.focus_row == 1 and i == self.sys_focus
            rect = pygame.Rect(pad + i * (bs + bgap), by, bs, bs)
            self.sys_rects.append(rect)
            col = (DANGER if b["id"] == "poweroff" else acc) if focused else None
            if col:
                pygame.draw.circle(scr, col, rect.center, bs // 2)
            else:
                circ = pygame.Surface(rect.size, pygame.SRCALPHA)
                pygame.draw.circle(circ, (17, 17, 17, 150), (bs // 2, bs // 2), bs // 2)
                scr.blit(circ, rect)
            draw_icon(scr, b["icon"], rect.inflate(int(16 * k), int(16 * k)), dark if focused else FG)
        if self.focus_row == 1:
            b = self.system_buttons[self.sys_focus]
            self.text(self.f_sub, b["label"], acc, (self.sys_rects[-1].right + int(24 * k), by + bs // 2), "midleft")

        # footer: logo, bluetooth, hints
        fy = self.h - pad
        hint = "A — выбрать · крестовина — навигация · 1–4 — быстрый выбор"
        if len(self.themes) > 1:
            hint += " · LB/RB — тема"
        hint = wrap(self.f_small, hint, inner)
        for i, l in enumerate(reversed(hint)):
            self.text(self.f_small, l, FG_DIM, (pad, fy - i * int(30 * k)), "bottomleft")
        fy -= len(hint) * int(30 * k) + int(16 * k)
        lines = []
        for s, col in self.bt_lines():
            lines += [(l, col) for l in wrap(self.f_small, s, inner)]
        for i, (s, col) in enumerate(reversed(lines)):
            self.text(self.f_small, s, col, (pad, fy - i * int(30 * k)), "bottomleft")
        fy -= len(lines) * int(30 * k) + int(14 * k)
        r = self.text(self.f_logo, "artemev", FG, (pad, fy), "bottomleft")
        self.text(self.f_logo, "OS", acc, (r.right, r.bottom), "bottomleft")
        self.logo_rect = r

    def draw_cards(self):
        k = self.k
        scr = self.screen
        pad = int(64 * k)

        # header
        r = self.text(self.f_title, "artemev", FG, (pad, pad))
        self.text(self.f_title, "OS", ACCENT, (r.right, r.top))
        self.text(self.f_sub, "Выберите режим, %s" % self.user, FG_DIM, (pad, r.bottom + int(6 * k)))
        now = datetime.datetime.now()
        cr = self.text(self.f_clock, now.strftime("%H:%M"), FG, (self.w - pad, pad), "topright")
        self.text(self.f_small, "%s, %d %s" % (WEEKDAYS[now.weekday()], now.day, MONTHS[now.month - 1]),
                  FG_DIM, (self.w - pad, cr.bottom + int(4 * k)), "topright")

        # session cards
        n = len(SESSIONS)
        cw, ch = int(400 * k), int(440 * k)
        gap = int(48 * k)
        total = n * cw + (n - 1) * gap
        if total > self.w - 2 * pad:
            scale = (self.w - 2 * pad) / total
            cw, gap = int(cw * scale), int(gap * scale)
            total = n * cw + (n - 1) * gap
        x0 = (self.w - total) // 2
        y0 = int(self.h * 0.5 - ch / 2)
        self.card_rects = []
        t = time.time()
        for i, s in enumerate(SESSIONS):
            focused = self.focus_row == 0 and i == self.focus
            rect = pygame.Rect(x0 + i * (cw + gap), y0, cw, ch)
            if focused:
                grow = int(14 * k)
                rect = rect.inflate(grow * 2, grow * 2)
                pulse = 0.7 + 0.3 * (1 + math.sin(t * 3)) / 2
                for layer in range(6, 0, -1):
                    spread = int(layer * 6 * k)
                    glow = pygame.Surface((rect.width + 2 * spread, rect.height + 2 * spread), pygame.SRCALPHA)
                    pygame.draw.rect(glow, s["accent"] + (int(14 * pulse),), glow.get_rect(),
                                     border_radius=int(28 * k) + spread)
                    scr.blit(glow, (rect.x - spread, rect.y - spread))
            self.card_rects.append(rect)
            pygame.draw.rect(scr, CARD_FOCUS if focused else CARD, rect, border_radius=int(28 * k))
            if focused:
                pygame.draw.rect(scr, s["accent"], rect, max(2, int(4 * k)), border_radius=int(28 * k))
            icon_rect = pygame.Rect(0, 0, int(cw * 0.55), int(cw * 0.55))
            icon_rect.center = (rect.centerx, rect.top + int(ch * 0.38))
            draw_icon(scr, s["icon"], icon_rect, s["accent"] if focused else FG_DIM)
            self.text(self.f_card, s["title"], FG, (rect.centerx, rect.top + int(ch * 0.70)), "center")
            self.text(self.f_sub, s["subtitle"], FG_DIM, (rect.centerx, rect.top + int(ch * 0.82)), "center")
            self.text(self.f_small, str(i + 1), FG_DIM, (rect.left + int(22 * k), rect.top + int(16 * k)))

        # system buttons
        self.sys_rects = []
        bh = int(64 * k)
        widths = [int(self.f_sub.size(b["label"])[0] + 110 * k) for b in self.system_buttons]
        bgap = int(20 * k)
        bx = (self.w - (sum(widths) + bgap * (len(widths) - 1))) // 2
        by = y0 + ch + int(70 * k)
        for i, b in enumerate(self.system_buttons):
            focused = self.focus_row == 1 and i == self.sys_focus
            rect = pygame.Rect(bx, by, widths[i], bh)
            bx += widths[i] + bgap
            self.sys_rects.append(rect)
            pygame.draw.rect(scr, CARD_FOCUS if focused else CARD, rect, border_radius=bh // 2)
            if focused:
                pygame.draw.rect(scr, DANGER if b["id"] == "poweroff" else ACCENT, rect, max(2, int(3 * k)), border_radius=bh // 2)
            ir = pygame.Rect(rect.left + int(14 * k), rect.top + int(8 * k), bh - int(16 * k), bh - int(16 * k))
            draw_icon(scr, b["icon"], ir, FG if focused else FG_DIM)
            self.text(self.f_sub, b["label"], FG if focused else FG_DIM, (ir.right + int(12 * k), rect.centery), "midleft")

        # footer: controllers + bluetooth
        fy = self.h - pad
        for i, (s, col) in enumerate(reversed(self.bt_lines())):
            self.text(self.f_small, s, col, (pad, fy - i * int(32 * k)), "bottomleft")
        self.text(self.f_small, "A / Enter — выбрать    крестовина / стрелки — навигация    1–3 — быстрый выбор",
                  FG_DIM, (self.w - pad, fy), "bottomright")
        self.status_y = y0 - int(50 * k)

    def draw_overlay(self):
        k, scr = self.k, self.screen
        if self.layout == "side":
            pad = int(56 * k)
            pw = self.panel_width()
            msg = None
            if self.message and time.time() < self.message_until:
                msg = (self.message, self.message_color)
            elif self.autostart_deadline:
                left = max(0, int(math.ceil(self.autostart_deadline - time.time())))
                msg = ("Автозапуск через %d с — любая кнопка отменит" % left, self.accent)
            elif self.season:
                line = new_year_line(datetime.datetime.now())
                msg = (line, FG) if line else None
            if msg:
                lines = wrap(self.f_small, msg[0], pw - 2 * pad)
                for i, l in enumerate(reversed(lines)):
                    self.text(self.f_small, l, msg[1], (pad, self.status_y + int(16 * k) - i * int(28 * k)), "bottomleft")
        else:
            if self.autostart_deadline:
                left = max(0, int(math.ceil(self.autostart_deadline - time.time())))
                self.text(self.f_sub, "Автозапуск через %d с — нажмите любую кнопку для выбора" % left, ACCENT,
                          (self.w // 2, self.status_y), "center")
            if self.message and time.time() < self.message_until:
                self.text(self.f_sub, self.message, self.message_color, (self.w // 2, self.status_y), "center")

        if self.password_prompt or self.launching:
            veil = pygame.Surface((self.w, self.h), pygame.SRCALPHA)
            veil.fill((10, 10, 18, 200))
            scr.blit(veil, (0, 0))
            if self.password_prompt:
                p = self.password_prompt
                self.text(self.f_card, p["prompt"], FG, (self.w // 2, self.h // 2 - int(50 * k)), "center")
                box = pygame.Rect(0, 0, int(600 * k), int(70 * k))
                box.center = (self.w // 2, self.h // 2 + int(30 * k))
                pygame.draw.rect(scr, CARD_FOCUS, box, border_radius=int(14 * k))
                pygame.draw.rect(scr, self.accent, box, 2, border_radius=int(14 * k))
                self.text(self.f_card, "•" * len(p["text"]), FG, box.center, "center")
            else:
                self.text(self.f_title, self.launching, FG, (self.w // 2, self.h // 2 - int(20 * k)), "center")
                dots = "•" * (1 + int(time.time() * 3) % 3)
                self.text(self.f_card, dots, self.accent, (self.w // 2, self.h // 2 + int(60 * k)), "center")


def main():
    pygame.display.init()
    pygame.font.init()
    pygame.joystick.init()
    try:
        from pygame._sdl2 import controller
        controller.init()
    except Exception:
        pass
    flags = pygame.FULLSCREEN
    size = (0, 0)
    if os.environ.get("ARTEMEVOS_GREETER_WINDOW"):
        flags = 0
        size = tuple(int(x) for x in os.environ["ARTEMEVOS_GREETER_WINDOW"].split("x"))
    screen = pygame.display.set_mode(size, flags)
    pygame.display.set_caption("artemevOS")
    pygame.mouse.set_visible(True)

    cfg = load_config()
    greeter = Greeter(screen, cfg)

    # Steam "Switch to Desktop" / GNOME "Game mode" leave a one-shot request.
    nxt = take_next_session()
    if nxt and nxt != "menu" and any(s["id"] == nxt for s in SESSIONS):
        if greeter.launch(nxt):
            greeter.stop()
            return 0

    touch_pair_request()
    clock = pygame.time.Clock()
    last_draw = 0.0
    last_frame = -1
    try:
        while True:
            dirty = False
            for ev in pygame.event.get():
                dirty = True
                if greeter.handle(ev):
                    return 0
            if greeter.tick():
                return 0
            now = time.time()
            serial = greeter.video.serial if greeter.video else -1
            # new video frame, input, or ~10 fps for the focus glow / clock
            if dirty or serial != last_frame or now - last_draw > 0.1:
                last_frame, last_draw = serial, now
                greeter.draw()
                pygame.display.flip()
            clock.tick(60)
    finally:
        greeter.stop()


if __name__ == "__main__":
    sys.exit(main())
