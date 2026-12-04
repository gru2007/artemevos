#!/usr/bin/env python3
"""artemevos-btpair — auto-pair Bluetooth gamepads while the mode picker is on screen.

The greeter keeps /run/artemevos/bt-pair-request fresh while it is visible.
While that request is fresh this daemon:
  * powers the adapter on,
  * registers a NoInputNoOutput pairing agent that only accepts gamepads,
  * runs discovery and pairs + trusts + connects every gamepad that shows up
    in pairing mode (Xbox, DualShock/DualSense, Switch Pro, 8BitDo, ...).
When the request goes stale (a session started) discovery stops and the agent
is unregistered, so GNOME/Steam handle Bluetooth as usual.

Status for the greeter is written to /run/artemevos/bt.json.
"""

import asyncio
import json
import logging
import os
import re
import time

from dbus_next import BusType, Variant, DBusError
from dbus_next.aio import MessageBus
from dbus_next.service import ServiceInterface, method

RUN_DIR = os.environ.get("ARTEMEVOS_RUN_DIR", "/run/artemevos")
REQUEST_FILE = os.path.join(RUN_DIR, "bt-pair-request")
STATUS_FILE = os.path.join(RUN_DIR, "bt.json")
REQUEST_TTL = 45          # seconds a pairing request stays valid
RETRY_AFTER = 20          # seconds before retrying a failed device
AGENT_PATH = "/org/artemevos/btpair"
BLUEZ = "org.bluez"

log = logging.getLogger("artemevos-btpair")

GAMEPAD_NAME = re.compile(
    r"(controller|gamepad|joy-?con|dualsense|dualshock|wireless controller|8bitdo|"
    r"xbox|pro controller|stadia|gamesir|flydigi|ipega|nimbus|shield)",
    re.IGNORECASE,
)


def is_gamepad(props):
    """props: dict of org.bluez.Device1 properties (plain values)."""
    icon = props.get("Icon") or ""
    if icon == "input-gaming":
        return True
    cls = props.get("Class")
    if isinstance(cls, int) and cls:
        major = (cls >> 8) & 0x1F
        minor = (cls >> 2) & 0x3F
        # peripheral, minor: joystick (0x01) / gamepad (0x02), possibly combined with keyboard/pointer bits
        if major == 0x05 and (minor & 0x0F) in (0x01, 0x02):
            return True
    appearance = props.get("Appearance")
    if appearance in (0x03C3, 0x03C4):  # BLE joystick / gamepad
        return True
    name = props.get("Name") or props.get("Alias") or ""
    return bool(GAMEPAD_NAME.search(name))


def unwrap(d):
    return {k: (v.value if isinstance(v, Variant) else v) for k, v in d.items()}


def pairing_requested():
    try:
        return time.time() - os.path.getmtime(REQUEST_FILE) < REQUEST_TTL
    except OSError:
        return False


class Agent(ServiceInterface):
    def __init__(self, daemon):
        super().__init__("org.bluez.Agent1")
        self.daemon = daemon

    def _check(self, device):
        if not self.daemon.device_is_gamepad(device):
            log.info("rejecting pairing with non-gamepad %s", device)
            raise DBusError("org.bluez.Error.Rejected", "only gamepads are auto-paired")

    @method()
    def Release(self):
        pass

    @method()
    def RequestPinCode(self, device: "o") -> "s":
        self._check(device)
        return "0000"

    @method()
    def RequestPasskey(self, device: "o") -> "u":
        self._check(device)
        return 0

    @method()
    def DisplayPasskey(self, device: "o", passkey: "u", entered: "q"):
        pass

    @method()
    def DisplayPinCode(self, device: "o", pincode: "s"):
        pass

    @method()
    def RequestConfirmation(self, device: "o", passkey: "u"):
        self._check(device)

    @method()
    def RequestAuthorization(self, device: "o"):
        self._check(device)

    @method()
    def AuthorizeService(self, device: "o", uuid: "s"):
        self._check(device)

    @method()
    def Cancel(self):
        pass


