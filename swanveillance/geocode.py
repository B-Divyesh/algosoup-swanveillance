"""Reverse geocoding: turn a point on a building into a mailable US address.

Google Geocoding is used when a key is configured (best rooftop accuracy).
Otherwise Nominatim, held to its one-request-per-second usage policy and cached.
"""
from __future__ import annotations

import threading
import time
from typing import Optional

from . import config, net

NOMINATIM = "https://nominatim.openstreetmap.org/reverse"
GOOGLE = "https://maps.googleapis.com/maps/api/geocode/json"

_nominatim_lock = threading.Lock()
_last_nominatim = [0.0]

EMPTY = {"number": "", "street": "", "unit": "", "city": "", "state": "", "postcode": ""}


def _nominatim(lat: float, lon: float) -> Optional[dict]:
    key = f"nominatim:{lat:.5f},{lon:.5f}"
    hit = net.cache_get(key, 30 * 86400)
    if hit is None:
        with _nominatim_lock:
            hit = net.cache_get(key, 30 * 86400)
            if hit is None:
                wait = 1.1 - (time.time() - _last_nominatim[0])
                if wait > 0:
                    time.sleep(wait)
                try:
                    hit = net.get_json(
                        NOMINATIM,
                        params={"format": "jsonv2", "lat": f"{lat:.6f}", "lon": f"{lon:.6f}", "zoom": 18,
                                "addressdetails": 1},
                        timeout=15,
                    )
                finally:
                    _last_nominatim[0] = time.time()
                net.cache_put(key, hit)
    a = (hit or {}).get("address") or {}
    if not a:
        return None
    iso = a.get("ISO3166-2-lvl4", "")
    state = iso.split("-", 1)[1] if iso.startswith("US-") else a.get("state", "")
    city = next((a[k] for k in ("city", "town", "village", "hamlet", "municipality", "suburb", "county") if a.get(k)), "")
    return {
        "number": a.get("house_number", ""),
        "street": a.get("road", ""),
        "unit": "",
        "city": city,
        "state": state,
        "postcode": (a.get("postcode") or "").split("-")[0].split(":")[0],
        "country": a.get("country_code", ""),
        "display": hit.get("display_name", ""),
        "source": "Nominatim (OpenStreetMap)",
    }


def _google(lat: float, lon: float) -> Optional[dict]:
    key = f"google-geocode:{lat:.6f},{lon:.6f}"
    hit = net.cache_get(key, 30 * 86400)
    if hit is None:
        params = {"latlng": f"{lat:.7f},{lon:.7f}", "key": config.GOOGLE_MAPS_KEY,
                  "result_type": "street_address|premise|subpremise"}
        hit = net.get_json(GOOGLE, params=params, timeout=15)
        if hit.get("status") == "ZERO_RESULTS":
            params.pop("result_type")
            hit = net.get_json(GOOGLE, params=params, timeout=15)
        if hit.get("status") not in ("OK", "ZERO_RESULTS"):
            raise net.FetchError(f"Google Geocoding: {hit.get('status')} {hit.get('error_message', '')}".strip())
        net.cache_put(key, hit)
    for result in hit.get("results", []):
        comp = {}
        for c in result.get("address_components", []):
            for t in c.get("types", []):
                comp.setdefault(t, c)
        if "street_number" not in comp or "route" not in comp:
            continue
        city = next((comp[t]["long_name"] for t in ("locality", "sublocality", "postal_town", "neighborhood",
                                                    "administrative_area_level_3") if t in comp), "")
        return {
            "number": comp["street_number"]["long_name"],
            "street": comp["route"]["long_name"],
            "unit": comp.get("subpremise", {}).get("long_name", ""),
            "city": city,
            "state": comp.get("administrative_area_level_1", {}).get("short_name", ""),
            "postcode": comp.get("postal_code", {}).get("long_name", ""),
            "country": comp.get("country", {}).get("short_name", "").lower(),
            "display": result.get("formatted_address", ""),
            "source": "Google Geocoding",
        }
    return None


def reverse(lat: float, lon: float) -> Optional[dict]:
    """Best available street address at a point, or None."""
    if config.GOOGLE_MAPS_KEY:
        try:
            found = _google(lat, lon)
            if found:
                return found
        except net.FetchError:
            pass
    try:
        return _nominatim(lat, lon)
    except net.FetchError:
        return None
