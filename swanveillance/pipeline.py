"""The sweep: one crash coordinate in, three lists out.

  List 1  businesses within the radius, with contact details
  List 2  premises with a camera that is visible in a street-level photo,
          each with a mailable address and an evidence image
  List 3  public-agency traffic cameras (a records request, not a letter)

Three independent strands run in parallel and publish as they go, so the map
fills in while the slower work (address lookups, vision) is still running.
"""
from __future__ import annotations

import json
import re
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional

from . import config, dot, geocode, imagery, net, osm, vision, westkite
from .geo import angle_diff, bearing_deg, compass, destination, haversine_m, point_in_polygon, ray_hit_polygon

PUBLIC_RADIUS_M = 800.0       # traffic cameras sit on tall poles and see a long way
MAX_CAMERA_RANGE_M = 90.0     # how far from the photographer a spotted camera can plausibly be
RAY_OFFSETS = (0.0, -4.0, 4.0, -8.0, 8.0, -12.0, 12.0)  # compass headings in photo metadata are not exact
RESIDENTIAL = {"house", "detached", "residential", "apartments", "semidetached_house", "terrace", "bungalow",
               "dormitory", "cabin", "static_caravan", "garage", "garages"}

JOBS: dict[str, "Job"] = {}
_jobs_lock = threading.Lock()


class Job:
    def __init__(self, lat: float, lon: float, radius_m: float, max_images: int):
        self.id = time.strftime("%Y%m%d-%H%M%S") + f"_{lat:.5f}_{lon:.5f}_{uuid.uuid4().hex[:4]}"
        self.lat, self.lon = lat, lon
        self.radius_m = radius_m
        self.max_images = max_images
        self.dir = config.CASES_DIR / self.id
        self.lock = threading.RLock()
        self.version = 0
        self.status = "running"
        self.started = time.time()
        self.events: list[dict] = []
        self.area: Optional[osm.Area] = None
        self.area_ready = threading.Event()
        self._addr_cache: dict[str, dict] = {}
        self._evidence_n = 0
        self._frame_ix: dict[str, dict] = {}
        self.finished = 0.0
        self.result: dict = {
            "site": {"lat": lat, "lon": lon, "radius_m": radius_m, "label": "", "city": "", "state": "", "postcode": ""},
            "businesses": [], "buildings": [], "osm_cameras": [], "public_cameras": [], "premises": [],
            "street_cameras": [], "frames": [],
            "stages": {"map": "running", "addresses": "pending", "public": "running", "imagery": "running",
                       "vision": "pending"},
            "progress": {"frames_total": 0, "frames_done": 0},
            "public_coverage": {"checked": [], "failed": [], "covered_states": dot.COVERED_STATES},
            "notes": [],
            "providers": config.providers(),
            "elapsed_s": 0.0,
        }

    # -- state
    def log(self, stage: str, message: str, level: str = "info") -> None:
        with self.lock:
            self.events.append({"t": round(time.time() - self.started, 1), "stage": stage, "message": message,
                                "level": level})
            self.version += 1

    def set(self, **fields) -> None:
        with self.lock:
            self.result.update(fields)
            self.version += 1

    def stage(self, name: str, state: str) -> None:
        with self.lock:
            self.result["stages"][name] = state
            self.version += 1

    def note(self, text: str) -> None:
        with self.lock:
            if text not in self.result["notes"]:
                self.result["notes"].append(text)
            self.version += 1

    def frame_state(self, frame_id: str, state: str) -> None:
        """pending -> scanning -> clear | hit | error, shown live in the console."""
        with self.lock:
            entry = self._frame_ix.get(frame_id)
            if entry is not None:
                entry["state"] = state
                self.version += 1

    def snapshot(self) -> str:
        with self.lock:
            self.result["elapsed_s"] = round((self.finished if self.status != "running" else time.time()) - self.started, 1)
            return json.dumps({"id": self.id, "status": self.status, "version": self.version,
                               "events": self.events, "result": self.result})


# --------------------------------------------------------------------------- strand 1: the map

def _site_context(job: Job) -> None:
    ctx = geocode.reverse(job.lat, job.lon)
    if not ctx:
        return
    street = " ".join(p for p in (ctx.get("number"), ctx.get("street")) if p)
    label = ", ".join(p for p in (street, ctx.get("city"), ctx.get("state")) if p)
    with job.lock:
        job.result["site"].update({"label": label, "city": ctx.get("city", ""), "state": ctx.get("state", ""),
                                   "postcode": ctx.get("postcode", ""), "country": ctx.get("country", "")})
        job.version += 1
    if ctx.get("country") and ctx["country"] != "us":
        job.note("This point is outside the United States. The tool is built for US addresses.")


