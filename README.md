# Swanveillance

### After a car crash, who should a law firm ask to save the footage — before it's recorded over?

Drop a pin on the crash. Swanveillance maps every nearby business and camera, works out which
cameras could actually have seen it, and hands you a ready-to-mail list of who to contact first.

*Built at the Algosoup FDE Hackathon (London, 13 Dec 2026) for the Swans brief, “Find the footage.”*

---

## The problem, in plain terms

When someone is hurt in a crash that wasn't their fault, a personal-injury firm has to prove who was
at fault — and the clearest proof is video. That video is almost never the firm's own: it's on a
camera owned by a nearby shop, petrol station, or house. Those recordings are overwritten on the
owner's schedule, often within **days**.

So the firm has to find every nearby premises with a camera and mail each one a letter asking them to
preserve the footage — fast. Today someone does this by hand on Google Maps and Street View, and when
the team is busy, the step gets skipped and the evidence is lost.

Swanveillance does that search in under a minute, and tells you where to start.

---

## What it gives you

You give it one thing — the crash location (latitude, longitude). You get back:

- **📋 Businesses nearby** — everyone within the radius, with a complete mailing address, phone, and
  website. This is the canvass list.
- **📸 Premises with a camera** — buildings where a camera is **actually visible in a street photo**,
  each with the photo (camera circled), a mailing address, and the property's owner of record.
  *Nothing is listed here without a picture a person can check.*
- **🎥 Public traffic cameras** — official city/state cameras near the crash, with their live
  snapshot. These you request from the agency, not the owner.
- **🎯 “Did it see the crash?”** — for every camera, a verdict (**LIKELY / MAYBE / BLOCKED / FACING
  AWAY**) based on distance, whether a building is in the way, and which way it points.
- **▶ Reconstruction** — a short replay that flies through the cameras that could have caught the
  crash, best first.
- **✅ Evidence plan** — an ordered, deadline-stamped to-do list: who to write to today, who within 48
  hours, who to canvass this week — and a one-click printable **preservation pack**.

Everything uses public data only. The tool never contacts anyone and never touches a private camera's
feed — it finds *who to write to*.

---

## Try it in 60 seconds

```bash
./run.sh          # first run sets up the environment, then starts the server
```

Open **http://localhost:8787** and either:

- pick a **Saved case** (Phoenix or Atlanta) — loads instantly, cameras already found; or
- press **RANDOM SITE** → **RUN SWEEP** to watch a fresh one come in live.

Then:

1. Open the **LIST 2 · CAMERA PREMISES** tab and click a row → the map dives to the camera and shows
   the evidence photo with the camera circled, the mailing address, and the owner.
2. Click a **business row with a thumbnail** → see the camera that's on that building.
3. Press **▶ REPLAY** → the reconstruction runs and ends on the **EVIDENCE PLAN**.
4. Press **EXPORT PRESERVATION PACK** → a printable report of everything.

> **Tip for a live demo:** a fresh sweep spends ~40 s detecting cameras. Run your demo site once
> beforehand so it's cached and instant, or just use a Saved case.

---

## Setup

