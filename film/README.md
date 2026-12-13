# Swanveillance — Find the footage

60.3 seconds, 1080p30, no narration. The orbit, camera replay and evidence plan
are recorded from the web console. Other scenes are motion graphics. The animated
collision is an illustration, **not** the console's reconstruction: the console
replays camera coverage, not vehicle movements.

The filmed Austin sweep returned 44 businesses with complete addresses within
100 m, 24 street views and 8 public cameras within 800 m. The map estimated
one clear sightline. Camera direction and recording history are unknown.
Vision was off. The street photos are from October 2017, not incident footage.

## Record and render

Use the coverage-enabled console from revision `f06122a` in a separate checkout.
Run the public Austin example at `30.2496, -97.7494` (100 m, 24 photos) and
open the saved case. Check that the results match the numbers above and that
the official snapshot is available. Counts and images can change; if they do,
update the film data and copy before recording. Never use a private case.

Use Node.js, Python 3.11 or 3.12 and FFmpeg with libx264. Set `MAPILLARY_TOKEN` in the
repository's ignored `.env` to fetch the seven street photographs. Start at the
repository root and use a separate directory for all downloaded and rendered media:

```sh
export PYTHONPATH="$PWD"
film="$PWD/film"
mkdir -p ../swanveillance-render
cd ../swanveillance-render
python3 -m venv .venv
. .venv/bin/activate
pip install -r "$film/requirements.txt"
python "$film/prepare.py"
npm install --no-save playwright-core@1.66.0
# Set CDP_URL to a local Chromium debugging endpoint and CASE_URL to the
# console URL with ?case=... (no replay or plan query options).
NODE_PATH="$PWD/node_modules" node "$film/capture.cjs" "$CASE_URL"
python "$film/film.py" 2 13.9 31 34 42 45  # optional stills, in seconds
python "$film/film.py"
python "$film/sound.py" "$AUDIO_SOURCE"     # optional music cut
```

`film.py` creates `Swanveillance-Silent.mp4`. For `Swanveillance-Thunder.mp4`,
set `AUDIO_SOURCE` to the supplied 4:52.93 audio recording. The mix uses the
opening riff and closing chords. The recording isn't distributed with the code.
The included geometry
uses metre offsets from the public test coordinate, not a client case.
To reconstruct it, pass the original Austin case JSON and normalized OSM ways
JSON as two positional arguments to `prepare.py`.

## Media credits

- Optional score: AC/DC, “Thunderstruck”. No music rights are included.
  Use the silent master for publication unless you have the necessary rights.
- [Mapillary](https://www.mapillary.com/) images by mly_aus04, cropped and
  colour graded, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
  Image IDs are listed in `austin.json`. Keep the adapted imagery under the same license.
- Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
  (ODbL), OpenFreeMap, West Kite, Austin Transportation public camera records
  and [snapshot](https://cctv.austinmobility.io/image/124.jpg), and public-domain US
  outline from [Natural Earth](https://www.naturalearthdata.com/).
- Inter and IBM Plex Mono via Google Fonts (SIL Open Font License).