def _complete_address(job: Job, lat: float, lon: float, addr: dict, source: str) -> tuple[dict, str]:
    """Fill what is missing: street number from the county parcel, then city/ZIP from a reverse geocode."""
    if osm.address_complete(addr):
        return addr, source
    if westkite.enabled() and not (addr.get("number") and addr.get("street")):
        try:
            parcel = westkite.parcel_at(lat, lon)
        except net.FetchError:
            parcel = None
        if parcel and parcel["number"] and parcel["street"]:
            addr = osm.merge_address(addr, parcel)
            source = "county parcel (West Kite)"
    found = geocode.reverse(lat, lon)
    if not found:
        return addr, source
    had_street = bool(addr.get("number") and addr.get("street"))
    merged = osm.merge_address(addr, found)
    if had_street:
        source = f"{source} + {found['source']} for city/ZIP" if source else found["source"]
    elif merged.get("number") and merged.get("street"):
        source = f"{found['source']} reverse geocode"
    return merged, source


def _as_business(job: Job, place: dict, area: osm.Area) -> dict:
    building = area.building_at(place["lat"], place["lon"], tolerance_m=3.0)
    addr = place["address"]
    return {
        "id": place["id"], "name": place["name"], "category": place["category"], "brand": place["brand"],
        "lat": place["lat"], "lon": place["lon"],
        "distance_m": round(haversine_m(job.lat, job.lon, place["lat"], place["lon"]), 1),
        "address": addr, "address_text": osm.format_address(addr), "address_complete": osm.address_complete(addr),
        "address_source": "West Kite (Overture Maps)" if addr["number"] and addr["street"] else "",
        "phone": place["phone"], "website": osm._clean_url(place["website"]), "email": place["email"],
        "contact_source": "West Kite (Overture Maps)" if (place["phone"] or place["website"] or place["email"]) else "",
        "opening_hours": place["opening_hours"], "building_id": building["id"] if building else "",
        "osm_url": "", "source": "West Kite (Overture Maps)",
    }


def _merge_places(job: Job, businesses: list[dict], places: list[dict], area: osm.Area) -> tuple[int, int]:
    """Fold West Kite business listings into the OSM ones. Returns (added, enriched)."""
    added = enriched = 0
    index = {_norm(b["name"]): b for b in businesses}
    for place in places:
        key = _norm(place["name"])
        if not key:
            continue
        match = index.get(key)
        if match is None:
            for b in businesses:
                other = _norm(b["name"])
                if min(len(key), len(other)) >= 5 and (key in other or other in key) and haversine_m(
                        b["lat"], b["lon"], place["lat"], place["lon"]) < 80:
                    match = b
                    break
        if match is None:
            biz = _as_business(job, place, area)
            if biz["distance_m"] <= job.radius_m:
                businesses.append(biz)
                if biz not in area.businesses:
                    area.businesses.append(biz)  # tenants and signage matching read this list
                index[key] = biz
                added += 1
            continue
        changed = False
        for field in ("phone", "website", "email", "opening_hours"):
            value = osm._clean_url(place[field]) if field == "website" else place[field]
            if value and not match.get(field):
                match[field] = value
                changed = changed or field != "opening_hours"
        if changed:
            match["contact_source"] = " + ".join(x for x in (match.get("contact_source"), "West Kite (Overture Maps)") if x)
        if not match["address_complete"] and osm.address_complete(place["address"]):
            match["address"] = place["address"]
            match["address_text"] = osm.format_address(place["address"])
            match["address_complete"] = True
            match["address_source"] = "West Kite (Overture Maps)"
            changed = True
        enriched += 1 if changed else 0
    businesses.sort(key=lambda b: b["distance_m"])
    return added, enriched


