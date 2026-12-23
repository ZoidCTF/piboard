import json
import sys
import tempfile
import unittest
import wave
from datetime import date, datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

import icalendar  # noqa: E402

import chime  # noqa: E402
import ical  # noqa: E402
import monitor  # noqa: E402
import seasonal  # noqa: E402
import sources  # noqa: E402

TZ = ZoneInfo("America/Vancouver")

ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VTIMEZONE
TZID:America/Vancouver
BEGIN:STANDARD
DTSTART:19701101T020000
RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU
TZOFFSETFROM:-0700
TZOFFSETTO:-0800
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:19700308T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU
TZOFFSETFROM:-0800
TZOFFSETTO:-0700
END:DAYLIGHT
END:VTIMEZONE
BEGIN:VEVENT
UID:weekly
SUMMARY:Weekly reminder
DTSTART;TZID=America/Vancouver:20260105T073000
DTEND;TZID=America/Vancouver:20260105T074500
RRULE:FREQ=WEEKLY;BYDAY=MO
EXDATE;TZID=America/Vancouver:20261026T073000
END:VEVENT
BEGIN:VEVENT
UID:trip
SUMMARY:Trip
DTSTART;VALUE=DATE:20261029
DTEND;VALUE=DATE:20261101
END:VEVENT
BEGIN:VEVENT
UID:utc
SUMMARY:Pack Windows
DTSTART:20261022T150000Z
DTEND:20261022T160000Z
END:VEVENT
BEGIN:VEVENT
UID:late
SUMMARY:Overnight
DTSTART;TZID=America/Vancouver:20261023T220000
DTEND;TZID=America/Vancouver:20261024T020000
END:VEVENT
END:VCALENDAR
"""


class CalendarTest(unittest.TestCase):
    def setUp(self):
        cal = icalendar.Calendar.from_ical(ICS)
        grid = ical.build_grid([cal], date(2026, 10, 21), 3, TZ)
        self.start = grid["start"]
        self.days = {d["date"]: d["events"] for d in grid["days"]}

    def test_grid_starts_sunday(self):
        self.assertEqual(self.start, "2026-10-18")
        self.assertEqual(len(self.days), 21)

    def test_weekly_recurrence_with_exdate(self):
        self.assertEqual(self.days["2026-10-19"], [{"time": "7:30am", "title": "Weekly reminder", "all_day": False}])
        self.assertEqual(self.days["2026-10-26"], [])  # excluded occurrence
        # Same local time across Nov 1 (BC stays on UTC-7 from 2026; the US falls back).
        self.assertEqual(self.days["2026-11-02"][0]["time"], "7:30am")

    def test_multi_day_all_day(self):
        for d in ("2026-10-29", "2026-10-30", "2026-10-31"):
            self.assertEqual(self.days[d], [{"time": "", "title": "Trip", "all_day": True}])
        self.assertEqual(self.days["2026-11-01"], [])

    def test_utc_converted_to_local(self):
        self.assertEqual(self.days["2026-10-22"][0]["time"], "8:00am")

    def test_overnight_spills_into_next_day(self):
        self.assertEqual(self.days["2026-10-23"][0]["time"], "10:00pm")
        self.assertEqual(self.days["2026-10-24"][0], {"time": "", "title": "Overnight", "all_day": True})


WIFE_ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VEVENT
UID:utc
SUMMARY:Pack Windows
DTSTART:20261022T150000Z
DTEND:20261022T160000Z
END:VEVENT
BEGIN:VEVENT
UID:yoga
SUMMARY:Yoga
DTSTART:20261022T010000Z
DTEND:20261022T020000Z
END:VEVENT
END:VCALENDAR
"""


class TwoCalendarsTest(unittest.TestCase):
    def setUp(self):
        his = icalendar.Calendar.from_ical(ICS)
        hers = icalendar.Calendar.from_ical(WIFE_ICS)
        grid = ical.build_grid([(his, None, "#7bc8f6"), (hers, None, "#f7a8c8")], date(2026, 10, 21), 3, TZ)
        self.days = {d["date"]: d["events"] for d in grid["days"]}

    def test_each_calendar_keeps_its_colour(self):
        self.assertEqual(self.days["2026-10-21"], [{"time": "6:00pm", "title": "Yoga", "all_day": False, "colors": ["#f7a8c8"]}])
        self.assertEqual(self.days["2026-10-19"][0]["colors"], ["#7bc8f6"])

    def test_shared_event_listed_once_with_both_colours(self):
        self.assertEqual(self.days["2026-10-22"], [{"time": "8:00am", "title": "Pack Windows", "all_day": False,
                                                    "colors": ["#7bc8f6", "#f7a8c8"]}])


