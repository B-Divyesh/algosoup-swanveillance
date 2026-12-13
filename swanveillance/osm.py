"""OpenStreetMap layer: buildings, businesses, mapped cameras and address points.

One fetch per sweep returns everything mapped around the crash site. The OSM
API is the primary source (fast and dependable); Overpass mirrors are the
fallback. Both are normalised to the same element shape:

  node      {"type": "node", "id", "tags", "lat", "lon"}
  way       {"type": "way", "id", "tags", "geometry": [[lat, lon], ...]}
  relation  {"type": "relation", "id", "tags", "outers": [[[lat, lon], ...], ...]}
"""
from __future__ import annotations

import re
from typing import Any, Optional

from . import net
from .geo import (LocalFrame, bbox_around, dist_point_polygon, haversine_m, point_in_polygon,
                  polygon_centroid)

OSM_API = "https://api.openstreetmap.org/api/0.6/map.json"
OVERPASS_MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]

BUSINESS_KEYS = ("shop", "amenity", "office", "craft", "healthcare", "tourism", "leisure")

# Tagged things that have a name but are not a premises anyone could write to.
NOT_A_BUSINESS = {
    "amenity": {
        "parking", "parking_space", "parking_entrance", "bicycle_parking", "motorcycle_parking", "bench",
        "waste_basket", "waste_disposal", "drinking_water", "toilets", "shelter", "fountain", "post_box",
        "telephone", "vending_machine", "charging_station", "bicycle_rental", "bicycle_repair_station",
        "recycling", "clock", "taxi", "bus_station", "ferry_terminal", "loading_dock", "public_bookcase",
        "bbq", "grit_bin", "give_box", "compressed_air", "water_point", "atm", "parcel_locker", "letter_box",
    },
    "leisure": {
        "park", "pitch", "playground", "garden", "swimming_pool", "track", "dog_park", "picnic_table",
        "nature_reserve", "common", "slipway", "outdoor_seating",
    },
    "tourism": {"information", "artwork", "viewpoint", "attraction", "picnic_site"},
    "shop": {"vacant", "no"},
    "office": {"no"},
}

PUBLIC_OPERATOR = re.compile(
    r"\b(dot|department of transportation|caltrans|city of|county|police|sheriff|state|municipal|"
    r"transit|metro|highway|public works|authority)\b",
    re.I,
)

CARDINALS = {
    "N": 0, "NNE": 22.5, "NE": 45, "ENE": 67.5, "E": 90, "ESE": 112.5, "SE": 135, "SSE": 157.5,
    "S": 180, "SSW": 202.5, "SW": 225, "WSW": 247.5, "W": 270, "WNW": 292.5, "NW": 315, "NNW": 337.5,
}


# --------------------------------------------------------------------------- fetch

def _normalise_api(elements: list[dict]) -> list[dict]:
    nodes = {e["id"]: (e["lat"], e["lon"]) for e in elements if e.get("type") == "node" and "lat" in e}
    ways: dict[int, list[list[float]]] = {}
    out: list[dict] = []
    for e in elements:
        if e.get("type") == "node":
            if e.get("tags") and "lat" in e:
                out.append({"type": "node", "id": e["id"], "tags": e["tags"], "lat": e["lat"], "lon": e["lon"]})
        elif e.get("type") == "way":
            geom = [list(nodes[n]) for n in e.get("nodes", []) if n in nodes]
            ways[e["id"]] = geom
            if e.get("tags") and len(geom) >= 2:
                out.append({"type": "way", "id": e["id"], "tags": e["tags"], "geometry": geom})
    for e in elements:
        if e.get("type") == "relation" and e.get("tags"):
            outers = [
                ways[m["ref"]]
                for m in e.get("members", [])
                if m.get("type") == "way" and m.get("role") in ("outer", "") and len(ways.get(m.get("ref"), [])) >= 3
            ]
            if outers:
                out.append({"type": "relation", "id": e["id"], "tags": e["tags"], "outers": outers})
    return out


def _normalise_overpass(elements: list[dict]) -> list[dict]:
    out: list[dict] = []
    for e in elements:
        tags = e.get("tags") or {}
        if not tags:
            continue
        if e.get("type") == "node" and "lat" in e:
            out.append({"type": "node", "id": e["id"], "tags": tags, "lat": e["lat"], "lon": e["lon"]})
        elif e.get("type") == "way" and e.get("geometry"):
            geom = [[p["lat"], p["lon"]] for p in e["geometry"] if p]
            if len(geom) >= 2:
                out.append({"type": "way", "id": e["id"], "tags": tags, "geometry": geom})
        elif e.get("type") == "relation":
            outers = []
            for m in e.get("members", []):
                if m.get("type") == "way" and m.get("role") in ("outer", "") and m.get("geometry"):
                    ring = [[p["lat"], p["lon"]] for p in m["geometry"] if p]
                    if len(ring) >= 3:
                        outers.append(ring)
            if outers:
                out.append({"type": "relation", "id": e["id"], "tags": tags, "outers": outers})
    return out


