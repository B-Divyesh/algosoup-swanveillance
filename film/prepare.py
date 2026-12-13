"""Stage public assets in the working directory, never in the web root."""

import argparse
import json
import math
from pathlib import Path

import requests
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

SNAPSHOT = Path(__file__).with_name("austin.json")


def fetch(name, url):
    if Path(name).exists():
        return
    response = requests.get(url, timeout=35)
    if not response.ok:
        raise RuntimeError(f"Cannot load {name} ({response.status_code})")
    Path(name).write_bytes(response.content)


def rebuild_geometry(args, photos):
    raw = json.loads(args.case.read_text())
    d = raw.get("result", raw)
    if (
        d["site"]["lat"],
        d["site"]["lon"],
        len(d["businesses"]),
        len(d["public_cameras"]),
        len(d["frames"]),
    ) != (30.2496, -97.7494, 44, 8, 24):
        raise ValueError("Use the 44-business Austin coverage run.")
    verdicts = [c["saw"]["verdict"] for c in d["public_cameras"]]
    if verdicts != ["likely"] + ["blocked"] * 7 or d["providers"]["vision"]:
        raise ValueError("The coverage and review scenes require the original results.")

    def xy(lat, lon):
        return [
            round((lon + 97.7494) * 111320 * math.cos(math.radians(30.2496)), 2),
            round((30.2496 - lat) * 110850, 2),
        ]

    roads = []
    for e in json.loads(args.roads.read_text())["elements"]:
        kind = e.get("tags", {}).get("highway")
        if kind and e.get("geometry"):
            width = {"primary": 10, "residential": 7, "tertiary": 8, "service": 3}.get(
                kind, 1
            )
            roads.append([width, [xy(*p) for p in e["geometry"]]])
    if not roads:
        raise ValueError("Expected normalized OSM ways with geometry")
    fetch(
        "world.json",
        "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_admin_0_countries.geojson",
    )
    usa = next(
        f
        for f in json.loads(Path("world.json").read_text())["features"]
        if f["properties"]["ADM0_A3"] == "USA"
    )
    outline = max(usa["geometry"]["coordinates"], key=lambda rings: len(rings[0]))[0]
    Path("austin.json").write_text(
        json.dumps(
            dict(
                outline=outline,
                roads=roads,
                photos=photos,
                blocks=[
                    [[xy(*pt) for pt in b["ring"]], b.get("height_m") or 6]
                    for b in d["buildings"]
                ],
                points=[xy(b["lat"], b["lon"]) for b in d["businesses"]],
                cameras=[xy(b["lat"], b["lon"]) for b in d["public_cameras"]],
                verdicts=verdicts,
                rows=[
                    [b["name"], b["address_text"], round(b["distance_m"])]
                    for b in d["businesses"][:5]
                ],
            )
        )
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("case", type=Path, nargs="?")
    parser.add_argument("roads", type=Path, nargs="?")
    args = parser.parse_args()
    if bool(args.case) != bool(args.roads):
        parser.error("Pass both the Austin case and normalized roads or neither.")
    if Path.cwd() == SNAPSHOT.resolve().parent:
        parser.error("Render in a separate working directory.")
    photos = json.loads(SNAPSHOT.read_text())["photos"]
    if args.case:
        rebuild_geometry(args, photos)
    else:
        Path("austin.json").write_bytes(SNAPSHOT.read_bytes())
    fetch("city.jpg", "https://cctv.austinmobility.io/image/124.jpg")
    fetch(
        "Inter.ttf",
        "https://raw.githubusercontent.com/google/fonts/main/ofl/inter/Inter%5Bopsz,wght%5D.ttf",
    )
    fetch(
        "mono.ttf",
        "https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexmono/IBMPlexMono-Medium.ttf",
    )
    for w in (460, 640, 760):
        instantiateVariableFont(TTFont("Inter.ttf"), {"wght": w, "opsz": 32}).save(
            f"{w}.ttf"
        )
    for key in photos:
        if not Path(key + ".jpg").exists():
            from swanveillance.config import MAPILLARY_TOKEN

            resp = requests.get(
                "https://graph.mapillary.com/" + key,
                params={"fields": "thumb_1024_url"},
                headers={"Authorization": "OAuth " + MAPILLARY_TOKEN},
                timeout=20,
            )
            if not resp.ok:
                raise RuntimeError("Mapillary photo metadata unavailable")
            fetch(key + ".jpg", resp.json()["thumb_1024_url"])


if __name__ == "__main__":
    main()
