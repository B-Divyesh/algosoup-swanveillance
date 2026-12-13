"""Vector artwork for the Swanveillance launch film. Logical canvas: 1920 x 1080."""

from contextlib import contextmanager
from functools import lru_cache
from math import cos, sin, tau

import skia as sk

INK, WHITE, HOT, LIGHT, GREY = "0b0c0e", "f5f3ed", "ff552a", "ffac76", "aaacb2"
faces = {k: sk.Typeface.MakeFromFile(f"{k}.ttf") for k in (460, 640, 760, "mono")}
if not all(faces.values()):
    raise RuntimeError("Run prepare.py in the asset directory first")


def clamp(x):
    return min(1, max(0, x))


def ease(t, start=0, duration=1):
    u = clamp((t - start) / duration)
    return u * u * (3 - 2 * u)


def pop(t, start=0, duration=0.65):
    return 1 - (1 - clamp((t - start) / duration)) ** 4


def mix(a, b, f):
    return a + (b - a) * f


@lru_cache(15000)
def color(c, a=1):
    return (int(clamp(a) * 255) << 24) | int(c, 16)


def paint(c, a=1, stroke=0):
    p = sk.Paint(AntiAlias=True, Color=color(c, a))
    if stroke:
        p.setStyle(sk.Paint.kStroke_Style)
        p.setStrokeWidth(stroke)
        p.setStrokeCap(sk.Paint.kRound_Cap)
        p.setStrokeJoin(sk.Paint.kRound_Join)
    return p


@lru_cache(200)
def font(w, s):
    f = sk.Font(faces[w], s)
    f.setSubpixel(True)
    f.setLinearMetrics(True)
    f.setHinting(sk.FontHinting.kNone)
    return f


class Frame:
    def __init__(self, w=1920, h=1080):
        self.surface = sk.Surface(w, h)
        self.c = self.surface.getCanvas()
        self.c.clear(color(INK))

    @contextmanager
    def at(self, x=0, y=0, zoom=1, angle=0):
        self.c.save()
        self.c.translate(x, y)
        self.c.rotate(angle)
        self.c.scale(zoom, zoom)
        yield
        self.c.restore()

    @contextmanager
    def crop(self, x, y, w, h, r=0):
        self.c.save()
        self.c.clipRRect(sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(x, y, w, h), r, r), True)
        yield
        self.c.restore()

    def box(self, x, y, w, h, c=WHITE, a=1, r=0, stroke=0):
        self.c.drawRoundRect(sk.Rect.MakeXYWH(x, y, w, h), r, r, paint(c, a, stroke))

    def orb(self, x, y, r, c=HOT, a=1, stroke=0):
        self.c.drawCircle(x, y, r, paint(c, a, stroke))

    def light(self, x, y, r, c=HOT, a=0.5):
        p = sk.Paint(
            Shader=sk.GradientShader.MakeRadial(
                (x, y), r, [color(c, a), color(c, a * 0.33), color(c, 0)], [0, 0.42, 1]
            )
        )
        self.c.drawCircle(x, y, r, p)

    def line(self, x, y, x2, y2, c=WHITE, a=1, w=1):
        self.c.drawLine(x, y, x2, y2, paint(c, a, w))

    def path(self, points, c=WHITE, a=1, w=0, closed=True):
        p = sk.Path()
        p.addPoly(points, closed)
        self.c.drawPath(p, paint(c, a, w))

    def text(self, s, x, y, size=40, c=WHITE, w=640, align=0, a=1):
        f = font(w, size)
        self.c.drawString(str(s), x - align * f.measureText(str(s)), y, f, paint(c, a))

    def mono(self, s, x, y, size=23, c=WHITE, align=0, a=1):
        self.text(s, x, y, size, c, "mono", align, a)

    def reveal(self, s, x, y, size, t, delay=0, c=WHITE, align=0, w=640):
        e = pop(t, delay, 0.72)
        if e:
            with self.crop(x - 2100, y - size, 4200, size * 1.27):
                self.text(s, x, y + (1 - e) * size * 1.32, size, c, w, align, e)

    def logo(self, x, y, r, c=HOT, phase=1):
        with self.at(x, y, r / 100):
            for k in [-1, 1]:
                p = sk.Path()
                p.moveTo(-108, 0)
                p.cubicTo(-42, 104 * k * phase, 42, 104 * k * phase, 108, 0)
                self.c.drawPath(p, paint(c, 1, 19))
            self.orb(0, 0, 37 * phase, c, 1, 18)
            self.orb(0, 0, 12 * phase, c)

    def iris(self, t, scale=1):
        with self.at(960, 540, scale, 12 * t):
            self.light(0, 0, 1000, "a42909", 0.6)
            for i in range(192):
                q = i * tau / 192
                u = (0.5 + 0.5 * sin(q * 3 + 2 * t)) ** 3
                v = (0.5 + 0.5 * cos(q * 5 - t)) ** 2
                r = 300 + 45 * v + 22 * sin(2 * q + t)
                b = 540 + u * 350 + 80 * cos(q * 4)
                self.line(
                    r * cos(q),
                    r * sin(q),
                    b * cos(q + 0.49),
                    b * sin(q + 0.49),
                    HOT,
                    0.15 + 0.65 * u,
                    2 + 5 * v,
                )
                self.line(
                    r * cos(q),
                    r * sin(q),
                    r * cos(q) + 0.19 * (b * cos(q + 0.49) - r * cos(q)),
                    r * sin(q) + 0.19 * (b * sin(q + 0.49) - r * sin(q)),
                    LIGHT,
                    0.2 + 0.7 * v,
                    2,
                )
            for i in range(16):
                self.orb(0, 0, 260 + i * 3.5, HOT, 0.06 + i * 0.009, 1.5)
            self.light(210, 240, 575, HOT, 0.47)
            self.light(-240, -145, 470, "ff4400", 0.55)
            self.light(0, 0, 480, "080809", 1)

    def poster(self):
        with self.at(0, -40):
            self.iris(1.18, 1.22)
        self.box(0, 0, 1920, 1080, INK, 0.22)
        self.logo(960, 370, 110, WHITE)
        self.text("Swanveillance", 960, 671, 226, WHITE, 640, 0.5)
        self.mono("F I N D   T H E   F O O T A G E", 960, 817, 34, WHITE, 0.5)

    def save(self, file):
        self.surface.makeImageSnapshot().save(str(file), sk.kPNG)


if __name__ == "__main__":
    frame = Frame(1500, 1000)
    frame.c.translate(-139, 0)
    frame.c.scale(1000 / 1080, 1000 / 1080)
    frame.poster()
    frame.save("Swanveillance.png")
