"""Configuration: everything comes from the environment (or a local .env file).

No key is required to run. Each key switches on one more layer:

  ANTHROPIC_API_KEY   camera detection on street-level imagery (Claude vision)
  MAPILLARY_TOKEN     free street-level imagery (mapillary.com/dashboard/developers)
  WESTKITE_API_KEY    county parcel records (situs address, owner of record) and business listings
  GOOGLE_MAPS_KEY     rooftop reverse geocoding
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
CASES_DIR = DATA_DIR / "cases"
WEB_DIR = ROOT / "web"


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


_load_dotenv(ROOT / ".env")

for _d in (DATA_DIR, CACHE_DIR, CASES_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY")
MAPILLARY_TOKEN = env("MAPILLARY_TOKEN") or env("MAPILLARY_ACCESS_TOKEN")
GOOGLE_MAPS_KEY = env("GOOGLE_MAPS_KEY") or env("GOOGLE_MAPS_API_KEY")
WESTKITE_API_KEY = env("WESTKITE_API_KEY")

# Claude model used for camera detection. Opus is the default; any current
# vision-capable Claude model id works here.
VISION_MODEL = env("VISION_MODEL", "claude-opus-5-5")
VISION_EFFORT = env("VISION_EFFORT", "low")
VISION_WORKERS = int(env("VISION_WORKERS", "6"))

# Without an API key, camera detection can run through the Claude Code CLI using
# the login already on this machine (set VISION_USE_CLI=0 to forbid that).
CLAUDE_CLI = shutil.which("claude") if env("VISION_USE_CLI", "1") != "0" else None
VISION_CLI_MODEL = env("VISION_CLI_MODEL", "opus")


def vision_backend() -> str:
    """"api" (Anthropic SDK), "cli" (Claude Code login) or "" (off)."""
    if ANTHROPIC_API_KEY:
        return "api"
    return "cli" if CLAUDE_CLI else ""

PORT = int(env("PORT", "8787"))

# Sent on every outbound request. OSM services ask for an identifying User-Agent.
USER_AGENT = env("SWANVEILLANCE_UA", "swanveillance/0.1 (hackathon prototype; footage preservation research)")


def providers() -> dict:
    """Which optional layers are switched on (shown in the UI)."""
    return {
        "vision": bool(vision_backend()),
        "vision_backend": vision_backend(),
        "mapillary": bool(MAPILLARY_TOKEN),
        "google": bool(GOOGLE_MAPS_KEY),
        "westkite": bool(WESTKITE_API_KEY),
        "vision_model": VISION_MODEL if vision_backend() != "cli" else f"claude {VISION_CLI_MODEL} (CLI login)",
    }
