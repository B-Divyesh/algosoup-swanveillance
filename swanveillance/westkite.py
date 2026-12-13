"""West Kite (optional, needs WESTKITE_API_KEY): county parcel records and business listings.

Two things OpenStreetMap is thin on in the US, and that a mailing list needs:

  places(lat, lon, r)       open businesses around a point with address, ZIP, phone and
                            website (Overture Maps, checked against chain store locators)
  parcel_at(lat, lon)       the county parcel under a point: situs address and land use (free)
  parcel_record(lat, lon)   the same plus the owner of record and their mailing address

Everything is cached on disk so a repeated sweep is not billed twice. Responses are
treated as data only.
"""
from __future__ import annotations

import re
from typing import Optional

from . import config, net

API = "https://api.westkite.com/v1"
PLACE_MIN_CONFIDENCE = 0.75
PARCEL_MAX_SNAP_M = 30.0  # a "nearest" parcel further away than this is a guess, so it is not used

_DIRECTIONALS = {"N", "S", "E", "W", "NE", "NW", "SE", "SW"}
_KEEP_UPPER = _DIRECTIONALS | {"LLC", "LP", "LLP", "PLLC", "PC", "NA", "USA", "II", "III", "IV", "PO"}
_UNIT_RE = re.compile(r"[,\s]+((?:ste|suite|unit|apt|bldg|building|fl|floor|#)\.?\s*[\w-]+.*)$", re.I)


def enabled() -> bool:
    return bool(config.WESTKITE_API_KEY)


def _get(path: str, params: dict, cache_key: str, ttl: float) -> Optional[dict]:
    hit = net.cache_get(cache_key, ttl)
    if hit is not None:
        return hit
    body = net.get_json(API + path, params=params, headers={"Authorization": f"Bearer {config.WESTKITE_API_KEY}"},
                        timeout=30)
    data = body.get("data") if isinstance(body, dict) else None
    if data is not None:
        net.cache_put(cache_key, data)
    return data


def smart_title(text: str) -> str:
    """County rolls shout: '1610 E CAMELBACK RD' -> '1610 E Camelback Rd'."""
    words = []
    for w in (text or "").split():
        if w.upper().strip(".,") in _KEEP_UPPER:
            words.append(w.upper())
        elif re.fullmatch(r"\d+(ST|ND|RD|TH)", w, re.I):
            words.append(w.lower())
        elif w.isupper() or w.islower():
            words.append(w.capitalize())
        else:
            words.append(w)
    return " ".join(words)


def split_street(line: str) -> tuple[str, str, str]:
    """'1615 E Camelback Rd Ste 101' -> ('1615', 'E Camelback Rd', 'Ste 101')."""
    line = " ".join((line or "").split())
    unit = ""
    m = _UNIT_RE.search(line)
    if m:
        unit = m.group(1).strip()
        line = line[: m.start()].strip(" ,")
    line = line.split(",")[0].strip()  # a full "street, city, ST ZIP" line: keep the street part
    m = re.match(r"^(\d+[A-Za-z]?(?:-\d+)?)\s+(.+)$", line)
    if not m:
        return "", line, unit
    return m.group(1), m.group(2), unit


# --------------------------------------------------------------------------- businesses