VCARDS = """BEGIN:VCARD
VERSION:3.0
N:Example;Ann;;;
FN:Ann Example
BDAY:1980-10-20
END:VCARD
BEGIN:VCARD
VERSION:3.0
N:Lee;Jo\\, Sr.;;;
item1.BDAY;X-APPLE-OMIT-YEAR=1604:1604-10-22
END:VCARD
BEGIN:VCARD
VERSION:4.0
FN:A Very Long Na
 me
BDAY;VALUE=date:--0229
END:VCARD
BEGIN:VCARD
VERSION:3.0
FN:No Birthday
END:VCARD
"""


class BirthdaysTest(unittest.TestCase):
    PEOPLE = [("Ann Example", 10, 20), ("Jo, Sr. Lee", 10, 22), ("A Very Long Name", 2, 29)]

    def test_read(self):
        self.assertEqual(ical.read_birthdays(VCARDS), self.PEOPLE)
        self.assertEqual(ical.read_birthdays(VCARDS.replace("\n", "\r\n")), self.PEOPLE)
        self.assertEqual(ical.read_birthdays("BEGIN:VCARD\nFN:X\nBDAY:19800506T000000Z\nEND:VCARD"), [("X", 5, 6)])

    def test_in_the_grid(self):
        his = icalendar.Calendar.from_ical(ICS)
        grid = ical.build_grid([his], date(2026, 10, 21), 3, TZ, (self.PEOPLE, "#ff7a1a"))
        days = {d["date"]: d["events"] for d in grid["days"]}
        bday = {"time": "", "title": "Ann Example", "all_day": True, "birthday": True, "colors": ["#ff7a1a"]}
        self.assertEqual(days["2026-10-20"][0], bday)
        self.assertIn("Jo, Sr. Lee", [e["title"] for e in days["2026-10-22"]])

    def test_leap_day(self):
        on = lambda y: [d.isoformat() for d, _ in ical.birthday_entries(self.PEOPLE, date(y, 2, 1), date(y, 4, 1))]
        self.assertEqual(on(2027), ["2027-02-28"])
        self.assertEqual(on(2028), ["2028-02-29"])

    def test_missing_file_is_not_fatal(self):
        self.assertEqual(ical.load_birthdays(None), ([], None))
        with self.assertLogs("piboard", "WARNING"):
            self.assertEqual(ical.load_birthdays({"file": "no-such-file.vcf"}), ([], None))