def _strand_map(job: Job) -> None:
    try:
        fetch_radius = max(job.radius_m, 120.0) + 60.0
        area = osm.load_area(job.lat, job.lon, fetch_radius)
        job.area = area
        businesses = [b for b in area.businesses if b["distance_m"] <= job.radius_m]
        buildings = [osm.public_building(b) for b in area.buildings if b["distance_m"] <= fetch_radius]
        cameras = [c for c in area.cameras if c["distance_m"] <= fetch_radius]
        for cam in cameras:
            b = next((x for x in area.buildings if x["id"] == cam["building_id"]), None) if cam["building_id"] else None
            cam["address_text"] = osm.format_address(b["address"]) if b else ""
        job.set(businesses=businesses, buildings=buildings, osm_cameras=cameras)
        job.log("map", f"{area.source}: {len(businesses)} businesses within {int(job.radius_m)} m, "
                       f"{len(buildings)} building footprints, {len(cameras)} cameras already mapped in OpenStreetMap")
        if westkite.enabled():
            try:
                listed = westkite.places(job.lat, job.lon, job.radius_m)
                with job.lock:
                    added, enriched = _merge_places(job, businesses, listed, area)
                    job.version += 1
                job.log("map", f"West Kite business listings: {added} more businesses found, "
                               f"{enriched} given contact details ({len(businesses)} in total)")
            except net.FetchError as exc:
                job.log("map", f"West Kite business listings unavailable: {exc}", "warn")
        job.stage("map", "done")
    except net.FetchError as exc:
        job.log("map", str(exc), "error")
        job.stage("map", "error")
        job.stage("addresses", "skipped")
        job.area_ready.set()
        return
    except Exception as exc:  # keep the other strands alive whatever happens here
        job.log("map", f"Map strand failed: {exc}", "error")
        traceback.print_exc()
        job.stage("map", "error")
        job.stage("addresses", "skipped")
        job.area_ready.set()
        return
    job.area_ready.set()

    job.stage("addresses", "running")
    todo = [b for b in businesses if not b["address_complete"]]
    if todo:
        job.log("addresses", f"Completing {len(todo)} business addresses by reverse geocoding")
    for b in todo:
        try:
            addr, source = _complete_address(job, b["lat"], b["lon"], b["address"], b["address_source"])
        except Exception:
            continue
        with job.lock:
            b["address"] = addr
            b["address_text"] = osm.format_address(addr)
            b["address_complete"] = osm.address_complete(addr)
            b["address_source"] = source
            job.version += 1
    done = sum(1 for b in businesses if b["address_complete"])
    job.log("addresses", f"{done} of {len(businesses)} businesses have a complete mailing address")
    job.stage("addresses", "done")


# --------------------------------------------------------------------------- strand 2: public cameras

def _strand_public(job: Job) -> None:
    try:
        with job.lock:
            state = job.result["site"].get("state", "")
        found = dot.nearby(job.lat, job.lon, PUBLIC_RADIUS_M, log=lambda m: job.log("public", m, "warn"), state=state)
        with job.lock:
            job.result["public_cameras"] = found["cameras"]
            job.result["public_coverage"].update({"checked": found["checked"], "failed": found["failed"]})
            job.version += 1
        if job.area_ready.wait(timeout=30) and job.area is not None:
            with job.lock:
                for c in found["cameras"]:
                    c["saw"] = assess_coverage(job.area, c["lat"], c["lon"])
                job.version += 1
        if found["checked"]:
            likely = sum(1 for c in found["cameras"] if c.get("saw", {}).get("verdict") == "likely")
            job.log("public", f"{', '.join(found['checked'])}: {len(found['cameras'])} public traffic cameras "
                              f"within {int(PUBLIC_RADIUS_M)} m" + (f", {likely} with a clear view of the crash" if likely else ""))
        elif not found["failed"]:
            msg = (f"No public traffic-camera feed is integrated for {state or 'this location'} yet "
                   f"(covered: {', '.join(dot.COVERED_STATES)}).")
            job.log("public", msg, "warn")
            job.note(msg)
        job.stage("public", "done" if not found["failed"] or found["checked"] else "error")
    except Exception as exc:
        job.log("public", f"Public camera lookup failed: {exc}", "error")
        traceback.print_exc()
        job.stage("public", "error")


# --------------------------------------------------------------------------- strand 3: imagery + vision

def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


LIKELY_M = 120.0      # a camera this close, with a clear view, most likely caught the crash
POSSIBLE_M = 260.0    # beyond this it is a long shot even with a clear view
FRONT_DEG = 75.0      # half-angle of a camera's assumed field of view, when we know its facing