def places(lat: float, lon: float, radius_m: float) -> list[dict]:
    """Open businesses within radius_m, nearest first. About $0.001 per row."""
    data = _get(
        "/find/places",
        {"lat": f"{lat:.6f}", "lng": f"{lon:.6f}", "radius_m": int(radius_m), "limit": 100, "max_cost_usd": 0.15},
        f"westkite-places:{lat:.5f},{lon:.5f},{int(radius_m)}", 6 * 3600,
    ) or {}
    out = []
    for p in data.get("places", []):
        name = (p.get("name") or "").strip()
        if not name or p.get("operating_status") != "open":
            continue
        if (p.get("confidence") is not None) and p["confidence"] < PLACE_MIN_CONFIDENCE:
            continue
        store = p.get("store") or {}
        number, street, unit = split_street(p.get("address") or "")
        if not number and isinstance(store.get("address"), str):
            number, street, unit = split_street(store["address"])
        region = (p.get("region") or "").split("-")[-1]
        details = p.get("details") or {}
        hours = (details.get("opening_hours") or {}).get("value") or store.get("opening_hours") or ""
        out.append({
            "id": f"wk:{p.get('id', name)}",
            "name": name,
            "category": (p.get("category_label") or p.get("category") or "business").lower(),
            "brand": p.get("brand") or "",
            "lat": float(p["lat"]), "lon": float(p["lng"]),
            "address": {"number": number, "street": street, "unit": unit, "city": (p.get("locality") or "").title(),
                        "state": region, "postcode": p.get("postcode") or ""},
            "phone": store.get("phone") or next(iter(p.get("phones") or []), "") or "",
            "website": store.get("website") or next(iter(p.get("websites") or []), "") or "",
            "email": store.get("email") or next(iter(p.get("emails") or []), "") or "",
            "opening_hours": hours if isinstance(hours, str) else "",
            "confidence": p.get("confidence"),
        })
    return out


# --------------------------------------------------------------------------- parcels

def parcel_at(lat: float, lon: float) -> Optional[dict]:
    """The parcel whose outline contains the point (free). None if nothing is close enough."""
    data = _get("/search", {"lat": f"{lat:.6f}", "lng": f"{lon:.6f}"},
                f"westkite-parcel:{lat:.5f},{lon:.5f}", 30 * 86400) or {}
    results = data.get("results") or []
    if not results:
        return None
    r = results[0]
    if r.get("nearest") and float(r.get("distance_m") or 0) > PARCEL_MAX_SNAP_M:
        return None
    title, _, use = (r.get("title") or "").partition(" · ")
    street_line, _, city = title.partition(",")
    number, street, unit = split_street(smart_title(street_line))
    return {
        "property_id": r.get("id", ""),
        "number": number, "street": street, "unit": unit,
        "city": smart_title(city.strip()),
        "use": use.strip(),
        "units_on_parcel": len(results),
        "exact": not r.get("nearest"),
    }


def parcel_record(lat: float, lon: float) -> Optional[dict]:
    """Parcel under a point with the owner of record ($0.01, cached)."""
    found = parcel_at(lat, lon)
    if not found or not found["property_id"]:
        return found
    pid = found["property_id"].split(":")[-1]
    try:
        data = _get(f"/properties/{pid}", {"max_cost_usd": 0.02}, f"westkite-property:{pid}", 30 * 86400) or {}
    except net.FetchError:
        return found
    prop = data.get("property") or {}
    if not prop:
        return found
    number, street, unit = split_street(smart_title(prop.get("address") or ""))
    return {
        **found,
        "number": number or found["number"], "street": street or found["street"], "unit": unit or found["unit"],
        "city": smart_title(prop.get("city") or "") or found["city"],
        "state": prop.get("state") or "",
        "county": prop.get("county") or "",
        "apn": prop.get("apn") or "",
        "use": prop.get("property_type") or found["use"],
        "subtype": prop.get("subtype") or "",
        "year_built": prop.get("year_built"),
        "owner_name": smart_title(prop.get("owner_name") or ""),
        "owner_type": prop.get("owner_type") or "",
        "owner_mailing_address": smart_title_address(prop.get("owner_mailing_address") or ""),
        "absentee_owner": bool(prop.get("absentee_owner")),
        "url": f"https://app.westkite.com/properties/{pid}",
    }


def smart_title_address(text: str) -> str:
    """Title-case a full mailing address but keep the state code and PO BOX readable."""
    parts = [p.strip() for p in (text or "").split(",") if p.strip()]
    out = []
    for i, part in enumerate(parts):
        m = re.fullmatch(r"([A-Za-z]{2})\s+(\d{5}(?:-\d{4})?)", part)
        if m:
            out.append(f"{m.group(1).upper()} {m.group(2)}")
        else:
            out.append(re.sub(r"\bPo Box\b", "PO Box", smart_title(part)))
    return ", ".join(out)
