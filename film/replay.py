"""An illustrative intersection, not an inferred reconstruction or camera survey."""

from math import cos, sin, tau

from art import HOT, INK, WHITE, LIGHT, GREY, clamp, ease, pop

BLUE = "69d9ff"
ASPHALT = "22252b"


class Replay:
    def car(self, x, y, angle, c):
        with self.at(x, y, 1, angle):
            for j in range(10):
                self.box(-96 - j, -43 - j, 194 + 2 * j, 92 + 2 * j, "000000", 0.1, 28)
            for s in [-1, 1]:
                for j in [-57, 56]:
                    self.box(j - 17, s * 38 - 6, 34, 12, "050607", 1, 4)
                self.light(81, s * 27, 41, WHITE, 0.28)
                self.light(-90, s * 27, 48, "ff2200", 0.85)
                self.box(-160, s * 28 - 2, 76, 4, "ff4419", 0.34, 3)
            self.box(-90, -42, 180, 84, c, 1, 23)
            self.box(-88, -40, 176, 80, INK, 0.44, 22, 3)
            self.box(-84, -38, 168, 76, WHITE, 0.2, 18, 2)
            self.box(-67, -36, 119, 72, "0a0e16", 1, 21)
            self.path(
                [(-65, -20), (-28, -36), (17, -36), (48, -23), (50, 17), (-40, 31)],
                WHITE,
                0.15,
            )
            for s in [-1, 1]:
                self.path(
                    [
                        (-43, s * 31),
                        (-34, s * 28),
                        (12, s * 28),
                        (36, s * 34),
                        (-45, s * 34),
                    ],
                    c,
                )
                self.box(21, s * 43 - 4, 13, 8, c, 1, 3)
                self.line(52, s * 29, 73, s * 23, WHITE, 0.55, 2)
                self.line(77, s * 31, 84, s * 17, WHITE, 1, 5)
                self.line(-84, s * 29, -84, s * 14, "e51b13", 1, 6)
                self.line(-84, s * 29, -84, s * 18, "ff9182", 1, 2)
            self.box(-43, -29, 63, 58, c, 1, 10)
            self.box(-39, -25, 54, 50, WHITE, 0.23, 7)
            self.box(-33, -23, 43, 46, INK, 0.23, 7)
            self.box(85, -14, 4, 28, INK, 0.84, 2)

    def roads(self):
        self.box(-2300, -1800, 4600, 3600, ASPHALT)
        with self.at(-46, -55):
            for j in range(4):
                with self.at(0, 0, 1, 90 * j):
                    self.box(158, 158, 2110, 2190, "5d616b", 1, 43)
                    self.box(162, 162, 2110, 2190, "32363c", 1, 40)
                    self.box(205, 205, 2080, 2180, "13161d", 1, 13)
                    for i in range(5):
                        with self.at(223 + 305 * i, 223):
                            for row in range(3):
                                dy = 360 * row
                                self.box(0, dy, 288, 338, "30333c", 1, 5)
                                self.box(8, dy + 8, 272, 322, "1d2028", 1, 2)
                                self.box(50, dy + 54, 87, 135, "2b303a", 1, 5)
                                for a in range(6):
                                    self.line(
                                        62,
                                        dy + 68 + a * 21,
                                        126,
                                        dy + 68 + a * 21,
                                        INK,
                                        0.65,
                                        5,
                                    )
                                self.orb(210, dy + 246, 34, "30353c")
                                self.orb(210, dy + 246, 24, "111419", 1, 3)
                                for a in range(8):
                                    self.line(
                                        210,
                                        dy + 246,
                                        210 + 20 * cos(tau * a / 8),
                                        dy + 246 + 20 * sin(tau * a / 8),
                                        WHITE,
                                        0.10,
                                        4,
                                    )
                    self.line(188, 150, 1600, 150, WHITE, 0.54, 3)
                    self.line(275, 4, 1650, 4, "ffbf6b", 0.55, 3)
                    self.line(275, 9, 1650, 9, "ffbf6b", 0.55, 3)
                    for i in range(12):
                        self.box(190, -138 + 24 * i, 56, 13, WHITE, 0.49, 1)
                    self.line(265, 18, 265, 143, WHITE, 0.5, 7)
                    for a in range(10):
                        self.box(305 + a * 132, 74, 70, 4, WHITE, 0.22)
                    for y in [49, 113]:
                        self.line(300, y, 1500, y, INK, 0.16, 20)
                    for a in range(1, 7):
                        self.orb(188 + 146 * a, 183, 13, INK)
                        self.orb(188 + 146 * a, 183, 6, WHITE, 0.5)
                        self.light(188 + 146 * a, 183, 90, "ffca81", 0.18)
        for j in range(-22, 23):
            self.line(-1650, 60 * j, 1650, 60 * j, WHITE, 0.036)
            self.line(60 * j, -1650, 60 * j, 1650, WHITE, 0.036)

    def intersection(self, u, hit, travel):
        self.roads()
        remaining = clamp((hit - u) / travel)
        drift = pop(u, hit, 0.72)
        x = -90 - (594 if hit == 1 else 392) * remaining + 16 * drift
        y = 90 + (447 if hit == 1 else 303) * remaining - 19 * drift
        for j in range(4):
            self.line(-1230, 22, x, 22, HOT, 0.18 / (j + 1), 6 + 13 * j)
            self.line(41, 1120, 41, y, BLUE, 0.18 / (j + 1), 6 + 13 * j)
        for j in range(16):
            a = x - 140 - j * 76
            b = y + 140 + j * 76
            self.path([(a, 11), (a + 12, 22), (a, 33)], HOT, 0.84, 4, False)
            self.path([(30, b), (41, b - 12), (52, b)], BLUE, 0.84, 4, False)
        self.car(x, 22 - 40 * drift, -14 * drift, HOT)
        self.car(41 + 16 * drift, y, -90 + 17 * drift, BLUE)
        flash = clamp(1 - (u - hit) / 0.7) if u >= hit else 0
        if flash:
            self.light(0, 6, 560, HOT, flash)
            self.light(0, 6, 250, WHITE, flash**2)
            self.orb(0, 6, 28 + (1 - flash) * 290, WHITE, flash**2, 5)
            for j in range(36):
                th = tau * j / 36
                r = (1 - flash**2) * (98 + 113 * (1 + sin(63.9 * j)))
                self.line(
                    r * cos(th),
                    r * sin(th),
                    r * 1.18 * cos(th),
                    r * 1.18 * sin(th),
                    LIGHT,
                    flash,
                    3,
                )

    def opening(self, t):
        e = pop(t, 1.04, 0.91)
        shake = clamp(1 - abs(t - 1.09) / 0.12)
        with self.at(
            960 + 380 * e + 19 * shake * sin(t * 160),
            510 + 10 * shake * cos(t * 120),
            1.15 + 0.6 * clamp(t) - 0.59 * e,
            -18 + 12 * clamp(t) - 6 * e,
        ):
            self.intersection(t, 1, 1.26)
        for i in range(40):
            self.box(0, 0, 390 + i * 23, 1080, INK, 0.12 * e)
        self.box(78, 68, 338, 59, INK, 0.9, 10)
        self.orb(112, 97, 9, HOT)
        self.mono("CRASH SIMULATION", 140, 106, 25)
        self.reveal("Who caught", 86, 456, 149, t, 1.22)
        self.reveal("it on camera?", 86, 616, 145, t, 1.44, LIGHT)
        self.mono(
            "SWANVEILLANCE    /    AUSTIN, TX",
            94,
            762,
            30,
            WHITE,
            0,
            ease(t, 1.75, 0.4),
        )
        self.box(0, 0, 1920, 1080, WHITE, 0.42 * shake)

    def cone(self, x, y, dest, c, letter, e):
        if not e:
            return
        points = [(x, y)] + [(x + (a - x) * e, y + (b - y) * e) for a, b in dest]
        self.path(points, c, 0.28)
        self.path(points, c, 0.84, 3)
        self.light(x, y, 130, c, 0.54)
        self.orb(x, y, 51 * e, INK)
        self.orb(x, y, 43 * e, c)
        self.text(letter, x, y + 17, 48, INK, 760, 0.5, e)

    def replay(self, t):
        u = t if t < 3.43 else t - 2.81 * ease(t, 3.43, 0.56) - max(0, t - 4) * 0.35
        focus = ease(t, 3.45, 0.5)
        impact = ease(t, 5.7, 0.35)
        with self.crop(75, 151, 1770, 820, 24):
            with self.at(
                1315 + 34 * focus,
                449 + 110 * focus,
                0.90 + 0.16 * ease(t, 0, 2) - 0.14 * focus,
                -9 + 9 * ease(t, 0, 2.4),
            ):
                self.intersection(u, 2.50, 2.55)
                self.cone(
                    -385, -268, [(-568, 115), (-105, 115)], HOT, "A", pop(t, 3.9, 0.68)
                )
                self.cone(
                    221, -268, [(-186, 12), (96, 221)], BLUE, "B", pop(t, 5.86, 0.72)
                )
            for j in range(50):
                self.box(74, 151, 420 + 8 * j, 820, INK, 0.139)
            self.box(75, 830, 1770, 142, INK, 0.95)
            self.mono("SIMULATION   /   NOT FOOTAGE", 136, 254, 26, LIGHT)
            if t < 3.61:
                self.reveal("One possible", 125, 451, 90, t, 0.04)
                self.reveal("collision.", 125, 557, 100, t, 0.2)
                self.text(
                    "Which views matter?",
                    132,
                    697,
                    49,
                    WHITE,
                    460,
                    0,
                    ease(t, 1.35, 0.45),
                )
            else:
                self.text("Two angles.", 127, 404, 92)
                for i, (label, c) in enumerate(
                    [("The approach", HOT), ("The impact", BLUE)]
                ):
                    v = pop(t, 3.69 + 2 * i, 0.52)
                    y = 542 + 114 * i
                    self.orb(175, y, 37 * v, c)
                    self.text("AB"[i], 175, y + 14, 40, INK, 760, 0.5, v)
                    self.text(label, 244, y + 20, 56, WHITE, 640, 0, v)
                self.light(30, 500, 470, BLUE if impact > 0.5 else HOT, 0.13)
            pos = clamp(u / 2.5)
            self.mono(
                "REWIND" if 3.45 < t < 4 else ("PAUSED" if pos == 1 else "REPLAY"),
                136,
                915,
                28,
            )
            for j in range(141):
                x = 330 + j * 8.85
                h = 24 if j % 10 else 40
                self.line(
                    x,
                    901 - h / 2,
                    x,
                    901 + h / 2,
                    HOT if j <= pos * 140 else GREY,
                    0.94,
                    3,
                )
            self.box(326 + pos * 1239, 866, 9, 70, WHITE, 1, 3)
            self.mono(
                f"{-2.5 * (1 - pos):.2f} s" if pos < 1 else "IMPACT",
                1778,
                915,
                30,
                LIGHT,
                1,
            )
        self.frame(t + 40, 8, "POSSIBLE SCENARIO   /   CONCEPT")
