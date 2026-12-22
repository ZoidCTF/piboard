"""Hourly chime: the last phrase of the Westminster Quarters, then one bong per hour.

Off unless config.json has "chime": {"enabled": true}. The sound is made here, so
there is no audio file to ship. It plays through PipeWire (pw-play) as the user
logged in to the desktop, at whatever volume the Pi is set to.
"""

import array
import logging
import math
import os
import subprocess
import sys
import time
import wave
from datetime import datetime

DEFAULTS = {"enabled": False, "start": "08:00", "end": "21:00"}
RATE = 22050
B4, FS5, GS5, E5, E4 = 493.88, 739.99, 830.61, 659.25, 329.63
PARTIALS = ((1, 1, 1.2), (2, .5, 1.8), (2.4, .25, 2.5), (3, .2, 3), (4.1, .1, 5))   # pitch, level, decay
LATE = 30   # seconds past the hour after which a chime is skipped

log = logging.getLogger("piboard")


def settings(cfg):
    return {**DEFAULTS, **(cfg.get("chime") or {})}


def _minutes(hhmm):
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def rings_at(hour, start, end):
    """Whether to chime on this hour (0-23); both ends count, and the range may cross midnight."""
    at, first, last = hour * 60, _minutes(start), _minutes(end)
    return first <= at <= last if first <= last else at >= first or at <= last


def due(before, now, start, end):
    """Whether the hour turned between two checks, only just, and it's one that chimes."""
    turned = (before.date(), before.hour) != (now.date(), now.hour)
    return turned and now.minute == 0 and now.second < LATE and rings_at(now.hour, start, end)


def _bell(freq, length, level, decay):
    out = []
    for i in range(int(length * RATE)):
        t = i / RATE
        env = level * min(1, t / 0.004) * min(1, (length - t) / 0.3)
        out.append(env * sum(a * math.exp(-d * decay * t) * math.sin(2 * math.pi * freq * k * t)
                             for k, a, d in PARTIALS))
    return out


def render(path, bongs):
    """Write the chime for this many bongs as a mono WAV."""
    notes = [(0.4 + i * 0.75, _bell(f, 2.6, .8, 1.3)) for i, f in enumerate((B4, FS5, GS5, E5))]
    bong = _bell(E4, 3.2, 1.0, 1.0)
    notes += [(4.6 + i * 1.7, bong) for i in range(bongs)]
    mix = [0.0] * int(RATE * (notes[-1][0] + 3.4))
    for start, note in notes:
        at = int(start * RATE)
        for i, v in enumerate(note):
            mix[at + i] += v
    peak = max(map(abs, mix))
    pcm = array.array("h", (int(27000 * v / peak) for v in mix))
    if sys.byteorder == "big":
        pcm.byteswap()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())


def play(cache_dir, hour):
    bongs = hour % 12 or 12
    path = cache_dir / f"chime-{bongs:02}.wav"
    if not path.exists():
        tmp = path.with_suffix(".tmp")
        render(tmp, bongs)
        os.replace(tmp, path)
    env = dict(os.environ)
    if hasattr(os, "getuid"):   # a system service isn't told where the desktop's sound server is
        env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    subprocess.run(["pw-play", str(path)], env=env, check=True, timeout=60,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def run(cfg, cache_dir, tz):
    """Chime on the hour, forever (run in a thread)."""
    s = settings(cfg)
    log.info("Hourly chime on, %s to %s", s["start"], s["end"])
    before = datetime.now(tz)
    while True:
        # Short sleeps, so a clock corrected after boot doesn't throw it off.
        left = 3600 - before.minute * 60 - before.second - before.microsecond / 1e6
        time.sleep(min(left + 0.01, 20))
        now = datetime.now(tz)
        if due(before, now, s["start"], s["end"]):
            try:
                play(cache_dir, now.hour)
            except (OSError, subprocess.SubprocessError) as exc:
                detail = getattr(exc, "stderr", None) or b""
                log.warning("chime failed: %s %s", exc, detail.decode(errors="replace").strip())
        before = now