HOLIDAYS_ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Google Inc//Google Calendar 70.9054//EN
BEGIN:VEVENT
UID:rem
DTSTART;VALUE=DATE:20261111
DTEND;VALUE=DATE:20261112
SUMMARY:Remembrance Day (regional holiday)
DESCRIPTION:Public holiday in Alberta\\, British Columbia\\, Manitoba
END:VEVENT
BEGIN:VEVENT
UID:qc
DTSTART;VALUE=DATE:20261112
DTEND;VALUE=DATE:20261113
SUMMARY:Some Quebec Day (regional holiday)
DESCRIPTION:Public holiday in Quebec
END:VEVENT
BEGIN:VEVENT
UID:bcday
DTSTART;VALUE=DATE:20261113
DTEND;VALUE=DATE:20261114
SUMMARY:Civic/Provincial Day
DESCRIPTION:Public holiday
END:VEVENT
BEGIN:VEVENT
UID:dst
DTSTART;VALUE=DATE:20261101
DTEND;VALUE=DATE:20261102
SUMMARY:Daylight Saving Time ends in parts of Canada
DESCRIPTION:Observance\\nTo hide observances\\, go to Google Calendar Settings
END:VEVENT
BEGIN:VEVENT
UID:halloween
DTSTART;VALUE=DATE:20261031
DTEND;VALUE=DATE:20261101
SUMMARY:Halloween
DESCRIPTION:Observance\\nTo hide observances\\, go to Google Calendar Settings
END:VEVENT
END:VCALENDAR
"""


class HolidayTest(unittest.TestCase):
    def setUp(self):
        cal = icalendar.Calendar.from_ical(HOLIDAYS_ICS)
        opts = {"region": "British Columbia", "observances": ["Halloween"], "rename": {"Civic/Provincial Day": "BC Day"}}
        grid = ical.build_grid([(cal, ical.holiday_titles(opts))], date(2026, 11, 2), 3, TZ)
        self.days = {d["date"]: [e["title"] for e in d["events"]] for d in grid["days"]}
        self.flags = {d["date"]: [e.get("holiday") for e in d["events"]] for d in grid["days"]}

    def test_public_holiday_in_region_cleaned_up(self):
        self.assertEqual(self.days["2026-11-11"], ["Remembrance Day"])
        self.assertEqual(self.flags["2026-11-11"], [True])

    def test_other_province_dropped(self):
        self.assertEqual(self.days["2026-11-12"], [])

    def test_nationwide_holiday_renamed(self):
        self.assertEqual(self.days["2026-11-13"], ["BC Day"])

    def test_observances_only_when_listed(self):
        grid_start = "2026-11-01"
        self.assertEqual(self.days[grid_start], [])  # DST observance dropped
        cal = icalendar.Calendar.from_ical(HOLIDAYS_ICS)
        grid = ical.build_grid([(cal, ical.holiday_titles({"observances": ["Halloween"]}))], date(2026, 10, 28), 1, TZ)
        titles = {d["date"]: [e["title"] for e in d["events"]] for d in grid["days"]}
        self.assertEqual(titles["2026-10-31"], ["Halloween"])


class AirTest(unittest.TestCase):
    def test_aqhi_clean_air_is_low(self):
        self.assertLess(sources.aqhi(30, 5, 3), 3)

    def test_aqhi_smoke_is_high(self):
        # Heavy wildfire smoke: PM2.5 ~ 150 µg/m³.
        self.assertGreaterEqual(round(sources.aqhi(30, 10, 150)), 7)


class SeasonalTest(unittest.TestCase):
    def test_trip_destination(self):
        d = seasonal.destination
        self.assertEqual(d("Flight: Kelowna - Toronto (AC 123)", "Kelowna"), "Toronto")
        self.assertEqual(d("Flight to Calgary", "Kelowna"), "Calgary")
        self.assertEqual(d("Kelowna → San Diego", "Kelowna"), "San Diego")
        self.assertIsNone(d("Flight: Toronto - Kelowna", "Kelowna"))  # the trip home
        self.assertIsNone(d("Dentist", "Kelowna"))

    def test_distance_and_direction(self):
        # Kelowna to Vernon is ~45 km, roughly north.
        self.assertAlmostEqual(seasonal.distance_km(49.888, -119.496, 50.267, -119.272), 45, delta=3)
        self.assertEqual(seasonal.compass(49.888, -119.496, 50.267, -119.272), "N")
        self.assertEqual(seasonal.compass(49.888, -119.496, 49.89, -121.45), "W")

    def test_away_one_or_many_places(self):
        reply = {"timezone": "America/Regina",
                 "current": {"temperature_2m": -10, "apparent_temperature": -15, "weather_code": 0, "is_day": 1},
                 "daily": {"temperature_2m_max": [-5], "temperature_2m_min": [-14]}}
        real, seasonal.get_json = seasonal.get_json, lambda url: reply
        try:
            sk = {"name": "Saskatoon", "latitude": 52.13, "longitude": -106.67,
                  "cam": {"name": "Hwy 12", "url": "https://example.com/sk.jpg"}}
            yyc = {"name": "Calgary", "latitude": 51.05, "longitude": -114.07}
            one = seasonal.away({"seasonal": {"away": sk}})
            self.assertEqual([p["name"] for p in one], ["Saskatoon"])
            self.assertEqual(one[0]["cam"]["url"], "https://example.com/sk.jpg")
            two = seasonal.away({"seasonal": {"away": [sk, yyc]}})
            self.assertEqual([p["name"] for p in two], ["Saskatoon", "Calgary"])
            self.assertNotIn("cam", two[1])
            self.assertIsNone(seasonal.away({"seasonal": {"away": None}}))
        finally:
            seasonal.get_json = real

    def test_highway_and_points(self):
        self.assertEqual(seasonal.highway_of("Highway 97C, Okanagan Connector"), "97C")
        self.assertIsNone(seasonal.highway_of("E 25th Street Offramp"))
        self.assertEqual(seasonal._points({"type": "Point", "coordinates": [1, 2]}), [[1, 2]])
        self.assertEqual(seasonal._points({"type": "LineString", "coordinates": [[1, 2], [3, 4]]}), [[1, 2], [3, 4]])
        self.assertEqual(seasonal._points({"type": "MultiLineString", "coordinates": [[[1, 2]], [[3, 4]]]}), [[1, 2], [3, 4]])


class RoadCameraTest(unittest.TestCase):
    NOW = datetime.fromisoformat("2026-12-22T18:06:00-07:00")
    FRESH = {"is_on": True, "marked_stale": False, "last_update_modified": "2026-12-22T17:53:09-07:00"}
    STUCK = {"is_on": True, "marked_stale": True, "last_update_modified": "2026-12-22T13:08:56-07:00"}
    CAM = {"id": 1, "name": "Pass", "backup": {"id": 2, "name": "Other"}}

    def pick(self, **replies):
        def fake(url):
            reply = replies["main" if url.endswith("/1/") else "backup"]
            if isinstance(reply, Exception):
                raise reply
            return reply
        with mock.patch.object(seasonal, "get_json", fake):
            return seasonal.pick_camera(self.CAM, self.NOW)["name"]

    def test_stuck(self):
        self.assertFalse(seasonal.camera_stuck(self.FRESH, self.NOW))
        self.assertTrue(seasonal.camera_stuck(self.STUCK, self.NOW))
        self.assertTrue(seasonal.camera_stuck({**self.STUCK, "marked_stale": False}, self.NOW))   # old, not flagged yet
        self.assertTrue(seasonal.camera_stuck({**self.FRESH, "is_on": False}, self.NOW))
        self.assertFalse(seasonal.camera_stuck({}, self.NOW))

    def test_backup_only_when_it_helps(self):
        self.assertEqual(self.pick(main=self.FRESH, backup=self.FRESH), "Pass")
        self.assertEqual(self.pick(main=self.STUCK, backup=self.FRESH), "Other")
        self.assertEqual(self.pick(main=self.STUCK, backup=self.STUCK), "Pass")
        with self.assertLogs("seasonal", "WARNING"):
            self.assertEqual(self.pick(main=OSError("down"), backup=self.FRESH), "Pass")


class CreditsTest(unittest.TestCase):
    def test_first_indented_line_per_file(self):
        import tempfile
        import app

        with tempfile.TemporaryDirectory() as d:
            Path(d, "CREDITS.txt").write_text(
                "Header line\n\na.jpg\n  Photo by A, CC BY 2.0\n  https://example.com/a\n\nb.jpg\n  Photo by B\n",
                encoding="utf-8")
            self.assertEqual(app.read_credits(Path(d)), {"a.jpg": "Photo by A, CC BY 2.0", "b.jpg": "Photo by B"})


class WotdTest(unittest.TestCase):
    def test_parse(self):
        desc = """<p><strong>jilt</strong> &#149; \\JILT\\&nbsp; &#149; <em>verb</em><br />
    <p>To jilt someone is usually to abruptly end a romantic relationship with them. <em>Jilt</em> is also applied to various kinds of abrupt rejection. </p>
