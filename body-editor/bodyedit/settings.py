"""App settings kept between runs, in %LOCALAPPDATA%\\BodyShapeEditor\\settings.json.

A missing, unreadable or odd file never stops the app: the defaults are used and the
problem is logged. Values are clamped to the ranges the app accepts.
"""
import json
import logging
import os

from .logs import APP

log = logging.getLogger("bodyedit")

DEFAULTS = {
    "compress_triangles": 26500,
    "compress_texture": 2048,
}
RANGES = {
    "compress_triangles": (1000, 1_000_000),
}
TEXTURE_SIZES = (1024, 2048, 4096)

_cache = None


def path():
    if os.environ.get("BODYEDIT_SETTINGS"):
        return os.environ["BODYEDIT_SETTINGS"]
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, APP, "settings.json")


def _clean(key, value):
    default = DEFAULTS[key]
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    if key in RANGES:
        lo, hi = RANGES[key]
        value = min(hi, max(lo, value))
    if key == "compress_texture" and value not in TEXTURE_SIZES:
        return default
    return value


def load():
    global _cache
    data = dict(DEFAULTS)
    p = path()
    try:
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                for k in DEFAULTS:
                    if k in raw:
                        data[k] = _clean(k, raw[k])
    except Exception as e:   # a broken file must not stop the app
        log.warning("Settings file %s couldn't be read (%s); using defaults", p, e)
    _cache = data
    return dict(data)


def get(key):
    if _cache is None:
        load()
    return _cache.get(key, DEFAULTS[key])


def save(values):
    """Store the given keys (others keep their value). Returns True when written."""
    global _cache
    if _cache is None:
        load()
    for k, v in values.items():
        if k in DEFAULTS:
            _cache[k] = _clean(k, v)
    p = path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(_cache, fh, indent=2)
        os.replace(tmp, p)
        log.info("Settings saved: %s", _cache)
        return True
    except Exception as e:
        log.warning("Settings couldn't be saved to %s (%s); they last until the app closes", p, e)
        return False
