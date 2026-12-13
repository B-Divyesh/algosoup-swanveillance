#!/usr/bin/env python3
"""Swanveillance server.

    python server.py            then open http://localhost:8787

Serves the web console and a small JSON API:

  GET  /api/config                 which optional layers are switched on
  POST /api/sweep                  {lat, lon, radius_m?, max_images?} -> {id}
  GET  /api/sweep/<id>?v=<n>       sweep state (or {"unchanged": true})
  POST /api/review                 {id, premises_id, review}
  GET  /api/cases                  saved sweeps
  GET  /api/cases/<id>             one saved sweep
  GET  /evidence/<id>/<file>       evidence images
"""
from __future__ import annotations

import json
import math
import mimetypes
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from swanveillance import config, dot, pipeline

MAX_BODY = 64 * 1024


def _inside(base: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


class Handler(BaseHTTPRequestHandler):
    server_version = "Swanveillance/0.1"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet: the console shows progress
        if "/api/sweep/" not in str(args[0] if args else ""):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    # -- responses
    def _send(self, code: int, body: bytes, ctype: str, cache: str = "no-store") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        body = obj.encode("utf-8") if isinstance(obj, str) else json.dumps(obj).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def _file(self, base: Path, rel: str, cache: str = "no-store") -> None:
        path = base / rel
        if not _inside(base, path) or not path.is_file():
            self._json({"error": "not found"}, 404)
            return
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self._send(200, path.read_bytes(), ctype, cache)

    def _body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    # -- routes
    def do_GET(self) -> None:
        url = urlparse(self.path)
        path = url.path
        if path in ("/", "/index.html"):
            return self._file(config.WEB_DIR, "index.html")
        if path.startswith("/web/"):
            return self._file(config.WEB_DIR, path[len("/web/"):])
        if path.startswith("/evidence/"):
            return self._file(config.CASES_DIR, path[len("/evidence/"):], cache="max-age=3600")
        if path == "/api/hold" and config.env("SWANVEILLANCE_DEV"):
            # Dev aid: delays the page's load event so a headless screenshot captures a finished sweep.
            import time as _t
            _t.sleep(min(30.0, max(0.0, float(parse_qs(url.query).get("s", ["5"])[0] or 5))))
            return self._send(200, b"/* held */", "application/javascript; charset=utf-8")
        if path == "/api/config":
            return self._json({**config.providers(), "covered_states": dot.COVERED_STATES})
        if path == "/api/cases":
            return self._json({"cases": pipeline.list_cases()})
        if path.startswith("/api/cases/"):
            return self._file(config.CASES_DIR, path[len("/api/cases/"):].strip("/") + "/case.json")
        if path.startswith("/api/sweep/"):
            job_id = path[len("/api/sweep/"):].strip("/")
            job = pipeline.get(job_id)
            if not job:
                return self._file(config.CASES_DIR, job_id + "/case.json")
            seen = parse_qs(url.query).get("v", [""])[0]
            if seen and seen == str(job.version):
                return self._json({"unchanged": True, "status": job.status, "version": job.version})
            return self._json(job.snapshot())
        self._json({"error": "not found"}, 404)

    def _same_origin_json(self) -> bool:
        """POSTs start work that costs money, so only the console itself may send them."""
        local = {f"localhost:{config.PORT}", f"127.0.0.1:{config.PORT}"}
        if (self.headers.get("Host") or "") not in local:
            return False
        origin = self.headers.get("Origin")
        if origin and origin not in {f"http://{h}" for h in local}:
            return False
        return (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() == "application/json"

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if not self._same_origin_json():
            return self._json({"error": "forbidden"}, 403)
        data = self._body()
        if path == "/api/sweep":
            try:
                lat, lon = float(data["lat"]), float(data["lon"])
                radius = float(data.get("radius_m", 100))
                max_images = int(data.get("max_images", 24))
            except (KeyError, TypeError, ValueError, OverflowError):
                return self._json({"error": "lat and lon are required numbers"}, 400)
            if not all(math.isfinite(v) for v in (lat, lon, radius)):
                return self._json({"error": "numbers must be finite"}, 400)
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                return self._json({"error": "coordinates out of range"}, 400)
            radius = min(max(radius, 30.0), 300.0)
            max_images = min(max(max_images, 1), 80)
            job = pipeline.start(lat, lon, radius, max_images)
            return self._json({"id": job.id})
        if path == "/api/review":
            ok = pipeline.set_review(str(data.get("id", "")), str(data.get("premises_id", "")), str(data.get("review", "")))
            return self._json({"ok": ok}, 200 if ok else 400)
        self._json({"error": "not found"}, 404)


def main() -> None:
    mimetypes.add_type("application/javascript", ".js")
    server = ThreadingHTTPServer(("127.0.0.1", config.PORT), Handler)
    server.daemon_threads = True
    p = config.providers()
    print(f"Swanveillance  http://localhost:{config.PORT}")
    print(f"  camera detection (Claude vision): {'on, ' + p['vision_model'] if p['vision'] else 'OFF  set ANTHROPIC_API_KEY'}")
    print(f"  street-level imagery (Mapillary): {'on' if p['mapillary'] else 'OFF  set MAPILLARY_TOKEN'}")
    print(f"  parcels + businesses (West Kite): {'on' if p['westkite'] else 'off  set WESTKITE_API_KEY'}")
    print(f"  Google geocoding (optional):      {'on' if p['google'] else 'off'}")
    print(f"  public traffic cameras:           on ({', '.join(dot.COVERED_STATES)})")
    if "--no-prewarm" not in sys.argv:
        threading.Thread(target=dot.prewarm, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()
