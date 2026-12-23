"""Calendar grid from one or more iCal feeds (e.g. Google's secret iCal address).

Named ical rather than calendar so it doesn't shadow the stdlib module.
"""

import logging
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events
import x_wr_timezone

from sources import http_get

ROOT = Path(__file__).resolve().parent.parent
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}")   # only plain hex colours reach the page's style attribute

log = logging.getLogger("piboard")


def fmt_time(t):
    """7:30am / 12:00pm."""
    return f"{t.hour % 12 or 12}:{t.minute:02d}{'am' if t.hour < 12 else 'pm'}"


def grid_start(today):
    """The Sunday that starts the current week."""
    return today - timedelta(days=(today.weekday() + 1) % 7)


def holiday_titles(opts):
    """Title function for Google's public holiday feeds (e.g. Holidays in Canada).

    Keeps public holidays that apply in opts["region"] (or everywhere), plus any
    observances named in opts["observances"]; returns None for everything else.
    Strips Google's " (regional holiday)" suffix and applies opts["rename"].
    The feed's DESCRIPTION starts "Public holiday[ in A, B, ...]" or "Observance ...".
    """
    region = opts.get("region")
    keep = {o.lower() for o in opts.get("observances", [])}
    rename = opts.get("rename", {})

    def title_for(ev):
        title = re.sub(r"\s*\(regional holiday\)$", "", str(ev.get("SUMMARY", "")).strip())
        first_line = str(ev.get("DESCRIPTION", "")).split("\n")[0].strip()
        if first_line.startswith("Public holiday"):
            places = first_line.partition(" in ")[2]
            if region and places and region not in places:
                return None
        elif title.lower() not in keep:
            return None
        return rename.get(title, title)

    return title_for


def expand(cal, start, end, tz, title_for=None, color=None):
    """Yield (day, entry) for every day an event touches within [start, end).

    title_for, if given, maps an event to its displayed title (or None to skip it)
    and marks the entries as holidays. color, if given, tags the entries with
    their calendar's colour.
    """
    win_start = datetime.combine(start, time.min, tz)
    win_end = datetime.combine(end, time.min, tz)
    for ev in recurring_ical_events.of(cal).between(win_start, win_end):
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        if title_for:
            title = title_for(ev)
            if title is None:
                continue
            extra = {"holiday": True}
        else:
            title = str(ev.get("SUMMARY", "")).strip() or "(No title)"
            extra = {"colors": [color]} if color else {}
        extra["_uid"] = str(ev.get("UID", ""))
        s = ev["DTSTART"].dt
        e = ev["DTEND"].dt if "DTEND" in ev else None
        if e is None and "DURATION" in ev:
            e = s + ev["DURATION"].dt

        if isinstance(s, datetime):
            s = s.replace(tzinfo=tz) if s.tzinfo is None else s.astimezone(tz)
            e = s if e is None else (e.replace(tzinfo=tz) if e.tzinfo is None else e.astimezone(tz))
            first = s.date()
            # An event ending exactly at midnight doesn't spill into the next day.
            last = (e - timedelta(microseconds=1)).date() if e > s else first
            for i in range((last - first).days + 1):
                day = first + timedelta(days=i)
                if i == 0:
                    yield day, {"time": fmt_time(s), "title": title, "all_day": False, "_sort": s.time(), **extra}
                else:
                    yield day, {"time": "", "title": title, "all_day": True, "_sort": time.min, **extra}
        else:
            # All-day: DTEND is exclusive.
            e = e if isinstance(e, date) and e > s else s + timedelta(days=1)
            for i in range((e - s).days):
                yield s + timedelta(days=i), {"time": "", "title": title, "all_day": True, "_sort": time.min, **extra}


def read_birthdays(text):
    """[(name, month, day)] from a contacts export (vCard); contacts without a birthday are skipped."""
    text = re.sub(r"\r?\n[ \t]", "", text)   # unfold long lines
    people = []
    for card in re.findall(r"BEGIN:VCARD(.*?)END:VCARD", text, re.S | re.I):
        fields = {}
        for line in card.splitlines():
            key, colon, value = line.partition(":")
            if colon:   # "item1.BDAY;VALUE=date:1980-05-06" -> BDAY
                fields.setdefault(key.split(";")[0].split(".")[-1].upper(), value.strip())
        # 1980-05-06, 19800506, --05-06 or --0506 (no year), perhaps with a time after it
        born = re.match(r"(?:\d{4}|-)-?(\d\d)-?(\d\d)(?!\d)", fields.get("BDAY", ""))
        name = fields.get("FN") or " ".join(reversed([p for p in fields.get("N", "").split(";")[:2] if p]))
        name = re.sub(r"\\(.)", r"\1", name).strip()
        if born and name:
            people.append((name, int(born[1]), int(born[2])))
    return people


