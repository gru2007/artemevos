#!/usr/bin/env python3
"""Stands in for the x86Sim AppImage: logs its arguments, keeps a tiny state in X86SIM_DATA."""
import json
import os
import sys

data = os.environ["X86SIM_DATA"]
args = sys.argv[1:]
with open(os.path.join(data, "calls.log"), "a") as f:
    f.write(json.dumps(args) + "\n")
device = None
if args[:1] == ["--phone"]:
    device, args = args[1], args[2:]
state = os.path.join(data, "apps.json")


def apps(value=None):
    if value is not None:
        with open(state, "w") as f:
            json.dump(value, f)
    if not os.path.exists(state):
        return {"com.apple.TVSettings": {"ApplicationType": "System"}}
    with open(state) as f:
        return json.load(f)


if args[:2] == ["runtime", "fetch"]:
    if os.environ.get("FAKE_FETCH_FAILS"):
        print("no such build")
        sys.exit(1)
    base = os.path.join(data, "runtimes", "tvos-27.3-%s-arm64" % args[2])
    os.makedirs(os.path.join(base, "bundle"))
    sys.stdout.write(" 40  3.62G  40  1.45G   0      0 10.91M      0   05:40   02:16   03:24 11.66M\r")
    os.makedirs(os.path.join(base, "RuntimeRoot"))
elif args[:2] == ["firmware", "fetch"]:
    base = os.path.join(data, "runtimes", "retail", args[2].replace(",", "-") + "_27.3.1_24K330")
    os.makedirs(os.path.join(base, "root"))
    sys.stderr.write("\r####                      5.2%\r########               11.5%\n")
    open(os.path.join(base, ".ready"), "w").close()
elif args[:2] == ["device", "create"]:
    d = os.path.join(data, "var", "device-a64-" + args[-1])
    os.makedirs(os.path.join(d, "data"))
    with open(os.path.join(d, "model"), "w") as f:
        f.write(args[args.index("--model") + 1])
elif args[0] == "listapps":
    print(json.dumps({"schema": 1, "apps": apps()}))
elif args[0] == "install":
    with open(args[1], "rb") as f:
        body = f.read()
    if body != b"good ipa":
        print("the app is encrypted (App Store)", file=sys.stderr)
        sys.exit(1)
    apps(dict(apps(), **{"org.test": {"ApplicationType": "User", "CFBundleDisplayName": "Тест", "CFBundleShortVersionString": "1.0"}}))
elif args[0] == "uninstall":
    apps({k: v for k, v in apps().items() if k != args[1]})
elif args[0] == "screenshot":
    with open(args[1], "wb") as f:
        f.write(b"\x89PNG fake")
