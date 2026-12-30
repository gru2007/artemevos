"""Apps, remote keys and text for tvOS: what the web panel and artemevos-tvos share."""
import os
import tempfile
import time
import urllib.request

import common
import guest
from device import running  # noqa: F401

# name -> input line without the state (SIMHID.md); arrows are keys of the keyboard, as on Apple's simulator
KEYS = {
    "up": "key 82", "down": "key 81", "left": "key 80", "right": "key 79",
    "select": "button select", "back": "button menu", "home": "button tv", "play": "button playpause",
}


def press(sim, name, hold=0.06):
    kind, code = KEYS[name].split(" ")
    hid = common.Hid(sim.hid_path)
    fmt = "key %s " + code if kind == "key" else "button " + code + " %s"
    try:
        if not hid.send(fmt % "down"):
            raise common.SimError("tvOS не запущена")
        time.sleep(hold)
        hid.send(fmt % "up")
    finally:
        hid.close()


def type_text(sim, text):
    sim.run("type", "--", text, device=True, timeout=30)


def installed(sim):
    """[{id, name, version}] of the user's apps."""
    if sim.retail:
        return sorted(guest.apps(sim), key=lambda a: a["name"].lower())
    out = []
    for ident, a in sim.json("listapps", device=True)["apps"].items():
        if a.get("ApplicationType") == "User":
            out.append({"id": ident, "name": a.get("CFBundleDisplayName") or a.get("CFBundleName") or ident,
                        "version": str(a.get("CFBundleShortVersionString") or a.get("CFBundleVersion") or "")})
    return sorted(out, key=lambda a: a["name"].lower())


def install(sim, path):
    if sim.retail:
        if not path.startswith(("http://", "https://")):
            return guest.install(sim, path)
        with tempfile.TemporaryDirectory(prefix="upload-", dir=sim.data) as d:
            local = os.path.join(d, "app.ipa")
            try:
                urllib.request.urlretrieve(path, local)
            except (OSError, ValueError) as e:
                raise common.SimError("Не удалось скачать: %s" % e) from None
            return guest.install(sim, local)
    return sim.run("install", path, device=True, timeout=900)


def launch(sim, ident):
    if sim.retail:
        return guest.call(sim, "apps.launch", bundle_id=ident)
    sim.run("launch", ident, device=True)


def stop(sim, ident):
    if sim.retail:
        return guest.call(sim, "apps.terminate", bundle_id=ident)
    sim.run("terminate", ident, device=True)


def remove(sim, ident):
    if sim.retail:
        return guest.call(sim, "apps.uninstall", bundle_id=ident, force=True)
    sim.run("uninstall", ident, device=True)
