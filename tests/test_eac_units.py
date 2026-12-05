#!/usr/bin/env python3
"""Tests for rootfs/usr/lib/artemevos/eac-units: keeping the Easy Anti-Cheat service units
in /etc/systemd/system on a read-only system. Runs the script against a fake root.

Run: python3 tests/test_eac_units.py
"""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "rootfs/usr/lib/artemevos/eac-units")
FILES = {
    "easyanticheat_eos.service": "[Service]\nExecStart=/usr/local/bin/easyanticheat_eos\n",
    "easyanticheat_eos.socket": "[Socket]\nListenSequentialPacket=@easyanticheat_eos\n",
    "sockets.target.d/easyanticheat_eos.conf": "[Unit]\nUpholds=easyanticheat_eos.socket\n",
}
LIB = "usr/lib/systemd/system"
ETC = "etc/systemd/system"
UPPER = "run/artemevos-overlay/usr-lib-systemd-system/upper"


class EacUnits(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="artemevos-eac-units-")
        self.log = os.path.join(self.root, "systemctl.log")
        fake = os.path.join(self.root, "systemctl")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\necho "$*" >> "%s"\n' % self.log)
        os.chmod(fake, 0o755)
        self.env = dict(os.environ, ARTEMEVOS_EAC_UNITS_ROOT=self.root, SYSTEMCTL=fake)
        os.makedirs(os.path.join(self.root, LIB, "sockets.target.d"))
        os.makedirs(os.path.join(self.root, ETC))
        with open(os.path.join(self.root, LIB, "other.service"), "w") as f:
            f.write("[Service]\n")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def run_script(self, action):
        res = subprocess.run(["bash", SCRIPT, action], env=self.env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def path(self, where, name):
        return os.path.join(self.root, where, name)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().splitlines()

    def install(self):
        for name, text in FILES.items():
            with open(self.path(LIB, name), "w") as f:
                f.write(text)

    def test_installer_files_are_kept_in_etc(self):
        self.install()
        self.run_script("sync")
        for name, text in FILES.items():
            with open(self.path(ETC, name)) as f:
                self.assertEqual(f.read(), text)
            self.assertEqual(stat.S_IMODE(os.stat(self.path(ETC, name)).st_mode), 0o644)
        self.assertFalse(os.path.exists(self.path(ETC, "other.service")))  # only EAC
        self.assertEqual(self.calls(), ["daemon-reload", "start easyanticheat_eos.socket"])

    def test_nothing_changed_nothing_reloaded(self):
        self.install()
        self.run_script("sync")
        os.remove(self.log)
        self.run_script("sync")
        self.assertEqual(self.calls(), [])

    def test_service_update_is_copied(self):
        self.install()
        self.run_script("sync")
        with open(self.path(LIB, "easyanticheat_eos.service"), "w") as f:
            f.write("[Service]\nExecStart=/usr/local/bin/easyanticheat_eos --v2\n")
        self.run_script("sync")
        with open(self.path(ETC, "easyanticheat_eos.service")) as f:
            self.assertIn("--v2", f.read())

    def test_boot_puts_kept_files_back(self):
        # after a reboot or an update /usr/lib/systemd/system has no EAC files, /etc does
        for name, text in FILES.items():
            os.makedirs(os.path.dirname(self.path(ETC, name)), exist_ok=True)
            with open(self.path(ETC, name), "w") as f:
                f.write(text)
        self.run_script("boot")
        for name, text in FILES.items():
            with open(self.path(LIB, name)) as f:
                self.assertEqual(f.read(), text)
        self.assertEqual(self.calls(), [])  # no daemon-reload this early

    def test_boot_keeps_files_of_an_unlocked_system(self):
        self.install()  # written straight into the deployment after artemevos-unlock
        self.run_script("boot")
        for name in FILES:
            self.assertTrue(os.path.exists(self.path(ETC, name)), name)

    def test_uninstall_removes_the_kept_files(self):
        os.makedirs(os.path.join(self.root, UPPER))  # the overlay is mounted
        self.install()
        self.run_script("sync")
        for name in FILES:
            os.remove(self.path(LIB, name))
        os.remove(self.log)
        self.run_script("sync")
        for name in FILES:
            self.assertFalse(os.path.exists(self.path(ETC, name)), name)
        self.assertEqual(self.calls(), ["daemon-reload"])

    def test_boot_never_removes(self):
        # at boot the overlay is fresh and empty: missing files must not look like an uninstall
        os.makedirs(os.path.join(self.root, UPPER))
        self.install()
        self.run_script("sync")
        for name in FILES:
            os.remove(self.path(LIB, name))
        self.run_script("boot")
        for name in FILES:
            self.assertTrue(os.path.exists(self.path(ETC, name)), name)
            self.assertTrue(os.path.exists(self.path(LIB, name)), name)

    def test_unlocked_system_without_overlay_never_removes(self):
        self.install()
        self.run_script("sync")
        os.remove(self.path(LIB, "easyanticheat_eos.service"))
        self.run_script("sync")
        self.assertTrue(os.path.exists(self.path(ETC, "easyanticheat_eos.service")))


if __name__ == "__main__":
    unittest.main(verbosity=1)
