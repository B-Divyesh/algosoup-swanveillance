# Swanveillance

**Drop a crash pin. Get everyone to write to before the footage is overwritten.**

Built at the Algosoup FDE Hackathon (London, 13 Dec 2026) for the Swans brief, *Find the footage*.

After a road crash, the video that proves fault usually sits on a camera owned by a nearby shop,
petrol station or homeowner, and it is overwritten on the owner's schedule. A personal-injury firm
has to mail a preservation letter to each nearby premises, fast. Today a person does that by hand on
Google Maps and Street View, and the step gets skipped.

Swanveillance takes the latitude and longitude of the crash and returns:

| | What | How |
|---|---|---|
| **List 1** | Businesses within the radius, with mailing address, phone, website, email | OpenStreetMap merged with West Kite business listings |
| **List 2** | Premises with a camera **visible in a street-level photo**, each with a mailing address and an evidence image | Claude vision on street-level photos, traced to a building by line of sight |
| **Public cameras** | State and city traffic cameras near the site, with their live snapshot | Official DOT / 511 / city open-data feeds |
| **Leads** | Cameras other people already mapped | OpenStreetMap `man_made=surveillance` |
| **Coverage** | For every camera, *did it see the crash?* — distance, line of sight through buildings, and facing | geometry, shown as LIKELY / MAYBE / BLOCKED / AWAY with converging "lines of fire" |
| **Reconstruction** | A replay that steps through the cameras that could have captured the crash, best first | the coverage ranking |
| **Evidence plan** | An ordered, deadline-stamped action list: who to write to first before footage is overwritten | the coverage ranking + List 1 |

Nothing enters List 2 without a photo in which a reviewer can see the camera. Public data only.
Nobody is contacted.

## Run it

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # add the keys you have
.venv/bin/python server.py  # http://localhost:8787
```

It starts with no keys at all. Each key switches on one more layer:

| Key | Adds |
|---|---|
| `MAPILLARY_TOKEN` (free) | Street-level photos. Needed for List 2. |
| `ANTHROPIC_API_KEY` | Camera detection through the Claude API. Without it, detection runs through the Claude Code login on the machine, if there is one. |
| `WESTKITE_API_KEY` | County parcel records (situs address, owner of record) and business listings with phone and website. |
| `GOOGLE_MAPS_KEY` (optional) | Rooftop reverse geocoding. |

Paste a coordinate (or press **RANDOM SITE**, which starts with the five official test sites) and
press **RUN SWEEP**. Results fill in as they arrive. **EXPORT PRESERVATION PACK** opens a printable
report; each list also downloads as CSV.

## How a camera becomes an address

1. **Photos.** Street-level photos around the crash are thinned to an even spread: one per ~12 m
   cell and viewing direction, newest first.
2. **Scan.** Claude looks at each full photo and returns a pixel box for every candidate camera.
3. **Verify.** Each candidate is cropped, enlarged and shown to Claude again, cold. Only confirmed
   cameras survive. A wrong claim costs more than a missed one.
4. **Trace.** The pixel column gives a compass bearing from where the photo was taken. A ray on that
   bearing is intersected with building footprints; the first wall it meets is the mounting building.
   Photo headings are a few degrees off, so neighbouring bearings are tried too, and any shop sign
   or house number read next to the camera is used to choose between candidates.
5. **Address.** The building's address comes from OpenStreetMap, then the county parcel record,
   then a reverse geocode. Anything short of number, street, city, state and ZIP is flagged.
6. **Review.** A person confirms or rejects each premises. The evidence image shows the full photo
   with the camera boxed, a zoomed inset, and a caption with the address, photo source and bearing.

With West Kite configured, each premises also shows the owner of record and where the owner
receives mail, which matters when the building is rented.

## Public traffic cameras

Requests for these go to the agency, not to a premises, so they are a separate list. Several
agencies say outright that they do not record (Florida: "Video and images are neither stored nor
recorded"), and the console shows the agency's own wording where it gives one. Caltrans publishes
a short history of earlier snapshots, which the console links so they can be saved before they
roll off.

Covered so far, all key-free official feeds: AK, AZ, CA, FL, GA, ID, LA, ME, NH, NV, PA, VT, and
the City of Austin. Adding a state is one entry in `swanveillance/dot.py`.

## The five official test sites

Measured on 13 Dec 2026, 100 m radius.

| # | Site | Businesses | Complete address | Phone | Website | Public cameras within 800 m |
|---|---|---|---|---|---|---|
| 1 | South Congress Ave, Austin TX | 45 | 45 | 37 | 38 | 8 (nearest 91 m) |
| 2 | Camelback Rd & 16th St, Phoenix AZ | 24 | 24 | 22 | 21 | 1 |
| 3 | Peachtree St, Midtown Atlanta GA | 88 | 88 | ~60 | ~60 | 14 |
| 4 | W 14th St, Houston Heights TX | 29 | 29 | 29 | 25 | no feed for Houston yet |
| 5 | Arden Rd, Clintonville, Columbus OH | 1 | 1 | 1 | 1 | no feed for Ohio yet |

## Layout

```
server.py                 stdlib HTTP server and JSON API
swanveillance/
  pipeline.py             the sweep: three strands run in parallel and publish as they go
  osm.py                  buildings, businesses, mapped cameras, address points
  westkite.py             business listings and county parcel records
  dot.py                  public traffic-camera feeds
  imagery.py              street-level photos and their viewing geometry
  vision.py               scan, verify, evidence images
  geocode.py              reverse geocoding
  geo.py                  bearings, local projection, ray and polygon tests
web/                      the console (plain JS, MapLibre GL)
```

## Data and attribution

OpenStreetMap contributors (ODbL). Mapillary street-level imagery (CC BY-SA 4.0). West Kite parcel
records and Overture Maps places. State DOT, 511 and City of Austin camera feeds. Basemap by
OpenFreeMap; satellite imagery by Esri.

## Limits

- List 2 is only as good as the street-level coverage. Where there are no photos, the console says
  so and lists nothing.
- A camera in a 2019 photo may be gone. The capture date is on every evidence image, and old photos
  are flagged.
- The tool reports camera *locations* for preservation letters; it never accesses any private
  camera's feed. The only live feeds shown are official public DOT/city cameras.
- The reconstruction is a *coverage* replay (which cameras could have seen the crash), not a
  physics simulation of the collision — there is no vehicle data to support that.
- The building trace is geometric. Where two buildings sit on nearly the same line of sight, the
  premises is flagged for a person to confirm.
