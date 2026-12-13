"""Street-level imagery.

A provider turns a crash coordinate into "frames": photos taken from the street
with a known position and viewing direction. That geometry is what lets a
camera spotted in a photo be traced back to a building.

Frame fields
  id           unique within a sweep
  provider     "mapillary"
  lat, lon     where the photo was taken
  heading      compass bearing at the horizontal centre of the frame
  projection   "perspective" | "fisheye" | "equirect"
  focal        focal length normalised by max(width, height)   (perspective/fisheye)
  aspect_w     width / max(width, height)                      (perspective/fisheye)
  span_deg     horizontal angle covered                        (equirect slices)
  crop         optional (x0, y0, x1, y1) fractions of the source image
  url          image to download
  captured     ISO date
  viewer_url   link a reviewer can open
"""
from __future__ import annotations

import datetime as _dt
import math
from typing import Callable, Optional

from . import config, net
from .geo import bbox_around, haversine_m

MAPILLARY = "https://graph.mapillary.com"
MAPILLARY_FIELDS = (
    "id,geometry,computed_geometry,compass_angle,computed_compass_angle,captured_at,is_pano,"
    "camera_type,camera_parameters,width,height,thumb_2048_url,thumb_original_url"
)
DEFAULT_FOCAL = 0.85  # about a 61 degree horizontal field of view

# 360 photos are cut into four overlapping views: (centre yaw relative to the
# photo's heading, half-width in degrees).
PANO_SLICES = [(-135.0, 50.0), (-45.0, 50.0), (45.0, 50.0), (135.0, 50.0)]
PANO_BAND = (0.25, 0.72)  # vertical band kept: roughly 45 deg up to 40 deg down


def pixel_bearing(frame: dict, xn: float) -> float:
    """Compass bearing of a pixel column. xn is x / width of the analysed image."""
    if frame["projection"] == "equirect":
        return (frame["heading"] + (xn - 0.5) * frame["span_deg"]) % 360.0
    u = (xn - 0.5) * frame.get("aspect_w", 1.0)
    focal = frame.get("focal") or DEFAULT_FOCAL
    if frame["projection"] == "fisheye":
        offset = math.degrees(u / focal)
    else:
        offset = math.degrees(math.atan(u / focal))
    return (frame["heading"] + offset) % 360.0


def frame_fov(frame: dict) -> float:
    """Horizontal field of view in degrees (for drawing view cones)."""
    if frame["projection"] == "equirect":
        return frame["span_deg"]
    return (pixel_bearing(frame, 1.0) - pixel_bearing(frame, 0.0)) % 360.0


