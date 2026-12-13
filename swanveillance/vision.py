"""Camera detection on street-level photos with Claude vision.

Two passes per photo, because a wrong claim costs more than a missed one:

  1. scan    - find every candidate camera in the full photo, with a pixel box
  2. verify  - zoom in on each candidate and ask again, cold; only confirmed
               cameras survive, and the tighter box from the zoom is kept

The evidence image written for each confirmed camera shows the full photo with
the camera boxed plus the zoomed crop, so a reviewer can check it at a glance.
"""
from __future__ import annotations

import base64
import io
import json
import math
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Optional

import anthropic
from PIL import Image, ImageDraw, ImageFont

from . import config, net

# Claude 4.7 and later process images up to 2576 px on the long edge / 4784
# visual tokens. Sending at exactly the size Claude will use means the pixel
# coordinates it returns need no conversion.
MAX_EDGE = 2576
MAX_VISUAL_TOKENS = 4784

SCAN_MIN_CONFIDENCE = 0.30     # candidates below this are not worth a second look
CONFIRM_MIN_CONFIDENCE = 0.60  # verified cameras below this are dropped

CAMERA_TYPES = ["dome", "bullet", "turret", "ptz", "box", "doorbell", "floodlight_cam", "alpr", "traffic", "other"]
MOUNTS = ["building_wall", "eave_or_soffit", "door_frame", "canopy", "pole", "traffic_signal", "fence_or_gate", "other"]

SYSTEM = (
    "You are an imagery analyst working for a personal-injury law firm. After a road crash the firm writes to "
    "nearby property owners asking them to preserve security-camera footage before it is overwritten. Your job is "
    "to find cameras in street-level photos. Every camera you report will be shown to a human reviewer as "
    "evidence, so report only what is actually visible. A wrong claim costs more than a missed one."
)

SCAN_PROMPT = """This street-level photo is {w} x {h} pixels.

Find every surveillance or security camera visible in it: dome, bullet, turret, box or PTZ cameras on walls, \
under eaves and awnings, above doors and garage doors, on shopfronts, on petrol-station canopies and on poles in \
car parks; video doorbells; floodlight cameras; licence-plate readers; cameras on traffic signals.

For each camera give:
- the tight bounding box of the camera device itself, in pixel coordinates of this image (origin top-left)
- what it is mounted on, and a short description of the premises it belongs to (colour, storeys, signage)
- any business name or house number you can read on or next to that premises (empty string if none)
- a confidence between 0 and 1

Do not report lights, motion sensors, alarm bell boxes, loudspeakers, satellite dishes, antennas, utility meters, \
signs or anything you only assume is a camera. If something might be a camera but you cannot tell, include it with \
a confidence below 0.5. If there are no cameras, return an empty list."""

VERIFY_PROMPT = """This is an enlarged crop ({w} x {h} pixels) from a street-level photo. A first pass suggested \
there is a {kind} security camera near the centre of this crop.

Look at the crop on its own merits. Is there really a surveillance or security camera here? Lights, motion \
sensors, alarm boxes, loudspeakers, junction boxes, hinges, signs and image artefacts are not cameras. If you \
cannot make out a camera, say it is not one.

If it is a camera, give the tight bounding box of the camera device in pixel coordinates of this crop."""

_BOX = {"x1": {"type": "integer"}, "y1": {"type": "integer"}, "x2": {"type": "integer"}, "y2": {"type": "integer"}}

SCAN_SCHEMA = {
    "type": "object",
    "properties": {
        "cameras": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    **_BOX,
                    "camera_type": {"type": "string", "enum": CAMERA_TYPES},
                    "mounted_on": {"type": "string", "enum": MOUNTS},
                    "premises_description": {"type": "string"},
                    "visible_text": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "required": ["x1", "y1", "x2", "y2", "camera_type", "mounted_on", "premises_description",
                             "visible_text", "confidence"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["cameras"],
    "additionalProperties": False,
}

VERIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "is_camera": {"type": "boolean"},
        "camera_type": {"type": "string", "enum": CAMERA_TYPES},
        "confidence": {"type": "number"},
        "what_i_see": {"type": "string"},
        **_BOX,
    },
    "required": ["is_camera", "camera_type", "confidence", "what_i_see", "x1", "y1", "x2", "y2"],
    "additionalProperties": False,
}

_client: Optional[anthropic.Anthropic] = None
_client_lock = threading.Lock()
_use_fallbacks = [True]


class VisionError(RuntimeError):
    pass


