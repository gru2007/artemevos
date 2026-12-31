#!/usr/bin/env python3
"""tvOS mode: Apple TV on the whole screen, driven with a gamepad.

Runs inside cage (tvos-session). The first start asks where to put tvOS and downloads it from
Apple; later starts boot the Apple TV and show its picture. Select+Start opens the menu.
Exits with 0 when the user goes back to the mode picker.
"""
import io
import os
import subprocess
import signal
import sys
import threading
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
os.environ.setdefault("SDL_GAMECONTROLLER_USE_BUTTON_LABELS", "0")
os.environ.setdefault("SDL_RENDER_SCALE_QUALITY", "1")
import pygame  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
import device  # noqa: E402

FG, DIM = (240, 242, 250), (160, 165, 185)
BG, PANEL, FOCUS = (12, 13, 20), (28, 30, 44), (240, 242, 250)
ACCENT, WARN = (137, 180, 250), (243, 139, 168)

# USB HID keyboard usages; SDL scancodes are the same numbers
RIGHT, LEFT, DOWN, UP = 79, 80, 81, 82
MENU_KEY = 67  # F10


# --------------------------------------------------------------------------
# gamepad -> Siri Remote / game controller
# --------------------------------------------------------------------------

class Pad:
    """Turns one gamepad's events into input lines for tvOS."""
    REMOTE = {
        "a": "button select", "b": "button menu", "x": "button playpause", "start": "button playpause",
        "y": "button tv", "guide": "button tv", "back": "button tv",
        "up": "key %d" % UP, "down": "key %d" % DOWN, "left": "key %d" % LEFT, "right": "key %d" % RIGHT,
    }
    GAME = {
        "a": "gamepad a", "b": "gamepad b", "x": "gamepad x", "y": "gamepad y",
        "leftshoulder": "gamepad l1", "rightshoulder": "gamepad r1",
        "lefttrigger": "gamepad l2", "righttrigger": "gamepad r2",
        "up": "gamepad up", "down": "gamepad down", "left": "gamepad left", "right": "gamepad right",
        "start": "button menu", "guide": "button tv", "back": "button tv",
    }

    def __init__(self, send, mode="remote"):
        self.send = send
        self.mode = mode
        self.held = {}      # button -> the command that must be released
        self.stick = None   # direction the left stick holds as an arrow
        self.axes = {"leftx": 0.0, "lefty": 0.0, "rightx": 0.0, "righty": 0.0}
        self.sent = {}

    @staticmethod
    def line(command, down):
        kind, name = command.split(" ", 1)
        state = "down" if down else "up"
        return "key %s %s" % (state, name) if kind == "key" else "%s %s %s" % (kind, name, state)

    def button(self, name, down):
        if down:
            command = (self.GAME if self.mode == "game" else self.REMOTE).get(name)
            if command and name not in self.held:
                self.held[name] = command
                self.send(self.line(command, True))
        elif name in self.held:
            self.send(self.line(self.held.pop(name), False))

    def axis(self, name, value):
        if name in ("lefttrigger", "righttrigger"):
            # with hysteresis, so a trigger resting near the threshold does not flutter
            if value > 0.5:
                self.button(name, True)
            elif value < 0.3:
                self.button(name, False)
            return
        if name not in self.axes:
            return
        self.axes[name] = value
        if self.mode == "game":
            self._send_stick("left" if name.startswith("left") else "right")
        elif name.startswith("left"):
            self._stick_as_arrows()

    def _send_stick(self, side):
        x, y = self.axes[side + "x"], self.axes[side + "y"]
        if x * x + y * y < 0.0225:
            x = y = 0.0
        value = (round(x, 2), round(-y, 2) + 0.0)  # + 0.0: no "-0.000"; tvOS: y grows upwards
        if self.sent.get(side) != value:
            self.sent[side] = value
            self.send("gamepad stick %s %.3f %.3f" % (side, value[0], value[1]))

    def _stick_as_arrows(self):
        x, y = self.axes["leftx"], self.axes["lefty"]
        want = None
        need = 0.35 if self.stick else 0.6
        if max(abs(x), abs(y)) > need:
            want = ("right" if x > 0 else "left") if abs(x) > abs(y) else ("down" if y > 0 else "up")
        if want != self.stick:
            if self.stick:
                self.button("stick", False)
            self.stick = want
            if want:
                self.held["stick"] = self.REMOTE[want]
                self.send(self.line(self.REMOTE[want], True))

    def release(self):
        """Let go of everything: on a mode change, for the menu, when the gamepad is gone."""
        for command in self.held.values():
            self.send(self.line(command, False))
        self.held.clear()
        self.stick = None
        for side, value in list(self.sent.items()):
            if value != (0.0, 0.0):
                self.send("gamepad stick %s 0.000 0.000" % side)
        self.sent.clear()

    def set_mode(self, mode):
        self.release()
        self.mode = mode


