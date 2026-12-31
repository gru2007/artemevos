#!/usr/bin/env python3
"""New Year pictures for the mode picker, drawn while the image is built (used by build-themes).

Two kinds, both named in themes.ini:
  draw  = village | square | room        a whole pixel-art scene, 480x270 stretched to 1920x1080
  decor = snow garland fireworks ...     snow, lights and fireworks over another wallpaper

Every movement repeats a whole number of times per loop, so the video has no seam. The left third
of the screen is under the picker's panel: whatever matters is drawn to the right of it.
"""
import math
import os
import random

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402

W, H = 480, 270
FPS = 24
SECONDS = 16
BULBS = [(255, 84, 84), (255, 200, 72), (92, 220, 120), (90, 170, 255), (255, 120, 220)]
TAU = math.tau


# ---- helpers ---------------------------------------------------------------

def mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(surf, stops, top=0, bottom=None):
    """Vertical gradient in flat bands with a dithered edge, like old pixel art."""
    w, h = surf.get_size()
    bottom = h if bottom is None else bottom
    n = (len(stops) - 1) * 5
    band = (bottom - top) / n

    def color(i):
        p = max(0, min(n - 1, i)) / (n - 1) * (len(stops) - 1)
        k = min(len(stops) - 2, int(p))
        return mix(stops[k], stops[k + 1], p - k)
    for y in range(top, bottom):
        i = int((y - top) / band)
        pygame.draw.line(surf, color(i), (0, y), (w, y))
        if (i + 1) * band - (y - top) < 3:  # the last rows of a band: every other pixel of the next one
            c = color(i + 1)
            for x in range(y % 2, w, 2):
                surf.set_at((x, y), c)


_glows = {}


def glow(surf, pos, radius, color, strength=1.0, add=True):
    """A soft round light. add=False for a transparent layer (alpha instead of adding)."""
    strength = max(0.0, min(1.0, strength))
    key = (radius, tuple(color), int(strength * 16), add)
    img = _glows.get(key)
    if img is None:
        img = pygame.Surface((2 * radius + 1, 2 * radius + 1), 0 if add else pygame.SRCALPHA)
        for y in range(2 * radius + 1):
            for x in range(2 * radius + 1):
                f = max(0.0, 1 - math.hypot(x - radius, y - radius) / radius) ** 2 * strength
                img.set_at((x, y), mix((0, 0, 0), color, f) if add else tuple(color) + (int(255 * f),))
        if len(_glows) > 600:
            _glows.clear()
        _glows[key] = img
    surf.blit(img, (int(pos[0]) - radius, int(pos[1]) - radius), special_flags=pygame.BLEND_RGB_ADD if add else 0)


def sprite(rows, colors):
    img = pygame.Surface((max(len(r) for r in rows), len(rows)), pygame.SRCALPHA)
    for y, row in enumerate(rows):
        for x, c in enumerate(row):
            if c in colors:
                img.set_at((x, y), colors[c])
    return img


# ---- moving parts (t = 0..1 over the loop) ---------------------------------

class Snow:
    """px = size of a "pixel": 1 at 480x270; on a full-size layer flakes are soft and round."""

    def __init__(self, size, count, seconds, seed=1, soft=False, scale=1.0, area=None, wind=0):
        self.area = area or pygame.Rect(0, 0, *size)
        self.soft, self.wind = soft, wind
        rnd = random.Random(seed)
        self.flakes = []
        for _ in range(count):
            z = rnd.random() ** 1.6  # 0 far .. 1 near
            turns = max(1, round(seconds * (0.055 + 0.11 * z)))
            r = scale * (1.2 + 4.6 * z) if soft else (2 if z > 0.75 else 1)
            self.flakes.append((rnd.random(), rnd.random(), turns, rnd.randint(1, 4), rnd.random(), (2 + 6 * z) * scale,
                                r, 0.35 + 0.65 * z))
        self.imgs = {}

    def dot(self, r, a):
        key = (round(r * 2) / 2, round(a, 1))
        if key not in self.imgs:
            n = int(key[0] * 4) + 2
            img = pygame.Surface((n, n), pygame.SRCALPHA)
            for y in range(n):
                for x in range(n):
                    d = math.hypot(x + .5 - n / 2, y + .5 - n / 2) / (n / 2)
                    img.set_at((x, y), (245, 250, 255, int(255 * key[1] * max(0, 1 - d) ** 1.1)))
            self.imgs[key] = img
        return self.imgs[key]

    def draw(self, surf, t):
        a = self.area
        for x0, y0, turns, waves, phase, sway, r, alpha in self.flakes:
            m = r * 3
            y = (y0 + turns * t) % 1.0
            x = (x0 + self.wind * y) % 1.0
            px = a.left + x * a.width + sway * math.sin(TAU * (waves * t + phase))
            py = a.top - m + y * (a.height + 2 * m)
            if self.soft:
                img = self.dot(r, alpha)
                surf.blit(img, (px - img.get_width() / 2, py - img.get_height() / 2))
            elif a.collidepoint(px, py):
                c = mix((130, 150, 190), (255, 255, 255), alpha)
                surf.fill(c, pygame.Rect(int(px), int(py), int(r), int(r)).clip(a))