def _iso_date(ms) -> str:
    try:
        return _dt.datetime.fromtimestamp(int(ms) / 1000.0, tz=_dt.timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def _mapillary_images(lat: float, lon: float, radius_m: float) -> list[dict]:
    w, s, e, n = bbox_around(lat, lon, radius_m)
    data = net.get_json(
        f"{MAPILLARY}/images",
        params={"fields": MAPILLARY_FIELDS, "bbox": f"{w:.6f},{s:.6f},{e:.6f},{n:.6f}", "limit": 1000},
        headers={"Authorization": f"OAuth {config.MAPILLARY_TOKEN}"},
        timeout=40,
        ttl=900,  # signed image URLs expire, so keep this short
        cache_key=f"mapillary-images:{lat:.5f},{lon:.5f},{int(radius_m)}",
    )
    return data.get("data", [])


def select_images(images: list[dict], lat: float, lon: float, radius_m: float, max_images: int) -> list[dict]:
    """Thin a dense set of photos to an even spread: one photo per ~12 m cell and
    viewing quadrant, newest first, nearest cells first."""
    best: dict[tuple, dict] = {}
    for im in images:
        geom = im.get("computed_geometry") or im.get("geometry") or {}
        coords = geom.get("coordinates") or []
        if len(coords) != 2:
            continue
        ilon, ilat = float(coords[0]), float(coords[1])
        dist = haversine_m(lat, lon, ilat, ilon)
        if dist > radius_m:
            continue
        heading = im.get("computed_compass_angle")
        if heading is None:
            heading = im.get("compass_angle")
        if heading is None:
            continue
        pano = bool(im.get("is_pano"))
        cell = (round((ilat - lat) * 111_320 / 12.0), round((ilon - lon) * 111_320 * math.cos(math.radians(lat)) / 12.0))
        key = (cell, -1 if pano else int((float(heading) % 360.0) // 90))
        rec = {"raw": im, "lat": ilat, "lon": ilon, "heading": float(heading) % 360.0, "dist": dist,
               "pano": pano, "captured_at": int(im.get("captured_at") or 0)}
        prev = best.get(key)
        if prev is None or rec["captured_at"] > prev["captured_at"]:
            best[key] = rec
    chosen = sorted(best.values(), key=lambda r: r["dist"])
    return chosen[:max_images]


def _mapillary_frames(rec: dict) -> list[dict]:
    im = rec["raw"]
    image_id = str(im.get("id"))
    width = int(im.get("width") or 0) or 2048
    height = int(im.get("height") or 0) or 1536
    base = {
        "provider": "mapillary",
        "image_id": image_id,
        "lat": rec["lat"], "lon": rec["lon"],
        "captured": _iso_date(im.get("captured_at")),
        "viewer_url": f"https://www.mapillary.com/app/?pKey={image_id}&focus=photo",
        "attribution": "Mapillary (CC BY-SA 4.0)",
        "distance_m": round(rec["dist"], 1),
    }
    if rec["pano"]:
        url = im.get("thumb_original_url") or im.get("thumb_2048_url")
        if not url:
            return []
        frames = []
        for k, (yaw, half) in enumerate(PANO_SLICES):
            x0 = max(0.0, 0.5 + (yaw - half) / 360.0)
            x1 = min(1.0, 0.5 + (yaw + half) / 360.0)
            centre_yaw = ((x0 + x1) / 2.0 - 0.5) * 360.0
            frames.append({
                **base,
                "id": f"mly-{image_id}-{k}",
                "url": url,
                "projection": "equirect",
                "heading": (rec["heading"] + centre_yaw) % 360.0,
                "span_deg": (x1 - x0) * 360.0,
                "crop": (x0, PANO_BAND[0], x1, PANO_BAND[1]),
            })
        return frames
    url = im.get("thumb_2048_url") or im.get("thumb_original_url")
    if not url:
        return []
    params = im.get("camera_parameters") or []
    focal = float(params[0]) if params and isinstance(params[0], (int, float)) and 0.2 < float(params[0]) < 3.0 else DEFAULT_FOCAL
    projection = "fisheye" if (im.get("camera_type") or "").lower() == "fisheye" else "perspective"
    return [{
        **base,
        "id": f"mly-{image_id}",
        "url": url,
        "projection": projection,
        "heading": rec["heading"],
        "focal": focal,
        "aspect_w": width / float(max(width, height)),
        "crop": None,
    }]


def find_frames(lat: float, lon: float, radius_m: float, max_images: int,
                log: Optional[Callable[[str], None]] = None) -> tuple[list[dict], str]:
    """Frames around a point, plus a one-line note about what was (not) found."""
    if not config.MAPILLARY_TOKEN:
        return [], "No street-level imagery provider is configured (set MAPILLARY_TOKEN)."
    images = _mapillary_images(lat, lon, radius_m)
    if not images:
        return [], "Mapillary has no street-level photos within range of this point."
    chosen = select_images(images, lat, lon, radius_m, max_images)
    frames: list[dict] = []
    for rec in chosen:
        frames.extend(_mapillary_frames(rec))
    panos = sum(1 for r in chosen if r["pano"])
    note = (f"Mapillary: {len(images)} photos in range, {len(chosen)} selected "
            f"({panos} are 360 photos, cut into {len(PANO_SLICES)} views each).")
    return frames, note
