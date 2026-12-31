"""tvOS mode without tvOS: gamepad mapping, frames, input socket, install steps, web panel, CLI."""
import http.client
import http.server
import json
import os
import plistlib
import socket
import socketserver
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "rootfs", "usr", "lib", "artemevos", "tvos")
CLI = os.path.join(HERE, "..", "rootfs", "usr", "bin", "artemevos-tvos")
OUT = os.path.join(HERE, "out")
# a short path: a Unix socket's address holds about 100 bytes
TMP = tempfile.mkdtemp(prefix="tv", dir="/tmp")
FAKE = os.path.join(HERE, "fake_x86sim.py")
os.chmod(FAKE, os.stat(FAKE).st_mode | stat.S_IXUSR)
os.environ.update(XDG_CONFIG_HOME=os.path.join(TMP, "cfg"), XDG_RUNTIME_DIR=TMP, ARTEMEVOS_TVOS_APPIMAGE=FAKE,
                  ARTEMEVOS_TVOS_CONF=os.path.join(TMP, "tvos.conf"),
                  ARTEMEVOS_TVOS_GUEST=os.path.join(TMP, "guest"), SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy",
                  SDL_RENDER_DRIVER="software", ARTEMEVOS_TVOS_WINDOW="1920x1080", LANG="C")
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)
import apps  # noqa: E402
import common  # noqa: E402
import device  # noqa: E402
import guest  # noqa: E402
import tv  # noqa: E402
import web  # noqa: E402
import pygame  # noqa: E402

os.makedirs(OUT, exist_ok=True)


def config(**values):
    """Settings in a fresh data folder."""
    values.setdefault("data_dir", tempfile.mkdtemp(dir=TMP))
    values.setdefault("system", "simulator")
    with open(os.environ["ARTEMEVOS_TVOS_CONF"], "w") as f:
        f.write("[tvos]\n" + "".join("%s = %s\n" % kv for kv in values.items()))
    if os.path.exists(common.USER_CONF):
        os.unlink(common.USER_CONF)
    return common.Sim()


def make_parts(sim):
    """The image's guest parts, and x86Sim's unpacked programs."""
    driver = os.path.join(guest.PARTS, "iDroidAudio.driver")
    os.makedirs(driver, exist_ok=True)
    for path, text in (("ikernel", "ours"), ("idroid-daemon", "daemon"), ("iDroidAudio.driver/iDroidAudio", "sound"),
                       ("iDroidAudio.driver/Info.plist", "<string>iPhoneOS</string>")):
        with open(os.path.join(guest.PARTS, path), "w") as f:
            f.write(text)
    tools = os.path.join(sim.data, "app", "0.23.0", "bin")
    os.makedirs(tools)
    with open(os.path.join(tools, "ikernel"), "w") as f:
        f.write("theirs")
    with open(os.path.join(tools, "fwprep"), "w") as f:
        f.write('#!/bin/sh\n[ "$1" = tv-binary ] && { printf tv-; cat "$2"; } > "$3"\n')
    os.chmod(os.path.join(tools, "fwprep"), 0o755)
    return tools