<p>// The novel begins...</p>"""
        w = sources.parse_wotd("jilt", desc)
        self.assertEqual(w["pronunciation"], "\\JILT\\")
        self.assertEqual(w["part_of_speech"], "verb")
        self.assertTrue(w["definition_html"].startswith("To jilt someone"))
        self.assertIn("<em>Jilt</em> is also", w["definition_html"])


class AuroraTest(unittest.TestCase):
    def test_peak_kp_and_cloud_per_dark_night(self):
        from datetime import datetime, timedelta, timezone
        utc = timezone.utc
        sunset, sunrise = datetime(2026, 11, 15, 0, 15, tzinfo=utc), datetime(2026, 11, 15, 14, 50, tzinfo=utc)
        blocks = [
            {"time_tag": "2026-11-14T21:00:00", "kp": 8.0, "observed": "predicted", "noaa_scale": "G4"},  # before dark
            {"time_tag": "2026-11-15T03:00:00", "kp": 5.67, "observed": "predicted", "noaa_scale": "G2"},
            {"time_tag": "2026-11-15T06:00:00", "kp": 4.0, "observed": "predicted", "noaa_scale": None},
            {"time_tag": "2026-11-15T15:00:00", "kp": 9.0, "observed": "predicted", "noaa_scale": "G5"},  # after dawn
        ]
        clouds = {sunset + timedelta(hours=h): 40 if h < 6 else 100 for h in range(24)}
        now = datetime(2026, 11, 14, 20, 0, tzinfo=utc)
        (n,) = seasonal.aurora_nights(blocks, [(sunset, sunrise)], clouds, TZ, now)
        self.assertEqual(n["date"], "2026-11-14")      # the night is named after its evening
        self.assertEqual(n["kp"], 5.67)
        self.assertEqual(n["scale"], "G2")
        self.assertEqual(n["peak"], "2026-11-14T20:00")  # 03:00 UTC in Kelowna (UTC-7)
        self.assertEqual(n["dark_from"], "2026-11-14T18:15")
        self.assertEqual(n["cloud"], 77)                # dark hours 1-13 after sunset: 5 x 40 %, 8 x 100 %

    def test_past_nights_dropped(self):
        from datetime import datetime, timezone
        utc = timezone.utc
        sun = [(datetime(2026, 11, 14, 0, 15, tzinfo=utc), datetime(2026, 11, 14, 14, 50, tzinfo=utc))]
        blocks = [{"time_tag": "2026-11-14T03:00:00", "kp": 6.0, "observed": "observed"}]
        now = datetime(2026, 11, 14, 18, 0, tzinfo=utc)
        self.assertEqual(seasonal.aurora_nights(blocks, sun, {}, TZ, now), [])