def _overpass_query(lat: float, lon: float, radius_m: float) -> str:
    a = f"(around:{int(radius_m)},{lat:.6f},{lon:.6f})"
    return (
        "[out:json][timeout:25];("
        f'nwr{a}["name"];nwr{a}["man_made"="surveillance"];nwr{a}["building"];node{a}["addr:housenumber"];'
        ");out body geom qt;"
    )


def fetch_area(lat: float, lon: float, radius_m: float) -> tuple[list[dict], str]:
    """All tagged OSM elements around a point. Returns (elements, source label)."""
    key = f"osm-area:{lat:.5f},{lon:.5f},{int(radius_m)}"
    hit = net.cache_get(key, 3600)
    if hit:
        return hit["elements"], hit["source"] + " (cached)"

    errors: list[str] = []
    elements: Optional[list[dict]] = None
    source = ""
    w, s, e, n = bbox_around(lat, lon, radius_m)
    try:
        raw = net.get_json(OSM_API, params={"bbox": f"{w:.6f},{s:.6f},{e:.6f},{n:.6f}"}, timeout=25)
        elements = _normalise_api(raw.get("elements", []))
        source = "OpenStreetMap API"
    except net.FetchError as exc:
        errors.append(str(exc))

    if elements is None:
        query = _overpass_query(lat, lon, radius_m * 1.42)  # circle that covers the same box
        for mirror in OVERPASS_MIRRORS:
            try:
                raw = net.request("POST", mirror, data={"data": query}, timeout=30).json()
                elements = _normalise_overpass(raw.get("elements", []))
                source = "Overpass API"
                break
            except (net.FetchError, ValueError) as exc:
                errors.append(str(exc))

    if elements is None:
        raise net.FetchError("OpenStreetMap is unreachable (" + "; ".join(errors) + ")")
    net.cache_put(key, {"elements": elements, "source": source})
    return elements, source


# --------------------------------------------------------------------------- addresses

def address_from_tags(tags: dict) -> dict:
    return {
        "number": (tags.get("addr:housenumber") or "").strip(),
        "street": (tags.get("addr:street") or "").strip(),
        "unit": (tags.get("addr:unit") or tags.get("addr:suite") or "").strip(),
        "city": (tags.get("addr:city") or "").strip(),
        "state": (tags.get("addr:state") or "").strip(),
        "postcode": (tags.get("addr:postcode") or "").strip(),
    }


def address_complete(addr: dict) -> bool:
    """Complete enough to mail: number, street, city, state and ZIP."""
    return all(addr.get(k) for k in ("number", "street", "city", "state", "postcode"))


def format_address(addr: dict) -> str:
    line1 = " ".join(p for p in (addr.get("number"), addr.get("street")) if p)
    if addr.get("unit"):
        unit = addr["unit"]
        line1 += f", {unit}" if re.match(r"(?i)^(unit|suite|ste|apt|#)", unit) else f", Unit {unit}"
    line2 = " ".join(p for p in (addr.get("state"), addr.get("postcode")) if p)
    return ", ".join(p for p in (line1, addr.get("city"), line2) if p)


def merge_address(primary: dict, fallback: dict) -> dict:
    """Fill the blanks of `primary` from `fallback` without overwriting anything."""
    merged = dict(primary)
    # Number and street must come from the same source or the address is fiction.
    if not (primary.get("number") and primary.get("street")) and fallback.get("number") and fallback.get("street"):
        merged["number"], merged["street"] = fallback["number"], fallback["street"]
    for k in ("city", "state", "postcode"):
        if not merged.get(k) and fallback.get(k):
            merged[k] = fallback[k]
    return merged


# --------------------------------------------------------------------------- parse

def _direction(tags: dict) -> Optional[float]:
    raw = (tags.get("camera:direction") or tags.get("direction") or "").strip()
    if not raw:
        return None
    first = raw.split(";")[0].strip()
    try:
        return float(first) % 360.0
    except ValueError:
        return CARDINALS.get(first.upper())