COVERAGE_NOTE = {
    "likely": "Clear line of sight, {d} m away: this camera most likely captured the crash.",
    "possible": "Clear line of sight, {d} m away: it may have captured the crash.",
    "blocked": "A building stands between this camera and the crash, so it probably did not see it.",
    "away": "The camera faces away from the crash, so it probably did not see it.",
    "far": "{d} m from the crash: unlikely to have captured it.",
}
COVERAGE_RANK = {"likely": 0, "possible": 1, "far": 2, "away": 3, "blocked": 4, "unknown": 5}


def _los_clear(area: osm.Area, cam_lat: float, cam_lon: float, skip: set):
    """Is the straight line from a camera to the crash clear of buildings?"""
    import math
    cx, cy = area.frame.to_xy(cam_lat, cam_lon)
    dist = math.hypot(cx, cy)
    if dist < 2.0:
        return True, None
    brg = math.degrees(math.atan2(-cx, -cy)) % 360.0  # bearing from the camera toward the crash (origin)
    blocker, limit = None, dist - 3.0
    for b in area.buildings:
        if b["id"] in skip or point_in_polygon(cx, cy, b["xy"]):
            continue
        t = ray_hit_polygon(cx, cy, brg, b["xy"], limit)
        if t is not None and t < limit:
            limit, blocker = t, b
    return blocker is None, blocker


def assess_coverage(area: Optional[osm.Area], cam_lat: float, cam_lon: float,
                    direction: Optional[float] = None, skip_ids=()) -> dict:
    """Did this camera plausibly capture the crash? Judged on distance, a clear line of
    sight through the building footprints, and (when the camera's facing is known) whether
    the crash is in front of it. Honest by design: an unknown facing is never read as a hit."""
    if area is None:
        d = None
        verdict, clear, blocker, front = "unknown", None, None, None
    else:
        d = haversine_m(area.lat, area.lon, cam_lat, cam_lon)
        ox, oy = area.frame.to_xy(area.lat, area.lon)
        skip = set(skip_ids) | {b["id"] for b in area.buildings if point_in_polygon(ox, oy, b["xy"])}
        clear, blocker = _los_clear(area, cam_lat, cam_lon, skip)
        front = None
        if direction is not None:
            front = abs(angle_diff(bearing_deg(cam_lat, cam_lon, area.lat, area.lon), direction)) <= FRONT_DEG
        if front is False:
            verdict = "away"
        elif not clear:
            verdict = "blocked"
        elif d <= LIKELY_M:
            verdict = "likely"
        elif d <= POSSIBLE_M:
            verdict = "possible"
        else:
            verdict = "far"
    return {
        "verdict": verdict,
        "distance_m": round(d, 1) if d is not None else None,
        "line_of_sight": clear,
        "in_front": front,
        "blocked_by": blocker["id"] if blocker else "",
        "note": COVERAGE_NOTE.get(verdict, "").format(d=round(d) if d is not None else "?"),
    }


