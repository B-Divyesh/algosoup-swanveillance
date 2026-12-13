"""Time-based compositing. Run from the prepared asset directory."""

import json
import multiprocessing as mp
import subprocess
import sys
from math import sin, cos, tau, hypot
from pathlib import Path

import skia as sk
from PIL import Image, ImageOps
from art import Frame, color, clamp, ease, pop, HOT, LIGHT, INK, GREY, WHITE
from replay import Replay, BLUE

D = json.loads(Path("austin.json").read_text())
FPS, LENGTH = 30, 56
PAPER = "eeeee9"
SILVER = "caccd0"
photos = []
for key in D["photos"]:
    im = Image.open(key + ".jpg").convert("L")
    im = ImageOps.colorize(ImageOps.autocontrast(im, cutoff=1), "#07090c", "#f9f4e9")
    photos.append(
        sk.Image.frombytes(im.convert("RGBA").tobytes(), im.size, sk.kRGBA_8888_ColorType)
    )


class Shot(Replay, Frame):
    def photo(self, i, x, y, w, h, zoom=1):
        im = photos[i % len(photos)]
        k = max(w / im.width(), h / im.height()) * zoom
        iw, ih = im.width() * k, im.height() * k
        with self.crop(x, y, w, h):
            self.c.drawImageRect(
                im,
                sk.Rect.MakeXYWH(x + (w - iw) / 2, y + (h - ih) / 2, iw, ih),
                sk.SamplingOptions(sk.FilterMode.kLinear),
            )

    def frame(self, t, n, label, light=False):
        c = INK if light else WHITE
        self.logo(100, 83, 27)
        self.text("Swanveillance", 148, 97, 39, c)
        self.mono(f"{n:02}  /  {label}", 1834, 93, 24, c, 1)
        self.line(84, 1002, 1836, 1002, c, 0.24, 2)
        self.line(84, 1002, 84 + 1752 * t / 50, 1002, HOT, 1, 4)

    def hook(self, t):
        self.photo(2, 0, 0, 1920, 1080, 1.02 + 0.04 * t)
        self.box(0, 0, 1920, 1080, INK, 0.57)
        for y in range(0, 1080, 5):
            self.line(0, y, 1920, y, INK, 0.22)
        if t < 2:
            self.orb(104, 94, 12, HOT)
            self.mono("SOUTH CONGRESS   /   AUSTIN, TX", 141, 103, 26)
            self.reveal("Your firm needs", 960, 517, 158, t, 0, WHITE, 0.5)
            self.reveal("the video.", 960, 689, 166, t, 0.32, WHITE, 0.5)
        else:
            u = t - 2
            for i in range(54):
                y = i * 20
                e = ease(u, 0.14 + 0.85 * (0.5 + 0.5 * sin(i * 48.7)), 0.56)
                self.box(0, y, 1920 * e, 21, INK)
                if 0 < e < 1:
                    self.box(1920 * e - 85, y, 85, 20, HOT, 0.88)
            self.box(0, 0, 1920, 1080, INK, 0.72)
            self.reveal("Before it’s", 960, 516, 146, u, 0, WHITE, 0.5)
            self.reveal("overwritten.", 960, 686, 175, u, 0.15, HOT, 0.5)
            for j in range(110):
                self.box(
                    200 + 13.85 * j,
                    827,
                    7,
                    24,
                    HOT if j < 110 * (1 - ease(u, 0.12, 1.55)) else "303034",
                )
        self.mono(
            "MAPILLARY  /  11 OCT 2017     +     STREET IMAGERY, NOT CRASH FOOTAGE",
            960,
            994,
            23,
            WHITE,
            0.5,
        )

    def identity(self, t, end=False):
        self.iris(t * 0.49, (1.02 + 0.05 * t) + 2.6 * (1 - pop(t, 0, 1.25)))
        self.box(0, 0, 1920, 1080, INK, 0.28)
        self.logo(960, 328, 96, WHITE, 0.05 + 0.95 * pop(t, 0.14))
        self.reveal("Swanveillance", 960, 627, 211, t, 0.23, WHITE, 0.5)
        self.reveal("Find the footage.", 960, 755, 69, t, 0.7, WHITE, 0.5, 460)
        if end:
            self.mono("SWANS   /   ALGOSOUP FDE HACKATHON", 960, 908, 26, LIGHT, 0.5)
        else:
            self.mono(
                "A CASE TOOL FOR PERSONAL INJURY TEAMS", 960, 856, 30, WHITE, 0.5, ease(t, 1, 0.35)
            )

    def city(self, t, x, y, k, tilt, spin, height, scan=-1):
        co, si = cos(spin), sin(spin)

        def proj(pt, z=0):
            a, b = pt
            return x + k * (co * a - si * b), y + k * (tilt * (si * a + co * b) - z)

        for j in range(-20, 21):
            for a, b in [((j * 20, -400), (j * 20, 400)), ((-400, j * 20), (400, j * 20))]:
                self.line(*proj(a), *proj(b), "868b93", 0.14)
        for width, points in D["roads"]:
            p = [proj(pt) for pt in points]
            self.path(p, "2a2d32", 0.84, k * width * tilt, False)
            self.path(p, "77787a", 0.25, 1.4, False)

        def depth(b):
            return b[0][0][0] * si + b[0][0][1] * co

        for ring, h in sorted(D["blocks"], key=depth):
            if len(ring) < 3:
                continue
            dist = hypot(*ring[0])
            high = height * min(19, h) * 1.35
            lit = scan >= dist and dist <= 107
            top = [proj(p, high) for p in ring]
            if high > 0:
                base = [proj(p) for p in ring]
                for i in range(len(top) - 1):
                    if top[i][0] < top[i + 1][0]:
                        continue
                    bright = abs(top[i][1] - top[i + 1][1]) > abs(top[i][0] - top[i + 1][0]) * 0.5
                    c = (
                        ("9b4222" if bright else "663323")
                        if lit
                        else ("363940" if bright else "202329")
                    )
                    self.path([base[i], top[i], top[i + 1], base[i + 1]], c)
                    self.line(*top[i], *base[i], WHITE, 0.15)
            self.path(top, "e76b3e" if lit else "41444c")
            self.path(top, "ffd4a0" if lit else "999da2", 0.76, 1.35)
        if scan > 0:
            with self.at(x, y):
                self.c.scale(1, tilt)
                for r in range(4):
                    self.orb(0, 0, k * scan + r * 10, HOT, 0.76 / (1 + r), 3)
                self.orb(0, 0, k * scan, HOT, 0.065)
            for i, pt in enumerate(D["points"]):
                if hypot(*pt) > scan:
                    continue
                a, b = proj(pt, 16)
                self.line(a, b, a, b + k * 14, WHITE, 0.55, 1.6)
                self.orb(a, b, 8, INK)
                self.orb(a, b, 6, WHITE)
            self.light(x, y, 210, HOT, 0.56)
            self.line(x, y, x, y - 147, HOT, 1, 5)
            self.orb(x, y - 147, 28, HOT)
            self.orb(x, y - 147, 10, WHITE)

    def pin(self, t):
        e = pop(t, 0, 0.98)
        z = ease(t, 3.25, 0.9)
        self.city(t, 960, 540, 4.7 + e * 1.4 + 6 * z, 1 - 0.25 * z, 0.18 + 0.095 * t, 0)
        self.box(0, 0, 1920, 1080, INK, 0.78 - 0.22 * z)
        with self.at(960, 538 - 850 * z, 0.78 + 0.22 * e):
            self.reveal("Pin the crash site.", 0, -122, 118, t, 0.08, WHITE, 0.5)
            self.box(-621, -40, 1242, 170, PAPER, 1, 34)
            self.orb(-524, 44, 28, HOT, 1, 6)
            self.orb(-524, 44, 10, HOT)
            s = "30.2496, -97.7494"[: int(clamp((t - 0.55) / 1.11) * 17)]
            self.mono(s, -443, 68, 72, INK)
            if t < 2.6:
                self.box(-440 + len(s) * 43.2, 4, 4, 84, HOT)
            self.box(470, -20, 130, 130, HOT if t < 2.95 else INK, 1, 24)
            self.line(505, 45, 562, 45, WHITE, 1, 7)
            self.path([(536, 17), (565, 45), (536, 73)], WHITE, 1, 7, False)
            self.mono(
                "SOUTH CONGRESS AVENUE     /     AUSTIN, TEXAS",
                0,
                226,
                27,
                WHITE,
                0.5,
                ease(t, 1.58, 0.35),
            )
            u = pop(t, 2, 0.94)
            if u:
                with self.at(842 - 305 * u, 410 - 357 * u, 1 - 0.2 * ease(t, 2.86, 0.09)):
                    self.path([(0, 0), (26, 79), (41, 48), (76, 38)], WHITE)
                    self.path([(0, 0), (26, 79), (41, 48), (76, 38)], INK, 1, 4)
        self.frame(8 + t, 1, "LOCATION   /   CONCEPT UI")

    def sweep(self, t):
        e = pop(t, 0, 1.6)
        self.city(
            t,
            960 + 260 * e,
            590 + 50 * e,
            11.6 - 5.8 * e,
            0.75 - 0.22 * e,
            0.56 - 0.23 * t,
            e,
            100 * pop(t, 0.29, 2.8),
        )
        for i in range(45):
            self.box(0, 0, 10 + i * 19, 1080, INK, 0.064)
        self.frame(t + 12, 2, "SEARCH RADIUS")
        self.reveal("Search the", 94, 458, 117, t, 0.16)
        self.reveal("block.", 94, 590, 128, t, 0.28)
        self.mono(
            f"{round(100 * pop(t, 0.29, 2.8)):03} m   /   AUSTIN",
            101,
            710,
            37,
            LIGHT,
            0,
            ease(t, 0.4, 0.4),
        )
        self.mono("© OpenStreetMap contributors", 1834, 964, 21, WHITE, 1)

    def lists(self, t):
        self.c.clear(color(PAPER))
        self.frame(16 + t, 3, "BUSINESS CONTACTS", True)
        self.mono("AUSTIN    /    100 m", 110, 285, 27, INK)
        self.text(str(round(45 * pop(t, 0, 1.42))), 84, 637, 421, INK, 640)
        self.reveal("businesses", 106, 745, 91, t, 0.16, INK)
        self.reveal("All with mailing addresses.", 110, 845, 46, t, 0.8, "55585c", 0, 460)
        for i, (name, dist) in enumerate(
            [
                ("Imogene and Willie", 5),
                ("Llewellyn Richard Masonry", 8),
                ("TOMS Austin", 20),
                ("John Deere", 27),
                ("La La Land", 41),
            ]
        ):
            e = pop(t, 0.1 + i * 0.115, 0.86)
            with self.at(896 + 1050 * (1 - e), 175 + i * 151 - 23 * ease(t, 1.5, 2)):
                hi = i == 0 and t > 0.97
                self.box(0, 0, 919, 137, INK if hi else "ffffff", 1, 18)
                c = WHITE if hi else INK
                self.orb(65, 68, 28, HOT if hi else PAPER)
                self.mono(f"{i + 1:02}", 65, 76, 21, c, 0.5)
                self.text(name, 123, 63, 43, c)
                number = (1401, 1401, 1401, 1333, 1400)[i]
                address = f"{number} S Congress Ave, Austin, TX 78704"
                self.mono(address, 125, 104, 24, c, 0, 0.84)
                self.mono(f"{dist} m", 867, 80, 28, c, 1)
        self.mono("WEST KITE    +    OPENSTREETMAP", 1811, 958, 21, INK, 1)

    def strip(self, t):
        self.frame(t + 20, 4, "24 STREET PHOTOS   /   VISION OFF IN THIS RUN")
        self.reveal("Check for cameras.", 960, 278, 110, t, 0, WHITE, 0.5)
        u = pop(t, 0, 1.32) + ease(t, 1.56, 0.68) + ease(t, 2.79, 0.64)
        for j in range(-1, 6):
            v = j - u
            with self.at(960 + v * 995, 612 + abs(v) * 44, 1 - 0.1 * min(1, abs(v)), v * 4):
                self.box(-510, -288, 1020, 576, "323237", 1, 14)
                self.photo(j, -497, -275, 994, 550, 1.04 + 0.045 * t)
                self.box(-497, -275, 994, 550, INK, min(0.6, abs(v) * 0.45))
                self.box(-474, -249, 148, 50, INK, 0.9, 6)
                self.mono(f"{(j % 7) + 1:02} / 24", -400, -215, 25, WHITE, 0.5)
                for a in [-1, 1]:
                    for b in [-1, 1]:
                        self.line(492 * a, 270 * b, 441 * a, 270 * b, HOT, 1, 5)
                        self.line(492 * a, 270 * b, 492 * a, 219 * b, HOT, 1, 5)
        self.mono(
            "MAPILLARY   /   mly_aus04   /   11 OCT 2017   /   CC BY-SA 4.0",
            960,
            965,
            23,
            GREY,
            0.5,
        )

    def vision(self, t):
        self.frame(24 + t, 5, "VISION WORKFLOW   /   CONCEPT")
        self.light(1350, 525, 740, "9c3917", 0.4)
        self.reveal("Camera", 98, 379, 126, t, 0.03)
        self.reveal("or light?", 98, 511, 126, t, 0.14, LIGHT)
        for i, s in enumerate(["Scan the photo", "Recheck the crop", "Review the address"]):
            e = pop(t, 0.49 + i * 0.62)
            self.mono("0" + str(i + 1), 103, 666 + 86 * i, 29, HOT, 0, e)
            self.text(s, 200 + 70 * (1 - e), 666 + i * 86, 53, WHITE, 460, 0, e)
        with self.at(1353, 534, 0.64 + 0.36 * pop(t, 0, 0.84) + 0.06 * t):
            for i in range(132):
                q = tau * i / 132 + 0.19 * t
                r = 307 if i % 11 else 283
                self.line(r * cos(q), r * sin(q), 315 * cos(q), 315 * sin(q), WHITE, 0.52, 2)
            for r, c in [
                (249, "131316"),
                (233, "39383a"),
                (228, "111115"),
                (174, "2a292d"),
                (162, "06070b"),
            ]:
                self.orb(0, 0, r, c)
                self.orb(0, 0, r, WHITE, 0.27, 1.5)
            for i in range(12):
                with self.at(0, 0, 1, i * 30 + t * 15):
                    self.path([(0, -153), (65, -136), (124, -71), (80, 0), (0, -85)], "26262b")
                    self.line(0, -153, 80, 0, WHITE, 0.3, 1.4)
            self.orb(0, 0, 99, "090a0f")
            self.light(-26, -45, 93, "675997", 0.62)
            self.light(40, 40, 80, "ff652b", 0.53)
            self.orb(-25, -38, 13, WHITE, 0.83)
            self.orb(22, 31, 7, WHITE, 0.49)
            r = 345 - 188 * ease(t, 0.85, 0.72)
            for a in [-1, 1]:
                for b in [-1, 1]:
                    self.path(
                        [(a * r, b * (r - 61)), (a * r, b * r), (a * (r - 61), b * r)],
                        HOT,
                        1,
                        6,
                        False,
                    )
        self.mono("ILLUSTRATION   /   VISION OFF IN THIS RUN", 1353, 968, 23, LIGHT, 0.5)

    def agencies(self, t):
        self.frame(24 + t, 5, "CITY CAMERA DIRECTORY")
        self.light(570, 550, 612, "a93a15", 0.35)
        with self.at(556, 557, 1.65 - 0.65 * pop(t, 0, 1.23), -11 + 3 * t):
            for j in range(1, 9):
                self.orb(0, 0, j * 49.5, WHITE, 0.17, 1.3)
            for j in range(24):
                th = j * tau / 24
                self.line(0, 0, 396 * cos(th), 396 * sin(th), WHITE, 0.1)
            for i in range(72):
                th = t * 2 - i * 0.01
                self.line(0, 0, 396 * cos(th), 396 * sin(th), HOT, 0.46 * (1 - i / 72), 4)
            for j, (x, y) in enumerate(D["cameras"]):
                x *= 0.495
                y *= 0.495
                e = pop(t, 0.2 + 0.12 * j, 0.6)
                self.line(0, 0, x * e, y * e, HOT, e, 2)
                self.orb(x, y, 25 * e, HOT, 0.21)
                self.orb(x, y, 13 * e, HOT)
                self.orb(x, y, 6 * e, WHITE)
            self.orb(0, 0, 12, WHITE)
        self.mono("CITY OF AUSTIN    /    800 m", 1072, 290, 26, LIGHT)
        self.reveal("8 public", 1062, 454, 126, t, 0.05)
        self.reveal("cameras.", 1062, 588, 126, t, 0.19)
        self.reveal("The closest is 91 m", 1074, 746, 55, t, 0.82, SILVER, 0, 460)
        self.reveal("from the pin.", 1074, 811, 55, t, 0.98, SILVER, 0, 460)

    def directory(self, t):
        self.city(t, 633, 347, 5.6, 0.88, 0.04 * t, 0)
        self.box(0, 0, 1920, 1080, INK, 0.45)
        self.frame(28 + t, 6, "PUBLIC IP CAMERA   /   OFFICIAL LINK")
        for i, (x, y) in enumerate([(0, 0), D["cameras"][0]]):
            a, b = (
                633 + 5.6 * (x * cos(0.04 * t) - y * sin(0.04 * t)),
                347 + 4.928 * (y * cos(0.04 * t) + x * sin(0.04 * t)),
            )
            if i:
                for j in range(round(24 * pop(t, 0, 0.64))):
                    self.orb(633 + (a - 633) * j / 24, 347 + (b - 347) * j / 24, 4, WHITE)
                self.light(a, b, 220, HOT, 0.7)
                self.orb(a, b, 78 + 40 * ease(t % 1), HOT, 1 - ease(t % 1), 3)
                self.orb(a, b, 52, HOT)
                self.logo(a, b, 29, WHITE)
                self.box(a + 71, b - 34, 154, 69, INK, 1, 14)
                self.mono("91 m", a + 147, b + 12, 33, WHITE, 0.5)
            else:
                self.orb(a, b, 25, HOT)
                self.orb(a, b, 9, WHITE)
                self.mono("CRASH SITE", a, b - 61, 27, WHITE, 0.5)
        e = pop(t, 0.04, 0.69)
        with self.at(897 + 980 * (1 - e), 195):
            self.box(0, 0, 928, 702, PAPER, 1, 32)
            self.mono("CITY OF AUSTIN   /   NEAREST CAMERA", 60, 90, 29, INK)
            self.text("Congress Ave", 54, 213, 90, INK)
            self.text("& Elizabeth St", 54, 309, 90, INK)
            self.line(60, 361, 861, 361, INK, 0.22, 2)
            self.mono("PUBLIC FEED ADDRESS", 62, 444, 27, INK)
            hi = ease(t, 1.6, 0.24)
            self.box(57, 474, 809, 106, INK, 1, 14)
            self.box(57, 474, 809 * hi, 106, HOT, 1, 14)
            self.mono("cctv.austinmobility.io", 94, 542, 43, INK if hi > 0.8 else WHITE)
            self.path([(784, 507), (820, 507), (820, 543)], WHITE, 1, 5, False)
            self.line(820, 507, 779, 548, WHITE, 1, 5)
            self.text("Recording history unknown", 62, 648, 39, INK, 460)
        self.mono("© OpenStreetMap contributors", 98, 961, 21)

    def plan(self, t):
        self.frame(t + 40, 8, "EVIDENCE PLAN   /   EXAMPLE")
        self.reveal("Who to call first", 100, 274, 108, t, 0.01)
        for j, (c, title, request, reason) in enumerate(
            [
                (HOT, "Corner shop", "Ask for the minute before impact.", "Check the approach."),
                (
                    BLUE,
                    "Austin Transportation",
                    "Ask if the city kept a recording.",
                    "Check the impact.",
                ),
            ]
        ):
            e = pop(t, 0.16 + j * 0.29, 0.82)
            active = j == int(t >= 2.92)
            with self.at(99 + 1870 * (1 - e), 344 + 272 * j):
                self.box(0, 0, 1721, 241, "22252a", 1, 24)
                self.box(0, 0, 1721, 241, c, 1 if active else 0.12, 24, 3)
                self.orb(106, 119, 54, c)
                self.text("AB"[j], 106, 138, 53, INK, 760, 0.5)
                self.text(title, 206, 104, 60)
                self.text(request, 208, 175, 45, SILVER, 460)
                self.text(reason, 1658, 140, 49, c, 640, 1)
        self.mono("SUGGESTED REQUESTS ONLY   /   NOTHING SENT", 108, 946, 27, LIGHT)

    def pack(self, t):
        self.c.clear(color(PAPER))
        self.frame(46 + t, 9, "PRESERVATION PACK", True)
        self.reveal("Ask them", 100, 414, 132, t, 0, INK)
        self.reveal("to save the", 100, 559, 132, t, 0.35, INK)
        self.reveal("footage.", 100, 704, 132, t, 0.72, HOT)
        self.mono("NO AUTOMATIC OUTREACH", 109, 842, 28, INK)
        for j in (2, 1, 0):
            e = pop(t, 0.18 * (2 - j), 0.91)
            with self.at(
                1360 + 965 * (1 - e) - j * 17,
                535 + 80 * (1 - e),
                0.85 + e * 0.08,
                18 * (1 - e) + (j - 1) * 9 * ease(t, 0.7, 1.1) + 2 * t,
            ):
                self.box(-287, -369, 615, 782, INK, 0.07, 18)
                self.box(-305, -391, 610, 782, [WHITE, INK, HOT][j], 1, 14)
                if j:
                    continue
                self.logo(-226, -304, 28)
                self.text("Swanveillance", -175, -293, 36, INK)
                self.line(-249, -244, 248, -244, INK, 0.24, 2)
                self.text("Preservation pack", -249, -148, 61, INK)
                self.mono("AUSTIN, TX   /   SOUTH CONGRESS", -247, -95, 22, INK)
                for i, s in enumerate(["Business listings", "Public cameras", "Photo matches"]):
                    y = 24 + i * 81
                    self.text(s, -244, y, 32, INK, 460)
                    self.mono(["45", "08", "OFF"][i], 240, y, 28, INK, 1)
                    self.line(-246, y + 23, 246, y + 23, INK, 0.19)
                self.box(-246, 256, 492, 81, INK, 1, 12)
                self.mono("REPORT   +   CSV", 0, 307, 26, WHITE, 0.5)

    def sites(self, t):
        self.frame(36 + t, 8, "SWANS TEST SITES")

        def place(lon, lat):
            return 103 + 16.6 * (lon + 125), 793 - 21 * (lat - 25)

        p = [place(*pt) for pt in D["outline"]]
        self.path(p, "23252a")
        self.path(p, "85868b", 0.85, 2)
        self.reveal("Five sites.", 111, 243, 104, t, 0.05)
        self.mono("BUSINESS LISTINGS    /    100 m", 1190, 262, 26, LIGHT)
        for i, (s, n, lat, lon) in enumerate(
            [
                ("Austin", 45, 30.25, -97.75),
                ("Phoenix", 24, 33.51, -112.05),
                ("Atlanta", 48, 33.78, -84.38),
                ("Houston", 29, 29.8, -95.4),
                ("Columbus", 1, 40.04, -83.02),
            ]
        ):
            u = t - i * 0.28 - 0.12
            e = pop(u, 0, 0.54)
            x, y = place(lon, lat)
            self.orb(x, y, 50 * ease(u, 0, 1.12), HOT, e * (1 - ease(u, 0.21, 0.93)), 3)
            self.orb(x, y, 11 * e, HOT)
            self.orb(x, y, 5 * e, WHITE)
            self.text(s, 1187 + 80 * (1 - e), 375 + 112 * i, 57, WHITE, 460, 0, e)
            self.mono(str(n), 1788, 375 + 112 * i, 53, WHITE, 1, e)
            self.line(1192, 414 + 112 * i, 1788, 414 + 112 * i, WHITE, 0.18 * e)
        self.mono("NATURAL EARTH    /    CONTIGUOUS US", 116, 945, 21, GREY)

    def credits(self, t):
        self.light(960, 1080, 1040, "792b11", 0.55)
        self.logo(960, 172, 62)
        self.text("Swanveillance", 960, 344, 110, WHITE, 640, 0.5)
        self.mono(
            "IRON BACON  /  KEVIN MACLEOD  /  INCOMPETECH.COM  /  MIXED", 960, 494, 29, LIGHT, 0.5
        )
        self.mono("https://creativecommons.org/licenses/by/4.0/", 960, 548, 28, WHITE, 0.5)
        self.mono(
            "STREET PHOTOS  /  mly_aus04  /  MAPILLARY  /  CROPPED + GRADED",
            960,
            664,
            28,
            LIGHT,
            0.5,
        )
        self.mono("https://creativecommons.org/licenses/by-sa/4.0/", 960, 718, 28, WHITE, 0.5)
        self.mono(
            "© OpenStreetMap contributors   /   West Kite   /   City of Austin",
            960,
            863,
            26,
            GREY,
            0.5,
        )
        self.box(0, 0, 1920, 1080, INK, ease(t, 3.56, 0.44))

    def draw(self, t):
        shots = [
            self.opening,
            self.hook,
            self.pin,
            self.sweep,
            self.lists,
            self.strip,
            self.agencies,
            self.directory,
        ]
        if t >= 52:
            self.credits(t - 52)
            return
        if t >= 50:
            self.identity((t - 50) * 1.34, True)
        elif t >= 46:
            self.pack(t - 46)
        elif t >= 40:
            self.plan(t - 40)
        elif t >= 32:
            self.replay(t - 32)
        else:
            shots[int(t // 4)](t % 4)
        for cut in (4, 16, 32, 40, 50):
            if -0.3 < t - cut < 0.24:
                x = -680 + 3100 * ease(t, cut - 0.3, 0.54)
                with self.at(x, 540, 1, 12):
                    self.box(-300, -830, 530, 1660, HOT)
                    self.box(-328, -830, 14, 1660, HOT)
                    self.box(230, -830, 86, 1660, WHITE)
        for cut in (8, 20, 24, 28, 46):
            if 0 <= t - cut < 0.18:
                self.box(0, 0, 1920, 1080, WHITE, 0.34 * (1 - pop(t, cut, 0.18)))


def render(section):
    start, end = section
    fn = f"part-{start:02}.mp4"
    proc = subprocess.Popen(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pixel_format",
            "bgra",
            "-s",
            "1920x1080",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-vf",
            "scale=out_color_matrix=bt709,format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-threads",
            "2",
            "-crf",
            "15",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            fn,
        ],
        stdin=subprocess.PIPE,
    )
    with proc.stdin:
        for i in range(start * FPS, end * FPS):
            f = Shot()
            f.draw(i / FPS)
            proc.stdin.write(f.surface.makeImageSnapshot().tobytes())
    if proc.wait():
        raise RuntimeError(fn)
    print(fn, flush=True)
    return fn


if __name__ == "__main__":
    if len(sys.argv) > 1:
        for arg in sys.argv[1:]:
            f = Shot()
            f.draw(float(arg))
            f.save(f"shot-{arg}.png")
    else:
        cuts = [*range(0, 41, 4), 43, 46, 50, 52, LENGTH]
        with mp.Pool(4) as pool:
            parts = pool.map(render, zip(cuts, cuts[1:]))
        Path("parts.txt").write_text("".join(f"file '{part}'\n" for part in parts))
