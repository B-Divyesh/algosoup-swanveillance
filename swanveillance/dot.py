"""Public-agency traffic cameras (state DOT / 511 systems).

These are cameras the agencies themselves publish: locations plus a live
snapshot. They matter to a crash case for a different reason than a shop's
camera: the request goes to the agency (public-records or preservation
request), and most of these systems say outright that they do not record. So
they are reported as their own list, never mixed into "premises with a visible
camera".

Only feeds that were checked to answer without a key are registered here.
Adding a state is one entry in SOURCES.
"""
from __future__ import annotations

import html
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

from . import net
from .geo import bearing_deg, compass, haversine_m

FEED_TTL = 6 * 3600.0  # camera inventories change slowly

GENERIC_NOTE = (
    "Public agency camera. Traffic cameras usually stream live and are not recorded; ask the agency at once "
    "whether anything was kept, and send a public-records or preservation request."
)

# (south, west, north, east)
BBox = tuple[float, float, float, float]


def _in_bbox(lat: float, lon: float, box: BBox) -> bool:
    return box[0] <= lat <= box[2] and box[1] <= lon <= box[3]


# --------------------------------------------------------------------------- 511 "map icons" platform

def _platform511_list(host: str) -> list[dict]:
    data = net.get_json(
        f"https://{host}/map/mapIcons/Cameras", headers={"User-Agent": net.BROWSER_UA}, timeout=40, ttl=FEED_TTL
    )
    cams = []
    for item in data.get("item2", []):
        loc = item.get("location") or []
        if len(loc) == 2 and item.get("itemId") is not None:
            cams.append({"id": str(item["itemId"]), "lat": float(loc[0]), "lon": float(loc[1])})
    return cams


_NAME_RE = re.compile(r'id="CameraTooltipDescriptionColumn"[^>]*>\s*<(?:b|strong)>\s*(.*?)\s*</(?:b|strong)>', re.S)
_TAG_RE = re.compile(r"<[^>]+>")


def _platform511_detail(host: str, cam_id: str) -> dict:
    """Camera name and the site's own statement about recording, if it makes one."""
    key = f"511-tooltip-v2:{host}:{cam_id}"
    hit = net.cache_get(key, 7 * 86400)
    if hit is not None:
        return hit
    detail = {"name": "", "note": ""}
    try:
        page = net.get_text(
            f"https://{host}/tooltip/Cameras/{cam_id}", params={"lang": "en"},
            headers={"User-Agent": net.BROWSER_UA}, timeout=15,
        )
        m = _NAME_RE.search(page)
        if m:
            detail["name"] = html.unescape(_TAG_RE.sub("", m.group(1))).strip()
        text = re.sub(r"\s+", " ", html.unescape(_TAG_RE.sub(" ", page)))
        # e.g. FL511: "Video and images are neither stored nor recorded."
        note = re.search(r"[A-Z][a-z]+(?: [a-z]+){0,6} (?:are|is) (?:not|neither|never)\b[^.]{0,60}\brecord\w*[^.]{0,30}\.", text)
        if note:
            detail["note"] = note.group(0).strip()
        net.cache_put(key, detail)
    except net.FetchError:
        pass
    return detail


def _platform511(host: str, agency: str) -> Callable[[float, float, float], list[dict]]:
    def nearby(lat: float, lon: float, radius_m: float) -> list[dict]:
        out = []
        for cam in _platform511_list(host):
            d = haversine_m(lat, lon, cam["lat"], cam["lon"])
            if d > radius_m:
                continue
            detail = _platform511_detail(host, cam["id"])
            out.append({
                "id": f"{host}:{cam['id']}",
                "agency": agency,
                "name": detail["name"] or f"Camera {cam['id']}",
                "lat": cam["lat"], "lon": cam["lon"],
                "image_url": f"https://{host}/map/Cctv/{cam['id']}",
                "stream_url": "",
                "history_urls": [],
                "page_url": f"https://{host}/",
                "facing": "",
                "agency_note": detail["note"],
            })
        return out

    return nearby


# --------------------------------------------------------------------------- Caltrans

