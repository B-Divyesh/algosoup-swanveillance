"""Outbound HTTP with an identifying User-Agent and a small on-disk cache.

Public feeds (OSM, DOT camera lists) are cached so that repeated sweeps of the
same area are fast and polite to the services we depend on.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from typing import Any, Optional

import requests

from . import config

_session = requests.Session()
_session.headers.update({"User-Agent": config.USER_AGENT, "Accept-Language": "en"})
_lock = threading.Lock()

# Some state 511 sites only answer browser-like clients.
BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


class FetchError(RuntimeError):
    pass


def _cache_path(key: str):
    return config.CACHE_DIR / (hashlib.sha1(key.encode("utf-8")).hexdigest() + ".json")


def cache_get(key: str, ttl: float) -> Optional[Any]:
    path = _cache_path(key)
    try:
        if time.time() - path.stat().st_mtime > ttl:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def cache_put(key: str, value: Any) -> None:
    path = _cache_path(key)
    tmp = path.with_suffix(".tmp%d" % threading.get_ident())
    try:
        tmp.write_text(json.dumps(value), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def request(method: str, url: str, *, params=None, data=None, headers=None, timeout: float = 20.0) -> requests.Response:
    try:
        resp = _session.request(method, url, params=params, data=data, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        raise FetchError(f"{type(exc).__name__} for {url.split('?')[0]}") from exc
    if resp.status_code >= 400:
        raise FetchError(f"HTTP {resp.status_code} from {url.split('?')[0]}")
    return resp


def get_json(url: str, *, params=None, headers=None, timeout: float = 20.0, ttl: float = 0.0, cache_key: str = "") -> Any:
    """GET a JSON document. With ttl > 0 the parsed result is cached on disk."""
    key = cache_key or (url + "?" + json.dumps(params or {}, sort_keys=True))
    if ttl > 0:
        hit = cache_get(key, ttl)
        if hit is not None:
            return hit
    resp = request("GET", url, params=params, headers=headers, timeout=timeout)
    try:
        value = resp.json()
    except ValueError as exc:
        raise FetchError(f"Non-JSON reply from {url.split('?')[0]}") from exc
    if ttl > 0:
        cache_put(key, value)
    return value


def get_text(url: str, *, params=None, headers=None, timeout: float = 20.0) -> str:
    return request("GET", url, params=params, headers=headers, timeout=timeout).text


def get_bytes(url: str, *, params=None, headers=None, timeout: float = 30.0) -> bytes:
    return request("GET", url, params=params, headers=headers, timeout=timeout).content
