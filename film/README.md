# Swanveillance — Find the footage

56-second narrated concept film, not a recording of the console. The Austin test
returned 45 businesses, 24 street views and 8 public camera records. Vision was
off. The illustrated collision, angles and call plan are hypothetical. The city
directory links to a public image; it does not establish that any video was saved.

Use Python 3.11 or 3.12 and FFmpeg with libx264. Set `MAPILLARY_TOKEN` in the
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
python "$film/voice.py"
python "$film/film.py" 2 14.8 30 38.9 44  # optional stills, in seconds
python "$film/film.py"
python "$film/sound.py"
```

The output is `Swanveillance-Replay.mp4` (1080p30, stereo, selectable English
captions). `Swanveillance.srt` can also be uploaded separately. The included geometry
uses metre offsets from the public test coordinate, not a client case.
To reconstruct it, pass the original Austin case JSON and normalized OSM ways
JSON as two positional arguments to `prepare.py`.

## Media credits

- [Iron Bacon](https://incompetech.com/music/royalty-free/mp3-royaltyfree/Iron%20Bacon.mp3)
  by Kevin MacLeod (incompetech.com), mixed with original sound effects,
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- Narration generated locally with [Kokoro ONNX](https://github.com/thewh1teagle/kokoro-onnx),
  using a blend of the `am_michael` and `am_fenrir` voice presets.
- [Mapillary](https://www.mapillary.com/) images by mly_aus04, cropped and
  colour graded, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
  Image IDs are listed in `austin.json`. Keep the adapted imagery under the same license.
- Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
  (ODbL), Austin Transportation public camera records, and public-domain US
  outline from [Natural Earth](https://www.naturalearthdata.com/).
- Inter and IBM Plex Mono via Google Fonts (SIL Open Font License).