def locate(det: dict, frame: dict, img_w: int, area: Optional[osm.Area]) -> dict:
    """Trace a camera seen in a photo to a building.

    The pixel column gives a compass bearing from where the photo was taken.
    A ray on that bearing is intersected with the building footprints; the
    first wall it meets is the mounting building. Because headings in photo
    metadata are a few degrees off, neighbouring bearings are tried too and any
    signage or house number read next to the camera is used to pick between
    candidates.
    """
    x1, _, x2, _ = det["box"]
    bearing = imagery.pixel_bearing(frame, ((x1 + x2) / 2.0) / float(img_w))
    out = {"bearing": round(bearing, 1), "building": None, "range_m": None, "method": "", "ambiguous": False,
           "point": destination(frame["lat"], frame["lon"], bearing, 18.0)}
    if area is None or not area.buildings:
        out["method"] = "bearing only (no building footprints here)"
        return out

    ox, oy = area.frame.to_xy(frame["lat"], frame["lon"])
    # A street photo geotagged inside a footprint means the GPS fix drifted: the trace is unsure.
    inside = [b for b in area.buildings if point_in_polygon(ox, oy, b["xy"])]
    skip = {b["id"] for b in inside}
    candidates: list[tuple[float, float, dict]] = []  # (offset, range, building)
    for offset in RAY_OFFSETS:
        best = None
        for b in area.buildings:
            if b["id"] in skip:
                continue
            t = ray_hit_polygon(ox, oy, bearing + offset, b["xy"], MAX_CAMERA_RANGE_M)
            if t is not None and (best is None or t < best[0]):
                best = (t, b)
        if best:
            candidates.append((offset, best[0], best[1]))

    chosen = None
    text = _norm(det.get("visible_text", "") + " " + det.get("premises_description", ""))
    if candidates and text:
        for offset, rng, b in candidates:
            names = [b.get("name", "")] + [biz["name"] for biz in area.businesses if biz.get("building_id") == b["id"]]
            if any(len(_norm(n)) >= 4 and _norm(n) in text for n in names):
                chosen, out["method"] = (offset, rng, b), "signage read in the photo matches a business in this building"
                break
            number = b["address"].get("number")
            if number and re.search(rf"(?<!\d){re.escape(number)}(?!\d)", det.get("visible_text", "")):
                chosen, out["method"] = (offset, rng, b), "house number read in the photo matches this building"
                break
    if chosen is None and candidates:
        chosen = min(candidates, key=lambda c: (abs(c[0]), c[1]))
        # A wall reached only at the very edge of the fan, far away, is a guess: leave it unattributed.
        if abs(chosen[0]) >= 12.0 and chosen[1] > 40.0:
            chosen = None
        else:
            out["method"] = "line of sight from the photo position to the first building wall"
            near = {c[2]["id"] for c in candidates}
            out["ambiguous"] = len(near) > 1 or abs(chosen[0]) >= 8.0 or chosen[1] > 45.0
    if chosen and inside:
        out["ambiguous"] = True
    # No wall on the line of sight means no premises: the sighting is reported as
    # unattributed rather than pinned on whichever building happens to be nearby.

    if chosen:
        offset, rng, b = chosen
        out["building"] = b
        out["range_m"] = round(rng, 1)
        out["point"] = destination(frame["lat"], frame["lon"], bearing + offset, rng)
    else:
        out["method"] = "bearing only (no building on the line of sight)"
    return out


def _premises_address(job: Job, loc: dict) -> tuple[dict, str, Optional[dict]]:
    """Mailing address for the building a camera is on, and its county parcel
    record when West Kite is configured (cached per building)."""
    area = job.area
    b = loc["building"]
    key = b["id"] if b else "pt:%.5f,%.5f" % loc["point"]
    with job.lock:
        if key in job._addr_cache:
            c = job._addr_cache[key]
            return dict(c["address"]), c["source"], c["parcel"]
    addr, source = dict(geocode.EMPTY), ""
    lat, lon = loc["point"]
    parcel = None
    if westkite.enabled():
        try:
            plat, plon = b["centroid"] if b else loc["point"]
            parcel = westkite.parcel_record(plat, plon)
        except net.FetchError:
            parcel = None
    if b and area:
        addr = dict(b["address"])
        if addr["number"] and addr["street"]:
            source = "OpenStreetMap building"
        else:
            biz = next((x for x in area.businesses if x.get("building_id") == b["id"]
                        and x["address"].get("number") and x["address"].get("street")), None)
            if biz:
                addr, source = osm.merge_address(addr, biz["address"]), f"address of {biz['name']} in this building"
            else:
                inside = next((p for p in area.address_points
                               if point_in_polygon(*area.frame.to_xy(p["lat"], p["lon"]), b["xy"])), None)
                if inside:
                    addr, source = osm.merge_address(addr, inside["address"]), "OpenStreetMap address point in this building"
    if parcel and parcel.get("number") and parcel.get("street") and not (addr["number"] and addr["street"]):
        addr = osm.merge_address(addr, parcel)
        source = "county parcel record (West Kite)"
    addr, source = _complete_address(job, lat, lon, addr, source)
    with job.lock:
        job._addr_cache[key] = {"address": addr, "source": source, "parcel": parcel}
    return dict(addr), source, parcel


def _overlap(a, b) -> float:
    """Intersection over the smaller box: 1.0 when one box sits inside the other."""
    ix = min(a[2], b[2]) - max(a[0], b[0])
    iy = min(a[3], b[3]) - max(a[1], b[1])
    if ix <= 0 or iy <= 0:
        return 0.0
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return (ix * iy) / smaller if smaller > 0 else 0.0


