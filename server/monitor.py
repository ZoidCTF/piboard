"""Set the monitor's own volume and brightness over the HDMI cable (DDC/CI).

Off unless config.json's "monitor" section has numbers (0-100). Each value is sent
when the server starts and when night mode begins or ends, not in between, so the
monitor's buttons still work. Needs a monitor that speaks DDC/CI (the Raspberry Pi
Monitor does) and access to /dev/i2c-* (Raspberry Pi OS gives its first user that).
"""

import glob
import logging
import os
import time
from datetime import datetime

DEFAULTS = {"volume": None, "brightness": None, "night_brightness": None}
NIGHT = {"start": "22:00", "end": "06:00"}   # as in app.py's CLIENT_DEFAULTS
CODES = {"brightness": 0x10, "volume": 0x62}  # VESA MCCS control codes
DDC_ADDRESS = 0x37
I2C_SLAVE = 0x0703   # ioctl from linux/i2c-dev.h

log = logging.getLogger("piboard")


def settings(cfg):
    return {**DEFAULTS, **(cfg.get("monitor") or {})}


def enabled(cfg):
    return any(settings(cfg)[k] is not None for k in DEFAULTS)


def is_night(now, start, end):
    """Same rule as updateNight() in web/app.js."""
    t = now.hour * 60 + now.minute
    start, end = (int(h) * 60 + int(m) for h, m in (start.split(":"), end.split(":")))
    return start <= t < end if start <= end else t >= start or t < end


def wanted(cfg, now):
    """The values the monitor should have now, leaving out what isn't configured."""
    s, n = settings(cfg), {**NIGHT, **(cfg.get("night") or {})}
    brightness = s["brightness"]
    if s["night_brightness"] is not None and is_night(now, n["start"], n["end"]):
        brightness = s["night_brightness"]
    values = {"volume": s["volume"], "brightness": brightness}
    return {k: max(0, min(100, int(v))) for k, v in values.items() if v is not None}


def packet(*body):
    """A DDC/CI message from the host: source, length, body, checksum."""
    msg = bytes([0x51, 0x80 | len(body), *body])
    check = DDC_ADDRESS << 1
    for b in msg:
        check ^= b
    return msg + bytes([check])


def parse_reply(reply, code):
    """The current value out of a "get" reply, or None if it's garbled or unsupported."""
    check = 0x50
    for b in reply[:10]:
        check ^= b
    if len(reply) != 11 or check != reply[10] or reply[2] != 0x02 or reply[3] != 0 or reply[4] != code:
        return None
    return reply[8] << 8 | reply[9]


def bus():
    """The I2C device behind the connected HDMI port."""
    for status in sorted(glob.glob("/sys/class/drm/card*-HDMI*/status")):
        with open(status) as f:
            if f.read().strip() == "connected":
                return "/dev/" + os.path.basename(os.path.realpath(os.path.join(os.path.dirname(status), "ddc")))
    raise OSError("no monitor connected over HDMI")


def set_value(name, value):
    """Set one control and read it back. The bus is slow and drops messages, so retry."""
    import fcntl   # Linux only
    code, got = CODES[name], None
    fd = os.open(bus(), os.O_RDWR)
    try:
        fcntl.ioctl(fd, I2C_SLAVE, DDC_ADDRESS)
        for _ in range(5):
            try:
                os.write(fd, packet(0x03, code, value >> 8, value & 0xFF))
                time.sleep(0.2)
                os.write(fd, packet(0x01, code))
                time.sleep(0.07)
                got = parse_reply(os.read(fd, 11), code)
            except OSError as exc:
                got = exc
            if got == value:
                return
            time.sleep(0.2)
    finally:
        os.close(fd)
    raise OSError(f"monitor didn't take {name} {value} (last reply: {got})")


def run(cfg, tz):
    """Keep the monitor on the configured values, forever (run in a thread)."""
    done, failed = {}, None
    while True:
        try:
            for name, value in wanted(cfg, datetime.now(tz)).items():
                if done.get(name) != value:
                    set_value(name, value)
                    done[name] = value
                    log.info("Monitor %s set to %d", name, value)
            failed = None
        except (OSError, ImportError) as exc:
            if str(exc) != failed:   # it retries every 20 s: log each problem once
                failed = str(exc)
                log.warning("monitor: %s", exc)
        time.sleep(20)
