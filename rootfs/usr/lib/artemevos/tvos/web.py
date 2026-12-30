#!/usr/bin/env python3
"""Web panel of the tvOS mode for phones and computers in the home network.

Runs while the mode runs (tvos-session). It can only do what this file lists: remote keys, text,
app installs and removals, screenshots. x86Sim's own hub stays on this PC, because its owner link
gives full control of the account and would travel over plain HTTP here.
"""
import hmac
import http.server
import ipaddress
import json
import os
import re
import sys
import tempfile
import threading
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import apps  # noqa: E402
import common  # noqa: E402

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "panel.html")
MAX_UPLOAD = 8 * common.GB
BUNDLE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, cfg):
        super().__init__(address, Handler)
        self.key = common.web_key()
        self.installing = threading.Lock()

    @property
    def sim(self):
        return common.Sim()  # the settings of now: the menu can change the system and the disk


class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 60
    server_version = "artemevOS"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass  # the address of the first request holds the key

    # ---- answers ----------------------------------------------------------
    def answer(self, code, body=b"", kind="application/json", headers=()):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                         "img-src 'self' blob:; frame-ancestors 'none'")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json(self, value, code=200):
        self.answer(code, json.dumps(value, ensure_ascii=False).encode())

    # ---- who may use it -----------------------------------------------------
    def local_network(self):
        ip = ipaddress.ip_address(self.client_address[0])
        return ip.is_private or ip.is_loopback or ip.is_link_local

    def allowed(self):
        for part in self.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == "tvos" and hmac.compare_digest(value.encode(), self.server.key.encode()):
                return True
        return False

    # ---- requests -------------------------------------------------------------
    def do_GET(self):
        if not self.local_network():
            return self.answer(403)
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/k/"):
            if not hmac.compare_digest(path[3:].encode(), self.server.key.encode()):
                return self.answer(403, "Ссылка не подходит. Откройте её из меню tvOS.".encode(), "text/plain; charset=utf-8")
            cookie = "tvos=%s; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict" % self.server.key
            # a page, not a redirect: after a redirect from a camera app the strict cookie is not sent
            return self.answer(200, b'<meta http-equiv="refresh" content="0;url=/">', "text/html; charset=utf-8",
                               [("Set-Cookie", cookie)])
        if not self.allowed():
            return self.answer(403, "Откройте ссылку из меню tvOS (Select + Start).".encode(), "text/plain; charset=utf-8")
        if path == "/":
            with open(PAGE, "rb") as f:
                return self.answer(200, f.read(), "text/html; charset=utf-8")
        sim = self.server.sim
        try:
            if path == "/api/status":
                return self.json({"running": apps.running(sim), "installing": self.server.installing.locked()})
            if path == "/api/apps":
                return self.json(apps.installed(sim))
            if path == "/api/screen.png":
                with tempfile.TemporaryDirectory(prefix="tvos-", dir=common.RUNTIME_DIR) as d:
                    out = os.path.join(d, "s.png")
                    sim.run("screenshot", out, "2", device=True, timeout=20)
                    with open(out, "rb") as f:
                        return self.answer(200, f.read(), "image/png")
        except common.SimError as e:
            return self.json({"error": str(e)}, 502)
        self.answer(404)

    def do_POST(self):
        # the header cannot be set by a form on another site
        if not self.local_network() or not self.allowed() or self.headers.get("X-Tvos") != "1":
            self.close_connection = True
            return self.answer(403)
        path = urllib.parse.urlsplit(self.path)
        sim = self.server.sim
        try:
            if path.path == "/api/install":
                return self.install(sim, urllib.parse.parse_qs(path.query).get("name", ["app.ipa"])[0])
            size = int(self.headers.get("Content-Length") or 0)
            if size > 65536:
                self.close_connection = True
                return self.answer(413)
            body = json.loads(self.rfile.read(size) or b"{}")
            if path.path == "/api/key" and body.get("key") in apps.KEYS:
                apps.press(sim, body["key"], 0.9 if body.get("long") else 0.06)
            elif path.path == "/api/type" and isinstance(body.get("text"), str) and body["text"]:
                apps.type_text(sim, body["text"][:2000])
            elif path.path in ("/api/launch", "/api/stop", "/api/remove") and BUNDLE_ID.fullmatch(str(body.get("id", ""))):
                {"/api/launch": apps.launch, "/api/stop": apps.stop, "/api/remove": apps.remove}[path.path](sim, body["id"])
            else:
                return self.answer(400)
            return self.json({"ok": True})
        except common.SimError as e:
            return self.json({"error": str(e)}, 502)
        except (ValueError, AttributeError):
            return self.answer(400)

    def install(self, sim, name):
        size = int(self.headers.get("Content-Length") or 0)
        if not name.lower().endswith(".ipa") or not 0 < size <= MAX_UPLOAD:
            self.close_connection = True
            return self.json({"error": "Нужен файл .ipa"}, 400)
        if not self.server.installing.acquire(blocking=False):
            self.close_connection = True
            return self.json({"error": "Уже ставится другое приложение"}, 409)
        try:
            # on the disk with tvOS: /tmp and /run are memory
            with tempfile.TemporaryDirectory(prefix="upload-", dir=sim.data) as d:
                path = os.path.join(d, "app.ipa")
                with open(path, "wb") as f:
                    while size:
                        chunk = self.rfile.read(min(size, 1 << 20))
                        if not chunk:
                            self.close_connection = True
                            return
                        f.write(chunk)
                        size -= len(chunk)
                apps.install(sim, path)
            self.json({"ok": True})
        except OSError as e:
            self.close_connection = True
            self.json({"error": "Не удалось сохранить файл: %s" % e.strerror}, 507)
        finally:
            self.server.installing.release()


def main():
    cfg = common.load_config()
    if not cfg.getboolean("web", fallback=True):
        return 0
    Server(("0.0.0.0", cfg.getint("web_port", fallback=7390)), cfg).serve_forever()


if __name__ == "__main__":
    sys.exit(main())
