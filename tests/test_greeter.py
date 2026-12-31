#!/usr/bin/env python3
"""Headless tests for the artemevOS greeter.

Runs the greeter with SDL's dummy video driver against a fake greetd socket,
drives it with synthetic keyboard / gamepad events and checks what it asks
greetd to do. Also renders screenshots to tests/out/.

    python3 tests/test_greeter.py
"""
import importlib.util
import json
import os
import socket
import struct
import sys
import tempfile
import time
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(HERE, "out")
os.makedirs(OUT, exist_ok=True)

TMP = tempfile.mkdtemp(prefix="artemevos-test-")
os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["ARTEMEVOS_RUN_DIR"] = os.path.join(TMP, "run")
os.environ["ARTEMEVOS_STATE_DIR"] = os.path.join(TMP, "state")
os.environ["ARTEMEVOS_GREETER_CONF"] = os.path.join(TMP, "greeter.conf")
os.environ["ARTEMEVOS_FFMPEG"] = os.path.join(HERE, "fake_ffmpeg.py")
os.makedirs(os.environ["ARTEMEVOS_RUN_DIR"])

spec = importlib.util.spec_from_file_location(
    "greeter", os.path.join(ROOT, "rootfs/usr/lib/artemevos/greeter/greeter.py"))
greeter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(greeter)
import pygame  # noqa: E402


_COUNTER = [0]


class FakeGreetd(threading.Thread):
    """Minimal greetd IPC server. `password` set -> asks for a secret first."""

    def __init__(self, password=None, fail_start=False):
        super().__init__(daemon=True)
        _COUNTER[0] += 1
        self.path = os.path.join(TMP, "greetd-%d.sock" % _COUNTER[0])
        self.password = password
        self.fail_start = fail_start
        self.requests = []
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(self.path)
        self.srv.listen(1)

    def run(self):
        conn, _ = self.srv.accept()
        with conn:
            while True:
                hdr = conn.recv(4)
                if len(hdr) < 4:
                    return
                (n,) = struct.unpack("=I", hdr)
                req = json.loads(conn.recv(n))
                self.requests.append(req)
                t = req["type"]
                if t == "create_session" and self.password:
                    resp = {"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password:"}
                elif t == "post_auth_message_response":
                    ok = req.get("response") == self.password
                    resp = {"type": "success"} if ok else {"type": "error", "error_type": "auth_error", "description": "bad password"}
                elif t == "start_session" and self.fail_start:
                    resp = {"type": "error", "error_type": "error", "description": "boom"}
                else:
                    resp = {"type": "success"}
                data = json.dumps(resp).encode()
                conn.sendall(struct.pack("=I", len(data)) + data)


def make_greeter(size=(1920, 1080), **cfg):
    pygame.display.init()
    pygame.font.init()
    screen = pygame.display.set_mode(size)
    conf = {"user": "ruslan", "autostart_last": "false", "autostart_seconds": "5", "show_boot_entries": "false"}
    conf.update({k: str(v) for k, v in cfg.items()})
    with open(os.environ["ARTEMEVOS_GREETER_CONF"], "w") as f:
        f.write("[greeter]\n" + "".join("%s = %s\n" % kv for kv in conf.items()))
    g = greeter.Greeter(screen, greeter.load_config())
    return g


def key(k):
    return pygame.event.Event(pygame.KEYDOWN, key=k, mod=0, unicode="", scancode=0)


def pad(button):
    return pygame.event.Event(pygame.CONTROLLERBUTTONDOWN, button=button, instance_id=0)