class ChimeTest(unittest.TestCase):
    def test_off_unless_enabled(self):
        self.assertFalse(chime.settings({})["enabled"])
        self.assertEqual(chime.settings({"chime": {"enabled": True, "end": "20:00"}}),
                         {"enabled": True, "half_hour": False, "start": "08:00", "end": "20:00"})

    def test_hours(self):
        self.assertEqual([h for h in range(24) if chime.rings_at(h * 60, "08:00", "21:00")], list(range(8, 22)))
        self.assertEqual([h for h in range(24) if chime.rings_at(h * 60, "22:30", "01:00")], [0, 1, 23])

    def test_due_once_and_only_on_the_hour(self):
        def due(*times, half=False):
            before, now = (datetime(2026, 12, 21, *t, tzinfo=TZ) for t in times)
            return chime.due(before, now, "08:00", "21:00", half)
        self.assertTrue(due((17, 59, 50), (18, 0, 0)))
        self.assertFalse(due((18, 0, 0), (18, 0, 20)))    # already rung
        self.assertFalse(due((17, 59, 50), (18, 0, 45)))  # too late
        self.assertFalse(due((14, 10, 0), (18, 25, 0)))   # clock corrected
        self.assertFalse(due((21, 59, 50), (22, 0, 0)))   # after hours
        self.assertFalse(due((8, 29, 50), (8, 30, 0)))    # half hours are optional
        self.assertTrue(due((8, 29, 50), (8, 30, 0), half=True))
        self.assertTrue(due((8, 59, 50), (9, 0, 0), half=True))
        self.assertFalse(due((8, 30, 0), (8, 30, 20), half=True))
        self.assertFalse(due((7, 29, 50), (7, 30, 0), half=True))
        self.assertFalse(due((21, 29, 50), (21, 30, 0), half=True))

    def test_one_bong_per_hour(self):
        with tempfile.TemporaryDirectory() as tmp:
            seconds = []
            for bongs in (1, 3):
                path = Path(tmp) / f"{bongs}.wav"
                chime.render(path, bongs)
                with wave.open(str(path)) as w:
                    seconds.append(w.getnframes() / w.getframerate())
        self.assertAlmostEqual(seconds[0], 8.0, places=2)
        self.assertAlmostEqual(seconds[1], 8.0 + 2 * 1.7, places=2)


