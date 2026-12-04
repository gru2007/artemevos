#!/usr/bin/env python3
"""Stand-in for ffmpeg in tests: emits raw RGBX frames of the size asked for in the first `crop=W:H`.
The whole -vf string is saved next to the frames for assertions (ARTEMEVOS_FAKE_VF)."""
import os
import re
import sys
import time

vf = sys.argv[sys.argv.index("-vf") + 1]
w, h = map(int, re.search(r"crop=(\d+):(\d+)", vf).groups())
if os.environ.get("ARTEMEVOS_FAKE_VF"):
    with open(os.environ["ARTEMEVOS_FAKE_VF"], "w") as f:
        f.write(vf)
out = sys.stdout.buffer
i = 0
try:
    while True:
        row = b"".join(bytes((x * 255 // w, (i * 40) % 256, 160, 0)) for x in range(w))
        out.write(row * h)
        out.flush()
        i += 1
        time.sleep(1 / 15)
except (BrokenPipeError, KeyboardInterrupt):
    pass