It runs with **no keys at all** (you'll get the map, businesses, and public cameras). Each key you add
switches on one more layer:

| Key | What it unlocks | Get it |
|---|---|---|
| `MAPILLARY_TOKEN` | Street-level photos — **needed to find cameras (List 2)** | free, mapillary.com |
| `ANTHROPIC_API_KEY` | Camera detection in those photos | console.anthropic.com *(if unset, it uses the Claude Code login on the machine instead)* |
| `WESTKITE_API_KEY` | Property owner of record + richer business listings | westkite.com |
| `GOOGLE_MAPS_KEY` | Sharper address lookup *(optional)* | Google Cloud |

Copy `.env.example` to `.env` and fill in what you have. Manual setup, if you'd rather:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env     # add your keys
.venv/bin/python server.py
```

---

## How it finds a camera and turns it into an address

```
crash coordinate
   │
   ├─ nearby businesses ....... OpenStreetMap + West Kite listings
   ├─ public traffic cameras .. official city/state feeds
   └─ street-level photos ..... Mapillary
          │
          ▼
   for each photo:
     1. SCAN    Claude circles every camera it can see
     2. VERIFY  it zooms in on each one and checks again, cold — only real cameras survive
     3. TRACE   the camera's position in the photo gives a compass bearing; follow that line
                until it hits a building — that's the premises it's mounted on
     4. ADDRESS the building's address comes from OpenStreetMap → county parcel → reverse geocode
     5. COVER   measure distance + line of sight + facing → did it likely see the crash?
          │
          ▼
   evidence image + mailing address + owner + "likely saw it" verdict
```

Two design choices worth knowing:

- **A missed camera is cheaper than a wrong one.** Every candidate is verified a second time on a
  zoomed crop, and a camera that can't be tied to a building is listed as street furniture, not pinned
  to the wrong address. Anything uncertain is flagged for a human to confirm.
- **Everything is auditable.** Every premises shows the photo, the exact bearing used, the address
  source, and any warnings — so a paralegal (or a judge) can check the claim, not just trust it.

---

## The five official test sites

Measured 13 Dec 2026, 100 m radius. Every business shown has a complete, mailable address.

| # | Crash site | Businesses | Camera premises | Public cameras (≤800 m) |
|---|---|---|---|---|
| 1 | South Congress Ave, Austin TX *(commercial)* | 45 | yes | 8 (nearest 91 m) |
| 2 | Camelback Rd & 16th St, Phoenix AZ *(commercial)* | 24 | yes | 1 |
| 3 | Peachtree St, Midtown Atlanta GA *(commercial)* | 88 | yes | 14 |
| 4 | W 14th St, Houston Heights TX *(residential)* | 29 | traffic cams only | no feed yet |
| 5 | Arden Rd, Clintonville, Columbus OH *(residential)* | 1 | none found | no feed yet |

The core search (businesses + camera detection + owner + coverage + plan) works **anywhere in the
US**. The public-traffic-camera layer is a bonus and is state-by-state (see below).

---

## Public traffic cameras: coverage

These are official feeds, so a request goes to the **agency**, not a premises — they're kept in their
own list. Many agencies say outright that they don't record (Florida: *“Video and images are neither
stored nor recorded”*), and Swanveillance shows the agency's own words and links the recent snapshots
Caltrans publishes so they can be saved before they roll off.

**Wired up (13 states + a city):** AK, AZ, CA, CT, FL, GA, ID, LA, ME, NH, NV, PA, VT, and the City
of Austin.

The rest aren't included because they either need a paid API key, hide the data behind a
login-gated API, or block automated access — and faking coverage in a legal tool isn't acceptable.
When a state has no feed, the app says so plainly instead of pretending. Adding a state that does
publish a clean feed is one line in `swanveillance/dot.py`.

---

## What it deliberately does **not** do

- It never accesses a private camera's video feed, scrapes its IP, or taps into it. It finds the
  camera's **location** so the owner can be asked to preserve the footage. The only live feeds shown
  are official public ones.
- The reconstruction is a **coverage** replay — which cameras *could* have captured the crash. It is
  not a physics simulation of the collision; there's no vehicle data for that.
- A camera seen in an older photo may be gone. Every evidence image carries the photo's date, and old
  photos are flagged.

---

## Project layout

```
run.sh                 one-command setup + start
server.py              small HTTP server + JSON API (Python standard library only)
swanveillance/
  pipeline.py          the sweep — runs the data, camera, and photo strands in parallel
  osm.py               buildings, businesses, mapped cameras, address points
  westkite.py          business listings + county parcel / owner records
  dot.py               public traffic-camera feeds (one entry per agency)
  imagery.py           finding street-level photos and their viewing geometry
  vision.py            scan, verify, and draw the evidence images
  geocode.py           turning a point into a mailing address
  geo.py               bearings, projection, line-of-sight maths
web/                   the console — plain JavaScript + MapLibre GL, no build step
```

## Data & attribution

OpenStreetMap contributors (ODbL) · Mapillary street-level imagery (CC BY-SA 4.0) · West Kite /
Overture Maps places & parcels · state DOT, 511, and City of Austin camera feeds · basemap by
OpenFreeMap · satellite imagery by Esri.