class GreeterTests(unittest.TestCase):
    def setUp(self):
        for f in ("last-session",):
            p = os.path.join(os.environ["ARTEMEVOS_STATE_DIR"], f)
            if os.path.exists(p):
                os.unlink(p)

    def start_fake(self, **kw):
        srv = FakeGreetd(**kw)
        srv.start()
        os.environ["GREETD_SOCK"] = srv.path
        return srv

    def test_render_screens(self):
        for size in ((1920, 1080), (1280, 720), (3840, 2160), (1280, 800)):
            g = make_greeter(size)
            g.bt = {"powered": True, "devices": [{"name": "Xbox Wireless Controller", "connected": True, "state": "connected"}]}
            g.draw()
            pygame.image.save(g.screen, os.path.join(OUT, "greeter-%dx%d.png" % size))
            # every card must be fully on screen
            for r in g.card_rects + g.sys_rects:
                self.assertTrue(g.screen.get_rect().contains(r), "%s off-screen at %s" % (r, size))

    def test_card_numbers(self):
        g = make_greeter()
        drawn = []
        orig = g.text
        g.text = lambda font, s, *a, **kw: (drawn.append(s), orig(font, s, *a, **kw))[1]
        g.draw()
        self.assertEqual([s for s in drawn if s in ("1", "2", "3", "4")], ["1", "2", "3", "4"])

    def test_keyboard_select_gnome(self):
        srv = self.start_fake()
        g = make_greeter()
        self.assertEqual(g.focus, 0)
        self.assertFalse(g.handle(key(pygame.K_RIGHT)))
        self.assertEqual(g.focus, 1)
        self.assertTrue(g.handle(key(pygame.K_RETURN)))
        srv.join(2)
        types = [r["type"] for r in srv.requests]
        self.assertEqual(types, ["create_session", "start_session"])
        self.assertEqual(srv.requests[0]["username"], "ruslan")
        self.assertEqual(srv.requests[1]["cmd"], ["/usr/lib/artemevos/session", "gnome"])
        self.assertIn("XDG_SESSION_TYPE=wayland", srv.requests[1]["env"])
        with open(os.path.join(os.environ["ARTEMEVOS_STATE_DIR"], "last-session")) as f:
            self.assertEqual(f.read(), "gnome")

    def test_gamepad_select_waydroid_and_wrap(self):
        srv = self.start_fake()
        g = make_greeter()
        g.handle(pad(pygame.CONTROLLER_BUTTON_DPAD_LEFT))   # wraps 0 -> 3
        self.assertEqual(g.focus, 3)
        g.handle(pad(pygame.CONTROLLER_BUTTON_DPAD_LEFT))
        self.assertEqual(g.focus, 2)
        self.assertTrue(g.handle(pad(pygame.CONTROLLER_BUTTON_A)))
        srv.join(2)
        self.assertEqual(srv.requests[-1]["cmd"][-1], "waydroid")

    def test_tvos_by_number(self):
        srv = self.start_fake()
        g = make_greeter()
        self.assertTrue(g.handle(key(pygame.K_4)))
        srv.join(2)
        self.assertEqual(srv.requests[-1]["cmd"], ["/usr/lib/artemevos/session", "tvos"])
        self.assertIn("XDG_CURRENT_DESKTOP=tvOS", srv.requests[-1]["env"])

    def test_number_shortcut_gamescope(self):
        srv = self.start_fake()
        g = make_greeter()
        self.assertTrue(g.handle(key(pygame.K_1)))
        srv.join(2)
        self.assertEqual(srv.requests[-1]["cmd"][-1], "gamescope")

    def test_remembers_last_session(self):
        greeter.write_text(os.path.join(os.environ["ARTEMEVOS_STATE_DIR"], "last-session"), "waydroid")
        g = make_greeter()
        self.assertEqual(g.focus, 2)

    def test_system_row_navigation(self):
        g = make_greeter()
        g.handle(pad(pygame.CONTROLLER_BUTTON_DPAD_DOWN))
        self.assertEqual(g.focus_row, 1)
        g.handle(pad(pygame.CONTROLLER_BUTTON_DPAD_RIGHT))
        self.assertEqual(g.sys_focus, 1)
        g.handle(pad(pygame.CONTROLLER_BUTTON_B))
        self.assertEqual(g.focus_row, 0)

    def test_password_fallback(self):
        srv = self.start_fake(password="secret")
        g = make_greeter()
        g.ask_password = lambda prompt: "secret"
        self.assertTrue(g.handle(key(pygame.K_RETURN)))
        srv.join(2)
        self.assertEqual([r["type"] for r in srv.requests],
                         ["create_session", "post_auth_message_response", "start_session"])

    def test_start_failure_is_reported(self):
        srv = self.start_fake(fail_start=True)
        g = make_greeter()
        self.assertFalse(g.handle(key(pygame.K_RETURN)))
        srv.join(2)
        self.assertIn("boom", g.message)
        self.assertEqual(srv.requests[-1]["type"], "cancel_session")
        g.draw()
        pygame.image.save(g.screen, os.path.join(OUT, "greeter-error.png"))

    def test_next_session_oneshot(self):
        path = os.path.join(os.environ["ARTEMEVOS_RUN_DIR"], "next-session")
        greeter.write_text(path, "gnome")
        self.assertEqual(greeter.take_next_session(), "gnome")
        self.assertFalse(os.path.exists(path))
        self.assertIsNone(greeter.take_next_session())

    def test_autostart_countdown(self):
        srv = self.start_fake()
        greeter.write_text(os.path.join(os.environ["ARTEMEVOS_STATE_DIR"], "last-session"), "gamescope")
        g = make_greeter(autostart_last="true", autostart_seconds="0")
        g.draw()
        self.assertTrue(g.tick())
        srv.join(2)
        self.assertEqual(srv.requests[-1]["cmd"][-1], "gamescope")

    def test_any_input_cancels_autostart(self):
        greeter.write_text(os.path.join(os.environ["ARTEMEVOS_STATE_DIR"], "last-session"), "gamescope")
        g = make_greeter(autostart_last="true", autostart_seconds="30")
        self.assertIsNotNone(g.autostart_deadline)
        g.handle(key(pygame.K_RIGHT))
        self.assertIsNone(g.autostart_deadline)

    def test_pair_request_is_written(self):
        g = make_greeter()
        g.pair_touch = 0
        g.tick()
        self.assertTrue(os.path.exists(os.path.join(os.environ["ARTEMEVOS_RUN_DIR"], "bt-pair-request")))

    def test_efi_entries_parsing(self):
        sample = """BootCurrent: 0003
Timeout: 1 seconds
BootOrder: 0003,0000,0001
Boot0000* Windows Boot Manager\tHD(1,GPT,abc)/File(\\EFI\\Microsoft\\Boot\\bootmgfw.efi)
Boot0001* UEFI OS\tHD(1,GPT,def)
Boot0002  OpenCore\tHD(1,GPT,ghi)
Boot0003* Linux Boot Manager\tHD(1,GPT,jkl)
Boot0004* OpenCore\tHD(1,GPT,mno)
"""
        import subprocess
        orig = subprocess.run
        subprocess.run = lambda *a, **k: type("R", (), {"stdout": sample})()
        try:
            entries = greeter.efi_boot_entries()
        finally:
            subprocess.run = orig
        self.assertEqual(entries, [{"num": "0000", "label": "Windows"}, {"num": "0004", "label": "OpenCore"}])


