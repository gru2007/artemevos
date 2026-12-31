#!/usr/bin/env python3
"""Tests for rootfs/usr/lib/artemevos/greeter/build-themes (the picker wallpapers built into
the image): downloads are checked against sha256, a broken theme does not stop the others,
finished themes are not built twice. ffmpeg and the network are faked.

Run: python3 tests/test_build_themes.py
"""
import hashlib
import io
import os
import shutil
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "rootfs/usr/lib/artemevos/greeter/build-themes")

bt = types.ModuleType("build_themes")
bt.__file__ = SCRIPT
with open(SCRIPT) as f:
    exec(compile(f.read(), SCRIPT, "exec"), bt.__dict__)

GOOD = b"fake-video-good"
OTHER = b"fake-video-other"


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class BuildThemes(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="artemevos-themes-")
        self.bin = tempfile.mkdtemp(prefix="artemevos-fakeffmpeg-")
        ffmpeg = os.path.join(self.bin, "ffmpeg")
        with open(ffmpeg, "w") as f:
            # writes "encoded:<input>" to the output file (the last argument)
            f.write('#!/bin/sh\nfor a; do last=$a; done\nin=$(echo "$@" | sed "s/.* -i \\([^ ]*\\) .*/\\1/")\n'
                    'printf "encoded:%s" "$(cat "$in")" > "$last"\n')
        os.chmod(ffmpeg, 0o755)
        bt.FFMPEG = ffmpeg
        self.fps = os.path.join(self.bin, "fps")
        with open(self.fps, "w") as f:
            f.write("60/1\n")
        ffprobe = os.path.join(self.bin, "ffprobe")
        with open(ffprobe, "w") as f:
            f.write('#!/bin/sh\ncat "%s"\n' % self.fps)
        os.chmod(ffprobe, 0o755)
        bt.FFPROBE = ffprobe
        self.fetched = []
        with open(os.path.join(self.base, "themes.ini"), "w") as f:
            f.write("[good]\nsource = https://example.invalid/good.mp4\nsha256 = %s\n\n"
                    "[tampered]\nsource = https://example.invalid/other.mp4\nsha256 = %s\n"
                    % (hashlib.sha256(GOOD).hexdigest(), hashlib.sha256(GOOD).hexdigest()))

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)
        shutil.rmtree(self.bin, ignore_errors=True)

    def opener(self, req, timeout):
        self.fetched.append(req.full_url)
        return Response(GOOD if req.full_url.endswith("good.mp4") else OTHER)

    def test_builds_good_and_skips_tampered(self):
        built, failed = bt.build(self.base, opener=self.opener)
        self.assertEqual((built, failed), (["good"], ["tampered"]))
        with open(os.path.join(self.base, "good", "bg.mp4"), "rb") as f:
            self.assertEqual(f.read(), b"encoded:" + GOOD)
        self.assertTrue(os.path.exists(os.path.join(self.base, "good", "still.jpg")))
        self.assertFalse(os.path.exists(os.path.join(self.base, "tampered")))

    def test_second_run_does_not_download_again(self):
        bt.build(self.base, opener=self.opener)
        self.fetched.clear()
        built, _ = bt.build(self.base, only={"good"}, opener=self.opener)
        self.assertEqual(built, ["good"])
        self.assertEqual(self.fetched, [])

    def test_ffmpeg_never_reads_stdin(self):
        # the image build feeds its chroot script through stdin: ffmpeg must not swallow it
        calls = []
        real = bt.subprocess.run
        bt.subprocess.run = lambda cmd, **kw: (calls.append((cmd, kw)), real(cmd, **kw))[1]
        try:
            bt.build(self.base, only={"good"}, opener=self.opener)
        finally:
            bt.subprocess.run = real
        self.assertEqual(len(calls), 3)  # ffprobe, encode, still frame
        for cmd, kw in calls:
            self.assertIs(kw.get("stdin"), bt.subprocess.DEVNULL)
            if cmd[0] == bt.FFMPEG:
                self.assertIn("-nostdin", cmd)

    def encode_vf(self):
        calls = []
        real = bt.subprocess.run
        bt.subprocess.run = lambda cmd, **kw: (calls.append(cmd), real(cmd, **kw))[1]
        try:
            bt.build(self.base, only={"good"}, opener=self.opener)
        finally:
            bt.subprocess.run = real
        enc = [c for c in calls if c[0] == bt.FFMPEG and "-vf" in c][0]
        return enc[enc.index("-vf") + 1]

    def test_fps_is_capped(self):
        self.assertIn("fps=24,", self.encode_vf())

    def test_fps_is_never_raised(self):
        with open(self.fps, "w") as f:
            f.write("15/1\n")
        self.assertIn("fps=15,", self.encode_vf())

    def draw_themes(self):
        """ffmpeg that counts the bytes of the drawn frames it is given."""
        with open(bt.FFMPEG, "w") as f:
            f.write('#!/bin/sh\nfor a; do last=$a; done\ncase "$*" in *pipe:0*) wc -c > "$last"; echo "$@" > "$last.args";;'
                    ' *) echo still > "$last";; esac\n')
        with open(bt.FFPROBE, "w") as f:
            f.write('#!/bin/sh\ncase "$*" in *duration*) echo 1.05;; *) echo 24/1;; esac\n')
        with open(os.path.join(self.base, "themes.ini"), "a") as f:
            f.write("\n[scene]\ndraw = village\n\n[over]\nsource = https://example.invalid/good.mp4\nsha256 = %s\n"
                    "decor = pixel snow garland fireworks\n" % hashlib.sha256(GOOD).hexdigest())

    def test_draws_new_year_themes(self):
        self.draw_themes()
        bt.newyear().SECONDS, seconds = 1, bt.newyear().SECONDS
        self.addCleanup(setattr, bt.newyear(), "SECONDS", seconds)
        self.assertEqual(bt.build(self.base, only={"scene", "over"}, opener=self.opener), (["scene", "over"], []))
        self.assertEqual(self.fetched, ["https://example.invalid/good.mp4"])  # a scene has no source
        for tid, size in (("scene", 480 * 270 * 3 * 24), ("over", 480 * 270 * 4 * 25)):
            with open(os.path.join(self.base, tid, "bg.mp4")) as f:
                self.assertEqual(int(f.read()), size, tid)
        self.fetched.clear()
        bt.build(self.base, only={"scene", "over"}, opener=self.opener)
        self.assertEqual(self.fetched, [])  # already built

    def test_drawing_has_no_seam(self):
        ny = bt.newyear()
        n = ny.SECONDS * ny.FPS
        for name, scene in ny.SCENES.items():
            sc, surf, shots = scene(ny.SECONDS), ny.pygame.Surface((ny.W, ny.H), 0, 32), {}
            for i in (n - 2, n - 1, 0, 1, 2):
                sc.draw(surf, i / n)
                shots[i] = ny.pygame.image.tobytes(surf, "RGB")

            def step(a, b):
                return sum(abs(x - y) for x, y in zip(shots[a], shots[b]))
            usual = max(step(n - 2, n - 1), step(0, 1), step(1, 2))
            self.assertGreater(usual, 0, name)
            self.assertLess(step(n - 1, 0), usual * 1.5, name)  # the video starts again without a jump

    def test_shipped_decor_is_known(self):
        cat = bt.configparser.ConfigParser(interpolation=None)
        cat.read(os.path.join(os.path.dirname(HERE), "rootfs/usr/share/artemevos/greeter/themes/themes.ini"), encoding="utf-8")
        for tid in cat.sections():
            if cat[tid].get("draw"):
                self.assertIn(cat[tid]["draw"], bt.newyear().SCENES)
            for w in cat[tid].get("decor", "").split():
                self.assertRegex(w, r"^(pixel|snow|garland|fireworks|window=\d+:\d+:\d+:\d+)$", tid)

    def test_only_selected(self):
        built, failed = bt.build(self.base, only={"good"}, opener=self.opener)
        self.assertEqual((built, failed), (["good"], []))
        self.assertEqual(len(self.fetched), 1)


if __name__ == "__main__":
    unittest.main(verbosity=1)