BUTTONS = {
    "CONTROLLER_BUTTON_A": "a", "CONTROLLER_BUTTON_B": "b", "CONTROLLER_BUTTON_X": "x", "CONTROLLER_BUTTON_Y": "y",
    "CONTROLLER_BUTTON_BACK": "back", "CONTROLLER_BUTTON_GUIDE": "guide", "CONTROLLER_BUTTON_START": "start",
    "CONTROLLER_BUTTON_LEFTSHOULDER": "leftshoulder", "CONTROLLER_BUTTON_RIGHTSHOULDER": "rightshoulder",
    "CONTROLLER_BUTTON_DPAD_UP": "up", "CONTROLLER_BUTTON_DPAD_DOWN": "down",
    "CONTROLLER_BUTTON_DPAD_LEFT": "left", "CONTROLLER_BUTTON_DPAD_RIGHT": "right",
}
BUTTONS = {getattr(pygame, k): v for k, v in BUTTONS.items()}
AXES = {
    "CONTROLLER_AXIS_LEFTX": "leftx", "CONTROLLER_AXIS_LEFTY": "lefty", "CONTROLLER_AXIS_RIGHTX": "rightx",
    "CONTROLLER_AXIS_RIGHTY": "righty", "CONTROLLER_AXIS_TRIGGERLEFT": "lefttrigger",
    "CONTROLLER_AXIS_TRIGGERRIGHT": "righttrigger",
}
AXES = {getattr(pygame, k): v for k, v in AXES.items()}


class Combo:
    """Select+Start. Select and Start act on release, so the pair never reaches tvOS."""
    KEYS = ("back", "start")

    def __init__(self):
        self.down = set()
        self.used = False

    def event(self, name, down):
        """'menu' when the pair is complete, a button name to tap, or None; not for other buttons."""
        if down:
            self.down.add(name)
            if len(self.down) == 2:
                self.used = True
                return "menu"
            return None
        self.down.discard(name)
        tap = None if self.used else name
        if not self.down:
            self.used = False
        return tap


# --------------------------------------------------------------------------
# drawing
# --------------------------------------------------------------------------

def find_font(bold):
    try:
        path = subprocess.run(["fc-match", "-f", "%{file}", "Noto Sans:bold" if bold else "Noto Sans"],
                              capture_output=True, text=True, timeout=3).stdout
        return path if path and os.path.exists(path) else None
    except (OSError, subprocess.SubprocessError):
        return None


def wrap(font, text, width):
    lines = []
    for part in text.split("\n"):
        cur = ""
        for word in part.split():
            trial = (cur + " " + word).strip()
            if cur and font.size(trial)[0] > width:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        lines.append(cur)
    return lines


def qr_surface(text, size):
    """A QR code of `text`, or None without qrencode."""
    try:
        png = subprocess.run(["qrencode", "-t", "PNG", "-o", "-", "-s", "12", "-m", "3", text],
                             capture_output=True, timeout=5, check=True).stdout
        img = pygame.image.load(io.BytesIO(png), "qr.png")
        return pygame.transform.scale(img, (size, size))
    except (OSError, subprocess.SubprocessError, pygame.error):
        return None


