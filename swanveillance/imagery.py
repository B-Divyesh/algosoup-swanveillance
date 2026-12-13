"""Street-level imagery.

A provider turns a crash coordinate into "frames": photos taken from the street
with a known position and viewing direction. That geometry is what lets a
camera spotted in a photo be traced back to a building.

Frame fields
  id           unique within a sweep
  provider     "mapillary" | "kartaview"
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
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

from . import config, net
from .geo import bbox_around, haversine_m

MAPILLARY = "https://graph.mapillary.com"
KARTAVIEW = "https://api.kartaview.org/2.0/photo/"
MAPILLARY_FIELDS = (
    "id,geometry,computed_geometry,compass_angle,computed_compass_angle,captured_at,is_pano,"
    "camera_type,camera_parameters,width,height,thumb_256_url,thumb_2048_url,thumb_original_url"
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


def _mapillary_tile(box: tuple[float, float, float, float]) -> list[dict]:
    w, s, e, n = box
    data = net.get_json(
        f"{MAPILLARY}/images",
        params={"fields": MAPILLARY_FIELDS, "bbox": f"{w:.6f},{s:.6f},{e:.6f},{n:.6f}", "limit": 500},
        headers={"Authorization": f"OAuth {config.MAPILLARY_TOKEN}"},
        timeout=40,
        ttl=900,  # signed image URLs expire, so keep this short
        cache_key=f"mapillary-tile-v2:{w:.5f},{s:.5f},{e:.5f},{n:.5f}",  # bump when MAPILLARY_FIELDS changes
    )
    return data.get("data", [])


def _mapillary_records(lat: float, lon: float, radius_m: float) -> list[dict]:
    # Four quarter tiles instead of one big box: Mapillary answers small boxes far more
    # reliably, and busy streets no longer crowd the rest out of a single capped reply.
    w, s, e, n = bbox_around(lat, lon, radius_m)
    tiles = [(w, s, lon, lat), (lon, s, e, lat), (w, lat, lon, n), (lon, lat, e, n)]
    images: dict[str, dict] = {}
    failures: list[str] = []

    def fetch(box):
        for attempt in range(2):
            try:
                return _mapillary_tile(box)
            except net.FetchError as exc:
                err = str(exc)
        failures.append(err)
        return []

    with ThreadPoolExecutor(max_workers=4) as pool:
        for rows in pool.map(fetch, tiles):
            for im in rows:
                images[str(im.get("id"))] = im
    if not images and failures:
        raise net.FetchError(failures[0])
    out = []
    for im in images.values():
        geom = im.get("computed_geometry") or im.get("geometry") or {}
        coords = geom.get("coordinates") or []
        heading = im.get("computed_compass_angle")
        if heading is None:
            heading = im.get("compass_angle")
        if len(coords) != 2 or heading is None:
            continue
        pano = bool(im.get("is_pano"))
        url = (im.get("thumb_original_url") or im.get("thumb_2048_url")) if pano else (
            im.get("thumb_2048_url") or im.get("thumb_original_url"))
        if not url:
            continue
        params = im.get("camera_parameters") or []
        focal = float(params[0]) if params and isinstance(params[0], (int, float)) and 0.2 < float(params[0]) < 3.0 else DEFAULT_FOCAL
        image_id = str(im.get("id"))
        out.append({
            "provider": "mapillary", "image_id": image_id,
            "lat": float(coords[1]), "lon": float(coords[0]), "heading": float(heading) % 360.0,
            "pano": pano, "captured_ms": int(im.get("captured_at") or 0), "url": url,
            "thumb": im.get("thumb_256_url") or "",
            "width": int(im.get("width") or 0) or 2048, "height": int(im.get("height") or 0) or 1536,
            "focal": focal,
            "projection": "fisheye" if (im.get("camera_type") or "").lower() == "fisheye" else "perspective",
            "viewer_url": f"https://www.mapillary.com/app/?pKey={image_id}&focus=photo",
            "attribution": "Mapillary (CC BY-SA 4.0)",
        })
    return out


def _kartaview_records(lat: float, lon: float, radius_m: float) -> list[dict]:
    """KartaView (formerly OpenStreetCam): open street-level photos, no key needed."""
    data = net.get_json(
        KARTAVIEW, params={"lat": f"{lat:.6f}", "lng": f"{lon:.6f}", "radius": int(radius_m), "itemsPerPage": 100, "page": 1},
        timeout=30, ttl=3600,
    )
    out = []
    for im in (data.get("result") or {}).get("data", []) or []:
        try:
            ilat = float(im.get("matchLat") or im.get("lat"))
            ilon = float(im.get("matchLng") or im.get("lng"))
            heading = float(im.get("heading"))
        except (TypeError, ValueError):
            continue
        url = im.get("fileurlProc") or im.get("fileurlLTh")
        if not url or im.get("status") not in (None, "active") or im.get("visibility") not in (None, "public"):
            continue
        try:
            shot = _dt.datetime.strptime((im.get("shotDate") or "")[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=_dt.timezone.utc)
            captured_ms = int(shot.timestamp() * 1000)
        except ValueError:
            captured_ms = 0
        width = int(float(im.get("width") or 0)) or 2048
        height = int(float(im.get("height") or 0)) or 1536
        out.append({
            "provider": "kartaview", "image_id": str(im.get("id")),
            "lat": ilat, "lon": ilon, "heading": heading % 360.0,
            "pano": (im.get("projection") or "PLANE").upper() != "PLANE",
            "captured_ms": captured_ms, "url": url, "width": width, "height": height,
            "focal": DEFAULT_FOCAL, "projection": "perspective",
            "viewer_url": f"https://kartaview.org/details/{im.get('sequenceId')}/{im.get('sequenceIndex')}",
            "attribution": "KartaView (CC BY-SA 4.0)",
        })
    return out


def select_images(records: list[dict], lat: float, lon: float, radius_m: float, max_images: int) -> list[dict]:
    """Choose which photos to scan so that the whole radius is covered evenly.

    Step 1 keeps the newest photo per ~12 m cell and viewing quadrant. Step 2 is greedy
    farthest-point sampling over those: start beside the crash, then keep adding the
    photo that is farthest (in position and viewing direction) from everything already
    chosen. Taking simply the nearest photos would put every one of them at the crash
    point and leave the rest of the radius unseen; sampling a plain disc evenly would
    put most of them on the rim, so the disc is stretched towards the centre first.
    """
    kx = 111_320 * math.cos(math.radians(lat))
    best: dict[tuple, dict] = {}
    for rec in records:
        dist = haversine_m(lat, lon, rec["lat"], rec["lon"])
        if dist > radius_m:
            continue
        x, y = (rec["lon"] - lon) * kx, (rec["lat"] - lat) * 111_320
        # Stretch the middle of the disc (r -> sqrt(r R)) so sampling is denser near the crash,
        # where a camera is most likely to have caught it, and thinner at the rim.
        stretch = min(3.0, math.sqrt(radius_m / dist)) if dist > 1.0 else 3.0
        rec = {**rec, "dist": dist, "_x": x * stretch, "_y": y * stretch}
        key = ((round(x / 12.0), round(y / 12.0)), -1 if rec["pano"] else int(rec["heading"] // 90))
        prev = best.get(key)
        if prev is None or rec["captured_ms"] > prev["captured_ms"]:
            best[key] = rec
    cands = sorted(best.values(), key=lambda r: r["dist"])
    if len(cands) <= max_images:
        chosen = cands
    else:
        def apart(a: dict, b: dict) -> float:
            turn = 0.0 if (a["pano"] or b["pano"]) else abs((a["heading"] - b["heading"] + 180.0) % 360.0 - 180.0)
            return math.hypot(a["_x"] - b["_x"], a["_y"] - b["_y"]) + 0.15 * turn  # facing the other way counts as ~27 m apart

        chosen = [cands[0]]
        nearest = [apart(c, cands[0]) for c in cands]
        while len(chosen) < max_images:
            i = max(range(len(cands)), key=nearest.__getitem__)
            if nearest[i] <= 0.0:
                break
            chosen.append(cands[i])
            for j, c in enumerate(cands):
                d = apart(c, cands[i])
                if d < nearest[j]:
                    nearest[j] = d
        chosen.sort(key=lambda r: r["dist"])
    for rec in chosen:
        rec.pop("_x", None)
        rec.pop("_y", None)
    return chosen


def _frames(rec: dict) -> list[dict]:
    base = {
        "provider": rec["provider"], "image_id": rec["image_id"], "lat": rec["lat"], "lon": rec["lon"],
        "captured": _iso_date(rec["captured_ms"]) if rec["captured_ms"] else "",
        "viewer_url": rec["viewer_url"], "attribution": rec["attribution"], "distance_m": round(rec["dist"], 1),
        "url": rec["url"], "thumb": rec.get("thumb", ""),
    }
    tag = "mly" if rec["provider"] == "mapillary" else "kv"
    if rec["pano"]:
        frames = []
        for k, (yaw, half) in enumerate(PANO_SLICES):
            x0 = max(0.0, 0.5 + (yaw - half) / 360.0)
            x1 = min(1.0, 0.5 + (yaw + half) / 360.0)
            centre_yaw = ((x0 + x1) / 2.0 - 0.5) * 360.0
            frames.append({**base, "id": f"{tag}-{rec['image_id']}-{k}", "projection": "equirect",
                           "heading": (rec["heading"] + centre_yaw) % 360.0, "span_deg": (x1 - x0) * 360.0,
                           "crop": (x0, PANO_BAND[0], x1, PANO_BAND[1])})
        return frames
    return [{**base, "id": f"{tag}-{rec['image_id']}", "projection": rec["projection"], "heading": rec["heading"],
             "focal": rec["focal"], "aspect_w": rec["width"] / float(max(rec["width"], rec["height"])), "crop": None}]


def find_frames(lat: float, lon: float, radius_m: float, max_images: int,
                log: Optional[Callable[[str], None]] = None) -> tuple[list[dict], str]:
    """Frames around a point, plus a one-line note about what was (not) found."""
    records: list[dict] = []
    counts: list[str] = []
    errors: list[str] = []
    if config.MAPILLARY_TOKEN:
        try:
            found = _mapillary_records(lat, lon, radius_m)
            records += found
            counts.append(f"Mapillary {len(found)}")
        except net.FetchError as exc:
            errors.append(f"Mapillary: {exc}")
    if config.env("KARTAVIEW_ENABLED") == "1":
        # Off by default: KartaView still lists photos, but its image servers stopped answering.
        try:
            found = _kartaview_records(lat, lon, radius_m)
            records += found
            counts.append(f"KartaView {len(found)}")
        except net.FetchError as exc:
            errors.append(f"KartaView: {exc}")
    if not records:
        if errors and not counts:
            raise net.FetchError("; ".join(errors))
        if not config.MAPILLARY_TOKEN:
            return [], "No street-level imagery provider is configured (set MAPILLARY_TOKEN)."
        return [], f"No street-level photos within range of this point ({', '.join(counts) or 'no provider answered'})."
    chosen = select_images(records, lat, lon, radius_m, max_images)
    frames: list[dict] = []
    for rec in chosen:
        frames.extend(_frames(rec))
    note = f"Street-level photos in range: {', '.join(counts)}; {len(chosen)} selected for scanning."
    return frames, note