def garland(surf, t, seconds, points, sag, step, r=1, add=True, wire=(30, 34, 44), seed=0):
    """Lights on a wire between the points; neighbours blink in turn."""
    n = 0
    cycles = max(1, round(seconds / 2.4))
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        def at(p):
            return x0 + (x1 - x0) * p, y0 + (y1 - y0) * p + sag * 4 * p * (1 - p)
        line = [at(i / 24) for i in range(25)]
        pygame.draw.lines(surf, wire, False, line, max(1, int(r)))
        count = max(2, int(math.hypot(x1 - x0, y1 - y0) / step))
        for i in range(count):
            x, y = at((i + 0.5) / count)
            c = BULBS[(n + seed) % len(BULBS)]
            on = 0.5 + 0.5 * math.sin(TAU * (cycles * t + (n % 3) / 3))
            on = 0.25 + 0.75 * on
            y += r
            glow(surf, (x, y + r), int(8 * r), c, 0.75 * on, add)
            body = pygame.Rect(0, 0, max(2, int(2 * r)), max(3, int(3 * r)))
            body.midtop = (int(x), int(y))
            if r > 2:
                pygame.draw.ellipse(surf, mix((40, 30, 40), c, 0.35 + 0.65 * on), body.inflate(r, r * 1.6))
                pygame.draw.ellipse(surf, mix(c, (255, 255, 255), 0.75 * on), body.inflate(-r * 0.6, -r * 0.4))
            else:
                surf.fill(mix((60, 40, 50), c, 0.4 + 0.6 * on), body)
                surf.set_at(body.topleft, mix(c, (255, 255, 255), 0.8 * on))
            n += 1


class Fireworks:
    def __init__(self, area, seconds, count, seed=3, scale=1.0, add=True, size=(28, 48)):
        rnd = random.Random(seed)
        self.seconds, self.scale, self.add = seconds, scale, add
        self.shots = []
        for i in range(count):
            start = (i + rnd.uniform(0, 0.7)) * seconds / count
            x = area.left + ((i * 0.618 + rnd.uniform(-.06, .06)) % 1.0) * area.width
            y = area.top + rnd.random() * area.height
            c = rnd.choice(BULBS + [(255, 230, 170), (170, 230, 255)])
            kind = rnd.choice(("ball", "ball", "ring", "willow"))
            n = 44 if kind == "ring" else 110
            sparks = []
            for k in range(n):
                a = TAU * k / n + rnd.uniform(-.05, .05)
                v = 1.0 if kind == "ring" else math.sqrt(rnd.random())
                sparks.append((math.cos(a) * v, math.sin(a) * v * (0.95 if kind != "ring" else 0.6), rnd.random()))
            self.shots.append((start, x, y, c, kind, rnd.uniform(*size) * scale, sparks))

    def draw(self, surf, t, ground):
        now = t * self.seconds
        s = self.scale
        for start, x, y, c, kind, size, sparks in self.shots:
            age = (now - start) % self.seconds
            if age < 0.8:  # the rocket
                p = age / 0.8
                ry = ground + (y - ground) * (1 - (1 - p) ** 2)
                for k in range(6):
                    a = max(0.0, (1 - k / 6) * 0.9)
                    col = mix((0, 0, 0), (255, 220, 160), a)
                    pos = pygame.Rect(int(x), int(ry + k * 2 * s), max(1, int(s)), max(1, int(2 * s)))
                    if self.add:
                        surf.fill(col, pos, special_flags=pygame.BLEND_RGB_ADD)
                    else:
                        surf.fill((255, 220, 160, int(255 * a)), pos)
                continue
            age -= 0.8
            life = 2.6 if kind == "willow" else 2.0
            if age > life:
                continue
            p = age / life
            if p < 0.22:
                glow(surf, (x, y), int(size * 1.5), c, 0.55 * (1 - p / 0.22), self.add)
            for trail in range(4):
                q = p - trail * 0.035
                if q <= 0:
                    continue
                reach = size * (1 - (1 - q) ** 3)
                fall = size * (1.1 if kind == "willow" else 0.45) * q * q
                fade = min(1.0, 1.25 * (1 - p) ** 0.7) * (1 - trail / 4)
                for dx, dy, tw in sparks:
                    f = fade
                    if p > 0.5:  # glitter before going out
                        f *= 0.35 + 0.65 * (math.sin(TAU * (tw + age * 5)) > 0)
                    col = mix(c, (255, 255, 255), 0.7 * (1 - p) if trail == 0 else 0)
                    dot = max(1, int(s * (2 if tw < 0.4 and trail == 0 else 1)))
                    pos = pygame.Rect(int(x + dx * reach), int(y + dy * reach + fall), dot, dot)
                    if self.add:
                        surf.fill(mix((0, 0, 0), col, f), pos, special_flags=pygame.BLEND_RGB_ADD)
                    else:
                        surf.fill(col + (int(255 * f),), pos)


def spruce(surf, cx, base, height, width, dark, light, snow=None, tiers=7, seed=5):
    """A fir with ragged branches; returns the places for the lights."""
    rnd = random.Random(seed)
    spots = []
    top = base - height
    for i in range(tiers):
        y0 = top + height * i / (tiers + 1.2)
        y1 = top + height * (i + 1.9) / (tiers + 1.2) if i < tiers - 1 else base
        half = width / 2 * ((i + 1.2) / tiers) ** 0.9
        for y in range(int(y0), int(y1)):
            p = (y - y0) / max(1, y1 - y0)
            hw = half * (0.12 + 0.88 * p) + rnd.choice((-1, 0, 0, 1))
            for x in range(int(cx - hw), int(cx + hw) + 1):
                side = (x - cx) / max(1, hw)
                c = mix(light, dark, 0.45 + 0.5 * side + 0.35 * (p < 0.3) + rnd.uniform(-.12, .12))
                surf.set_at((x, y), c)
        if snow:
            for x in range(int(cx - half), int(cx + half)):
                if rnd.random() < 0.62:
                    d = abs(x - cx) / max(1, half)
                    if d > 0.25:
                        surf.set_at((x, int(y1 - 2 - (1 - d) * 2 + rnd.random() * 2)), snow)
        n = 2 + i
        for k in range(n):
            u = (k + 0.5) / n * 2 - 1
            spots.append((cx + u * half * 0.82, y1 - 5 - 4 * (1 - u * u) + rnd.randint(-1, 1)))
    return spots