class MonitorTest(unittest.TestCase):
    CFG = {"monitor": {"volume": 100, "brightness": 80, "night_brightness": 40}, "night": {"start": "22:00", "end": "6:00"}}

    def test_off_unless_set(self):
        self.assertFalse(monitor.enabled({}))
        self.assertFalse(monitor.enabled({"monitor": {"volume": None}}))
        self.assertTrue(monitor.enabled({"monitor": {"volume": 0}}))

    def test_day_and_night(self):
        at = lambda h, m=0: monitor.wanted(self.CFG, datetime(2026, 12, 22, h, m, tzinfo=TZ))
        self.assertEqual(at(21, 59), {"volume": 100, "brightness": 80})
        self.assertEqual(at(22), {"volume": 100, "brightness": 40})
        self.assertEqual(at(5, 59), {"volume": 100, "brightness": 40})
        self.assertEqual(at(6), {"volume": 100, "brightness": 80})
        only_volume = {"monitor": {"volume": 120}}
        self.assertEqual(monitor.wanted(only_volume, datetime(2026, 12, 22, 23, tzinfo=TZ)), {"volume": 100})

    def test_messages(self):
        self.assertEqual(monitor.packet(0x01, 0x10).hex(), "51820110ac")
        reply = bytes.fromhex("6e88020062000064003280")   # from a Raspberry Pi Monitor
        self.assertEqual(monitor.parse_reply(reply, 0x62), 50)
        self.assertIsNone(monitor.parse_reply(reply, 0x10))
        self.assertIsNone(monitor.parse_reply(reply[:-1] + b"\0", 0x62))


if __name__ == "__main__":
    unittest.main()


class HomeAssistantTest(unittest.TestCase):
    def test_summarize(self):
        from datetime import datetime, timezone
        import homeassistant
        now = datetime(2026, 11, 14, 20, 0, tzinfo=timezone.utc)
        st = lambda eid, state, changed="2026-11-14T19:00:00+00:00", **attrs: (
            eid, {"entity_id": eid, "state": state, "last_changed": changed, "attributes": attrs})
        states = dict([
            st("climate.up", "heat", friendly_name="Upstairs", current_temperature=21.3, current_humidity=45, temperature=20.5, hvac_action="heating"),
            st("climate.gone", "unavailable"),
            st("sensor.co2", "1150"),
            st("binary_sensor.leak", "on", friendly_name="Water Leak Sensor 2 Alarm Status"),
            st("binary_sensor.dry", "off"),
            st("binary_sensor.freezer", "on", "2026-11-14T19:55:00+00:00", friendly_name="Fridge freezer Freezer door"),
            st("binary_sensor.fridge", "on", "2026-11-14T19:59:00+00:00"),  # open a minute: not yet
            st("switch.oven", "on", "2026-11-14T18:00:00+00:00"),
            st("sensor.oven_t", "204.4"),
            st("alarm_control_panel.a", "armed_away"),
            st("sensor.kw", "7.24"), st("sensor.kwh", "12.04"), st("sensor.kw2", "0.0"),
            st("event.ring", "2026-11-14T19:59:10.1+00:00"),
        ])
        ha = {**homeassistant.DEFAULTS, "climate": ["climate.up", "climate.gone"], "co2": "sensor.co2",
              "leaks": ["binary_sensor.leak", "binary_sensor.dry"], "doors": ["binary_sensor.freezer", "binary_sensor.fridge"],
              "ovens": [{"name": "Top oven", "power": "switch.oven", "temp": "sensor.oven_t"}],
              "alarm": "alarm_control_panel.a",
              "chargers": [{"name": "Car", "power": "sensor.kw", "energy": "sensor.kwh"}, {"name": "Other", "power": "sensor.kw2"}],
              "doorbell": {"ring": "event.ring", "package": "event.missing", "camera": "camera.door"}}
        out = homeassistant.summarize(states, ha, now)
        self.assertEqual(out["climate"], [{"name": "Upstairs", "temp": 21.3, "humidity": 45, "target": 20.5, "heating": True}])
        self.assertEqual(out["co2"], 1150)
        self.assertEqual(out["leaks"], ["Water Leak Sensor 2"])
        self.assertEqual(out["doors"], [{"name": "Freezer door", "minutes": 5}])
        self.assertEqual(out["ovens"], [{"name": "Top oven", "minutes": 120, "temp": 204.4}])
        self.assertEqual(out["alarm"], "away")
        self.assertEqual(out["chargers"], [{"name": "Car", "kw": 7.2, "kwh": 12.0}])
        self.assertEqual(out["doorbell"], {"ring": "2026-11-14T19:59:10.1+00:00", "camera": True, "package_camera": False})
        self.assertNotIn("token", json.dumps(out))
