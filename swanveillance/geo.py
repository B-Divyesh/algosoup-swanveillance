"""Small geometry helpers.

Everything spatial in this tool happens within a few hundred metres of the crash
site, so we work in a local metric frame (east, north) centred on it. At that
scale an equirectangular projection is accurate to centimetres.
"""
from __future__ import annotations

import math
from typing import Iterable, Optional, Sequence

EARTH_R = 6_371_008.8  # mean Earth radius, metres

Point = tuple[float, float]


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_R * math.asin(min(1.0, math.sqrt(a)))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial bearing from point 1 to point 2, degrees clockwise from north."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlmb = math.radians(lon2 - lon1)
    y = math.sin(dlmb) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dlmb)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def destination(lat: float, lon: float, bearing: float, dist_m: float) -> tuple[float, float]:
    """Point reached travelling dist_m from (lat, lon) on the given bearing."""
    b = math.radians(bearing)
    p1 = math.radians(lat)
    l1 = math.radians(lon)
    d = dist_m / EARTH_R
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
    l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), (math.degrees(l2) + 540.0) % 360.0 - 180.0


def bbox_around(lat: float, lon: float, radius_m: float) -> tuple[float, float, float, float]:
    """(west, south, east, north) box that contains a circle of radius_m."""
    dlat = math.degrees(radius_m / EARTH_R)
    dlon = dlat / max(0.01, math.cos(math.radians(lat)))
    return lon - dlon, lat - dlat, lon + dlon, lat + dlat


def compass(bearing: float) -> str:
    names = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return names[int((bearing % 360) / 22.5 + 0.5) % 16]


def angle_diff(a: float, b: float) -> float:
    """Smallest signed difference a - b in degrees, in (-180, 180]."""
    return (a - b + 180.0) % 360.0 - 180.0


class LocalFrame:
    """Metric (east, north) frame centred on a reference point."""

    def __init__(self, lat0: float, lon0: float):
        self.lat0 = lat0
        self.lon0 = lon0
        self.ky = math.radians(1.0) * EARTH_R
        self.kx = self.ky * math.cos(math.radians(lat0))

    def to_xy(self, lat: float, lon: float) -> Point:
        return (lon - self.lon0) * self.kx, (lat - self.lat0) * self.ky

    def to_latlon(self, x: float, y: float) -> tuple[float, float]:
        return self.lat0 + y / self.ky, self.lon0 + x / self.kx

    def ring(self, latlons: Iterable[Sequence[float]]) -> list[Point]:
        return [self.to_xy(la, lo) for la, lo in latlons]


def point_in_polygon(x: float, y: float, poly: Sequence[Point]) -> bool:
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def dist_point_segment(px: float, py: float, a: Point, b: Point) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    seg2 = dx * dx + dy * dy
    if seg2 <= 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def dist_point_polygon(x: float, y: float, poly: Sequence[Point]) -> float:
    """0 inside the polygon, otherwise distance to its nearest edge."""
    if len(poly) < 2:
        return math.hypot(x - poly[0][0], y - poly[0][1]) if poly else float("inf")
    if len(poly) >= 3 and point_in_polygon(x, y, poly):
        return 0.0
    return min(dist_point_segment(x, y, poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly)))


def polygon_centroid(poly: Sequence[Point]) -> Point:
    """Area-weighted centroid; falls back to the vertex mean for degenerate rings."""
    n = len(poly)
    if n == 0:
        return 0.0, 0.0
    a = cx = cy = 0.0
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        cross = x0 * y1 - x1 * y0
        a += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(a) < 1e-9:
        return sum(p[0] for p in poly) / n, sum(p[1] for p in poly) / n
    return cx / (3.0 * a), cy / (3.0 * a)


def ray_hit_polygon(ox: float, oy: float, bearing: float, poly: Sequence[Point], max_dist: float) -> Optional[float]:
    """Distance along a ray (from origin, on a compass bearing) to the first edge
    of the polygon it crosses, or None if it misses within max_dist."""
    b = math.radians(bearing)
    dx, dy = math.sin(b), math.cos(b)
    best: Optional[float] = None
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        ex, ey = x2 - x1, y2 - y1
        denom = dx * ey - dy * ex
        if abs(denom) < 1e-12:
            continue
        wx, wy = x1 - ox, y1 - oy
        t = (wx * ey - wy * ex) / denom
        u = (wx * dy - wy * dx) / denom
        if 0.0 <= t <= max_dist and 0.0 <= u <= 1.0 and (best is None or t < best):
            best = t
    return best


def lateral_offset(ox: float, oy: float, bearing: float, px: float, py: float) -> tuple[float, float]:
    """(along, across) distance of a point relative to a ray. `along` is negative
    behind the origin; `across` is the absolute perpendicular distance."""
    b = math.radians(bearing)
    dx, dy = math.sin(b), math.cos(b)
    wx, wy = px - ox, py - oy
    return wx * dx + wy * dy, abs(wx * dy - wy * dx)