def star(surf, cx, cy, r, t, seconds):
    f = 0.75 + 0.25 * math.sin(TAU * round(seconds / 2) * t)
    glow(surf, (cx, cy), r * 5, (255, 205, 110), 0.7 * f)
    pts = [(cx + (r if i % 2 == 0 else r * 0.42) * math.sin(TAU * i / 10), cy - (r if i % 2 == 0 else r * 0.42) * math.cos(TAU * i / 10))
           for i in range(10)]
    pygame.draw.polygon(surf, (255, 226, 130), pts)
    surf.set_at((int(cx), int(cy)), (255, 255, 240))


def tree_lights(surf, spots, t, seconds, seed=0):
    cycles = max(1, round(seconds / 2))
    for i, (x, y) in enumerate(spots):
        c = BULBS[(i * 2 + seed) % len(BULBS)]
        on = 0.3 + 0.7 * (0.5 + 0.5 * math.sin(TAU * (cycles * t + (i * 5 % 7) / 7)))
        glow(surf, (x, y), 7, c, 0.6 * on)
        surf.fill(mix(c, (255, 255, 255), 0.55 * on), (int(x), int(y), 2, 2))


def stars(surf, t, seconds, count, bottom, seed=9):
    rnd = random.Random(seed)
    for _ in range(count):
        x, y = rnd.randrange(W), int(rnd.random() ** 1.3 * bottom)
        n, ph, b = rnd.randint(2, 6), rnd.random(), rnd.uniform(.25, .9)
        f = b * (0.65 + 0.35 * math.sin(TAU * (n * t + ph)))
        surf.fill(mix((0, 0, 0), (215, 228, 255), f), (x, y, 1, 1), special_flags=pygame.BLEND_RGB_ADD)
        if b > 0.82:
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                surf.fill(mix((0, 0, 0), (170, 190, 255), f * 0.35), (x + dx, y + dy, 1, 1), special_flags=pygame.BLEND_RGB_ADD)


def hills(surf, base, amp, color, seed, top=None):
    rnd = random.Random(seed)
    parts = [(rnd.uniform(.004, .02), rnd.random() * TAU, rnd.uniform(.3, 1)) for _ in range(4)]
    ys = []
    for x in range(W):
        y = int(base + amp * sum(a * math.sin(x * f * TAU / 2 + p) for f, p, a in parts) / 2)
        pygame.draw.line(surf, color, (x, y), (x, H))
        if top:
            pygame.draw.line(surf, top, (x, y), (x, y + 1))
        ys.append(y)
    return ys


SLEIGH = sprite([
    "..............................................rr....",
    ".............................................rrrw...",
    "..b..b......b..b......b..b...................wffw...",
    "...bb........bb........bb....................fwwf...",
    "..bbbb......bbbb......bbbb..............ggg.rrwwrr..",
    ".nbb.......bbb.......bbb...............ggggg.rrrrrr.",
    "....bbbbbb....bbbbbb....bbbbbb.........ggggg.rrrrrr.",
    "....bbbbbbb...bbbbbbb...bbbbbbbyyyyyyyyyggggyrrrrryy",
    "....bbbbbb....bbbbbb....bbbbbb.......yyRRRRRRRRRRRy.",
    "....b....b....b....b....b....b........yRRRRRRRRRRR..",
    "...b....b....b....b....b....b..........yRRRRRRRRR...",
    "......................................y...y....y....",
    ".....................................yyyyyyyyyyyyyy.",
], {"b": (150, 104, 74), "n": (255, 70, 60), "r": (214, 48, 52), "R": (166, 34, 44), "w": (245, 245, 250),
    "f": (240, 190, 160), "g": (110, 78, 56), "y": (232, 184, 92)})


# ---- scenes ----------------------------------------------------------------