DEFAULT_HEIGHT = {"house": 6.0, "detached": 6.0, "residential": 7.0, "garage": 3.0, "garages": 3.0, "shed": 2.5,
                  "roof": 4.0, "retail": 6.0, "commercial": 10.0, "office": 16.0, "apartments": 13.0, "hotel": 20.0,
                  "industrial": 8.0, "warehouse": 8.0}


def _height(tags: dict) -> float:
    """Building height in metres for the 3D view: tagged height, else storeys, else a guess by type."""
    try:
        return max(2.0, min(400.0, float(str(tags.get("height", "")).split()[0])))
    except (ValueError, IndexError):
        pass
    try:
        return max(2.5, min(400.0, float(tags.get("building:levels", "")) * 3.3))
    except ValueError:
        return DEFAULT_HEIGHT.get(tags.get("building", ""), 7.0)


def _clean_url(url: str) -> str:
    url = (url or "").strip()
    if url and not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    return url


class Area:
    """Everything OSM knows around the crash site, in a form the pipeline can use."""

    def __init__(self, lat: float, lon: float, elements: list[dict], source: str):
        self.lat, self.lon = lat, lon
        self.source = source
        self.frame = LocalFrame(lat, lon)
        self.buildings: list[dict] = []
        self.businesses: list[dict] = []
        self.cameras: list[dict] = []
        self.address_points: list[dict] = []
        self._parse(elements)

    # -- helpers
    def _rings(self, el: dict) -> list[list[list[float]]]:
        if el["type"] == "way":
            return [el["geometry"]]
        if el["type"] == "relation":
            return el["outers"]
        return []

    def building_at(self, lat: float, lon: float, tolerance_m: float = 0.0) -> Optional[dict]:
        """Building containing the point, or the nearest one within tolerance."""
        x, y = self.frame.to_xy(lat, lon)
        best, best_d = None, tolerance_m
        for b in self.buildings:
            if point_in_polygon(x, y, b["xy"]):
                return b
            if tolerance_m > 0:
                d = dist_point_polygon(x, y, b["xy"])
                if d <= best_d:
                    best, best_d = b, d
        return best

    def nearest_address_point(self, lat: float, lon: float, max_m: float) -> Optional[dict]:
        best, best_d = None, max_m
        for p in self.address_points:
            d = haversine_m(lat, lon, p["lat"], p["lon"])
            if d <= best_d:
                best, best_d = p, d
        return best

    # -- parsing
    def _parse(self, elements: list[dict]) -> None:
        f = self.frame
        for el in elements:
            tags = el.get("tags") or {}
            if tags.get("building") and tags["building"] != "no" and el["type"] in ("way", "relation"):
                for k, ring in enumerate(self._rings(el)):
                    if len(ring) < 4:
                        continue
                    xy = f.ring(ring)
                    cx, cy = polygon_centroid(xy)
                    clat, clon = f.to_latlon(cx, cy)
                    bid = f"{el['type']}/{el['id']}" + (f"#{k}" if k else "")
                    self.buildings.append({
                        "id": bid, "ring": ring, "xy": xy, "tags": tags, "name": tags.get("name", ""),
                        "kind": tags.get("building", "yes"),
                        "height_m": _height(tags),
                        "address": address_from_tags(tags), "centroid": [clat, clon],
                        "distance_m": round(dist_point_polygon(0.0, 0.0, xy), 1),
                    })
        for el in elements:
            tags = el.get("tags") or {}
            if tags.get("addr:housenumber") and tags.get("addr:street"):
                if el["type"] == "node":
                    lat, lon = el["lat"], el["lon"]
                else:
                    rings = self._rings(el)
                    if not rings:
                        continue
                    lat, lon = f.to_latlon(*polygon_centroid(f.ring(rings[0])))
                self.address_points.append({"lat": lat, "lon": lon, "address": address_from_tags(tags)})

        seen: dict[str, dict] = {}
        for el in elements:
            tags = el.get("tags") or {}
            if tags.get("man_made") == "surveillance" or tags.get("highway") == "speed_camera":
                cam = self._camera(el, tags)
                if cam:
                    self.cameras.append(cam)
                continue
            biz = self._business(el, tags)
            if not biz:
                continue
            key = re.sub(r"[^a-z0-9]", "", biz["name"].lower())
            prev = seen.get(key)
            if prev and haversine_m(prev["lat"], prev["lon"], biz["lat"], biz["lon"]) < 30:
                if biz["_richness"] > prev["_richness"]:
                    self.businesses[self.businesses.index(prev)] = biz
                    seen[key] = biz
                continue
            seen[key] = biz
            self.businesses.append(biz)
        for b in self.businesses:
            b.pop("_richness", None)
        self.businesses.sort(key=lambda b: b["distance_m"])
        self.cameras.sort(key=lambda c: c["distance_m"])

    def _position(self, el: dict) -> Optional[tuple[float, float, float]]:
        """(lat, lon, distance from the crash to the nearest part of the feature)."""
        if el["type"] == "node":
            return el["lat"], el["lon"], haversine_m(self.lat, self.lon, el["lat"], el["lon"])
        rings = self._rings(el)
        if not rings:
            return None
        xy = self.frame.ring(rings[0])
        lat, lon = self.frame.to_latlon(*polygon_centroid(xy))
        return lat, lon, min(dist_point_polygon(0.0, 0.0, self.frame.ring(r)) for r in rings)

    def _business(self, el: dict, tags: dict) -> Optional[dict]:
        name = (tags.get("name") or "").strip()
        if not name:
            return None
        category = ""
        for key in BUSINESS_KEYS:
            value = tags.get(key)
            if value and value not in NOT_A_BUSINESS.get(key, ()):
                category = value.replace("_", " ")
                break
        if not category:
            return None
        pos = self._position(el)
        if not pos:
            return None
        lat, lon, dist = pos
        addr = address_from_tags(tags)
        source = "OpenStreetMap tags" if addr["number"] and addr["street"] else ""
        building = None
        if el["type"] == "node":
            building = self.building_at(lat, lon, tolerance_m=3.0)
        else:
            building = next((b for b in self.buildings if b["id"].split("#")[0] == f"{el['type']}/{el['id']}"), None)
        if building and not (addr["number"] and addr["street"]):
            baddr = building["address"]
            if baddr["number"] and baddr["street"]:
                addr = merge_address(addr, baddr)
                source = "OpenStreetMap building tags"
        if not (addr["number"] and addr["street"]):
            near = self.nearest_address_point(lat, lon, 12.0)
            if near:
                addr = merge_address(addr, near["address"])
                source = "nearest OpenStreetMap address point"
        phone = tags.get("phone") or tags.get("contact:phone") or ""
        website = _clean_url(tags.get("website") or tags.get("contact:website") or tags.get("url") or "")
        email = tags.get("email") or tags.get("contact:email") or ""
        return {
            "id": f"{el['type']}/{el['id']}",
            "name": name,
            "category": category,
            "brand": tags.get("brand", ""),
            "lat": lat, "lon": lon,
            "distance_m": round(dist, 1),
            "address": addr,
            "address_text": format_address(addr),
            "address_complete": address_complete(addr),
            "address_source": source,
            "phone": phone.strip(), "website": website, "email": email.strip(),
            "contact_source": "OpenStreetMap" if (phone or website or email) else "",
            "opening_hours": tags.get("opening_hours", ""),
            "building_id": building["id"] if building else "",
            "osm_url": f"https://www.openstreetmap.org/{el['type']}/{el['id']}",
            "source": "OpenStreetMap",
            "_richness": len(tags),
        }

    def _camera(self, el: dict, tags: dict) -> Optional[dict]:
        pos = self._position(el)
        if not pos:
            return None
        lat, lon, dist = pos
        stype = (tags.get("surveillance:type") or ("speed camera" if tags.get("highway") == "speed_camera" else "camera"))
        zone = tags.get("surveillance:zone", "")
        operator = tags.get("operator", "")
        scope = tags.get("surveillance", "")
        public = zone == "traffic" or stype.upper() == "ALPR" or bool(operator and PUBLIC_OPERATOR.search(operator))
        building = self.building_at(lat, lon, tolerance_m=6.0)
        return {
            "id": f"{el['type']}/{el['id']}",
            "lat": lat, "lon": lon,
            "distance_m": round(dist, 1),
            "kind": stype,
            "scope": scope,
            "zone": zone,
            "camera_type": tags.get("camera:type", ""),
            "mount": tags.get("camera:mount", ""),
            "direction": _direction(tags),
            "operator": operator,
            "description": tags.get("description", "") or tags.get("name", ""),
            "public_agency": public,
            "building_id": building["id"] if building else "",
            "osm_url": f"https://www.openstreetmap.org/{el['type']}/{el['id']}",
        }


def load_area(lat: float, lon: float, radius_m: float) -> Area:
    elements, source = fetch_area(lat, lon, radius_m)
    return Area(lat, lon, elements, source)


def public_building(b: dict) -> dict:
    """Building record without the internal projected ring."""
    return {k: v for k, v in b.items() if k not in ("xy", "tags")}
