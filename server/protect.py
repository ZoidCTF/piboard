"""UniFi Protect doorbell, straight from a UniFi console (UDM, Cloud Key, NVR),
for homes without Home Assistant.

Logs in as a local UniFi OS user (`unifi_protect` in config.json; a view-only
Protect role is enough) and reads Protect's own API. It produces the same
summary as homeassistant.home(), with only the doorbell filled in, so the page
treats both alike: a ring takes over the card panel, a package left at the door
shows a notice, and snapshots come through /api/camera/<name>. The password
stays on the server.
"""

import http.cookiejar
import json
import ssl
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

DEFAULTS = {
    "url": "",              # the console, e.g. https://192.168.1.1
    "username": "",
    "password": "",
    "doorbell": "",         # camera name; empty means the first doorbell Protect has
    "package_minutes": 1,   # how often to look for package detections
}

_lock = threading.Lock()
_state = {"opener": None, "csrf": None, "packages_at": 0.0, "package": None}


def settings(cfg):
    return {**DEFAULTS, **cfg.get("unifi_protect", {})}


def enabled(cfg):
    p = cfg.get("unifi_protect") or {}
    return bool(p.get("url") and p.get("username") and p.get("password"))


def _opener():
    # Consoles use a self-signed certificate; this only ever talks to the one on the LAN.
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx),
                                       urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def _login(p):
    opener = _opener()
    body = json.dumps({"username": p["username"], "password": p["password"], "rememberMe": True}).encode()
    req = urllib.request.Request(p["url"].rstrip("/") + "/api/auth/login", data=body,
                                 headers={"Content-Type": "application/json"})
    with opener.open(req, timeout=15) as resp:
        csrf = resp.headers.get("X-Updated-CSRF-Token") or resp.headers.get("X-CSRF-Token")
    _state["opener"], _state["csrf"] = opener, csrf


def _get(p, path, timeout=10):
    """GET a Protect API path; logs in first, and again once if the session has expired."""
    with _lock:
        for attempt in (1, 2):
            if _state["opener"] is None:
                _login(p)
            headers = {"X-CSRF-Token": _state["csrf"]} if _state["csrf"] else {}
            req = urllib.request.Request(p["url"].rstrip("/") + "/proxy/protect/api" + path, headers=headers)
            try:
                with _state["opener"].open(req, timeout=timeout) as resp:
                    return resp.read(), resp.headers.get("Content-Type", "")
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403) and attempt == 1:
                    _state["opener"] = None
                    continue
                raise


def _iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat() if ms else None


def _doorbell(p):
    cams = json.loads(_get(p, "/cameras")[0])
    bells = [c for c in cams if (c.get("featureFlags") or {}).get("isDoorbell")]
    if p["doorbell"]:
        bells = [c for c in bells if c.get("name") == p["doorbell"]]
    if not bells:
        raise ValueError(f"no doorbell{' named ' + p['doorbell'] if p['doorbell'] else ''} in UniFi Protect")
    return bells[0]


def _last_package(p, cam_id):
    """Start time (ms) of the most recent package detection in the last 6 hours, checked
    every package_minutes; packages are news for hours, not seconds."""
    if time.monotonic() - _state["packages_at"] >= p["package_minutes"] * 60:
        now = int(time.time() * 1000)
        events = json.loads(_get(p, f"/events?start={now - 6 * 3600_000}&end={now}"
                                    f"&types=smartDetectZone&limit=100")[0])
        hits = [e.get("start") or 0 for e in events
                if e.get("camera") == cam_id and "package" in (e.get("smartDetectTypes") or [])]
        _state["package"] = max(hits) if hits else None
        _state["packages_at"] = time.monotonic()
    return _state["package"]


def home(cfg):
    p = settings(cfg)
    cam = _doorbell(p)
    flags = cam.get("featureFlags") or {}
    out = {"climate": [], "co2": None, "co2_limit": 1000, "pm25": None, "pm25_limit": 25,
           "leaks": [], "doors": [], "ovens": [], "alarm": None, "chargers": [], "batteries": [],
           "alerts": [], "doorbell": {"camera": True, "package_camera": bool(flags.get("hasPackageCamera"))}}
    if cam.get("lastRing"):
        out["doorbell"]["ring"] = _iso(cam["lastRing"])
    try:
        pkg = _last_package(p, cam["id"])
    except (OSError, ValueError):
        pkg = _state["package"]   # keep the last answer; the ring matters more
    if pkg:
        out["doorbell"]["package"] = _iso(pkg)
    if cam.get("state") and cam["state"] != "CONNECTED":
        out["alerts"].append({"text": f"{cam.get('name') or 'Doorbell'} offline", "level": "warn"})
    return out


def camera_snapshot(cfg, name):
    """JPEG bytes and type for 'camera' (the doorbell) or 'package_camera'."""
    p = settings(cfg)
    cam = _doorbell(p)
    ts = int(time.time() * 1000)
    if name == "package_camera":
        if not (cam.get("featureFlags") or {}).get("hasPackageCamera"):
            return None
        return _get(p, f"/cameras/{cam['id']}/package-snapshot?ts={ts}&force=true", timeout=15)
    return _get(p, f"/cameras/{cam['id']}/snapshot?ts={ts}&force=true", timeout=15)