def birthday_entries(people, start, end, color=None):
    """Yield (day, entry) for each birthday within [start, end)."""
    for i in range((end - start).days):
        day = start + timedelta(days=i)
        dates = {(day.month, day.day)}
        if (day.month, day.day) == (2, 28) and (day + timedelta(days=1)).month == 3:
            dates.add((2, 29))   # leap-day birthdays, in other years
        for name, month, dom in people:
            if (month, dom) in dates:
                yield day, {"time": "", "title": name, "all_day": True, "birthday": True, "_sort": time.min, "_uid": "",
                            **({"colors": [color]} if color else {})}


def load_birthdays(opts):
    """(people, colour) for the calendar.birthdays setting. A missing file doesn't stop the calendar."""
    if not opts or not opts.get("file"):
        return [], None
    try:
        people = read_birthdays((ROOT / opts["file"]).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError) as exc:
        log.warning("birthdays: %s", exc)
        return [], None
    color = opts.get("color") or ""
    return people, color if HEX_COLOR.fullmatch(color) else None


def build_grid(cals, today, weeks, tz, birthdays=((), None)):
    """cals: Calendar objects, or (Calendar, title_for[, color]) tuples.

    title_for marks a holiday feed; color tags a person's calendar. An event that
    shows up in two calendars (both invited) is listed once, with both colours.
    birthdays is (people, colour), as from load_birthdays.
    """
    start = grid_start(today)
    end = start + timedelta(days=7 * weeks)
    days = {start + timedelta(days=i): [] for i in range(7 * weeks)}
    seen = {}
    feeds = []
    for item in cals:
        cal, title_for, color = (*item, None, None)[:3] if isinstance(item, tuple) else (item, None, None)
        feeds.append(expand(cal, start, end, tz, title_for, color))
    feeds.append(birthday_entries(birthdays[0], start, end, birthdays[1]))
    for feed in feeds:
        for day, entry in feed:
            if day not in days:
                continue
            key = (day, entry["_uid"] or entry["title"], entry["time"], entry["title"])
            if key in seen:
                first = seen[key]
                for c in entry.get("colors", []):
                    if c not in first.setdefault("colors", []):
                        first["colors"].append(c)
                continue
            seen[key] = entry
            days[day].append(entry)
    out = []
    for day, events in days.items():
        # Holidays first, then other all-day events, then by time.
        events.sort(key=lambda ev: (not ev.get("holiday"), not ev["all_day"], ev["_sort"], ev["title"].lower()))
        out.append({"date": day.isoformat(),
                    "events": [{k: v for k, v in ev.items() if not k.startswith("_")} for ev in events]})
    return {"start": start.isoformat(), "days": out}


def calendar(cfg):
    tz = ZoneInfo(cfg["timezone"])
    c = cfg["calendar"]
    cals = []
    # Each entry is a URL, {"url": ..., "color": "#7bc8f6"} for a person's calendar
    # shown in their colour, or {"url": ..., "holidays": {...}} for a public holiday feed.
    for entry in c.get("urls", []):
        url = entry.get("url", "") if isinstance(entry, dict) else entry
        if not url:
            continue
        if url.startswith("webcal://"):
            url = "https://" + url[len("webcal://"):]
        cal = x_wr_timezone.to_standard(icalendar.Calendar.from_ical(http_get(url)))
        holidays = entry.get("holidays") if isinstance(entry, dict) else None
        color = entry.get("color") if isinstance(entry, dict) else None
        if color and not HEX_COLOR.fullmatch(color):
            color = None
        cals.append((cal, holiday_titles(holidays) if holidays is not None else None, color))
    return build_grid(cals, datetime.now(tz).date(), c.get("weeks", 3), tz, load_birthdays(c.get("birthdays")))