def client() -> anthropic.Anthropic:
    global _client
    with _client_lock:
        if _client is None:
            _client = anthropic.Anthropic(max_retries=4, timeout=180.0)
        return _client


def resized_size(width: int, height: int, max_edge: int = MAX_EDGE, max_tokens: int = MAX_VISUAL_TOKENS) -> tuple[int, int]:
    """The size Claude resizes an image to before reading it."""
    def fits(w: int, h: int) -> bool:
        return (math.ceil(w / 28) * 28 <= max_edge and math.ceil(h / 28) * 28 <= max_edge
                and math.ceil(w / 28) * math.ceil(h / 28) <= max_tokens)

    if fits(width, height):
        return width, height
    if height > width:
        h, w = resized_size(height, width, max_edge, max_tokens)
        return w, h
    aspect = width / height
    lo, hi = 1, width
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if fits(mid, max(round(mid / aspect), 1)):
            lo = mid
        else:
            hi = mid
    return lo, max(round(lo / aspect), 1)


def load_frame_image(frame: dict) -> Image.Image:
    """Download a frame, apply its crop, and size it exactly as Claude will see it."""
    raw = net.get_bytes(frame["url"], timeout=60)
    img = Image.open(io.BytesIO(raw))
    img.load()
    img = img.convert("RGB")
    crop = frame.get("crop")
    if crop:
        w, h = img.size
        img = img.crop((int(crop[0] * w), int(crop[1] * h), int(crop[2] * w), int(crop[3] * h)))
    target = resized_size(*img.size)
    if target != img.size:
        img = img.resize(target, Image.LANCZOS)
    return img


def _jpeg_b64(img: Image.Image, quality: int = 90) -> str:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return base64.standard_b64encode(buf.getvalue()).decode("ascii")


def _supports_fallbacks(model: str) -> bool:
    return model.startswith(("claude-opus-5", "claude-fable-5", "claude-mythos-5", "claude-sonnet-5-5"))


def _ask_cli(img: Image.Image, prompt: str, schema: dict) -> Optional[dict]:
    """The same structured vision call through the Claude Code CLI, using the
    login already on this machine. Slower than the API; meant for when no API
    key is configured."""
    message = {"type": "user", "message": {"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _jpeg_b64(img)}},
        {"type": "text", "text": prompt},
    ]}}
    cmd = [config.CLAUDE_CLI, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
           "--model", config.VISION_CLI_MODEL, "--effort", config.VISION_EFFORT, "--system-prompt", SYSTEM,
           "--tools", "", "--json-schema", json.dumps(schema), "--strict-mcp-config", "--no-session-persistence",
           "--disable-slash-commands"]
    try:
        proc = subprocess.run(cmd, input=json.dumps(message) + "\n", capture_output=True, text=True, timeout=300,
                              cwd=tempfile.gettempdir())
    except subprocess.TimeoutExpired as exc:
        raise VisionError("Claude CLI timed out on a photo.") from exc
    except OSError as exc:
        raise VisionError(f"Claude CLI could not be started: {exc}") from exc
    result = None
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "result":
            result = event
    if result is None:
        raise VisionError(f"Claude CLI gave no result (exit {proc.returncode}): {(proc.stderr or proc.stdout)[-200:].strip()}")
    if result.get("is_error"):
        raise VisionError(f"Claude CLI error: {str(result.get('result'))[:200]}")
    structured = result.get("structured_output")
    if isinstance(structured, dict):
        return structured
    text = str(result.get("result") or "").strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1] if "\n" in text else text.strip("`")
        text = text.rsplit("```", 1)[0]
    start, end = text.find("{"), text.rfind("}")
    try:
        return json.loads(text[start:end + 1])
    except ValueError as exc:
        raise VisionError("Claude CLI returned unreadable output.") from exc


