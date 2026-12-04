#!/usr/bin/env python3
"""Unit tests for the gamepad detection used by artemevos-btpair."""
import importlib.util
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("btpair", os.path.join(ROOT, "rootfs/usr/lib/artemevos/btpair.py"))
btpair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(btpair)


class GamepadDetection(unittest.TestCase):
    def test_icon(self):
        self.assertTrue(btpair.is_gamepad({"Icon": "input-gaming", "Name": "whatever"}))

    def test_class_of_device(self):
        # DualShock 4 reports CoD 0x002508 (peripheral / gamepad)
        self.assertTrue(btpair.is_gamepad({"Class": 0x002508}))
        # joystick
        self.assertTrue(btpair.is_gamepad({"Class": 0x000504}))
        # keyboard (peripheral / keyboard) is not a gamepad
        self.assertFalse(btpair.is_gamepad({"Class": 0x000540, "Name": "Logitech K380"}))
        # headphones
        self.assertFalse(btpair.is_gamepad({"Class": 0x240404, "Icon": "audio-headset", "Name": "WH-1000XM4"}))

    def test_ble_appearance(self):
        self.assertTrue(btpair.is_gamepad({"Appearance": 0x03C4}))

    def test_names(self):
        for n in ("Xbox Wireless Controller", "DualSense Wireless Controller", "Wireless Controller",
                  "Pro Controller", "8BitDo Ultimate 2C", "Joy-Con (L)"):
            self.assertTrue(btpair.is_gamepad({"Name": n}), n)
        for n in ("iPhone", "JBL Flip 5", "MX Master 3", ""):
            self.assertFalse(btpair.is_gamepad({"Name": n}), n)


if __name__ == "__main__":
    unittest.main(verbosity=2)