class FakeDaemon(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    """idroid-daemon's part that is used here."""
    daemon_threads = True

    def __init__(self, sim):
        self.apps, self.calls, self.upload = {}, [], None
        os.makedirs(sim.device_dir, exist_ok=True)
        super().__init__(os.path.join(sim.device_dir, "idroid-daemon.sock"), self.Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    class Handler(http.server.BaseHTTPRequestHandler):
        def address_string(self):
            return ""

        def log_message(self, *a):
            pass

        def body(self):
            return self.rfile.read(int(self.headers["Content-Length"]))

        def reply(self, value, code=200):
            data = json.dumps(value).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_PUT(self):
            self.server.upload = self.body()
            self.reply({"result": {}})

        def do_POST(self):
            q, s = json.loads(self.body()), self.server
            method, p = q["method"], q["params"]
            s.calls.append((method, p))
            if method == "apps.list":
                return self.reply({"result": {"apps": list(s.apps.values())}})
            if method == "apps.install":
                if s.upload != b"good ipa":
                    return self.reply({"error": {"code": "failed", "message": "main binary is encrypted"}}, 400)
                s.apps["org.test"] = {"bundle_id": "org.test", "name": "Тест", "version": "1.0", "type": "user"}
            if method == "apps.uninstall":
                del s.apps[p["bundle_id"]]
            self.reply({"result": {}})


def calls(sim):
    with open(os.path.join(sim.data, "calls.log")) as f:
        return [json.loads(x) for x in f]


def write_ring(path, seq=1, color=(10, 200, 30, 255), size=(1920, 1080)):
    w, h = size
    slot_bytes = w * h * 4
    head = bytearray(4096)
    struct.pack_into("<4sIIIIIII", head, 0, b"SFBR", 2, 3, slot_bytes, w, h, w * 4, 0)
    struct.pack_into("<QI", head, 32, seq, 1)
    struct.pack_into("<QQIIII", head, 64 + 32, seq, 0, w, h, w * 4, 0)
    with open(path + ".new", "wb") as f:
        f.write(head)
        f.seek(4096 + slot_bytes)
        f.write(bytes(color) * (w * h))
        f.truncate(4096 + 3 * slot_bytes)
    os.replace(path + ".new", path)


class FakeDevice(threading.Thread):
    """The device's input socket."""

    def __init__(self, sim):
        super().__init__(daemon=True)
        os.makedirs(os.path.dirname(sim.hid_path), exist_ok=True)
        self.lines, self.answered = [], 0
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(sim.hid_path)
        self.sock.listen(8)
        self.start()

    def run(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self.read, args=(c,), daemon=True).start()

    def read(self, c):
        with c, c.makefile() as f:
            for line in f:
                if line == "ping\n":
                    time.sleep(0.05)
                    c.sendall(b"pong hid=1\n")  # BrokenPipeError here would be x86Sim's crash
                    self.answered += 1
                else:
                    self.lines.append(line.strip())

    def close(self):
        self.sock.close()

    def expect(self, n):
        end = time.time() + 2
        while len(self.lines) < n and time.time() < end:
            time.sleep(0.01)
        return self.lines


class PadTests(unittest.TestCase):
    def setUp(self):
        self.out = []
        self.pad = tv.Pad(self.out.append)

    def test_remote(self):
        for name in ("a", "b", "up"):
            self.pad.button(name, True)
            self.pad.button(name, False)
        self.assertEqual(self.out, ["button select down", "button select up", "button menu down", "button menu up",
                                    "key down 82", "key up 82"])

    def test_stick_holds_an_arrow(self):
        self.pad.axis("lefty", 0.9)
        self.pad.axis("lefty", 0.5)   # still held: no flutter
        self.pad.axis("leftx", -0.95)  # turns
        self.pad.axis("leftx", 0.0)
        self.pad.axis("lefty", 0.0)
        self.assertEqual(self.out, ["key down 81", "key up 81", "key down 80", "key up 80", "key down 81", "key up 81"][:len(self.out)])
        self.assertEqual(self.pad.held, {})

    def test_game_controller(self):
        self.pad.set_mode("game")
        self.pad.axis("leftx", 0.5)
        self.pad.axis("lefty", -0.25)
        self.pad.axis("righttrigger", 0.8)
        self.pad.axis("righttrigger", 0.4)
        self.pad.axis("righttrigger", 0.1)
        self.assertEqual(self.out, ["gamepad stick left 0.500 0.000", "gamepad stick left 0.500 0.250",
                                    "gamepad r2 down", "gamepad r2 up"])
        self.pad.release()
        self.assertEqual(self.out[-1], "gamepad stick left 0.000 0.000")

    def test_mode_change_releases(self):
        self.pad.button("a", True)
        self.pad.set_mode("game")
        self.pad.button("a", False)
        self.assertEqual(self.out, ["button select down", "button select up"])

    def test_combo(self):
        c = tv.Combo()
        self.assertIsNone(c.event("back", True))
        self.assertEqual(c.event("start", True), "menu")
        self.assertIsNone(c.event("start", False))
        self.assertIsNone(c.event("back", False))
        self.assertIsNone(c.event("start", True))
        self.assertEqual(c.event("start", False), "start")  # alone it is a button again


class PictureTests(unittest.TestCase):
    def test_ring(self):
        path = os.path.join(TMP, "a.ring")
        ring = common.Ring(path)
        self.assertIsNone(ring.frame())
        write_ring(path, seq=5)
        ring.checked = 0
        seq, w, h, stride, pixels = ring.frame()
        self.assertEqual((seq, w, h, stride), (5, 1920, 1080, 7680))
        self.assertEqual(bytes(pixels[:4]), b"\x0a\xc8\x1e\xff")
        self.assertTrue(ring.intact())
        self.assertIsNone(ring.frame())  # nothing newer
        write_ring(path, seq=1)          # the device was started again: a new file
        ring.checked = 0
        self.assertEqual(ring.frame()[0], 1)

    def test_not_a_ring(self):
        path = os.path.join(TMP, "b.ring")
        with open(path, "wb") as f:
            f.write(b"x" * 8192)
        self.assertIsNone(common.Ring(path).frame())


class InstallTests(unittest.TestCase):
    def job(self, sim, **kw):
        job = device.Job(sim, **kw)
        job.thread.join(15)
        self.assertTrue(job.finished)
        return job

    def test_curl_progress(self):
        line = "40  3.62G  40  1.45G   0      0 10.91M      0   05:40   02:16   03:24 11.66M"
        self.assertEqual(device.parse_curl(line), (40, "03:24"))
        self.assertIsNone(device.parse_curl("Building arm64 dyld shared cache on Linux"))

        self.assertEqual(device.parse_curl("#######                 11.5%"), (11.5, None))
        self.assertEqual(device.parse_curl("##O=-   #"), None)

    def test_time_left(self):
        eta = device.Eta()
        self.assertIsNone(eta.left(20.0, now=100))  # resumed at 20 %
        self.assertIsNone(eta.left(20.2, now=110))
        self.assertEqual(eta.left(30.0, now=160), "7 мин")
        self.assertEqual(eta.left(99.0, now=560), "меньше минуты")

    def test_real_firmware(self):
        self.assertEqual(common.DEFAULTS["system"], "retail")
        need, device.NEED["retail"] = device.NEED["retail"], 1
        self.addCleanup(device.NEED.__setitem__, "retail", need)
        sim = config(system="retail")
        self.assertEqual(sim.device, "tvos-retail")
        os.makedirs(os.path.join(sim.data, "runtimes", "retail", "AppleTV14-1_27.3.1_24K330", "root"))
        self.assertFalse(device.ready(sim))  # still being unpacked
        os.rmdir(os.path.join(sim.data, "runtimes", "retail", "AppleTV14-1_27.3.1_24K330", "root"))
        tools = make_parts(sim)

        def picture():
            while not os.path.isdir(sim.device_dir):
                time.sleep(0.02)
            time.sleep(1)
            write_ring(sim.ring_path)
        threading.Thread(target=picture, daemon=True).start()
        self.assertIsNone(self.job(sim, install=True).error)
        self.assertTrue(device.ready(sim))
        self.assertEqual(calls(sim)[:2], [["firmware", "fetch", "AppleTV14,1"], ["device", "create", "--retail", "--model",
                                          "Apple TV 4K (3rd generation)", "tvos-retail"]])
        upper = os.path.join(sim.device_dir, "volume", "upper")
        driver = os.path.join(upper, "Library/Audio/Plug-Ins/HAL/iDroidAudio.driver")

        def read(path):
            with open(path) as f:
                return f.read()
        self.assertEqual(read(os.path.join(tools, "ikernel")), "ours")
        self.assertEqual(read(os.path.join(upper, "usr/libexec/idroid-daemon")), "daemon")
        self.assertEqual(read(os.path.join(driver, "iDroidAudio")), "tv-sound")
        self.assertIn("AppleTVOS", read(os.path.join(driver, "Info.plist")))
        # a newer image brings newer parts; nothing changes while the Apple TV is on
        with open(os.path.join(guest.PARTS, "iDroidAudio.driver", "iDroidAudio"), "w") as f:
            f.write("sound 2")
        device.Job._retail_setup(type("J", (), {"sim": sim})())
        self.assertEqual(read(os.path.join(driver, "iDroidAudio")), "tv-sound 2")
        self.assertEqual(sim.env()["IDROID_AIRPLAY_LAN"], common.AIRPLAY_PORTS)
        self.assertNotIn("IDROID_AIRPLAY_LAN", config(system="retail", airplay="false").env())
        self.assertNotIn("IDROID_AIRPLAY_LAN", config().env())

    def test_language_of_the_real_firmware(self):
        sim = config(system="retail")
        make_parts(sim)
        root = os.path.join(sim.data, "runtimes", "retail", "AppleTV14-1_27.3.1_24K330", "root")
        prefs = "private/var/mobile/Library/Preferences"
        os.makedirs(os.path.join(root, prefs))
        with open(os.path.join(root, prefs, ".GlobalPreferences.plist"), "wb") as f:
            plistlib.dump({"Kept": 1}, f)
        os.makedirs(sim.device_dir)
        os.environ["LANG"] = "ru_RU.UTF-8"
        self.addCleanup(os.environ.__setitem__, "LANG", "C")
        device.Job._retail_setup(type("J", (), {"sim": sim})())
        with open(os.path.join(sim.device_dir, "volume", "upper", prefs, ".GlobalPreferences.plist"), "rb") as f:
            self.assertEqual(plistlib.load(f), {"Kept": 1, "AppleLocale": "ru_RU", "AppleLanguages": ["ru", "en"]})

    def test_firewall_opens_the_same_ports(self):
        with open(os.path.join(LIB, "..", "tvos-firewall")) as f:
            self.assertEqual(f.read().count(common.AIRPLAY_PORTS.replace("-", ":")), 2)

    def test_first_start(self):
        device.NEED["simulator"], need = 1, device.NEED["simulator"]
        self.addCleanup(device.NEED.__setitem__, "simulator", need)
        sim = config()
        self.assertFalse(device.ready(sim))

        def picture():
            while not os.path.isdir(sim.device_dir):
                time.sleep(0.02)
            time.sleep(1)
            write_ring(sim.ring_path)
        threading.Thread(target=picture, daemon=True).start()
        job = self.job(sim, install=True)
        self.assertIsNone(job.error)
        self.assertTrue(device.ready(sim))
        self.assertEqual([c[:2] for c in calls(sim)], [["runtime", "fetch"], ["device", "create"], ["start", "tvos"]])
        self.assertIn("Apple TV 4K (3rd generation) (at 1080p)", calls(sim)[1])
        self.assertFalse(os.path.exists(os.path.join(sim.data, "runtimes", "tvos-27.3-24K310-arm64", "bundle")))

    def test_resolution_keeps_the_device(self):
        sim = config(resolution="4k")
        os.makedirs(os.path.join(sim.data, "runtimes", "tvos-27.3-24K310-arm64", "RuntimeRoot"))
        os.makedirs(sim.device_dir)
        with open(os.path.join(sim.device_dir, "model"), "w") as f:
            f.write("Apple TV 4K (3rd generation) (at 1080p)")
        threading.Timer(0.5, write_ring, (sim.ring_path,)).start()
        self.assertIsNone(self.job(sim, install=False).error)
        with open(os.path.join(sim.device_dir, "model")) as f:
            self.assertEqual(f.read(), "Apple TV 4K (3rd generation)")

    def test_running_reads_the_answer(self):
        sim = config()
        self.assertFalse(device.running(sim))
        dev = FakeDevice(sim)
        self.addCleanup(dev.close)
        self.assertTrue(device.running(sim))
        self.assertEqual(dev.answered, 1)

    def test_errors_are_told(self):
        sim = config()
        need, device.NEED["simulator"] = device.NEED["simulator"], 10 ** 18
        self.addCleanup(device.NEED.__setitem__, "simulator", need)
        self.assertIn("Не хватает места", self.job(sim, install=True).error)
        device.NEED["simulator"] = 1
        os.environ["FAKE_FETCH_FAILS"] = "1"
        self.addCleanup(os.environ.pop, "FAKE_FETCH_FAILS")
        self.assertEqual(self.job(sim, install=True).error, "no such build")


class ScreenTests(unittest.TestCase):
    def app(self, sim):
        app = tv.App()
        self.addCleanup(app.close)
        self.addCleanup(setattr, app, "exit", True)
        return app

    def save(self, app, name):
        app.ui_key = None
        app.draw()
        pygame.image.save(app.renderer.to_surface(), os.path.join(OUT, "tvos-%s.png" % name))

    def test_welcome(self):
        app = self.app(config())
        self.assertEqual(app.view, "welcome")
        self.save(app, "welcome")
        app.focus = len(app.items()) - 1
        app.activate()
        self.assertTrue(app.exit)

    def test_overwritten_frame_is_not_shown(self):
        sim = config()
        app = self.app(sim)
        write_ring(sim.ring_path, seq=3)
        app.ring.intact = lambda: False  # tvOS drew into it while it was copied
        shown = []
        for _ in range(4):
            app.ring.checked = 0
            shown.append(app.update_screen())
        self.assertEqual(shown, [False, False, False, True])  # a slow computer still gets a picture
        app.ring.intact = lambda: True
        app.ring.checked = app.ring.seq = 0
        self.assertTrue(app.update_screen())
        self.assertEqual(app.torn, 0)

    def test_picture_menu_and_input(self):
        sim = config()
        app = self.app(sim)
        dev = FakeDevice(sim)
        self.addCleanup(dev.close)
        write_ring(sim.ring_path, color=(90, 60, 20, 255))
        app.view, app.web_link = "tv", "http://192.168.1.2:7390/k/0123456789abcdef"
        app.ring.checked = 0
        self.assertTrue(app.update_screen())
        self.save(app, "picture")
        shot = app.renderer.to_surface()
        self.assertEqual(tuple(shot.get_at((900, 500)))[:3], (20, 60, 90))
        pad, combo = tv.Pad(app.hid.send), tv.Combo()
        app.pads[0] = (None, pad, combo)
        app.pad_button(pad, combo, "a", True)
        app.pad_button(pad, combo, "back", True)
        app.pad_button(pad, combo, "start", True)
        self.assertTrue(app.menu)
        self.assertEqual(dev.expect(2), ["button select down", "button select up"])  # released for the menu
        app.focus = 1  # the gamepad row
        app.activate()
        self.assertEqual(pad.mode, "game")
        self.assertEqual(common.load_config()["gamepad"], "game")
        self.save(app, "menu")
        app.pad_button(pad, combo, "b", True)
        self.assertFalse(app.menu)
        self.assertEqual(len(dev.lines), 2)  # the menu's own buttons never reach tvOS

    def test_switch_between_systems(self):
        sim = config(system="retail")
        for name in ("tvos", "tvos-retail"):
            os.makedirs(sim.dir_of(name))
        os.makedirs(os.path.join(sim.data, "runtimes", "tvos-27.3-24K310-arm64", "RuntimeRoot"))
        with open(os.path.join(sim.dir_of("tvos"), "model"), "w") as f:
            f.write("Apple TV 4K (3rd generation) (at 1080p)")
        app = self.app(sim)
        self.assertEqual(app.view, "welcome")  # the firmware is not there yet
        self.assertIn("настоящая прошивка", [r[1] for r in app.items()])
        self.save(app, "welcome-retail")
        app.view, app.menu = "tv", True
        self.assertNotIn("Геймпад", [r[0] for r in app.items()])
        self.save(app, "menu-retail")
        app.focus = [r[0] for r in app.items()].index("Система")
        app.activate()
        self.assertEqual((app.sim.device, app.view), ("tvos", "work"))
        time.sleep(1)
        self.assertEqual(calls(sim)[:2], [["stop", "tvos-retail"], ["start", "tvos"]])  # one at a time
        app.view = "tv"
        app.switch_system()
        self.assertEqual((app.sim.device, app.view, app.pad_mode), ("tvos-retail", "welcome", "remote"))

    def test_error(self):
        app = self.app(config())
        app.fail("Не хватает места: нужно около 16 ГБ")
        self.save(app, "error")
        self.assertIn("Выбрать другой диск", [r[0] for r in app.items()])


class WebTests(unittest.TestCase):
    def setUp(self):
        self.sim = config()
        os.makedirs(os.path.join(self.sim.device_dir, "data"))
        self.server = web.Server(("127.0.0.1", 0), common.load_config())
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = {"Cookie": "tvos=" + common.web_key()}

    def ask(self, method, path, body=None, headers=None, ours=True):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        h = dict(self.cookie if headers is None else headers)
        if method == "POST" and ours:
            h["X-Tvos"] = "1"
        c.request(method, path, body if isinstance(body, bytes) or body is None else json.dumps(body), h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def test_key_is_needed(self):
        for path in ("/", "/api/apps", "/k/wrong", "/api/screen.png"):
            self.assertEqual(self.ask("GET", path, headers={})[0].status, 403, path)
        self.assertEqual(self.ask("POST", "/api/key", {"key": "up"}, headers={})[0].status, 403)
        self.assertEqual(self.ask("POST", "/api/key", {"key": "up"}, ours=False)[0].status, 403)
        r, _ = self.ask("GET", "/k/" + common.web_key(), headers={})
        self.assertEqual(r.status, 200)
        self.assertIn("HttpOnly; SameSite=Strict", r.getheader("Set-Cookie"))
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(TMP, "cfg", "artemevos", "tvos-web-key")).st_mode), 0o600)

    def test_only_the_home_network(self):
        check = web.Handler.local_network
        for address, ok in (("192.168.1.5", True), ("127.0.0.1", True), ("8.8.8.8", False)):
            fake = type("H", (), {"client_address": (address, 1)})()
            self.assertEqual(check(fake), ok, address)

    def test_apps(self):
        self.assertEqual(json.loads(self.ask("GET", "/api/apps")[1]), [])
        r, data = self.ask("POST", "/api/install?name=a.ipa", b"bad ipa")
        self.assertEqual((r.status, json.loads(data)["error"]), (502, "the app is encrypted (App Store)"))
        self.assertEqual(self.ask("POST", "/api/install?name=a.exe", b"x")[0].status, 400)
        self.assertEqual(self.ask("POST", "/api/install?name=a.ipa", b"good ipa")[0].status, 200)
        self.assertEqual(json.loads(self.ask("GET", "/api/apps")[1]), [{"id": "org.test", "name": "Тест", "version": "1.0"}])
        self.assertEqual(self.ask("POST", "/api/launch", {"id": "--all"})[0].status, 400)
        self.assertEqual(self.ask("POST", "/api/launch", {"id": "org.test"})[0].status, 200)
        self.assertEqual(self.ask("POST", "/api/remove", {"id": "org.test"})[0].status, 200)
        self.assertEqual(json.loads(self.ask("GET", "/api/apps")[1]), [])
        self.assertEqual([x for x in os.listdir(self.sim.data) if x.startswith("upload-")], [])

    def test_apps_on_the_real_firmware(self):
        common.save_setting("system", "retail")  # chosen in the menu while the panel runs
        r, data = self.ask("GET", "/api/apps")
        self.assertEqual((r.status, json.loads(data)["error"]), (502, "tvOS не запущена или ещё загружается"))
        daemon = FakeDaemon(common.Sim())
        self.addCleanup(daemon.server_close)
        self.addCleanup(daemon.shutdown)
        r, data = self.ask("POST", "/api/install?name=a.ipa", b"bad ipa")
        self.assertEqual(r.status, 502)
        self.assertIn("расшифрованный", json.loads(data)["error"])
        self.assertEqual(self.ask("POST", "/api/install?name=a.ipa", b"good ipa")[0].status, 200)
        self.assertEqual(json.loads(self.ask("GET", "/api/apps")[1]), [{"id": "org.test", "name": "Тест", "version": "1.0"}])
        self.assertEqual(self.ask("POST", "/api/launch", {"id": "org.test"})[0].status, 200)
        self.assertEqual(daemon.calls[-1], ("apps.launch", {"bundle_id": "org.test"}))
        self.assertEqual(self.ask("POST", "/api/remove", {"id": "org.test"})[0].status, 200)
        self.assertEqual(daemon.calls[-1], ("apps.uninstall", {"bundle_id": "org.test", "force": True}))
        self.assertEqual(json.loads(self.ask("GET", "/api/apps")[1]), [])

    def test_remote_and_screen(self):
        self.assertEqual(self.ask("POST", "/api/key", {"key": "home"})[0].status, 502)  # tvOS is off
        dev = FakeDevice(self.sim)
        self.addCleanup(dev.close)
        self.assertEqual(self.ask("POST", "/api/key", {"key": "home"})[0].status, 200)
        self.assertEqual(dev.expect(2), ["button tv down", "button tv up"])
        self.assertEqual(self.ask("POST", "/api/key", {"key": "power"})[0].status, 400)
        self.assertEqual(self.ask("POST", "/api/type", {"text": "привет"})[0].status, 200)
        self.assertEqual(calls(self.sim)[-1], ["--phone", "tvos", "type", "--", "привет"])
        self.assertEqual(self.ask("GET", "/api/screen.png")[1], b"\x89PNG fake")