class Daemon:
    def __init__(self, bus):
        self.bus = bus
        self.agent = Agent(self)
        self.agent_registered = False
        self.discovering_by_us = False
        self.objects = {}
        self.failed = {}      # device path -> time of failure
        self.busy = set()     # device paths being paired right now
        self.bus.export(AGENT_PATH, self.agent)

    async def iface(self, path, name):
        intro = await self.bus.introspect(BLUEZ, path)
        obj = self.bus.get_proxy_object(BLUEZ, path, intro)
        return obj.get_interface(name)

    async def refresh(self):
        om = await self.iface("/", "org.freedesktop.DBus.ObjectManager")
        raw = await om.call_get_managed_objects()
        self.objects = {path: {i: unwrap(p) for i, p in ifaces.items()} for path, ifaces in raw.items()}

    def adapter_path(self):
        for path, ifaces in self.objects.items():
            if "org.bluez.Adapter1" in ifaces:
                return path
        return None

    def device_is_gamepad(self, path):
        props = self.objects.get(path, {}).get("org.bluez.Device1")
        return bool(props) and is_gamepad(props)

    async def set_agent(self, on):
        if on == self.agent_registered:
            return
        mgr = await self.iface("/org/bluez", "org.bluez.AgentManager1")
        try:
            if on:
                await mgr.call_register_agent(AGENT_PATH, "NoInputNoOutput")
                await mgr.call_request_default_agent(AGENT_PATH)
                log.info("pairing agent registered")
            else:
                await mgr.call_unregister_agent(AGENT_PATH)
                log.info("pairing agent unregistered")
        except DBusError as e:
            log.warning("agent %s failed: %s", "register" if on else "unregister", e)
        self.agent_registered = on

    async def set_discovery(self, adapter, on):
        a = await self.iface(adapter, "org.bluez.Adapter1")
        discovering = self.objects[adapter]["org.bluez.Adapter1"].get("Discovering", False)
        try:
            if on and not discovering:
                await a.call_start_discovery()
                self.discovering_by_us = True
                log.info("discovery started")
            elif not on and self.discovering_by_us:
                if discovering:
                    await a.call_stop_discovery()
                self.discovering_by_us = False
                log.info("discovery stopped")
        except DBusError as e:
            log.debug("discovery toggle: %s", e)

    async def pair(self, path, name):
        self.busy.add(path)
        try:
            dev = await self.iface(path, "org.bluez.Device1")
            log.info("pairing %s (%s)", name, path)
            await asyncio.wait_for(dev.call_pair(), timeout=40)
            await dev.set_trusted(True)
            try:
                await asyncio.wait_for(dev.call_connect(), timeout=20)
            except (DBusError, asyncio.TimeoutError) as e:
                log.info("connect after pair: %s (controller usually connects itself)", e)
            log.info("paired %s", name)
            self.failed.pop(path, None)
        except (DBusError, asyncio.TimeoutError) as e:
            log.warning("pairing %s failed: %s", name, e)
            self.failed[path] = time.time()
            try:
                dev = await self.iface(path, "org.bluez.Device1")
                if not (await dev.get_paired()):
                    adapter = self.adapter_path()
                    if adapter:
                        a = await self.iface(adapter, "org.bluez.Adapter1")
                        await a.call_remove_device(path)
            except DBusError:
                pass
        finally:
            self.busy.discard(path)

    def write_status(self, powered, pairing):
        devices = []
        for path, ifaces in self.objects.items():
            d = ifaces.get("org.bluez.Device1")
            if not d or not is_gamepad(d):
                continue
            if not (d.get("Paired") or d.get("Connected") or path in self.busy):
                continue
            state = "pairing" if path in self.busy else ("connected" if d.get("Connected") else "paired")
            entry = {"name": d.get("Alias") or d.get("Name") or d.get("Address"),
                     "connected": bool(d.get("Connected")), "paired": bool(d.get("Paired")), "state": state}
            batt = ifaces.get("org.bluez.Battery1", {}).get("Percentage")
            if batt is not None:
                entry["battery"] = batt
            devices.append(entry)
        status = {"powered": powered, "pairing": pairing, "devices": devices, "time": int(time.time())}
        try:
            tmp = STATUS_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(status, f)
            os.chmod(tmp, 0o644)
            os.replace(tmp, STATUS_FILE)
        except OSError as e:
            log.debug("status write failed: %s", e)

    async def step(self):
        await self.refresh()
        adapter = self.adapter_path()
        if not adapter:
            self.write_status(False, False)
            return
        props = self.objects[adapter]["org.bluez.Adapter1"]
        want = pairing_requested()

        if want and not props.get("Powered"):
            try:
                a = await self.iface(adapter, "org.bluez.Adapter1")
                await a.set_powered(True)
                await self.refresh()
                props = self.objects[adapter]["org.bluez.Adapter1"]
            except DBusError as e:
                log.warning("cannot power adapter: %s", e)

        await self.set_agent(want)
        if props.get("Powered"):
            await self.set_discovery(adapter, want)

        if want:
            now = time.time()
            for path, ifaces in self.objects.items():
                d = ifaces.get("org.bluez.Device1")
                if not d or d.get("Paired") or path in self.busy:
                    continue
                if not path.startswith(adapter + "/") or not is_gamepad(d):
                    continue
                # only devices currently advertising (seen during this discovery)
                if d.get("RSSI") is None:
                    continue
                if now - self.failed.get(path, 0) < RETRY_AFTER:
                    continue
                asyncio.ensure_future(self.pair(path, d.get("Alias") or d.get("Name") or path))

        self.write_status(bool(props.get("Powered")), want)

    async def run(self):
        while True:
            try:
                await self.step()
            except DBusError as e:
                log.debug("bluez not ready: %s", e)
                self.agent_registered = False
                self.write_status(False, False)   # no adapter / bluetoothd not running
            except Exception:
                log.exception("unexpected error")
            await asyncio.sleep(2)


async def main():
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(message)s")
    os.makedirs(RUN_DIR, exist_ok=True)
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    await Daemon(bus).run()


if __name__ == "__main__":
    asyncio.run(main())