class App:
    def __init__(self):
        self.cfg = common.load_config()
        self.sim = common.Sim(self.cfg)
        pygame.display.init()
        pygame.font.init()
        pygame.joystick.init()
        from pygame._sdl2 import controller, video
        controller.init()
        self.controller_api, self.video = controller, video
        size = os.environ.get("ARTEMEVOS_TVOS_WINDOW")
        if size:
            self.window = video.Window("tvOS", size=tuple(int(x) for x in size.split("x")))
        else:
            info = pygame.display.Info()
            self.window = video.Window("tvOS", size=(info.current_w, info.current_h), fullscreen_desktop=True)
        self.renderer = video.Renderer(self.window, vsync=True)
        pygame.mouse.set_visible(False)
        self.resize()
        self.hid = common.Hid(self.sim.hid_path)
        self.ring = common.Ring(self.sim.ring_path)
        self.screen_tex = None      # tvOS picture
        self.torn = 0               # frames in a row that were overwritten while they were copied
        self.screen_rect = None
        self.ui_tex = None          # our own screens and the menu
        self.ui_key = None
        self.pads = {}              # instance id -> (controller, Pad, Combo)
        self.pad_mode = self.wanted_pad_mode()
        self.focus = 0
        self.menu = False
        self.web_link = common.web_url(self.cfg)
        self.toast_text, self.toast_until = None, 0.0
        self.qr = {}
        self.repeat = None
        self.exit = False
        self.job = None             # what runs in the background: device.Job
        self.view = None            # welcome | work | tv | error
        self.keys_down = set()
        self.off = False
        threading.Thread(target=self.watch, daemon=True).start()
        self.start()

    def wanted_pad_mode(self):
        # Apple's firmware gets no game controller from x86Sim yet
        return "game" if self.cfg["gamepad"] == "game" and not self.sim.retail else "remote"

    def resize(self):
        self.w, self.h = self.window.size
        self.k = self.h / 1080.0
        reg, bold = find_font(False), find_font(True)
        self.f_title = pygame.font.Font(bold, int(56 * self.k))
        self.f_item = pygame.font.Font(bold, int(32 * self.k))
        self.f_text = pygame.font.Font(reg, int(28 * self.k))
        self.f_small = pygame.font.Font(reg, int(23 * self.k))

    # ---- what happens ---------------------------------------------------
    def start(self):
        """Pick the first screen: set up tvOS, or boot it."""
        self.focus = 0
        if device.ready(self.sim):
            self.boot()
        elif self.sim.custom and not os.path.isdir(self.sim.data):
            self.fail("Диск с tvOS не подключён: %s" % self.sim.data)
        else:
            self.places = device.places(self.sim)
            self.view = "welcome"

    def boot(self):
        self.view = "work"
        self.job = device.Job(self.sim, install=False)

    def install(self, place):
        if place["path"]:
            common.save_setting("data_dir", place["path"])
            self.reload()
        self.view = "work"
        self.job = device.Job(self.sim, install=True)

    def watch(self):
        """Notice "Выключить" in tvOS's settings, or a crash: nothing answers three times in a row."""
        missed = 0
        while not self.exit:
            time.sleep(1.5)
            missed = missed + 1 if self.view == "tv" and not device.running(self.sim) else 0
            self.off = missed >= 3

    def volume(self, step):
        try:
            subprocess.run(["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", "5%" + step], timeout=3)
            out = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], capture_output=True, text=True,
                                 timeout=3).stdout
            self.toast("Громкость %d%%" % round(float(out.split()[1]) * 100), 1.5)
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            pass

    def reload(self):
        self.cfg = common.load_config()
        self.sim = common.Sim(self.cfg)
        self.hid.close()
        self.ring.close()
        self.hid = common.Hid(self.sim.hid_path)
        self.ring = common.Ring(self.sim.ring_path)
        self.screen_tex = None

    def fail(self, text):
        self.view, self.error, self.focus, self.menu = "error", text, 0, False

    def quit(self):
        self.exit = True

    def toast(self, text, seconds=3):
        self.toast_text, self.toast_until = text, time.monotonic() + seconds

    def background(self, fn, done=None):
        """Run a slow command off the drawing loop; its error becomes a message on screen."""
        def work():
            try:
                fn()
                if done:
                    self.toast(done)
            except common.SimError as e:
                self.toast("Ошибка: %s" % e, 6)
        threading.Thread(target=work, daemon=True).start()

    def tick(self):
        job = self.job
        if self.view == "work" and job and job.finished:
            if job.error:
                self.fail(job.error)
            else:
                self.view = "tv"
                self.toast("Меню: Select + Start на геймпаде или F10", 6)
        if self.view == "tv" and self.off:
            self.fail("Apple TV выключилась.")
        if self.repeat and time.monotonic() >= self.repeat[1]:
            self.move(self.repeat[0])
            self.repeat = (self.repeat[0], time.monotonic() + 0.14)

    # ---- menus: list of (label, value shown on the right, action) ---------
    def items(self):
        if self.view == "welcome":
            rows = []
            for p in self.places:
                free = "%d ГБ свободно" % (p["free"] / common.GB)
                if p["free"] < device.need_bytes(self.sim):
                    rows.append((p["label"], free + " — мало", None))
                else:
                    rows.append((p["label"], free, lambda p=p: self.install(p)))
            return rows + [("Система", device.SYSTEM_NAMES[self.sim.system], self.switch_system),
                           ("Назад к выбору режима", "", self.quit)]
        if self.view == "work":
            return [("Отмена" if self.job.install else "Назад к выбору режима", "", self.quit)]
        if self.view == "error":
            rows = [("Повторить", "", self.start)]
            if self.sim.custom:
                rows.append(("Выбрать другой диск", "", self.forget_place))
            rows.append(("Система", device.SYSTEM_NAMES[self.sim.system], self.switch_system))
            return rows + [("Назад к выбору режима", "", self.quit)]
        if self.menu:
            rows = [("Продолжить", "", self.close_menu)]
            if not self.sim.retail:  # the real firmware: always a remote, always 4K
                rows += [("Геймпад", "пульт" if self.pad_mode == "remote" else "игровой", self.toggle_pad),
                         ("Разрешение", self.cfg["resolution"], self.toggle_resolution)]
            return rows + [
                ("Снимок экрана", "", self.screenshot),
                ("Система", device.SYSTEM_NAMES[self.sim.system], self.switch_system),
                ("Перезапустить tvOS", "", self.restart),
                ("Выйти к выбору режима", "", self.quit),
            ]
        return []

    def forget_place(self):
        common.save_setting("data_dir", "")
        self.reload()
        self.places = device.places(self.sim)
        self.view, self.focus = "welcome", 0

    def switch_system(self):
        """The real firmware <-> the simulator. Each keeps its own Apple TV; the other one is installed when chosen."""
        old, was_on = self.sim, self.view in ("tv", "error")
        common.save_setting("system", "simulator" if old.retail else "retail")
        self.close_menu()
        self.reload()
        self.pad_mode = self.wanted_pad_mode()
        for _c, pad, _combo in self.pads.values():
            pad.set_mode(self.pad_mode)
        if device.ready(self.sim):
            self.view = "work"
            self.job = device.Job(self.sim, install=False, stop_first=old if was_on else None)
        else:
            if was_on:  # its memory is needed for the other one
                self.background(lambda: old.run("stop", old.device, timeout=60))
            focus = self.focus if self.view == "welcome" else 0
            self.places = device.places(self.sim)
            self.view, self.focus = "welcome", focus

    def open_menu(self):
        if self.view != "tv":
            return
        for _c, pad, _combo in self.pads.values():
            pad.release()
        self.release_keys()
        self.menu, self.focus = True, 0
        self.web_link = common.web_url(self.cfg)  # the network may have come up later

    def close_menu(self):
        self.menu = False

    def toggle_pad(self):
        self.pad_mode = "game" if self.pad_mode == "remote" else "remote"
        for _c, pad, _combo in self.pads.values():
            pad.set_mode(self.pad_mode)
        common.save_setting("gamepad", self.pad_mode)

    def screenshot(self):
        self.close_menu()
        folder = device.pictures_dir()
        path = os.path.join(folder, time.strftime("tvOS-%Y-%m-%d-%H%M%S.png"))
        self.background(lambda: self.sim.run("screenshot", path, device=True), "Снимок: %s" % path)

    def restart(self):
        self.close_menu()
        self.view = "work"
        self.job = device.Job(self.sim, install=False, restart=True)

    def toggle_resolution(self):
        value = "4k" if self.cfg["resolution"] != "4k" else "1080p"
        common.save_setting("resolution", value)
        self.reload()
        self.toast("Разрешение сменится после перезапуска tvOS", 5)

    def move(self, step):
        n = len(self.items())
        if n:
            self.focus = (self.focus + step) % n

    def activate(self):
        rows = self.items()
        if rows and self.focus < len(rows) and rows[self.focus][2]:
            rows[self.focus][2]()

    def back(self):
        if self.menu:
            self.close_menu()

    # ---- input ----------------------------------------------------------
    def in_ui(self):
        return self.menu or self.view != "tv"

    def ui_button(self, name, down):
        if not down:
            self.repeat = None
        elif name in ("up", "down"):
            step = -1 if name == "up" else 1
            self.move(step)
            self.repeat = (step, time.monotonic() + 0.45)
        elif name == "a":
            self.activate()
        elif name == "b":
            self.back()

    def pad_button(self, pad, combo, name, down):
        if name in Combo.KEYS:
            act = combo.event(name, down)
            if act == "menu":
                self.close_menu() if self.menu else self.open_menu()
            elif act and not self.in_ui():
                pad.button(act, True)
                pygame.time.wait(40)
                pad.button(act, False)
            elif act == "start" and self.in_ui():
                self.activate()
            return
        if self.in_ui():
            self.ui_button(name, down)
        elif self.pad_mode == "remote" and name in ("leftshoulder", "rightshoulder"):
            if down:
                self.volume("-" if name == "leftshoulder" else "+")
        else:
            pad.button(name, down)

    def release_keys(self):
        for code in self.keys_down:
            self.hid.send("key up %d" % code)
        self.keys_down.clear()

    def key(self, ev):
        down = ev.type == pygame.KEYDOWN
        code = ev.scancode
        if code == MENU_KEY:
            if down:
                self.close_menu() if self.menu else self.open_menu()
        elif self.in_ui():
            names = {UP: "up", DOWN: "down", 40: "a", 88: "a", 44: "a", 41: "b"}
            if code in names:
                self.ui_button(names[code], down)
        elif down and code not in self.keys_down:
            self.keys_down.add(code)
            self.hid.send("key down %d" % code)
        elif not down and code in self.keys_down:
            self.keys_down.discard(code)
            self.hid.send("key up %d" % code)

    def add_pad(self, index):
        try:
            if not self.controller_api.is_controller(index):
                return
            c = self.controller_api.Controller(index)
            iid = c.as_joystick().get_instance_id()
        except pygame.error:
            return
        if iid not in self.pads:
            self.pads[iid] = (c, Pad(lambda line: self.hid.send(line), self.pad_mode), Combo())

    def handle(self, ev):
        if ev.type == pygame.QUIT or ev.type == pygame.WINDOWCLOSE:
            self.quit()
        elif ev.type == pygame.CONTROLLERDEVICEADDED:
            self.add_pad(ev.device_index)
        elif ev.type == pygame.CONTROLLERDEVICEREMOVED:
            entry = self.pads.pop(ev.instance_id, None)
            if entry:
                entry[1].release()
        elif ev.type in (pygame.CONTROLLERBUTTONDOWN, pygame.CONTROLLERBUTTONUP):
            entry = self.pads.get(ev.instance_id)
            name = BUTTONS.get(ev.button)
            if entry and name:
                self.pad_button(entry[1], entry[2], name, ev.type == pygame.CONTROLLERBUTTONDOWN)
        elif ev.type == pygame.CONTROLLERAXISMOTION:
            entry = self.pads.get(ev.instance_id)
            name = AXES.get(ev.axis)
            if entry and name:
                self.pad_axis(entry[1], name, ev.value / 32767.0)
        elif ev.type in (pygame.KEYDOWN, pygame.KEYUP):
            self.key(ev)
        elif ev.type == pygame.WINDOWSIZECHANGED:
            self.resize()
            self.ui_key = None

    def pad_axis(self, pad, name, value):
        if not self.in_ui():
            pad.axis(name, value)
        elif name == "lefty":
            want = (value > 0.6) - (value < -0.6)
            if want != getattr(pad, "ui_dir", 0):
                pad.ui_dir = want
                self.ui_button("down" if want > 0 else "up", bool(want))

    # ---- picture ---------------------------------------------------------
    def update_screen(self):
        """Upload the newest tvOS frame; True when there was one."""
        got = self.ring.frame()
        if not got:
            return False
        _seq, w, h, stride, pixels = got
        if self.screen_tex is None or (self.screen_tex.width, self.screen_tex.height) != (w, h):
            self.screen_tex = self.video.Texture(self.renderer, (w, h), streaming=True)
            self.screen_tex.blend_mode = 0
            f = min(self.w / w, self.h / h)
            size = (round(w * f), round(h * f))
            self.screen_rect = pygame.Rect((self.w - size[0]) // 2, (self.h - size[1]) // 2, *size)
        if stride != w * 4:
            pixels = b"".join(pixels[y * stride:y * stride + w * 4] for y in range(h))
        self.screen_tex.update(pygame.image.frombuffer(pixels, (w, h), "BGRA"))
        if not self.ring.intact():
            self.ring.seq = 0  # overwritten while it was copied: take the next one
            self.torn += 1
            return self.torn > 3  # a computer too slow for whole frames still gets a picture
        self.torn = 0
        return True

    def state_key(self):
        rows = tuple((r[0], r[1]) for r in self.items())
        job = self.job.snapshot() if self.view == "work" else None
        toast = self.toast_text if time.monotonic() < self.toast_until else None
        return (self.view, self.menu, self.focus, rows, job, toast, self.web_link, self.w, self.h)

    def text(self, surf, font, text, color, x, y, width=None):
        for line in wrap(font, text, width or self.w):
            if line:
                surf.blit(font.render(line, True, color), (x, y))
            y += int(font.get_height() * 1.12)
        return y

    def rows(self, surf, x, y, width):
        height = int(62 * self.k)
        for i, (label, value, action) in enumerate(self.items()):
            rect = pygame.Rect(x, y, width, height)
            on = i == self.focus
            if on:
                pygame.draw.rect(surf, FOCUS, rect, border_radius=int(14 * self.k))
            color = BG if on else (FG if action else DIM)
            img = self.f_item.render(label, True, color)
            surf.blit(img, (x + int(22 * self.k), rect.centery - img.get_height() // 2))
            if value:
                img = self.f_small.render(value, True, (70, 74, 92) if on else DIM)
                surf.blit(img, (rect.right - img.get_width() - int(22 * self.k), rect.centery - img.get_height() // 2))
            y += height + int(8 * self.k)
        return y

    def draw_ui(self):
        """Our own screens as one surface; None when only tvOS is shown."""
        toast = self.toast_text if time.monotonic() < self.toast_until else None
        if self.view == "tv" and not self.menu and not toast:
            return None
        k = self.k
        surf = pygame.Surface((self.w, self.h), pygame.SRCALPHA)
        x, width = int(140 * k), int(900 * k)
        if self.view != "tv":
            surf.fill(BG)
        if self.view == "welcome":
            y = self.text(surf, self.f_title, "tvOS", FG, x, int(110 * k))
            y = self.text(surf, self.f_text, device.welcome_text(self.sim), DIM, x, y + int(16 * k), int(1350 * k))
            y = self.text(surf, self.f_text, "Куда установить?", FG, x, y + int(24 * k))
            self.rows(surf, x, y + int(14 * k), width)
        elif self.view == "work":
            title, detail, part = self.job.snapshot()
            y = self.text(surf, self.f_title, title, FG, x, int(360 * k), int(1500 * k))
            y = self.text(surf, self.f_text, detail, DIM, x, y + int(12 * k), int(1500 * k)) + int(28 * k)
            bar = pygame.Rect(x, y, int(1200 * k), int(14 * k))
            pygame.draw.rect(surf, PANEL, bar, border_radius=int(7 * k))
            if part is not None:
                pygame.draw.rect(surf, ACCENT, (bar.x, bar.y, int(bar.w * part), bar.h), border_radius=int(7 * k))
            self.rows(surf, x, y + int(60 * k), width)
        elif self.view == "error":
            y = self.text(surf, self.f_title, "tvOS не работает", WARN, x, int(300 * k))
            y = self.text(surf, self.f_text, self.error, FG, x, y + int(16 * k), int(1500 * k))
            self.rows(surf, x, y + int(40 * k), width)
        elif self.menu:
            surf.fill((8, 9, 14, 215))
            y = self.text(surf, self.f_title, "tvOS", FG, x, int(150 * k))
            self.rows(surf, x, y + int(24 * k), int(780 * k))
            self.draw_side(surf, int(1130 * k), int(150 * k), int(620 * k))
        if toast:
            img = self.f_small.render(toast, True, FG)
            box = img.get_rect(midbottom=(self.w // 2, self.h - int(60 * k))).inflate(int(56 * k), int(30 * k))
            pygame.draw.rect(surf, (28, 30, 44, 235), box, border_radius=int(20 * k))
            surf.blit(img, img.get_rect(center=box.center))
        return surf

    def draw_side(self, surf, x, y, width):
        k = self.k
        y = self.text(surf, self.f_item, "Телефон как пульт, установка приложений", FG, x, y, width) + int(14 * k)
        if self.web_link:
            size = int(330 * k)
            if self.web_link not in self.qr:
                self.qr = {self.web_link: qr_surface(self.web_link, size)}
            if self.qr[self.web_link]:
                surf.blit(self.qr[self.web_link], (x, y))
                y += size + int(14 * k)
            y = self.text(surf, self.f_small, "Наведите камеру: телефон должен быть в той же сети. "
                          "Или откройте на компьютере: " + self.web_link, DIM, x, y, width)
        elif not self.cfg.getboolean("web", fallback=True):
            y = self.text(surf, self.f_small, "Веб-панель выключена в /etc/artemevos/tvos.conf", DIM, x, y, width)
        else:
            y = self.text(surf, self.f_small, "Нет сети: веб-панель недоступна", DIM, x, y, width)
        help_text = ("A — выбор, B — назад, Y — домой (держать — Пункт управления), X — пауза, LB / RB — громкость" if self.pad_mode == "remote"
                     else "Геймпад передаётся играм; Start — меню игры, Home — домой")
        self.text(surf, self.f_small, help_text, DIM, x, y + int(18 * k), width)

    def draw(self):
        key = self.state_key()
        if key != self.ui_key:
            self.ui_key = key
            surf = self.draw_ui()
            self.ui_tex = self.video.Texture.from_surface(self.renderer, surf) if surf else None
        self.renderer.draw_color = (0, 0, 0, 255)
        self.renderer.clear()
        if self.view == "tv" and self.screen_tex:
            self.screen_tex.draw(dstrect=self.screen_rect)
        if self.ui_tex:
            self.ui_tex.draw()
        self.renderer.present()

    def run(self):
        last = 0.0
        while not self.exit:
            for ev in pygame.event.get():
                self.handle(ev)
            self.tick()
            fresh = self.view == "tv" and self.update_screen()
            now = time.monotonic()
            if fresh or self.state_key() != self.ui_key or now - last > 1.0:
                self.draw()
                last = now
            elif self.view == "tv":
                self.ring.wait(0.006)
            else:
                pygame.time.wait(15)

    def close(self):
        for _c, pad, _combo in self.pads.values():
            pad.release()
        self.release_keys()
        if self.job:
            self.job.cancel()
        pygame.quit()


def main():
    app = App()

    def leave(_signum, _frame):
        app.exit = True  # so that close() also stops a start that is under way
    signal.signal(signal.SIGTERM, leave)
    try:
        app.run()
    finally:
        app.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