def _process_frame(job: Job, frame: dict) -> list[dict]:
    """Scan one photo, verify each candidate, trace it to a building, write evidence."""
    job.frame_state(frame["id"], "scanning")
    img = vision.load_frame_image(frame)
    confirmed = []
    for cand in vision.scan(img):
        try:
            det = vision.verify(img, cand)
        except vision.VisionError:
            continue  # one unverifiable candidate must not discard the cameras already confirmed
        if det and not any(_overlap(det["box"], other["box"]) > 0.5 for other in confirmed):
            confirmed.append(det)
    results = []
    for det in confirmed:
        loc = locate(det, frame, img.size[0], job.area)
        # Only a camera on a building that the line of sight actually reaches is a premises.
        # Signals, poles and anything that cannot be traced go to the street-furniture list.
        if det["mounted_on"] in ("traffic_signal", "pole") or det["camera_type"] in ("traffic", "alpr"):
            public, why = True, "on a signal or pole: likely the roads authority, or owner unclear"
        elif loc["building"] is None:
            public, why = True, "could not be traced to a building"
        else:
            public, why = False, ""
        det["street_reason"] = why
        skip = {loc["building"]["id"]} if loc["building"] else set()
        det["saw"] = assess_coverage(job.area, loc["point"][0], loc["point"][1], skip_ids=skip)
        address, source, parcel = (dict(geocode.EMPTY), "", None) if public else _premises_address(job, loc)
        with job.lock:
            job._evidence_n += 1
            n = job._evidence_n
        filename = f"evidence_{n:03d}.jpg"
        where = osm.format_address(address) or ("street furniture" if public else "address unresolved")
        caption = (f"{where}  |  {frame['provider'].title()} photo {frame.get('image_id', '')}, taken "
                   f"{frame.get('captured') or 'date unknown'}  |  camera bearing {loc['bearing']:.0f} deg "
                   f"({compass(loc['bearing'])}) from {frame['lat']:.5f}, {frame['lon']:.5f}")
        vision.render_evidence(img, det, caption, job.dir / filename)
        results.append({"det": det, "loc": loc, "address": address, "address_source": source, "public": public,
                        "evidence": filename, "frame": frame, "parcel": parcel, "image_size": list(img.size)})
    return results


def _integrate(job: Job, found: list[dict]) -> None:
    """Fold confirmed cameras into the premises list (List 2)."""
    area = job.area
    with job.lock:
        premises = job.result["premises"]
        for item in found:
            det, loc, frame = item["det"], item["loc"], item["frame"]
            b = loc["building"]
            cam = {
                "evidence_url": f"/evidence/{job.id}/{item['evidence']}",
                "camera_type": det["camera_type"], "mounted_on": det["mounted_on"],
                "confidence": det["confidence"], "what_i_see": det.get("what_i_see", ""),
                "premises_description": det.get("premises_description", ""),
                "visible_text": det.get("visible_text", ""),
                "bearing": loc["bearing"], "range_m": loc["range_m"],
                "box": list(det["box"]), "image_size": item.get("image_size"),
                "lat": loc["point"][0], "lon": loc["point"][1],
                "method": loc["method"], "ambiguous": loc["ambiguous"], "street_reason": det.get("street_reason", ""),
                "saw": det.get("saw", {"verdict": "unknown"}),
                "frame": {k: frame.get(k) for k in ("id", "lat", "lon", "captured", "viewer_url", "provider",
                                                    "attribution", "image_id")},
            }
            if item["public"]:
                job.result["street_cameras"].append(cam)
                continue
            addr = item["address"]
            addr_key = osm.format_address(addr) if (addr.get("number") and addr.get("street")) else ""
            key = b["id"] if b else "pt:" + (addr_key or "%.5f,%.5f" % loc["point"])
            entry = next((p for p in premises if p["key"] == key), None)
            if entry is None:
                tenants = [x for x in (area.businesses if area else []) if b and x.get("building_id") == b["id"]]
                parcel = item.get("parcel") or {}
                kind = (parcel.get("use") or "").lower() or ("commercial" if tenants else (
                    "residential" if b and b.get("kind") in RESIDENTIAL else "unclassified"))
                centre = b["centroid"] if b else list(loc["point"])
                entry = {
                    "id": f"P{len(premises) + 1}", "key": key, "building_id": b["id"] if b else "",
                    "name": (b.get("name") if b else "") or (tenants[0]["name"] if tenants else ""),
                    "kind": kind, "lat": centre[0], "lon": centre[1],
                    "distance_m": round(b["distance_m"] if b else haversine_m(job.lat, job.lon, *loc["point"]), 1),
                    "address": item["address"], "address_text": osm.format_address(item["address"]),
                    "address_complete": osm.address_complete(item["address"]),
                    "address_source": item["address_source"],
                    "tenants": [{"name": x["name"], "phone": x["phone"], "website": x["website"], "email": x["email"]}
                                for x in tenants],
                    "parcel": {k: parcel.get(k) for k in ("owner_name", "owner_type", "owner_mailing_address",
                                                             "absentee_owner", "use", "subtype", "year_built", "apn",
                                                             "county", "url", "exact")} if parcel.get("owner_name") or parcel.get("apn") else None,
                    "cameras": [], "confidence": 0.0, "review": "unreviewed", "flags": [], "saw": "unknown",
                }
                premises.append(entry)
            entry["cameras"].append(cam)
            entry["cameras"].sort(key=lambda c: (COVERAGE_RANK.get(c["saw"]["verdict"], 5), -c["confidence"]))
            entry["confidence"] = max(c["confidence"] for c in entry["cameras"])
            entry["saw"] = min((c["saw"]["verdict"] for c in entry["cameras"]), key=lambda v: COVERAGE_RANK.get(v, 5))
            flags = set(entry["flags"])
            if cam["ambiguous"]:
                flags.add("A neighbouring building is on nearly the same line of sight: confirm which one")
            if not entry["address_complete"]:
                flags.add("Address incomplete: needs a manual check before mailing")
            elif "reverse geocode" in entry["address_source"]:
                flags.add("House number comes from reverse geocoding: verify before mailing")
            year = (frame.get("captured") or "")[:4]
            if year.isdigit() and int(year) <= time.gmtime().tm_year - 3:
                flags.add(f"Photo is from {year}: confirm the camera is still there")
            if entry["confidence"] < 0.75:
                flags.add("Low-confidence sighting: look at the photo before relying on it")
            else:
                flags.discard("Low-confidence sighting: look at the photo before relying on it")
            if det["mounted_on"] == "pole":
                flags.add("Pole-mounted camera: owner may not be this building")
            entry["flags"] = sorted(flags)
        premises.sort(key=lambda p: (COVERAGE_RANK.get(p.get("saw", "unknown"), 5), -p["confidence"], p["distance_m"]))
        job.version += 1