def _ask(img: Image.Image, prompt: str, schema: dict) -> Optional[dict]:
    """One structured vision call. Returns None if the model declined."""
    if config.vision_backend() == "cli":
        return _ask_cli(img, prompt, schema)
    kwargs = dict(
        model=config.VISION_MODEL,
        max_tokens=16000,
        system=SYSTEM,
        output_config={"effort": config.VISION_EFFORT, "format": {"type": "json_schema", "schema": schema}},
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _jpeg_b64(img)}},
                {"type": "text", "text": prompt},
            ],
        }],
    )
    try:
        resp = None
        if _use_fallbacks[0] and _supports_fallbacks(config.VISION_MODEL):
            try:
                # If a safety classifier declines, the API re-runs the request on a fallback model.
                resp = client().beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
            except anthropic.BadRequestError:
                _use_fallbacks[0] = False
        if resp is None:
            resp = client().messages.create(**kwargs)
    except anthropic.AuthenticationError as exc:
        raise VisionError("Claude API key was rejected. Check ANTHROPIC_API_KEY.") from exc
    except anthropic.RateLimitError as exc:
        raise VisionError("Claude API rate limit hit; lower VISION_WORKERS or retry.") from exc
    except anthropic.APIStatusError as exc:
        raise VisionError(f"Claude API error {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise VisionError("Could not reach the Claude API.") from exc

    if resp.stop_reason == "refusal":
        return None
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        return json.loads(text)
    except ValueError as exc:
        raise VisionError(f"Claude returned unreadable output (stop_reason={resp.stop_reason}).") from exc


def _clamp_box(box: dict, w: int, h: int) -> Optional[tuple[int, int, int, int]]:
    try:
        x1, y1, x2, y2 = (int(box[k]) for k in ("x1", "y1", "x2", "y2"))
    except (KeyError, TypeError, ValueError):
        return None
    x1, x2 = sorted((max(0, min(w, x1)), max(0, min(w, x2))))
    y1, y2 = sorted((max(0, min(h, y1)), max(0, min(h, y2))))
    if x2 - x1 < 2 or y2 - y1 < 2:
        return None
    return x1, y1, x2, y2


def scan(img: Image.Image) -> list[dict]:
    """First pass: candidate cameras in the full photo."""
    w, h = img.size
    data = _ask(img, SCAN_PROMPT.format(w=w, h=h), SCAN_SCHEMA)
    out = []
    for cam in (data or {}).get("cameras", []):
        box = _clamp_box(cam, w, h)
        conf = float(cam.get("confidence") or 0.0)
        if box is None or conf < SCAN_MIN_CONFIDENCE:
            continue
        out.append({
            "box": box,
            "camera_type": cam.get("camera_type", "other"),
            "mounted_on": cam.get("mounted_on", "other"),
            "premises_description": (cam.get("premises_description") or "").strip(),
            "visible_text": (cam.get("visible_text") or "").strip(),
            "scan_confidence": round(max(0.0, min(1.0, conf)), 2),
        })
    return out


def zoom_region(box: tuple[int, int, int, int], w: int, h: int) -> tuple[int, int, int, int]:
    """Square-ish region around a box: the camera plus enough context to judge it."""
    x1, y1, x2, y2 = box
    side = max(6 * max(x2 - x1, y2 - y1), 260)
    side = min(side, w, h)
    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    left = int(max(0, min(w - side, cx - side / 2.0)))
    top = int(max(0, min(h - side, cy - side / 2.0)))
    return left, top, left + int(side), top + int(side)


def verify(img: Image.Image, cand: dict) -> Optional[dict]:
    """Second pass on a zoomed crop. Returns the confirmed detection or None."""
    w, h = img.size
    left, top, right, bottom = zoom_region(cand["box"], w, h)
    crop = img.crop((left, top, right, bottom))
    scale = 1.0
    if max(crop.size) < 900:
        scale = 900.0 / max(crop.size)
        crop = crop.resize((round(crop.size[0] * scale), round(crop.size[1] * scale)), Image.LANCZOS)
    cw, ch = crop.size
    data = _ask(crop, VERIFY_PROMPT.format(w=cw, h=ch, kind=cand["camera_type"].replace("_", " ")), VERIFY_SCHEMA)
    if not data or not data.get("is_camera"):
        return None
    conf = max(0.0, min(1.0, float(data.get("confidence") or 0.0)))
    if conf < CONFIRM_MIN_CONFIDENCE:
        return None
    box = cand["box"]
    refined = _clamp_box(data, cw, ch)
    if refined:
        rx1, ry1, rx2, ry2 = refined
        mapped = (left + rx1 / scale, top + ry1 / scale, left + rx2 / scale, top + ry2 / scale)
        # The verifier may have confirmed a different object that happens to be in the same
        # crop (a real camera next to the floodlight we asked about). Accept only a box that
        # lands on the candidate, allowing for the candidate box being loose by its own size.
        bw, bh = box[2] - box[0], box[3] - box[1]
        ox = min(mapped[2], box[2] + bw) - max(mapped[0], box[0] - bw)
        oy = min(mapped[3], box[3] + bh) - max(mapped[1], box[1] - bh)
        if ox <= 0 or oy <= 0:
            return None
        box = tuple(int(round(v)) for v in mapped)
    return {
        **cand,
        "box": box,
        "camera_type": data.get("camera_type") or cand["camera_type"],
        "confidence": round(conf, 2),
        "what_i_see": (data.get("what_i_see") or "").strip(),
        "zoom_region": (left, top, right, bottom),
    }


# --------------------------------------------------------------------------- evidence images

AMBER = (245, 166, 35)
INK = (11, 14, 20)
PAPER = (236, 240, 245)


def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


def _brackets(draw: ImageDraw.ImageDraw, box, colour, width: int, arm: int) -> None:
    x1, y1, x2, y2 = box
    for (cx, cy, dx, dy) in ((x1, y1, 1, 1), (x2, y1, -1, 1), (x1, y2, 1, -1), (x2, y2, -1, -1)):
        draw.line([(cx, cy), (cx + dx * arm, cy)], fill=colour, width=width)
        draw.line([(cx, cy), (cx, cy + dy * arm)], fill=colour, width=width)


def render_evidence(img: Image.Image, det: dict, caption: str, path: Path) -> None:
    """Write the evidence image: full photo with the camera boxed, a zoomed inset,
    and a caption strip. `img` is the analysed image the boxes refer to."""
    w, h = img.size
    x1, y1, x2, y2 = det["box"]
    pad = max(6, int(0.004 * max(w, h)))
    frame_box = (max(0, x1 - pad), max(0, y1 - pad), min(w - 1, x2 + pad), min(h - 1, y2 + pad))

    canvas = img.copy()
    draw = ImageDraw.Draw(canvas)
    line = max(3, w // 500)
    draw.rectangle(frame_box, outline=AMBER, width=line)

    # zoomed inset, placed in the bottom corner away from the camera. Tighter than the
    # region used for verification, so that a small camera fills enough of it to be seen.
    side = int(min(w, h, max(4.5 * max(x2 - x1, y2 - y1), 120)))
    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    left = int(max(0, min(w - side, cx - side / 2.0)))
    top = int(max(0, min(h - side, cy - side / 2.0)))
    right, bottom = left + side, top + side
    inset_side = int(min(w, h) * 0.42)
    inset = img.crop((left, top, right, bottom)).resize((inset_side, inset_side), Image.LANCZOS)
    idraw = ImageDraw.Draw(inset)
    s = inset_side / float(right - left)
    ibox = ((x1 - left) * s, (y1 - top) * s, (x2 - left) * s, (y2 - top) * s)
    ipad = 10
    ibox = (max(2, ibox[0] - ipad), max(2, ibox[1] - ipad), min(inset_side - 3, ibox[2] + ipad), min(inset_side - 3, ibox[3] + ipad))
    _brackets(idraw, ibox, AMBER, max(3, inset_side // 160), max(14, inset_side // 14))
    margin = max(12, w // 120)
    ix = margin if (x1 + x2) / 2.0 > w / 2.0 else w - inset_side - margin
    iy = h - inset_side - margin
    draw.rectangle((ix - 3, iy - 3, ix + inset_side + 2, iy + inset_side + 2), fill=INK, outline=AMBER, width=3)
    canvas.paste(inset, (ix, iy))
    # leader line from the box to the inset
    draw.line([((frame_box[0] + frame_box[2]) / 2.0, frame_box[3]), (ix + inset_side / 2.0, iy - 3)], fill=AMBER, width=max(2, line - 1))

    label = f"CAMERA  {det['camera_type'].replace('_', ' ')}  {int(round(det['confidence'] * 100))}%"
    font = _font(max(16, w // 90))
    tb = draw.textbbox((0, 0), label, font=font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    lx = min(max(0, frame_box[0]), w - tw - 12)
    ly = frame_box[1] - th - 12 if frame_box[1] - th - 12 > 0 else frame_box[3] + 4
    draw.rectangle((lx, ly, lx + tw + 12, ly + th + 10), fill=AMBER)
    draw.text((lx + 6, ly + 3), label, fill=INK, font=font)

    # caption strip
    cfont = _font(max(15, w // 100))
    strip_h = int(cfont.size * 2.2) if hasattr(cfont, "size") else 36
    out = Image.new("RGB", (w, h + strip_h), INK)
    out.paste(canvas, (0, 0))
    ImageDraw.Draw(out).text((margin, h + strip_h * 0.25), caption, fill=PAPER, font=cfont)
    path.parent.mkdir(parents=True, exist_ok=True)
    out.save(path, format="JPEG", quality=88)