class CommandTests(unittest.TestCase):
    def cli(self, *args, stdin=""):
        env = dict(os.environ, ARTEMEVOS_TVOS_LIB=LIB, PYTHONIOENCODING="utf-8")
        return subprocess.run([sys.executable, CLI] + list(args), env=env, capture_output=True, text=True, timeout=20, input=stdin)

    def test_commands(self):
        sim = config()
        self.assertIn("нет", self.cli("status").stdout)
        ipa = os.path.join(TMP, "x.ipa")
        with open(ipa, "wb") as f:
            f.write(b"good ipa")
        self.assertEqual(self.cli("install", ipa).returncode, 0)
        self.assertIn("org.test", self.cli("apps").stdout)
        self.assertEqual(self.cli("x86sim", "logs", "--follow").returncode, 0)
        self.assertEqual(calls(sim)[-1], ["--phone", "tvos", "logs", "--follow"])
        r = self.cli("install", "/nowhere.ipa")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Нет такого файла", r.stderr)
        self.assertEqual(self.cli("key", "up").returncode, 1)  # off

    def test_erase(self):
        sim = config()
        os.makedirs(sim.device_dir)
        marker = os.path.join(sim.device_dir, "artemevos-setup")
        open(marker, "w").close()
        self.cli("erase", stdin="n\n")
        self.assertTrue(os.path.exists(marker))
        self.assertEqual(self.cli("erase", stdin="y\n").returncode, 0)
        self.assertFalse(os.path.exists(marker))
        self.assertEqual(calls(sim)[-1], ["--phone", "tvos", "erase"])
        sim = config(system="retail")
        os.makedirs(sim.device_dir)
        self.assertEqual(self.cli("erase", stdin="y\n").returncode, 0)
        self.assertEqual(calls(sim), [["device", "delete", "tvos-retail", "--stop"]])

    def test_uninstall_keeps_other_files(self):
        sim = config()
        for d in ("app/0.23.0", "runtimes/x", "cache/y", "var/device-a64-tvos"):
            os.makedirs(os.path.join(sim.data, d))
        with open(os.path.join(sim.data, "photo.jpg"), "w"):
            pass
        os.chmod(os.path.join(sim.data, "cache", "y"), 0)
        self.cli("uninstall", stdin="n\n")
        self.assertTrue(os.path.isdir(os.path.join(sim.data, "app")))
        r = self.cli("uninstall", stdin="y\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(os.listdir(sim.data)), ["calls.log", "photo.jpg"])
        self.assertEqual(calls(sim), [["device", "delete", "tvos", "--stop"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