def side_theme(**extra):
    """The default artemevOS look: left panel over a looping video."""
    still = os.path.join(TMP, "still.png")
    if not os.path.exists(still):
        surf = pygame.Surface((320, 180))
        for x in range(320):
            pygame.draw.line(surf, (40 + x // 3, 30, 90 + x // 4), (x, 0), (x, 179))
        pygame.image.save(surf, still)
    video = os.path.join(TMP, "bg.mp4")
    open(video, "w").close()
    conf = {"layout": "side", "background": video, "background_still": still,
            "accent": "#b4d8ff", "panel_color": "#242455"}
    conf.update(extra)
    return conf


class SideLayoutTests(unittest.TestCase):
    def setUp(self):
        p = os.path.join(os.environ["ARTEMEVOS_STATE_DIR"], "last-session")
        if os.path.exists(p):
            os.unlink(p)

    def test_render_side(self):
        for size in ((1920, 1080), (1280, 720), (3840, 2160), (1280, 800)):
            g = make_greeter(size, show_boot_entries="false", **side_theme())
            g.system_buttons.append({"id": "boot:0000", "label": "Windows", "icon": "os"})
            g.bt = {"powered": True, "devices": [{"name": "DualSense Wireless Controller", "connected": True, "state": "connected"}]}
            g.draw()
            for r in g.card_rects + g.sys_rects:
                self.assertTrue(g.screen.get_rect().contains(r), "%s off-screen at %s" % (r, size))
            # cards must not overlap the footer text block
            self.assertLess(g.sys_rects[-1].bottom, size[1] - 200 * g.k)
            pygame.image.save(g.screen, os.path.join(OUT, "side-%dx%d.png" % size))
            g.stop()

    def test_video_frames_arrive(self):
        g = make_greeter((1280, 720), **side_theme())
        self.assertIsNotNone(g.video)
        import time as _t
        deadline = _t.time() + 5
        while g.video.get() is None and _t.time() < deadline:
            _t.sleep(0.05)
        frame = g.video.get()
        self.assertIsNotNone(frame)
        self.assertEqual(frame.get_size(), (1280, 720))
        g.draw()
        pygame.image.save(g.screen, os.path.join(OUT, "side-video.png"))
        proc = g.video.proc
        g.stop()
        self.assertIsNotNone(proc.poll())

    def test_panel_is_baked_into_video(self):
        vf_file = os.path.join(TMP, "vf.txt")
        os.environ["ARTEMEVOS_FAKE_VF"] = vf_file
        try:
            g = make_greeter((1920, 1080), **side_theme())
            import time as _t
            deadline = _t.time() + 5
            while not os.path.exists(vf_file) and _t.time() < deadline:
                _t.sleep(0.05)
            with open(vf_file) as f:
                vf = f.read()
            self.assertTrue(g.video.baked_panel)
            self.assertIn("boxblur", vf)
            self.assertIn("drawbox=x=0:y=0:w=%d" % (g.panel_width() // 2 * 2), vf)
            self.assertIn("0x242455@", vf)
            g.stop()
        finally:
            del os.environ["ARTEMEVOS_FAKE_VF"]

    def test_4k_decodes_at_1080p(self):
        v = greeter.VideoBackground(os.path.join(TMP, "bg.mp4"), (3840, 2160))
        try:
            self.assertEqual(v.size, (1920, 1080))
        finally:
            v.stop()

    def test_missing_ffmpeg_falls_back_to_still(self):
        os.environ["ARTEMEVOS_FFMPEG"] = "/nonexistent/ffmpeg"
        try:
            g = make_greeter((1280, 720), **side_theme())
            self.assertIsNone(g.video)
            g.draw()
        finally:
            os.environ["ARTEMEVOS_FFMPEG"] = os.path.join(HERE, "fake_ffmpeg.py")

    def test_vertical_navigation(self):
        g = make_greeter(**side_theme())
        self.assertEqual((g.focus_row, g.focus), (0, 0))
        g.handle(pad(pygame.CONTROLLER_BUTTON_DPAD_DOWN))
        g.handle(pad(pygame.CONTROLLER_BUTTON_DPAD_DOWN))
        self.assertEqual((g.focus_row, g.focus), (0, 2))
        g.handle(pad(pygame.CONTROLLER_BUTTON_DPAD_DOWN))
        g.handle(pad(pygame.CONTROLLER_BUTTON_DPAD_DOWN))
        self.assertEqual(g.focus_row, 1)
        g.handle(pad(pygame.CONTROLLER_BUTTON_DPAD_RIGHT))
        self.assertEqual(g.sys_focus, 1)
        g.draw()
        pygame.image.save(g.screen, os.path.join(OUT, "side-system-row.png"))
        g.handle(pad(pygame.CONTROLLER_BUTTON_DPAD_UP))
        self.assertEqual((g.focus_row, g.focus), (0, 3))
        g.handle(pad(pygame.CONTROLLER_BUTTON_DPAD_UP))
        self.assertEqual(g.focus, 2)
        g.stop()

    def test_select_from_side(self):
        srv = FakeGreetd()
        srv.start()
        os.environ["GREETD_SOCK"] = srv.path
        g = make_greeter(**side_theme())
        g.handle(key(pygame.K_DOWN))
        self.assertTrue(g.handle(pad(pygame.CONTROLLER_BUTTON_A)))
        srv.join(2)
        self.assertEqual(srv.requests[-1]["cmd"][-1], "gnome")
        self.assertIsNone(g.video)  # decoder stopped once the session started

    def test_long_message_wraps_in_panel(self):
        g = make_greeter(**side_theme())
        g.notify("Не удалось запустить «Android TV»: очень длинное сообщение об ошибке, которое не помещается в одну строку панели", 10)
        g.draw()
        pygame.image.save(g.screen, os.path.join(OUT, "side-error.png"))
        g.stop()


def make_themes(ids=("kath", "rei", "sakura"), built=None, season=()):
    """A themes dir like the image has: themes.ini + <id>/still.jpg (+ bg.mp4)."""
    base = tempfile.mkdtemp(prefix="themes-", dir=TMP)
    colors = {"kath": "#b4d8ff", "rei": "#b9c2ff", "sakura": "#ffb3c1", "ken": "#ff4d4d"}
    with open(os.path.join(base, "themes.ini"), "w") as f:
        for tid in ids:
            f.write("[%s]\nname = %s\nsource = https://example.invalid/%s.mp4\naccent = %s\npanel_color = #101020\n\n"
                    % (tid, tid.title(), tid, colors.get(tid, "#ffffff")))
    with open(os.path.join(base, "themes.ini"), "a") as f:
        for tid in season:
            f.write("[%s]\nname = %s\nseason = newyear\naccent = #ffd98a\npanel_color = #131a44\n\n" % (tid, tid))
    for i, tid in enumerate(tuple(ids) + tuple(season)):
        if built is not None and tid not in built:
            continue
        os.makedirs(os.path.join(base, tid))
        surf = pygame.Surface((320, 180))
        surf.fill((40 * i % 255, 60, 120))
        pygame.image.save(surf, os.path.join(base, tid, "still.jpg"))
        open(os.path.join(base, tid, "bg.mp4"), "w").close()
    return base


class ThemeTests(unittest.TestCase):
    def setUp(self):
        pygame.display.init()
        self.old = greeter.THEMES_DIR
        os.makedirs(os.environ["ARTEMEVOS_STATE_DIR"], exist_ok=True)
        for f in os.listdir(os.environ["ARTEMEVOS_STATE_DIR"]):
            p = os.path.join(os.environ["ARTEMEVOS_STATE_DIR"], f)
            if os.path.exists(p):
                os.unlink(p)

    def tearDown(self):
        greeter.THEMES_DIR = self.old

    def test_theme_from_config(self):
        greeter.THEMES_DIR = make_themes()
        g = make_greeter(layout="side", theme="rei")
        self.assertEqual(g.theme["id"], "rei")
        self.assertEqual(g.accent, (0xb9, 0xc2, 0xff))
        self.assertIsNotNone(g.video)
        self.assertEqual(g.system_buttons[0]["id"], "theme")
        g.stop()

    def test_unknown_theme_falls_back_to_first(self):
        greeter.THEMES_DIR = make_themes()
        g = make_greeter(layout="side", theme="nope")
        self.assertEqual(g.theme["id"], "kath")
        g.stop()

    def test_shoulder_buttons_cycle_and_remember(self):
        greeter.THEMES_DIR = make_themes()
        g = make_greeter(layout="side", theme="kath")
        g.handle(pad(pygame.CONTROLLER_BUTTON_RIGHTSHOULDER))
        self.assertEqual(g.theme["id"], "rei")
        self.assertIn("Rei", g.message)
        g.handle(pad(pygame.CONTROLLER_BUTTON_LEFTSHOULDER))
        g.handle(pad(pygame.CONTROLLER_BUTTON_LEFTSHOULDER))  # kath -> random (the last entry)
        self.assertEqual(g.theme_choice, "random")
        g.handle(key(pygame.K_PAGEDOWN))  # random -> kath (wraps)
        self.assertEqual(g.theme["id"], "kath")
        g.handle(key(pygame.K_t))
        g.stop()
        # the picked theme wins over the config next time
        g2 = make_greeter(layout="side", theme="kath")
        self.assertEqual(g2.theme["id"], "rei")
        g2.stop()

    def test_random_stays_random(self):
        greeter.THEMES_DIR = make_themes()
        with open(os.path.join(os.environ["ARTEMEVOS_STATE_DIR"], "theme"), "w") as f:
            f.write("random")
        seen = set()
        for _ in range(12):
            g = make_greeter(layout="side")
            seen.add(g.theme["id"])
            self.assertTrue(g.theme_label().startswith("Тема: случайная"))
            g.stop()
        self.assertGreater(len(seen), 1)

    def test_theme_button_on_system_row(self):
        greeter.THEMES_DIR = make_themes()
        g = make_greeter(layout="side", theme="kath")
        g.focus_row, g.sys_focus = 1, 0
        self.assertFalse(g.activate())
        self.assertEqual(g.theme["id"], "rei")
        self.assertEqual(g.system_buttons[0]["label"], "Тема: Rei")
        g.draw()
        pygame.image.save(g.screen, os.path.join(OUT, "side-theme-button.png"))
        g.stop()

    def test_own_background_wins(self):
        greeter.THEMES_DIR = make_themes()
        g = make_greeter(**side_theme(theme="rei"))
        self.assertIsNone(g.theme)
        self.assertEqual(g.accent, (0xb4, 0xd8, 0xff))
        self.assertNotIn("theme", [b["id"] for b in g.system_buttons])
        g.stop()

    def test_missing_files_are_skipped(self):
        greeter.THEMES_DIR = make_themes(built=("kath",))
        g = make_greeter(layout="side", theme="rei")
        self.assertEqual([t["id"] for t in g.themes], ["kath"])
        self.assertNotIn("theme", [b["id"] for b in g.system_buttons])  # nothing to switch to
        g.handle(pad(pygame.CONTROLLER_BUTTON_RIGHTSHOULDER))
        self.assertEqual(g.theme["id"], "kath")
        g.stop()

    def test_no_themes_installed(self):
        greeter.THEMES_DIR = os.path.join(TMP, "no-themes")
        g = make_greeter(layout="side")
        self.assertIsNone(g.theme)
        g.draw()
        g.stop()

    def test_layout_fits_with_any_title_font(self):
        # Noto Bold is much taller than the pixel font at the same size: the buttons must still
        # stay above the logo and footer
        greeter.THEMES_DIR = make_themes()
        for size in ((1920, 1080), (1280, 720), (1280, 800), (3840, 2160)):
            g = make_greeter(size, layout="side", theme="rei")
            g.focus_row, g.sys_focus = 1, 0
            g.bt = {"powered": True, "devices": [{"name": "DualSense Wireless Controller", "connected": True, "state": "connected"}]}
            g.draw()
            self.assertLess(g.sys_rects[-1].bottom, g.logo_rect.top, size)
            self.assertLessEqual(g.f_bigclock.size("00:00")[1], int(150 * g.k), size)
            pygame.image.save(g.screen, os.path.join(OUT, "theme-rei-%dx%d.png" % size))
            g.stop()

    def test_switching_fonts_does_not_reuse_cached_text(self):
        greeter.THEMES_DIR = make_themes()
        g = make_greeter(layout="side", theme="kath")
        g.draw()
        old = dict(g._text_cache)
        g.cycle_theme(1)
        self.assertFalse(set(g.__dict__.get("_text_cache", {})) & set(old))
        g.stop()

    def test_panel_alpha_per_theme(self):
        base = make_themes()
        with open(os.path.join(base, "themes.ini"), "a") as f:
            f.write("[light]\nname = Light\naccent = #ffb3c1\npanel_color = #2c2636\npanel_alpha = 205\n")
        os.makedirs(os.path.join(base, "light"))
        open(os.path.join(base, "light", "bg.mp4"), "w").close()
        greeter.THEMES_DIR = base
        g = make_greeter(layout="side", theme="light", panel_alpha="150")
        self.assertEqual(g.panel_alpha, 205)
        g.cycle_theme(1)  # -> random, a theme without panel_alpha falls back to the config
        g.apply_theme(g.themes[0])
        self.assertEqual(g.panel_alpha, 150)
        g.stop()

    # ---- New Year ----
    def new_year(self, *when, **cfg):
        """A picker that is opened at `when`, with three New Year themes installed."""
        real = greeter.datetime.datetime

        class Clock(real):
            @classmethod
            def now(cls, tz=None):
                return real(*when)
        greeter.datetime.datetime = Clock
        self.addCleanup(setattr, greeter.datetime, "datetime", real)
        g = make_greeter(layout="side", theme="kath", **cfg)
        self.addCleanup(g.stop)
        return g

    def state(self, name):
        return greeter.read_text(os.path.join(os.environ["ARTEMEVOS_STATE_DIR"], name))

    def test_new_year_season(self):
        greeter.THEMES_DIR = make_themes(season=("ny-a", "ny-b", "ny-c"))
        with open(os.path.join(os.environ["ARTEMEVOS_STATE_DIR"], "theme"), "w") as f:
            f.write("sakura")  # picked long ago
        g = self.new_year(2026, 12, 31, 18, 5, 0)
        self.assertEqual((g.theme_choice, g.theme["season"]), ("newyear", "newyear"))
        self.assertTrue(g.theme_label().startswith("Тема: новогодние"))
        g.draw()
        pygame.image.save(g.screen, os.path.join(OUT, "newyear.png"))
        # they change by themselves, and all of them come up
        order = [g.theme["id"]]
        for _ in range(5):
            g.change_at = 0
            self.assertFalse(g.tick())
            order.append(g.theme["id"])
        self.assertEqual(set(order[:3]), {"ny-a", "ny-b", "ny-c"})
        self.assertTrue(all(a != b for a, b in zip(order, order[1:])), order)
        self.assertGreater(g.change_at, time.time() + 60)
        # what is picked in the holidays is kept for the holidays only
        g.handle(key(pygame.K_PAGEDOWN))  # -> random
        g.handle(key(pygame.K_PAGEDOWN))  # -> the first theme
        self.assertEqual(g.theme["id"], "kath")
        self.assertEqual((self.state("theme"), self.state("theme-newyear-2027")), ("sakura", "kath"))
        self.assertEqual(self.new_year(2027, 1, 14, 23, 0, 0).theme["id"], "kath")
        self.assertEqual(self.new_year(2027, 1, 15, 0, 0, 0).theme["id"], "sakura")
        self.assertEqual(self.new_year(2027, 12, 20, 0, 0, 0).theme_choice, "newyear")

    def test_new_year_off_and_out_of_season(self):
        greeter.THEMES_DIR = make_themes(season=("ny-a", "ny-b"))
        self.assertEqual(self.new_year(2026, 12, 31, newyear="off").theme["id"], "kath")
        with open(os.path.join(os.environ["ARTEMEVOS_STATE_DIR"], "theme"), "w") as f:
            f.write("random")
        for _ in range(8):
            self.assertEqual(self.new_year(2026, 7, 1).theme["season"], "")
        with open(os.path.join(os.environ["ARTEMEVOS_STATE_DIR"], "theme"), "w") as f:
            f.write("newyear")  # by hand all year round
        self.assertEqual(self.new_year(2026, 7, 1).theme["season"], "newyear")

    def test_new_year_without_its_themes(self):
        greeter.THEMES_DIR = make_themes()
        self.assertEqual(self.new_year(2026, 12, 31).theme["id"], "kath")

    def test_new_year_line(self):
        dt = greeter.datetime.datetime
        for when, line in (((2026, 12, 14, 23, 59), ""), ((2026, 12, 15), "До Нового года 17 дней"),
                           ((2026, 12, 21, 12), "До Нового года 11 дней"), ((2026, 12, 29, 1), "До Нового года 3 дня"),
                           ((2026, 12, 30, 23, 59), "До Нового года 2 дня"), ((2026, 12, 31), "До Нового года 24:00:00"),
                           ((2026, 12, 31, 23, 59, 59), "До Нового года 0:00:01"), ((2027, 1, 1), "С Новым 2027 годом!"),
                           ((2027, 1, 14, 23), "С Новым 2027 годом!"), ((2027, 1, 15), "")):
            self.assertEqual(greeter.new_year_line(dt(*when)), line, when)

    def test_shipped_catalog(self):
        cat = greeter.configparser.ConfigParser(interpolation=None)
        cat.read(os.path.join(ROOT, "rootfs/usr/share/artemevos/greeter/themes/themes.ini"), encoding="utf-8")
        self.assertGreaterEqual(len([t for t in cat.sections() if cat[t].get("season") == "newyear"]), 8)
        self.assertGreaterEqual(len([t for t in cat.sections() if not cat[t].get("season")]), 10)
        for tid in cat.sections():
            sec = cat[tid]
            self.assertIsNotNone(greeter.parse_color(sec["accent"], None), tid)
            self.assertIsNotNone(greeter.parse_color(sec["panel_color"], None), tid)
            if sec.get("draw"):
                self.assertNotIn("source", sec)
                continue
            self.assertTrue(sec["source"].startswith("https://raw.githubusercontent.com/"), tid)
            commit = sec["source"].split("/")[5]
            self.assertRegex(commit, r"^[0-9a-f]{40}$", tid)  # pinned, not a branch
            self.assertRegex(sec["sha256"], r"^[0-9a-f]{64}$", tid)


if __name__ == "__main__":
    unittest.main(verbosity=2)