def _caltrans_district(district: int) -> list[dict]:
    url = f"https://cwwp2.dot.ca.gov/data/d{district}/cctv/cctvStatusD{district:02d}.json"
    key = f"caltrans-slim:{district}"
    hit = net.cache_get(key, FEED_TTL)
    if hit is not None:
        return hit
    data = net.get_json(url, timeout=60)
    cams = []
    for row in data.get("data", []):
        c = row.get("cctv") or {}
        loc = c.get("location") or {}
        try:
            lat, lon = float(loc["latitude"]), float(loc["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        img = c.get("imageData") or {}
        static = img.get("static") or {}
        history = [
            v for k, v in sorted(static.items(), key=lambda kv: int(re.sub(r"\D", "", kv[0]) or 0))
            if re.match(r"referenceImage\d+Updates?AgoURL", k) and v
        ]
        cams.append({
            "id": f"caltrans:d{district}:{c.get('index', '')}",
            "name": loc.get("locationName", "") or "Caltrans CCTV",
            "place": loc.get("nearbyPlace", ""),
            "route": loc.get("route", ""),
            "facing": loc.get("direction", ""),
            "lat": lat, "lon": lon,
            "in_service": str(c.get("inService", "true")).lower() == "true",
            "image_url": static.get("currentImageURL", ""),
            "stream_url": img.get("streamingVideoURL", ""),
            "history_urls": history,
            "history_step_min": static.get("referenceImageUpdateFrequency", ""),
        })
    net.cache_put(key, cams)
    return cams


def _caltrans(lat: float, lon: float, radius_m: float) -> list[dict]:
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(_safe_district, range(1, 13)))
    out = []
    for cams in results:
        for cam in cams:
            if not cam["in_service"] or haversine_m(lat, lon, cam["lat"], cam["lon"]) > radius_m:
                continue
            step = cam.get("history_step_min") or "15"
            note = ""
            if cam["history_urls"]:
                note = (f"Caltrans publishes the current image plus {len(cam['history_urls'])} earlier snapshots "
                        f"(one about every {step} min). Save them now: they roll off as new ones arrive.")
            out.append({
                "id": cam["id"],
                "agency": "Caltrans (California DOT)",
                "name": cam["name"] + (f" ({cam['place']})" if cam.get("place") else ""),
                "lat": cam["lat"], "lon": cam["lon"],
                "image_url": cam["image_url"],
                "stream_url": cam["stream_url"],
                "history_urls": cam["history_urls"],
                "page_url": "https://cwwp2.dot.ca.gov/vm/iframemap.htm",
                "facing": cam.get("facing", ""),
                "agency_note": note,
            })
    return out


def _safe_district(district: int) -> list[dict]:
    try:
        return _caltrans_district(district)
    except net.FetchError:
        return []


# --------------------------------------------------------------------------- City of Austin (open data portal)

AUSTIN_NOTE = ("City of Austin traffic camera. The city publishes a live snapshot only; ask Austin Transportation "
               "at once whether any recording exists and send a public-records request.")


def _austin(lat: float, lon: float, radius_m: float) -> list[dict]:
    rows = net.get_json(
        "https://data.austintexas.gov/resource/b4k4-adkb.json", params={"$limit": 5000}, timeout=40, ttl=FEED_TTL
    )
    out = []
    for row in rows:
        coords = (row.get("location") or {}).get("coordinates") or []
        if len(coords) != 2 or row.get("camera_status") != "TURNED_ON":
            continue
        clon, clat = float(coords[0]), float(coords[1])
        if haversine_m(lat, lon, clat, clon) > radius_m:
            continue
        out.append({
            "id": f"austin:{row.get('camera_id', '')}",
            "agency": "City of Austin (Austin Transportation)",
            "name": " ".join((row.get("location_name") or "Traffic camera").split()),
            "lat": clat, "lon": clon,
            "image_url": row.get("screenshot_address", ""),
            "stream_url": "",
            "history_urls": [],
            "page_url": "https://data.austintexas.gov/Transportation-and-Mobility/Traffic-Cameras/b4k4-adkb",
            "facing": "",
            "agency_note": AUSTIN_NOTE,
        })
    return out


# --------------------------------------------------------------------------- registry

SOURCES: list[dict] = [
    {"key": "caltrans", "states": ["CA"], "agency": "Caltrans (California DOT)", "bbox": (32.4, -124.6, 42.1, -114.0),
     "nearby": _caltrans},
    {"key": "austin", "states": ["TX"], "area": "Austin TX", "agency": "City of Austin (Austin Transportation)",
     "bbox": (30.05, -98.05, 30.65, -97.45), "nearby": _austin},
    {"key": "fl511", "states": ["FL"], "agency": "Florida DOT (FL511)", "bbox": (24.3, -87.7, 31.1, -79.8),
     "nearby": _platform511("fl511.com", "Florida DOT (FL511)")},
    {"key": "511ga", "states": ["GA"], "agency": "Georgia DOT (511GA)", "bbox": (30.3, -85.7, 35.1, -80.7),
     "nearby": _platform511("511ga.org", "Georgia DOT (511GA)")},
    {"key": "511la", "states": ["LA"], "agency": "Louisiana DOTD (511LA)", "bbox": (28.8, -94.1, 33.1, -88.7),
     "nearby": _platform511("511la.org", "Louisiana DOTD (511LA)")},
    {"key": "az511", "states": ["AZ"], "agency": "Arizona DOT (AZ511)", "bbox": (31.3, -114.9, 37.1, -109.0),
     "nearby": _platform511("www.az511.com", "Arizona DOT (AZ511)")},
    {"key": "511pa", "states": ["PA"], "agency": "PennDOT (511PA)", "bbox": (39.6, -80.6, 42.4, -74.6),
     "nearby": _platform511("www.511pa.com", "PennDOT (511PA)")},
    {"key": "nvroads", "states": ["NV"], "agency": "Nevada DOT (NVRoads)", "bbox": (35.0, -120.1, 42.1, -114.0),
     "nearby": _platform511("www.nvroads.com", "Nevada DOT (NVRoads)")},
    {"key": "ctroads", "states": ["CT"], "agency": "Connecticut DOT (CTRoads)", "bbox": (40.9, -73.8, 42.1, -71.7),
     "nearby": _platform511("ctroads.org", "Connecticut DOT (CTRoads)")},
    {"key": "id511", "states": ["ID"], "agency": "Idaho Transportation Department (Idaho 511)",
     "bbox": (41.9, -117.3, 49.1, -111.0),
     "nearby": _platform511("511.idaho.gov", "Idaho Transportation Department (Idaho 511)")},
    {"key": "ne511", "states": ["ME", "NH", "VT"], "agency": "New England 511 (ME / NH / VT)",
     "bbox": (42.6, -73.5, 47.5, -66.8),
     "nearby": _platform511("newengland511.org", "New England 511 (ME / NH / VT)")},
    {"key": "ak511", "states": ["AK"], "agency": "Alaska DOT&PF (511 Alaska)", "bbox": (51.0, -180.0, 71.6, -129.9),
     "nearby": _platform511("511.alaska.gov", "Alaska DOT&PF (511 Alaska)")},
]

# What is covered, for display: whole states, plus cities that publish their own feed.
COVERED_STATES = sorted({s for src in SOURCES if not src.get("area") for s in src["states"]}) + sorted(
    src["area"] for src in SOURCES if src.get("area"))


def nearby(lat: float, lon: float, radius_m: float = 800.0, log: Optional[Callable[[str], None]] = None,
           state: str = "") -> dict:
    """Public-agency cameras within radius_m of a point.

    When the two-letter state is known only that state's agencies are asked;
    otherwise every agency whose bounding box contains the point.
    Returns {"cameras": [...], "checked": [agency, ...], "failed": [agency, ...]}.
    """
    sources = [s for s in SOURCES if _in_bbox(lat, lon, s["bbox"])]
    if state:
        sources = [s for s in sources if state.upper() in s["states"]]
    cameras: list[dict] = []
    checked: list[str] = []
    failed: list[str] = []

    def run(src: dict) -> tuple[dict, Optional[list[dict]], str]:
        try:
            return src, src["nearby"](lat, lon, radius_m), ""
        except net.FetchError as exc:
            return src, None, str(exc)

    if sources:
        with ThreadPoolExecutor(max_workers=len(sources)) as pool:
            for src, cams, err in pool.map(run, sources):
                if cams is None:
                    failed.append(src["agency"])
                    if log:
                        log(f"{src['agency']}: feed unavailable ({err})")
                    continue
                checked.append(src["agency"])
                cameras.extend(cams)

    for cam in cameras:
        d = haversine_m(lat, lon, cam["lat"], cam["lon"])
        cam["distance_m"] = round(d, 1)
        to_site = bearing_deg(cam["lat"], cam["lon"], lat, lon)
        cam["bearing_to_site"] = round(to_site, 1)
        cam["site_direction"] = compass(to_site)
        cam["note"] = cam.pop("agency_note", "") or GENERIC_NOTE
        cam["likelihood"] = "likely in view" if d <= 250 else ("possibly in view" if d <= 600 else "long shot")
    cameras.sort(key=lambda c: c["distance_m"])
    return {"cameras": cameras, "checked": checked, "failed": failed}


def prewarm() -> None:
    """Fetch every camera inventory once so the first sweep in a state is quick."""
    def warm(src: dict) -> None:
        try:
            src["nearby"](0.0, 0.0, 1.0)  # distance filter rejects everything; the feed gets cached
        except net.FetchError:
            pass

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(warm, SOURCES))