def _strand_vision(job: Job) -> None:
    try:
        frames, note = imagery.find_frames(job.lat, job.lon, job.radius_m + 10.0, job.max_images)
    except net.FetchError as exc:
        job.log("imagery", f"Street-level imagery lookup failed: {exc}", "error")
        job.stage("imagery", "error")
        job.stage("vision", "skipped")
        return
    job.log("imagery", note, "info" if frames else "warn")
    if not frames:
        job.note(note)
        job.stage("imagery", "done" if config.MAPILLARY_TOKEN else "skipped")
        job.stage("vision", "skipped")
        return
    public_frames = [{"id": f["id"], "lat": f["lat"], "lon": f["lon"], "heading": round(f["heading"], 1),
                      "fov": round(imagery.frame_fov(f), 1), "captured": f["captured"],
                      "viewer_url": f["viewer_url"], "provider": f["provider"], "thumb": f.get("thumb", ""),
                      "state": "pending"} for f in frames]
    with job.lock:
        job._frame_ix = {f["id"]: f for f in public_frames}
        job.result["frames"] = public_frames
        job.result["progress"]["frames_total"] = len(frames)
        job.version += 1
    job.stage("imagery", "done")

    if not config.vision_backend():
        msg = "Street-level photos were found but camera detection is off (set ANTHROPIC_API_KEY)."
        job.log("vision", msg, "warn")
        job.note(msg)
        job.stage("vision", "skipped")
        return

    job.stage("vision", "running")
    job.area_ready.wait(timeout=90)
    job.log("vision", f"Scanning {len(frames)} street-level views for cameras with {config.providers()['vision_model']}")
    confirmed = 0
    failures = 0
    fatal = ""
    with ThreadPoolExecutor(max_workers=config.VISION_WORKERS) as pool:
        futures = {pool.submit(_process_frame, job, f): f for f in frames}
        for fut in as_completed(futures):
            frame = futures[fut]
            try:
                found = fut.result()
            except vision.VisionError as exc:
                failures += 1
                if "key was rejected" in str(exc) and not fatal:
                    fatal = str(exc)
                    for other in futures:
                        other.cancel()
                elif failures <= 3:
                    job.log("vision", f"View {frame['id']}: {exc}", "warn")
                found = []
            except (net.FetchError, OSError) as exc:
                failures += 1
                if failures <= 3:
                    job.log("vision", f"View {frame['id']}: could not load the photo ({exc})", "warn")
                found = []
            except Exception as exc:
                failures += 1
                traceback.print_exc()
                if failures <= 3:
                    job.log("vision", f"View {frame['id']}: {exc}", "warn")
                found = []
            job.frame_state(frame["id"], "hit" if found else ("error" if fut.cancelled() or fut.exception() else "clear"))
            if found:
                _integrate(job, found)
                confirmed += len(found)
                job.log("vision", f"Camera confirmed in view {frame['id']} "
                                  f"({', '.join(x['det']['camera_type'].replace('_', ' ') for x in found)})")
            with job.lock:
                job.result["progress"]["frames_done"] += 1
                job.version += 1
    if fatal:
        job.log("vision", fatal, "error")
        job.note(fatal)
        job.stage("vision", "error")
        return
    with job.lock:
        n_premises = len(job.result["premises"])
    job.log("vision", f"{confirmed} cameras confirmed across {n_premises} premises"
                      + (f"; {failures} views could not be analysed" if failures else ""))
    job.stage("vision", "done" if failures < len(frames) else "error")