class Village:
    """A snowed-in village under northern lights; Father Frost's sleigh passes the moon."""

    def __init__(self, seconds):
        self.s = seconds
        bg = self.sky = pygame.Surface((W, H))
        gradient(bg, [(9, 12, 40), (20, 30, 78), (52, 62, 124), (112, 104, 158)], 0, 190)
        front = self.front = pygame.Surface((W, H), pygame.SRCALPHA)
        hills(front, 150, 16, (52, 66, 122), 4, (92, 108, 164))
        rnd = random.Random(12)
        ys = hills(front, 172, 10, (74, 92, 150), 8, (128, 146, 198))
        for x in sorted(rnd.sample(range(0, W, 5), 60)):
            h = rnd.randint(14, 28)
            spruce(front, x, ys[x] + 5, h, h * 0.55, (22, 34, 68), (44, 66, 104), (150, 170, 214), 4, x)
        ys = hills(front, 206, 7, (128, 148, 200), 21, (196, 210, 240))
        self.windows, self.chimneys = [], []
        for x, w, h, wall in ((176, 44, 24, (96, 58, 52)), (236, 36, 20, (74, 62, 92)), (330, 48, 26, (108, 66, 48)),
                              (398, 36, 20, (70, 72, 104)), (446, 42, 24, (100, 56, 60))):
            self.house(front, x, ys[min(W - 1, x + w // 2)] + 8, w, h, wall, rnd)
        for x, h in ((222, 40), (310, 46), (388, 42), (440, 36)):
            spruce(front, x, ys[x] + 14, h, h * 0.55, (20, 44, 58), (46, 90, 88), (206, 220, 246), 5, x)
        ys = hills(front, 240, 5, (184, 200, 236), 33, (232, 240, 255))
        for _ in range(500):  # sparkle and shade of the snow
            x = rnd.randrange(W)
            y = rnd.randrange(ys[x] + 3, H)
            front.set_at((x, y), rnd.choice(((206, 218, 246), (166, 184, 226), (240, 246, 255))))
        self.tree = spruce(front, 284, 246, 98, 62, (14, 52, 46), (42, 112, 78), (224, 236, 250), 7, 3)
        self.snowman(front, 356, 246)
        self.far = Snow((W, H), 110, seconds, 5)
        self.near = Snow((W, H), 60, seconds, 6, wind=.05)

    def house(self, s, x, base, w, h, wall, rnd):
        body = pygame.Rect(x, base - h, w, h)
        s.fill(wall, body)
        for y in range(body.top + 3, body.bottom, 4):
            pygame.draw.line(s, mix(wall, (0, 0, 0), 0.22), (x, y), (x + w - 1, y))
        roof = h * 0.8
        snow = [(x - 5, base - h + 2), (x + w / 2, base - h - roof), (x + w + 4, base - h + 2)]
        cx = x + int(w * 0.72)
        s.fill(mix(wall, (30, 20, 30), 0.4), (cx, base - h - int(roof * .8), 5, 14))
        s.fill((236, 242, 255), (cx - 1, base - h - int(roof * .8) - 2, 7, 3))
        self.chimneys.append((cx + 2, base - h - int(roof * .8) - 3))
        pygame.draw.polygon(s, (222, 232, 252), snow)
        pygame.draw.polygon(s, (160, 178, 222), [snow[1], snow[2], (x + w / 2 + 3, base - h + 2)])
        for k in range(x - 4, x + w + 4, 3):
            pygame.draw.line(s, (222, 232, 252), (k, base - h + 2), (k, base - h + 2 + rnd.randint(1, 4)))
        n = 2 if w < 42 else 3
        for i in range(n):
            wx = x + int(w * (i + .5) / n) - 3
            if i == n - 1 and n == 3:
                s.fill((58, 34, 34), (wx, base - 14, 7, 14))
                pygame.draw.circle(s, (54, 130, 74), (wx + 3, base - 10), 2)
                s.set_at((wx + 3, base - 8), (230, 60, 60))
                continue
            s.fill((60, 38, 36), (wx - 1, base - h + 6, 9, 10))
            s.fill((255, 206, 112), (wx, base - h + 7, 7, 8))
            s.fill((60, 38, 36), (wx + 3, base - h + 7, 1, 8))
            s.fill((240, 246, 255), (wx - 1, base - h + 15, 9, 1))
            self.windows.append((wx + 3, base - h + 11, rnd.random()))

    @staticmethod
    def snowman(s, x, base):
        for r, y in ((11, 9), (8, 24), (6, 36)):
            pygame.draw.circle(s, (188, 204, 238), (x, base - y), r)
            pygame.draw.circle(s, (240, 246, 255), (x - 1, base - y - 1), r - 1)
        s.fill((36, 36, 52), (x - 6, base - 42, 13, 2))
        s.fill((36, 36, 52), (x - 4, base - 50, 9, 8))
        s.fill((206, 52, 56), (x - 4, base - 44, 9, 2))
        for dx in (-3, 2):
            s.fill((30, 30, 44), (x + dx, base - 38, 2, 2))
        s.fill((255, 142, 56), (x, base - 35, 6, 2))
        s.fill((206, 52, 56), (x - 6, base - 31, 13, 3))
        s.fill((206, 52, 56), (x + 4, base - 30, 3, 9))
        for y in (25, 20):
            s.fill((40, 40, 56), (x, base - y, 2, 2))
        pygame.draw.line(s, (92, 62, 48), (x + 7, base - 25), (x + 17, base - 33))
        pygame.draw.line(s, (92, 62, 48), (x - 8, base - 25), (x - 17, base - 30))

    def aurora(self, s, t):
        for k, (c, y0, amp) in enumerate((((60, 220, 160), 58, 12), ((90, 130, 250), 44, 14), ((180, 90, 220), 34, 9))):
            for x in range(0, W, 2):
                u = x / W
                y = y0 + amp * math.sin(TAU * (u * 1.3 + t + k * .3)) + amp * .5 * math.sin(TAU * (u * 2.9 - 2 * t + k * .17))
                f = 0.30 * (0.55 + 0.45 * math.sin(TAU * (u * 4 + 2 * t + k * .4))) * (0.65 + 0.35 * math.sin(TAU * (u * 11 - t)))
                h = 34 + int(10 * math.sin(TAU * (u * 5 + t)))
                for j in range(0, h, 4):
                    s.fill(mix((0, 0, 0), c, max(0, f * (1 - j / h))), (x, int(y) - j, 2, 4), special_flags=pygame.BLEND_RGB_ADD)

    def draw(self, s, t):
        s.blit(self.sky, (0, 0))
        stars(s, t, self.s, 130, 130)
        self.aurora(s, t)
        mx, my = 396, 56
        glow(s, (mx, my), 66, (150, 160, 220), 0.55)
        pygame.draw.circle(s, (246, 240, 214), (mx, my), 21)
        for dx, dy, r in ((-7, -5, 4), (6, 4, 5), (-3, 9, 3), (9, -8, 2)):
            pygame.draw.circle(s, (226, 218, 192), (mx + dx, my + dy), r)
        p = t  # once per loop, right to left past the moon
        x = W + 20 - p * (W + 110)
        y = 50 + 10 * math.sin(TAU * p * 1.5) + 10 * (1 - p)
        for k in range(18):
            q = random.Random(k)
            f = (1 - k / 18) * (0.5 + 0.5 * math.sin(TAU * (8 * t + q.random())))
            s.fill(mix((0, 0, 0), (255, 220, 140), f), (int(x + 52 + k * 4), int(y + 9 + q.randint(-3, 4) + k * .2), 1, 1),
                   special_flags=pygame.BLEND_RGB_ADD)
        s.blit(SLEIGH, (int(x), int(y)))
        glow(s, (x + 1, y + 5), 7, (255, 70, 60), .8)
        self.far.draw(s, t)
        s.blit(self.front, (0, 0))
        for i, (cx, cy) in enumerate(self.chimneys):
            for k in range(9):
                q = ((k / 9) + 4 * t + i * .13) % 1.0
                r = 1 + int(4 * q)
                puff = pygame.Surface((2 * r + 1, 2 * r + 1), pygame.SRCALPHA)
                pygame.draw.circle(puff, (196, 204, 232, int(110 * (1 - q))), (r, r), r)
                s.blit(puff, (cx - r + 9 * q + 2 * math.sin(TAU * (q + i * .2)), cy - r - 30 * q))
        for x, y, ph in self.windows:
            glow(s, (x, y), 15, (255, 170, 70), 0.42 + 0.06 * math.sin(TAU * (9 * t + ph)))
        glow(s, (284, 206), 62, (255, 190, 110), 0.22)
        tree_lights(s, self.tree, t, self.s)
        star(s, 284, 147, 6, t, self.s)
        self.near.draw(s, t)


class Square:
    """The big tree on a city square, fireworks over the roofs."""

    def __init__(self, seconds):
        self.s = seconds
        bg = self.bg = pygame.Surface((W, H))
        gradient(bg, [(10, 8, 30), (30, 18, 62), (74, 34, 92), (150, 66, 104)], 0, 214)
        city = self.city = pygame.Surface((W, H), pygame.SRCALPHA)
        rnd = random.Random(31)
        self.lit = []
        for layer, (col, base, hmin, hmax, win) in enumerate((((58, 34, 88), 212, 40, 92, .16), ((34, 22, 62), 216, 26, 66, .3))):
            x = -6
            while x < W:
                w, h = rnd.randint(16, 34), rnd.randint(hmin, hmax)
                if layer and 210 < x + w / 2 < 390:
                    h = int(h * .6)
                r = pygame.Rect(x, base - h, w, h + 40)
                city.fill(col, r)
                pygame.draw.line(city, (196, 190, 226), (r.left, r.top), (r.right - 1, r.top))  # snow on the roof
                if layer and rnd.random() < .5:
                    city.fill(col, (r.centerx, r.top - 10, 1, 10))
                for wy in range(r.top + 4, base - 3, 5):
                    for wx in range(r.left + 3, r.right - 3, 4):
                        if rnd.random() < win:
                            c = rnd.choice(((255, 206, 120), (255, 176, 92), (150, 200, 255)))
                            c = mix(col, c, .55 if not layer else .9)
                            city.fill(c, (wx, wy, 2, 3))
                            if rnd.random() < .12:
                                self.lit.append((wx, wy, col, rnd.random()))
                x += w + rnd.choice((0, 0, 1, 3))
        self.tower(city, 438, 216)
        # the square: snow with the lights lying on it
        for y in range(212, H):
            pygame.draw.line(city, mix((92, 84, 142), (176, 178, 222), (y - 212) / 58), (0, y), (W, y))
        for _ in range(700):
            x, y = rnd.randrange(W), rnd.randrange(214, H)
            city.set_at((x, y), rnd.choice(((150, 146, 200), (196, 198, 236), (120, 112, 172))))
        self.tree = spruce(city, 300, 240, 168, 104, (12, 46, 48), (36, 112, 84), (214, 226, 248), 9, 7)
        for x, c, d in ((262, (214, 60, 70), (255, 214, 110)), (278, (70, 120, 220), (240, 240, 255)), (322, (250, 190, 80), (210, 50, 60)),
                        (338, (80, 180, 110), (255, 240, 200)), (306, (170, 80, 200), (255, 220, 120))):
            h = 9 + x % 5
            city.fill(c, (x, 244 - h, 13, h))
            city.fill(mix(c, (0, 0, 0), .25), (x + 10, 244 - h, 3, h))
            city.fill(d, (x + 5, 244 - h, 2, h))
            city.fill(d, (x + 3, 243 - h, 2, 1))
            city.fill(d, (x + 7, 243 - h, 2, 1))
        self.people = []
        for x in (186, 196, 226, 238, 366, 376, 384, 412, 456):
            self.people.append((x + rnd.randint(-2, 2), 248 + rnd.randint(0, 12), rnd.choice(((30, 22, 52), (44, 28, 60), (26, 30, 62))),
                                rnd.choice(((220, 70, 80), (240, 240, 250), (90, 170, 230), (250, 190, 80))), rnd.randint(2, 6), rnd.random()))
        self.fire = Fireworks(pygame.Rect(180, 26, 284, 74), seconds, round(seconds * 1.7), 8, size=(34, 62))
        self.snow = Snow((W, H), 110, seconds, 15)

    def tower(self, s, x, base):
        """A clock tower a minute before twelve."""
        c, d = (92, 40, 66), (60, 26, 52)
        s.fill(c, (x - 12, base - 96, 24, 100))
        s.fill(d, (x + 6, base - 96, 6, 100))
        s.fill((214, 206, 232), (x - 14, base - 98, 28, 2))
        s.fill(c, (x - 9, base - 114, 18, 16))
        s.fill(d, (x + 5, base - 114, 4, 16))
        pygame.draw.polygon(s, (42, 84, 86), [(x - 10, base - 114), (x, base - 146), (x + 10, base - 114)])
        pygame.draw.polygon(s, (206, 214, 238), [(x - 10, base - 114), (x, base - 146), (x - 3, base - 114)])
        pygame.draw.circle(s, (250, 214, 130), (x, base - 82), 9)
        pygame.draw.circle(s, (34, 26, 46), (x, base - 82), 7)
        for i in range(12):
            s.set_at((int(x + 6 * math.sin(TAU * i / 12)), int(base - 82 - 6 * math.cos(TAU * i / 12))), (250, 214, 130))
        pygame.draw.line(s, (255, 240, 200), (x, base - 82), (x, base - 86))
        pygame.draw.line(s, (255, 240, 200), (x, base - 82), (x - 1, base - 87))
        for y in range(base - 62, base - 6, 14):
            for dx in (-6, 2):
                s.fill((255, 196, 104), (x + dx, y, 3, 6))

    def draw(self, s, t):
        s.blit(self.bg, (0, 0))
        stars(s, t, self.s, 70, 110, 4)
        self.fire.draw(s, t, 214)
        s.blit(self.city, (0, 0))
        for x, y, col, ph in self.lit:
            if math.sin(TAU * (2 * t + ph)) > .4:
                s.fill(col, (x, y, 2, 3))
        star(s, 438, 67, 4, t, self.s)
        glow(s, (438, 134), 18, (255, 200, 110), .4)
        glow(s, (300, 246), 78, (255, 176, 110), .3)
        # wound with lights: rows running round the tree
        cyc = round(self.s / 4)
        for row in range(8):
            y0 = 96 + row * 17
            half = 6 + row * 5.6
            for k in range(6 + row * 3):
                u = ((k / (6 + row * 3)) + cyc * t / (6 + row * 3)) % 1.0
                x = 300 - half + 2 * half * u
                y = y0 + 7 * u + 3 * math.sin(math.pi * u)
                glow(s, (x, y), 4, (255, 206, 120), .55)
                s.set_at((int(x), int(y)), (255, 244, 206))
        tree_lights(s, self.tree, t, self.s, 1)
        star(s, 300, 72, 9, t, self.s)
        garland(s, t, self.s, [(150, 176), (226, 168), (300, 178), (374, 168), (426, 174), (490, 168)], 12, 9)
        for x, y, body, hat, waves, ph in self.people:
            j = 1 if math.sin(TAU * (waves * t + ph)) > .5 else 0
            s.fill(mix((130, 124, 184), (90, 84, 140), .5), (x - 4, y + 1, 9, 2))
            s.fill(body, (x - 2, y - 10 - j, 5, 11))
            s.fill((236, 190, 164), (x - 1, y - 14 - j, 3, 4))
            s.fill(hat, (x - 2, y - 16 - j, 5, 2))
            s.fill(hat, (x - 2, y - 10 - j, 5, 1))
        self.snow.draw(s, t)


class Room:
    """A warm room: the tree, a fire, a sleeping cat, snow behind the window."""

    def __init__(self, seconds):
        self.s = seconds
        bg = self.bg = pygame.Surface((W, H))
        gradient(bg, [(58, 30, 48), (80, 40, 54), (92, 48, 56)], 0, 214)
        for x in range(0, W, 16):  # wallpaper
            pygame.draw.line(bg, (70, 35, 51), (x, 0), (x, 206))
            for y in range(8 + (x // 16 % 2) * 12, 200, 24):
                bg.fill((104, 56, 62), (x + 7, y, 2, 2))
                bg.set_at((x + 7, y - 1), (104, 56, 62))
        bg.fill((46, 24, 34), (0, 203, W, 5))
        for i, y in enumerate(range(208, H, 9)):  # floor
            bg.fill(mix((104, 58, 42), (74, 40, 36), i / 7), (0, y, W, 9))
            pygame.draw.line(bg, (58, 30, 30), (0, y), (W, y))
            for x in range((i * 37) % 60, W, 60):
                pygame.draw.line(bg, (58, 30, 30), (x, y), (x, y + 8))
        # window with the night outside
        self.pane = pygame.Rect(176, 40, 76, 92)
        self.night = pygame.Surface(self.pane.size)
        gradient(self.night, [(16, 22, 62), (40, 52, 112), (90, 96, 160)])
        for x in range(0, 80, 9):
            spruce(self.night, x, 92, 18 + x * 7 % 13, 13, (22, 34, 70), (44, 62, 108), (170, 188, 230), 4, x)
        self.night.fill((186, 200, 236), (0, 84, 80, 10))
        pygame.draw.circle(self.night, (244, 238, 214), (56, 20), 8)
        self.winsnow = Snow((W, H), 46, seconds, 2, area=self.pane)
        top = self.top = pygame.Surface((W, H), pygame.SRCALPHA)
        frame = (150, 92, 62)
        p = self.pane
        for r in ((p.left - 5, p.top - 5, p.width + 10, 5), (p.left - 5, p.bottom, p.width + 10, 5), (p.left - 5, p.top, 5, p.height),
                  (p.right, p.top, 5, p.height), (p.centerx - 1, p.top, 3, p.height), (p.left, p.top + 34, p.width, 3)):
            top.fill(frame, r)
        top.fill((178, 116, 78), (p.left - 9, p.bottom + 4, p.width + 18, 5))
        for x in (p.left + 1, p.centerx + 3):  # snow in the corners of the glass
            for k in range(9):
                top.fill((232, 240, 255), (x + k, p.bottom - 6 + k // 2, 1, 6 - k // 2))
        for side in (-1, 1):  # curtains
            for k in range(20):
                x = (p.left - 12 + k) if side < 0 else (p.right + 11 - k)
                n = 104 - int(k * 1.4)
                c = mix((176, 44, 56), (112, 24, 44), .5 + .5 * math.sin(k * 1.25))
                pygame.draw.line(top, c, (x, p.top - 9), (x, p.top - 9 + n))
        top.fill((226, 180, 96), (p.left - 20, p.top - 12, p.width + 40, 3))
        # fireplace
        f = self.hearth = pygame.Rect(388, 150, 56, 58)
        brick = pygame.Rect(370, 118, 92, 92)
        top.fill((130, 62, 52), brick)
        for j, y in enumerate(range(brick.top, brick.bottom, 7)):
            pygame.draw.line(top, (88, 40, 42), (brick.left, y), (brick.right - 1, y))
            for x in range(brick.left + (j % 2) * 7, brick.right, 14):
                pygame.draw.line(top, (88, 40, 42), (x, y), (x, y + 6))
        top.fill((130, 62, 52), (384, 0, 64, 112))
        for j, y in enumerate(range(0, 112, 7)):
            pygame.draw.line(top, (100, 46, 46), (384, y), (447, y))
            for x in range(384 + (j % 2) * 7, 448, 14):
                pygame.draw.line(top, (100, 46, 46), (x, y), (x, y + 6))
        top.fill((172, 112, 74), (362, 110, 108, 8))
        top.fill((206, 144, 96), (362, 110, 108, 2))
        top.fill((26, 14, 20), f)
        pygame.draw.rect(top, (84, 40, 42), f, 2)
        top.fill((92, 54, 40), (398, 199, 36, 5))
        top.fill((116, 70, 48), (404, 194, 26, 5))
        for x, c in ((372, (206, 52, 58)), (452, (56, 142, 88))):  # stockings
            top.fill(c, (x - 3, 124, 8, 14))
            top.fill(c, (x - 3, 136, 12, 6))
            top.fill((244, 240, 240), (x - 4, 121, 10, 4))
        # clock, five to twelve
        pygame.draw.circle(top, (206, 150, 92), (416, 82), 14)
        pygame.draw.circle(top, (246, 236, 214), (416, 82), 11)
        pygame.draw.line(top, (50, 32, 36), (416, 82), (415, 76), 1)
        pygame.draw.line(top, (50, 32, 36), (416, 82), (411, 74), 1)
        for x in (370, 456):  # candles
            top.fill((240, 232, 214), (x - 1, 98, 4, 12))
        self.candles = [(371, 95), (457, 95)]
        # rug, tree, presents
        pygame.draw.ellipse(top, (126, 34, 50), (352, 222, 124, 34))
        pygame.draw.ellipse(top, (206, 150, 96), (358, 225, 112, 28), 1)
        pygame.draw.ellipse(top, (160, 50, 62), (366, 228, 96, 22))
        top.fill((92, 56, 44), (302, 226, 9, 12))
        top.fill((140, 60, 58), (294, 234, 25, 10))
        self.tree = spruce(top, 306, 230, 160, 96, (16, 58, 46), (48, 128, 76), None, 9, 11)
        for x, y, w, h, c, d in ((262, 250, 22, 17, (206, 54, 62), (255, 220, 130)), (284, 254, 18, 12, (66, 116, 206), (238, 240, 255)),
                                 (322, 250, 20, 14, (242, 184, 78), (190, 44, 56)), (338, 254, 14, 20, (92, 170, 110), (255, 244, 210))):
            top.fill(c, (x, y - h, w, h))
            top.fill(mix(c, (0, 0, 0), .22), (x + w - 4, y - h, 4, h))
            top.fill(d, (x + w // 2 - 1, y - h, 3, h))
            top.fill(d, (x, y - h // 2 - 1, w, 2))
            pygame.draw.circle(top, d, (x + w // 2 - 3, y - h - 1), 2)
            pygame.draw.circle(top, d, (x + w // 2 + 3, y - h - 1), 2)

    def cat(self, s, t):
        b = 1 if math.sin(TAU * round(self.s / 3.2) * t) > 0 else 0  # breathing
        c, d = (226, 150, 84), (184, 108, 60)
        pygame.draw.ellipse(s, c, (396, 226 - b, 40, 17 + b))
        for k in range(4):
            pygame.draw.line(s, d, (408 + k * 6, 227 - b), (407 + k * 6, 232 - b))
        pygame.draw.circle(s, c, (398, 233), 8)
        pygame.draw.polygon(s, c, [(391, 229), (391, 221), (397, 226)])
        pygame.draw.polygon(s, c, [(399, 226), (405, 221), (405, 229)])
        s.fill(d, (393, 233, 3, 1))
        s.fill(d, (400, 233, 3, 1))
        s.fill((240, 170, 160), (397, 235, 2, 1))
        sw = math.sin(TAU * round(self.s / 4) * t)
        pts = [(433 + k * 1.5, 238 - 3 * math.sin(k * .5) - max(0, k - 5) * (1 + sw) * .8) for k in range(12)]
        pygame.draw.lines(s, c, False, pts, 3)
        s.fill((250, 244, 236), (392, 239, 7, 3))

    def flame(self, s, t):
        n = round(self.s * 1.5)
        for col, w, h in (((226, 70, 36), 34, 34), ((255, 140, 44), 24, 26), ((255, 226, 120), 13, 16)):
            for x in range(-w // 2, w // 2):
                u = x / (w / 2)
                k = (.62 + .2 * math.sin(TAU * (n * t + x * .11)) + .18 * math.sin(TAU * (2 * n * t - x * .23 + w)))
                hh = h * (1 - u * u) * k + 2
                s.fill(col, (416 + x, int(196 - hh), 1, int(hh)))
        for k in range(10):
            q = (k / 10 + round(self.s / 2) * t) % 1.0
            x = 416 + 14 * math.sin(k * 2.4) + 3 * math.sin(TAU * (q * 2 + k * .3))
            s.fill(mix((90, 30, 20), (255, 200, 110), 1 - q), (int(x), int(190 - 36 * q), 1, 1))

    def draw(self, s, t):
        s.blit(self.bg, (0, 0))
        s.blit(self.night, self.pane)
        self.winsnow.draw(s, t)
        s.blit(self.top, (0, 0))
        self.flame(s, t)
        n = round(self.s * 1.5)
        fl = .5 + .09 * math.sin(TAU * n * t) + .06 * math.sin(TAU * (2 * n + 3) * t)
        glow(s, (416, 190), 120, (255, 130, 50), fl)
        self.cat(s, t)
        glow(s, (416, 214), 50, (255, 120, 50), fl * .35)
        for i, (x, y) in enumerate(self.candles):
            k = math.sin(TAU * (n * t + i * .4))
            s.fill((255, 200, 96), (x - 1, y - 1, 2, 4))
            s.fill((255, 244, 200), (x - 1 + (k > 0), y - 2, 1, 3))
            glow(s, (x, y), 22, (255, 180, 80), .5 + .06 * k)
        glow(s, (306, 170), 90, (255, 180, 90), .2)
        tree_lights(s, self.tree, t, self.s, 2)
        star(s, 306, 70, 8, t, self.s)
        garland(s, t, self.s, [(150, 8), (250, 4), (350, 8), (420, 4), (490, 8)], 14, 11)
        garland(s, t, self.s, [(364, 118), (416, 118), (468, 118)], 7, 8, seed=2)


SCENES = {"village": Village, "square": Square, "room": Room}


class Decor:
    """Snow, lights and fireworks on a transparent layer over somebody's wallpaper.

    Words: pixel (480x270 stretched, for pixel art), snow, garland, fireworks, window=x:y:w:h (snow
    only there, in 480x270 units)."""

    def __init__(self, words, seconds):
        words = words.split()
        self.s = seconds
        self.words = words
        self.pixel = "pixel" in words
        self.size = (W, H) if self.pixel else (W * 4, H * 4)
        k = self.k = 1 if self.pixel else 4
        area = None
        for w in words:
            if w.startswith("window="):
                area = pygame.Rect(*(int(v) * k for v in w[7:].split(":")))
        self.snow = None
        if "snow" in words:
            self.snow = Snow(self.size, 60 if area else 170, seconds, 4, soft=not self.pixel, area=area,
                             scale=1.0 if self.pixel else 1.15)
        self.fire = None
        if "fireworks" in words:
            self.fire = Fireworks(pygame.Rect(170 * k, 22 * k, 290 * k, 54 * k), seconds, max(3, round(seconds / 1.3)), 6, k, add=False)

    def draw(self, s, t):
        s.fill((0, 0, 0, 0))
        k = self.k
        if self.fire:
            self.fire.draw(s, t, 150 * k)
        if self.snow:
            self.snow.draw(s, t)
        if "garland" in self.words:
            y = 3 * k
            garland(s, t, self.s, [(-10 * k, y), (90 * k, y), (190 * k, y), (290 * k, y), (390 * k, y), (490 * k, y)], 15 * k, 12 * k,
                    1 if self.pixel else 3, add=False)


def frames(kind, words, count, fps):
    """Yields (size, "rgb24" or "rgba", bytes) for every frame of the loop."""
    seconds = count / fps
    if kind == "draw":
        scene, surf, fmt = SCENES[words](seconds), pygame.Surface((W, H), 0, 32), "RGB"
    else:
        scene = Decor(words, seconds)
        surf, fmt = pygame.Surface(scene.size, pygame.SRCALPHA, 32), "RGBA"
    for i in range(count):
        scene.draw(surf, i / count)
        yield surf.get_size(), {"RGB": "rgb24", "RGBA": "rgba"}[fmt], pygame.image.tobytes(surf, fmt)
