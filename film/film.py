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
FPS, LENGTH = 30, 67
TEMPO = 1 / 0.9
CYAN, VIOLET, RED = "35e1d0", "a594ff", "ff4d5e"
city_still = sk.Image.open("city.jpg")
PAPER = "eeeee9"
SILVER = "caccd0"
photos = []
for key in D["photos"]:
    im = Image.open(key + ".jpg").convert("L")
    im = ImageOps.colorize(ImageOps.autocontrast(im, cutoff=1), "#07090c", "#f9f4e9")
    photos.append(
        sk.Image.frombytes(
            im.convert("RGBA").tobytes(), im.size, sk.kRGBA_8888_ColorType
        )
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
        self.line(84, 1002, 84 + 1752 * t / 60, 1002, HOT, 1, 4)

    def hook(self, t):
        self.photo([0, 2, 3, 5][min(3, int(t * 2))], 0, 0, 1920, 1080, 1.02 + 0.1 * t)
        self.box(0, 0, 1920, 1080, INK, 0.57)
        for y in range(0, 1080, 5):
            self.line(0, y, 1920, y, INK, 0.22)
        if t < 2:
            self.orb(104, 94, 12, HOT)
            self.mono("SOUTH CONGRESS   /   AUSTIN, TX", 141, 103, 26)
            self.reveal("After a crash,", 960, 517, 166, t, 0, WHITE, 0.5)
            self.reveal("who has video?", 960, 689, 166, t, 0.49, WHITE, 0.5)
        else:
            u = t - 2
            for i in range(54):
                y = i * 20
                e = ease(u, 0.14 + 0.85 * (0.5 + 0.5 * sin(i * 48.7)), 0.56)
                self.box(0, y, 1920 * e, 21, INK)
                if 0 < e < 1:
                    self.box(1920 * e - 85, y, 85, 20, HOT, 0.88)
            self.box(0, 0, 1920, 1080, INK, 0.72)
            self.reveal("Recordings get", 960, 516, 146, u, 0, WHITE, 0.5)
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
                "A CASE TOOL FOR PERSONAL INJURY TEAMS",
                960,
                856,
                30,
                WHITE,
                0.5,
                ease(t, 1, 0.35),
            )

    def city(self, t, x, y, k, tilt, spin, height, scan=-1):
        co, si = cos(spin), sin(spin)

        def proj(pt, z=0):
            a, b = pt
            return x + k * (co * a - si * b), y + k * (tilt * (si * a + co * b) - z)

        for j in range(-20, 21):
            for a, b in [
                ((j * 20, -400), (j * 20, 400)),
                ((-400, j * 20), (400, j * 20)),
            ]:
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
                    bright = (
                        abs(top[i][1] - top[i + 1][1])
                        > abs(top[i][0] - top[i + 1][0]) * 0.5
                    )
                    c = (
                        ("14585d" if bright else "0c333a")
                        if lit
                        else ("363940" if bright else "202329")
                    )
                    self.path([base[i], top[i], top[i + 1], base[i + 1]], c)
                    self.line(*top[i], *base[i], WHITE, 0.15)
            self.path(top, "167774" if lit else "253043")
            self.path(top, CYAN if lit else "516176", 0.76, 1.35)
        if scan > 0:
            with self.at(x, y):
                self.c.scale(1, tilt)
                radius = k * scan
                for r in (0.25, 0.5, 0.75, 1):
                    self.orb(0, 0, radius * r, CYAN, 0.76 if r == 1 else 0.21, 2)
                for i in range(120):
                    q = i * tau / 120
                    r = radius * (1.075 if i % 10 == 0 else 1.03)
                    self.line(
                        radius * cos(q),
                        radius * sin(q),
                        r * cos(q),
                        r * sin(q),
                        CYAN,
                        0.8,
                        2,
                    )
                for i in range(45):
                    q = t * 2.9 - i * 0.018
                    self.path(
                        [
                            (0, 0),
                            (radius * cos(q), radius * sin(q)),
                            (radius * cos(q + 0.019), radius * sin(q + 0.019)),
                        ],
                        CYAN,
                        0.4 * (1 - i / 45),
                    )
            for pt in D["points"]:
                if hypot(*pt) > scan:
                    continue
                a, b = proj(pt, 16)
                self.line(a, b, a, b + k * 14, CYAN, 0.75, 1.6)
                self.light(a, b, 44, CYAN, 0.5)
                with self.at(a, b, 1, 45):
                    self.box(-8, -8, 16, 16, CYAN)
            self.light(x, y, 160, RED, 0.56)
            self.line(x, y, x, y - 370, RED, 1, 4)
            self.orb(x, y, 57, RED, 0.92, 3)
            self.orb(x, y, 16, RED)
            self.orb(x, y, 7, WHITE)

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
                with self.at(
                    842 - 305 * u, 410 - 357 * u, 1 - 0.2 * ease(t, 2.86, 0.09)
                ):
                    self.path([(0, 0), (26, 79), (41, 48), (76, 38)], WHITE)
                    self.path([(0, 0), (26, 79), (41, 48), (76, 38)], INK, 1, 4)
        self.frame(8 + t, 1, "LOCATION   /   CONCEPT UI")

    def sweep(self, t):
        if t >= 2:
            u = (t - 2) / 2
            zoom = 1.57 - 0.57 * ease(u, 0, 0.66)
            with self.at(960, 540, zoom):
                self.capture(
                    "orbit", 108 * u, -960 + 55 * (zoom - 1), -540 + 185 * (zoom - 1)
                )
            if u < 0.12:
                self.box(0, 0, 1920, 1080, CYAN, 0.42 * (1 - u / 0.12))
            return
        t *= 2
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
            CYAN,
            0,
            ease(t, 0.4, 0.4),
        )
        self.mono("© OpenStreetMap contributors", 1834, 964, 21, WHITE, 1)

    def lists(self, t):
        self.c.clear(color(PAPER))
        self.frame(16 + t, 3, "BUSINESS CONTACTS", True)
        self.mono("AUSTIN    /    100 m", 110, 285, 27, INK)
        self.text(
            str(round(len(D["points"]) * pop(t, 0, 1.42))), 84, 637, 421, INK, 640
        )
        self.reveal("businesses", 106, 745, 91, t, 0.16, INK)
        self.reveal(
            "All with mailing addresses.", 110, 845, 46, t, 0.8, "55585c", 0, 460
        )
        for i, (name, address, dist) in enumerate(D["rows"]):
            e = pop(t, 0.1 + i * 0.115, 0.86)
            with self.at(896 + 1050 * (1 - e), 175 + i * 151 - 23 * ease(t, 1.5, 2)):
                hi = i < 3 and t > 0.97 + i * 0.48
                self.box(0, 0, 919, 137, INK if hi else "ffffff", 1, 18)
                c = WHITE if hi else INK
                self.orb(65, 68, 28, HOT if hi else PAPER)
                self.mono(f"{i + 1:02}", 65, 76, 21, c, 0.5)
                self.text(name, 123, 63, 43, c)
                self.mono(address, 125, 104, 23, CYAN if hi else c, 0, 0.95)
                self.mono(f"{dist} m", 867, 80, 28, c, 1)
        self.mono(
            "3 LISTINGS AT THE SAME ADDRESS", 110, 922, 28, INK, 0, ease(t, 1.92, 0.33)
        )
        self.mono("WEST KITE    +    OPENSTREETMAP", 1811, 958, 21, INK, 1)

    def strip(self, t):
        self.frame(t + 20, 4, "STREET IMAGERY")
        self.reveal("24 street views.", 960, 278, 113, t, 0, WHITE, 0.5)
        u = pop(t, 0, 1.32) + ease(t, 1.56, 0.68) + ease(t, 2.79, 0.64)
        for j in range(-1, 6):
            v = j - u
            with self.at(
                960 + v * 995, 612 + abs(v) * 44, 1 - 0.1 * min(1, abs(v)), v * 4
            ):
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
        for i, s in enumerate(
            ["Scan the photo", "Recheck the crop", "Review the address"]
        ):
            e = pop(t, 0.49 + i * 0.62)
            self.mono("0" + str(i + 1), 103, 666 + 86 * i, 29, HOT, 0, e)
            self.text(s, 200 + 70 * (1 - e), 666 + i * 86, 53, WHITE, 460, 0, e)
        with self.at(1353, 534, 0.64 + 0.36 * pop(t, 0, 0.84) + 0.06 * t):
            for i in range(132):
                q = tau * i / 132 + 0.19 * t
                r = 307 if i % 11 else 283
                self.line(
                    r * cos(q), r * sin(q), 315 * cos(q), 315 * sin(q), WHITE, 0.52, 2
                )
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
                    self.path(
                        [(0, -153), (65, -136), (124, -71), (80, 0), (0, -85)], "26262b"
                    )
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
        self.mono(
            "ILLUSTRATION   /   VISION OFF IN THIS RUN", 1353, 968, 23, LIGHT, 0.5
        )

    def agencies(self, t):
        self.frame(28 + t, 6, "CITY CAMERA DIRECTORY")
        self.light(570, 550, 612, "5634b8", 0.35)
        with self.at(556, 557, 1.65 - 0.65 * pop(t, 0, 1.23), -11 + 3 * t):
            for j in range(1, 9):
                self.orb(0, 0, j * 49.5, WHITE, 0.17, 1.3)
            for j in range(24):
                th = j * tau / 24
                self.line(0, 0, 396 * cos(th), 396 * sin(th), WHITE, 0.1)
            for i in range(72):
                th = t * 2 - i * 0.01
                self.line(
                    0, 0, 396 * cos(th), 396 * sin(th), VIOLET, 0.46 * (1 - i / 72), 4
                )
            for j, (x, y) in enumerate(D["cameras"]):
                x *= 0.495
                y *= 0.495
                e = pop(t, 0.2 + 0.12 * j, 0.6)
                blocked = D["verdicts"][j] == "blocked"
                assess = pop(t, 1.3 + j * 0.102, 0.43)
                c = VIOLET if not assess else RED if blocked else CYAN
                self.line(0, 0, x * e, y * e, c, e * (1 - 0.78 * assess * blocked), 3)
                self.orb(x, y, 30 * e, c, 0.25)
                if assess and blocked:
                    for dy in (-13, 13):
                        self.line(x - 13, y - dy, x + 13, y + dy, c, assess, 5)
                else:
                    self.path(
                        [
                            (x - 16 * e, y + 12 * e),
                            (x, y - 17 * e),
                            (x + 16 * e, y + 12 * e),
                        ],
                        c,
                        e,
                    )
                    self.orb(x, y, 36 * assess, c, assess, 3)
            self.orb(0, 0, 12, RED)
        self.mono("CITY OF AUSTIN    /    800 m", 1072, 290, 26, VIOLET)
        self.reveal("8 public", 1062, 454, 126, t, 0.05)
        self.reveal("cameras.", 1062, 588, 126, t, 0.19)
        self.reveal("7 blocked by buildings", 1074, 738, 55, t, 1.3, SILVER, 0, 460)
        self.reveal("1 clear sightline", 1074, 819, 66, t, 1.94, CYAN)

    def capture(self, name, index, x, y):
        im = sk.Image.open(f"console/{name}-{int(index + 1e-5)}.jpg")
        self.c.drawImage(im, x, y, sk.SamplingOptions(sk.FilterMode.kLinear))

    def coverage(self, t):
        pan = ease(t, 2, 1.1)
        with self.at(960, 540, 1.55 + 0.04 * ease(t, 0, 4)):
            self.capture("replay", 27 * t, -906, -432 - 66 * pan)
        self.box(0, 0, 1920, 105, INK, 0.94)
        self.mono("SWANVEILLANCE    /    CONSOLE REPLAY", 83, 64, 27, CYAN)
        self.mono("AUSTIN, TX    /    100 m", 1837, 64, 27, WHITE, 1)
        self.box(0, 966, 1920, 114, INK, 0.95)
        self.text("Which camera had a view?", 83, 1042, 53)
        self.mono("DIRECTION UNCONFIRMED", 1837, 1035, 26, VIOLET, 1)

    def directory(self, t):
        self.light(1340, 550, 870, "5130a5", 0.41)
        self.frame(36 + t, 7, "CITY OF AUSTIN   /   PUBLIC SNAPSHOT")
        self.mono("91 m FROM THE PIN", 99, 320, 31, CYAN)
        self.reveal("Congress Ave", 89, 450, 94, t, 0.02)
        self.reveal("& Elizabeth St", 89, 554, 94, t, 0.15)
        self.box(96, 626, 618, 88, VIOLET, 1, 12)
        self.mono("cctv.austinmobility.io", 405, 683, 40, INK, 0.5)
        self.reveal("Did the city save video?", 98, 812, 53, t, 1.03, WHITE, 0, 460)
        u = pop(t, 0, 0.8)
        with self.at(1316 + 520 * (1 - u), 552, 0.8 + 0.2 * u + 0.012 * t):
            self.box(-502, -343, 1004, 686, INK, 1, 12)
            self.box(-502, -343, 1004, 686, VIOLET, 0.85, 12, 2)
            self.mono("AUSTIN TRANSPORTATION    /    CAM 124", -480, -300, 24, VIOLET)
            self.c.drawImageRect(
                city_still,
                sk.Rect.MakeXYWH(-480, -270, 960, 540),
                sk.SamplingOptions(sk.FilterMode.kLinear),
            )
            self.mono("SNAPSHOT ONLY    /    NOT CRASH FOOTAGE", -480, 316, 24, WHITE)

    def plan(self, t):
        if t < 1:
            with self.at(960, 540, 1.6 + 0.12 * pop(t, 0, 1)):
                self.capture("plan", 12 * t, -906, -330)
            return
        t -= 1
        self.frame(t + 49, 9, "EVIDENCE PLAN   /   EXAMPLE")
        self.reveal("Who to call first", 100, 274, 108, t, 0.01)
        for j, (c, title, request, reason) in enumerate(
            [
                (
                    BLUE,
                    "Austin Transportation",
                    "Ask if the city kept a recording.",
                    "Today",
                ),
                (
                    HOT,
                    "1401 S Congress Ave",
                    "Ask who has a street-facing camera.",
                    "Next",
                ),
            ]
        ):
            e = pop(t, 0.16 + j * 0.29, 0.82)
            active = j == int(t >= 1.5)
            with self.at(99 + 1870 * (1 - e), 344 + 272 * j):
                self.box(0, 0, 1721, 241, "22252a", 1, 24)
                self.box(0, 0, 1721, 241, c, 1 if active else 0.12, 24, 3)
                self.orb(106, 119, 54, c)
                self.text(str(j + 1), 106, 138, 53, INK, 760, 0.5)
                self.text(title, 206, 104, 60)
                self.text(request, 208, 175, 45, SILVER, 460)
                self.text(reason, 1658, 140, 49, c, 640, 1)
        self.mono("SUGGESTED REQUESTS ONLY   /   NOTHING SENT", 108, 946, 27, LIGHT)

    def pack(self, t):
        self.c.clear(color(PAPER))
        self.frame(52 + t, 10, "PRESERVATION PACK", True)
        self.reveal("Review.", 100, 414, 137, t, 0, INK)
        self.reveal("Export.", 100, 559, 137, t, 0.5, INK)
        self.reveal("Act fast.", 100, 704, 137, t, 1, HOT)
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
                for i, s in enumerate(
                    ["Business listings", "Public cameras", "Photo matches"]
                ):
                    y = 24 + i * 81
                    self.text(s, -244, y, 32, INK, 460)
                    self.mono(
                        [str(len(D["points"])), "08", "OFF"][i], 240, y, 28, INK, 1
                    )
                    self.line(-246, y + 23, 246, y + 23, INK, 0.19)
                self.box(-246, 256, 492, 81, INK, 1, 12)
                self.mono("REPORT   +   CSV", 0, 307, 26, WHITE, 0.5)

    def sites(self, t):
        self.frame(56 + t, 11, "SWANS TEST SITES")

        def place(lon, lat):
            return 103 + 16.6 * (lon + 125), 793 - 21 * (lat - 25)

        p = [place(*pt) for pt in D["outline"]]
        self.path(p, "23252a")
        self.path(p, "85868b", 0.85, 2)
        self.reveal("Five sites.", 111, 243, 104, t, 0.05)
        self.mono("BUSINESS LISTINGS    /    100 m", 1190, 262, 26, LIGHT)
        for i, (s, n, lat, lon) in enumerate(
            [
                ("Austin", len(D["points"]), 30.25, -97.75),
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

    def credits(self, t, silent=False):
        self.light(960, 1080, 1040, "792b11", 0.55)
        self.logo(960, 172, 62)
        self.text("Swanveillance", 960, 344, 110, WHITE, 640, 0.5)
        if silent:
            self.mono("SWANS   /   FIND THE FOOTAGE", 960, 494, 29, LIGHT, 0.5)
            self.mono("ALGOSOUP FDE HACKATHON", 960, 548, 28, WHITE, 0.5)
        else:
            self.mono("AC/DC   /   THUNDERSTRUCK", 960, 494, 32, LIGHT, 0.5)
            self.mono("SWANS   /   ALGOSOUP FDE HACKATHON", 960, 548, 26, WHITE, 0.5)
        self.mono(
            "STREET PHOTOS  /  mly_aus04  /  MAPILLARY  /  CROPPED + GRADED",
            960,
            664,
            28,
            LIGHT,
            0.5,
        )
        self.mono(
            "https://creativecommons.org/licenses/by-sa/4.0/", 960, 718, 28, WHITE, 0.5
        )
        self.mono(
            "© OpenStreetMap contributors   /   OpenFreeMap   /   West Kite   /   City of Austin",
            960,
            863,
            26,
            GREY,
            0.5,
        )
        self.box(0, 0, 1920, 1080, INK, ease(t, 3.68, 1.07))

    def draw(self, t):
        shots = [
            self.hook,
            self.identity,
            self.pin,
            self.sweep,
            self.lists,
            self.strip,
            self.vision,
            self.agencies,
            self.coverage,
            self.directory,
        ]
        if t >= 62:
            self.credits(t - 62)
            return
        if t >= 60:
            self.identity((t - 60) * 1.34, True)
        elif t >= 56:
            self.sites(t - 56)
        elif t >= 52:
            self.pack(t - 52)
        elif t >= 48:
            self.plan(t - 48)
        elif t >= 40:
            self.replay(t - 40)
        else:
            shots[int(t // 4)](t % 4)
        for cut in (4, 16, 40, 52, 60):
            if -0.3 < t - cut < 0.24:
                x = -680 + 3100 * ease(t, cut - 0.3, 0.54)
                with self.at(x, 540, 1, 12):
                    self.box(-300, -830, 530, 1660, HOT)
                    self.box(-328, -830, 14, 1660, HOT)
                    self.box(230, -830, 86, 1660, WHITE)
        for cut in (8, 20, 24, 28, 32, 36, 48, 56):
            if 0 <= t - cut < 0.18:
                self.box(0, 0, 1920, 1080, WHITE, 0.34 * (1 - pop(t, cut, 0.18)))


def render(section, silent=False):
    start, end = section
    fn = "silent-credits.mp4" if silent else f"part-{start:02}.mp4"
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
        for i in range(round(start * FPS / TEMPO), round(end * FPS / TEMPO)):
            f = Shot()
            if silent:
                f.credits(i * TEMPO / FPS - 62, True)
            else:
                f.draw(i * TEMPO / FPS)
            proc.stdin.write(f.surface.makeImageSnapshot().tobytes())
    if proc.wait():
        raise RuntimeError(fn)
    print(fn, flush=True)
    return fn


if __name__ == "__main__":
    if len(sys.argv) > 1:
        for arg in sys.argv[1:]:
            f = Shot()
            f.draw(float(arg) * TEMPO)
            f.save(f"shot-{arg}.png")
    else:
        cuts = [*range(0, 61, 4), 62, LENGTH]
        with mp.Pool(4) as pool:
            parts = pool.map(render, zip(cuts, cuts[1:]))
        Path("parts.txt").write_text("".join(f"file '{part}'\n" for part in parts))
        parts[-1] = render((62, LENGTH), True)
        Path("silent.txt").write_text("".join(f"file '{part}'\n" for part in parts))
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-f",
                "concat",
                "-i",
                "silent.txt",
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                "Swanveillance-Silent.mp4",
            ],
            check=True,
        )