# --------------------------------------------------------------------------- run

def _run(job: Job) -> None:
    job.log("sweep", f"Sweep started at {job.lat:.6f}, {job.lon:.6f} (radius {int(job.radius_m)} m)")
    threads = [threading.Thread(target=fn, args=(job,), daemon=True) for fn in (_strand_map, _strand_vision)]
    for t in threads:
        t.start()
    try:
        _site_context(job)  # the public strand needs the state to pick the right agencies
    except Exception:
        traceback.print_exc()
    threads.append(threading.Thread(target=_strand_public, args=(job,), daemon=True))
    threads[-1].start()
    for t in threads:
        t.join()
    with job.lock:
        job.finished = time.time()
        r = job.result
        job.status = "done"
        job.events.append({
            "t": round(job.finished - job.started, 1), "stage": "sweep", "level": "done",
            "message": (f"Done in {job.finished - job.started:.0f}s: {len(r['businesses'])} businesses, "
                        f"{len(r['premises'])} premises with a visible camera, "
                        f"{len(r['public_cameras'])} public traffic cameras"),
        })
        job.version += 1
    save_case(job)


def save_case(job: Job) -> None:
    try:
        job.dir.mkdir(parents=True, exist_ok=True)
        (job.dir / "case.json").write_text(job.snapshot(), encoding="utf-8")
    except OSError:
        traceback.print_exc()


def start(lat: float, lon: float, radius_m: float = 100.0, max_images: int = 24) -> Job:
    job = Job(lat, lon, radius_m, max_images)
    with _jobs_lock:
        JOBS[job.id] = job
    threading.Thread(target=_run, args=(job,), daemon=True).start()
    return job


def get(job_id: str) -> Optional[Job]:
    with _jobs_lock:
        return JOBS.get(job_id)


def set_review(job_id: str, premises_id: str, review: str) -> bool:
    """Record a reviewer's verdict on a premises (confirmed / rejected / unreviewed)."""
    if review not in ("confirmed", "rejected", "unreviewed"):
        return False
    job = get(job_id)
    if job:
        with job.lock:
            entry = next((p for p in job.result["premises"] if p["id"] == premises_id), None)
            if not entry:
                return False
            entry["review"] = review
            job.version += 1
        if job.status != "running":
            save_case(job)
        return True
    if not re.fullmatch(r"[0-9A-Za-z._-]{8,80}", job_id or "") or ".." in job_id:
        return False
    path = config.CASES_DIR / job_id / "case.json"
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        entry = next((p for p in data["result"]["premises"] if p["id"] == premises_id), None)
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if not entry:
        return False
    entry["review"] = review
    path.write_text(json.dumps(data), encoding="utf-8")
    return True


def list_cases() -> list[dict]:
    out = []
    for path in sorted(config.CASES_DIR.glob("*/case.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        r = data.get("result", {})
        out.append({"id": data.get("id", path.parent.name), "site": r.get("site", {}),
                    "businesses": len(r.get("businesses", [])), "premises": len(r.get("premises", [])),
                    "public_cameras": len(r.get("public_cameras", []))})
    return out[:40]
