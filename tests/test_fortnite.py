#!/usr/bin/env python3
"""Tests for the Fortnite setup app logic (rootfs/usr/lib/artemevos/fortnite/core.py).

Run: python3 tests/test_fortnite.py
"""
import io
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "rootfs/usr/lib/artemevos/fortnite"))
import core  # noqa: E402

APPIMAGE = b"\x7fELF\x02\x01\x01\x00AI\x02" + b"\0" * 500


class FakeResponse(io.BytesIO):
    def __init__(self, data, length=None):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data) if length is None else length)}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class Base(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="artemevos-fortnite-test-")
        os.environ["HOME"] = self.home
        os.environ["XDG_DATA_HOME"] = os.path.join(self.home, ".local/share")

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)


class Launcher(Base):
    def test_install_writes_appimage_and_menu_entry(self):
        seen = []
        path = core.install_launcher(progress=lambda d, t: seen.append((d, t)),
                                     opener=lambda req, timeout: FakeResponse(APPIMAGE))
        self.assertTrue(core.launcher_installed())
        self.assertTrue(os.access(path, os.X_OK))
        self.assertEqual(seen[-1], (len(APPIMAGE), len(APPIMAGE)))
        with open(core.desktop_path()) as f:
            entry = f.read()
        self.assertIn('Exec="%s" %%U' % path, entry)
        self.assertIn("Name=Epic Games Launcher", entry)

    def test_html_error_page_is_rejected(self):
        with self.assertRaises(IOError):
            core.install_launcher(opener=lambda req, timeout: FakeResponse(b"<html>blocked</html>"))
        self.assertFalse(os.path.exists(core.launcher_path()))
        self.assertFalse(os.path.exists(core.launcher_path() + ".part"))

    def test_truncated_download_is_rejected(self):
        with self.assertRaises(IOError):
            core.install_launcher(opener=lambda req, timeout: FakeResponse(APPIMAGE, length=10 ** 6))
        self.assertFalse(core.launcher_installed())

    def test_cancel(self):
        with self.assertRaises(InterruptedError):
            core.install_launcher(cancelled=lambda: True, opener=lambda req, timeout: FakeResponse(APPIMAGE))

    def test_url_is_the_official_one(self):
        self.assertTrue(core.LAUNCHER_URL.startswith("https://launcher-public-service-prod06.ol.epicgames.com/"))
        self.assertTrue(core.LAUNCHER_URL.endswith("EpicGamesLauncher-x86_64.AppImage"))


class Steam(Base):
    def userdata(self, uid="12345678"):
        d = os.path.join(self.home, ".local/share/Steam/userdata", uid, "config")
        os.makedirs(d)
        return os.path.join(d, "shortcuts.vdf")

    def test_vdf_roundtrip(self):
        obj = {"shortcuts": {"0": {"appid": -123, "AppName": "Игра", "tags": {"0": "fav"},
                                   "LastPlayTime": 0, "big": ("u64", 2 ** 40)}}}
        self.assertEqual(core.vdf_load(core.vdf_dump(obj)), obj)

    def test_reads_a_real_steam_layout(self):
        # bytes as Steam writes them: type, key\0, value; 0x08 closes a map
        raw = (b"\x00shortcuts\x00" b"\x000\x00" b"\x02appid\x00" + struct.pack("<i", -5) +
               b"\x01AppName\x00Other\x00" b"\x01Exe\x00\"/usr/bin/other\"\x00" b"\x00tags\x00\x08" b"\x08" b"\x08" b"\x08")
        d = core.vdf_load(raw)
        self.assertEqual(d["shortcuts"]["0"]["AppName"], "Other")
        self.assertEqual(core.vdf_dump(d), raw)

    def test_add_shortcut_keeps_existing_and_is_idempotent(self):
        path = self.userdata()
        existing = {"shortcuts": {"0": {"appid": -5, "AppName": "Other", "Exe": '"/usr/bin/other"', "tags": {}}}}
        with open(path, "wb") as f:
            f.write(core.vdf_dump(existing))
        self.assertEqual(core.add_steam_shortcut(), [(path, "added")])
        self.assertEqual(core.add_steam_shortcut(), [(path, "present")])
        with open(path, "rb") as f:
            d = core.vdf_load(f.read())
        self.assertEqual(sorted(d["shortcuts"]), ["0", "1"])
        new = d["shortcuts"]["1"]
        self.assertEqual(new["Exe"], '"%s"' % core.launcher_path())
        self.assertEqual(new["appid"], core.shortcut_appid(new["Exe"], "Epic Games Launcher"))
        self.assertLess(new["appid"], 0)  # top bit set, stored as int32
        self.assertTrue(os.path.exists(path + ".artemevos-backup"))
        self.assertTrue(core.steam_shortcut_present())

    def test_new_file_and_several_accounts(self):
        a, b = self.userdata("111"), self.userdata("222")
        os.makedirs(os.path.join(self.home, ".local/share/Steam/userdata/0"))  # anonymous: skipped
        res = core.add_steam_shortcut()
        self.assertEqual(sorted(p for p, _ in res), sorted([a, b]))

    def test_no_steam(self):
        self.assertEqual(core.add_steam_shortcut(), [])
        self.assertFalse(core.steam_shortcut_present())


class Status(Base):
    def write(self, checks):
        p = os.path.join(self.home, "s.json")
        with open(p, "w") as f:
            json.dump({"ready": False, "checks": [{"id": k, "state": v} for k, v in checks.items()]}, f)
        return p

    def test_secure_boot_steps(self):
        cases = [
            ({"setup_mode": "fail", "ca": "fail", "secure_boot": "fail"}, "enroll"),
            ({"setup_mode": "ok", "ca": "fail", "secure_boot": "ok"}, "clear"),
            ({"setup_mode": "ok", "ca": "ok", "secure_boot": "fail"}, "enable"),
            ({"setup_mode": "ok", "ca": "ok", "secure_boot": "ok"}, "done"),
        ]
        for checks, step in cases:
            self.assertEqual(core.secure_boot_step(core.read_status(self.write(checks))), step, checks)
        self.assertEqual(core.secure_boot_step(core.read_status(os.path.join(self.home, "missing"))), "unknown")

    def test_broken_status_file(self):
        p = os.path.join(self.home, "bad.json")
        with open(p, "w") as f:
            f.write("{not json")
        self.assertIsNone(core.read_status(p))


if __name__ == "__main__":
    unittest.main(verbosity=1)
