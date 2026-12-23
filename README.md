# piboard

A self-hosted wall dashboard for a Raspberry Pi 5 driving a 1920×1080 screen. See [SPEC.md](SPEC.md).

![piboard showing a demo calendar for two people, Vancouver weather, the wind map and the word of the day](docs/screenshot.jpg)

*The demo board: calendar events are made up, everything else is live data.*

- `server/` is a stdlib Python HTTP server. It fetches weather (Open-Meteo), the calendar (iCal), the word of the day (Merriam-Webster RSS) and currency rates (Frankfurter, with open.er-api.com as a fallback) on a schedule, and caches the last good result in `cache/`.
- `web/` holds the full-screen page. It polls `/api/*` and keeps showing old data if a request fails.
- `bin/kiosk.sh` waits for the server, then keeps Chromium running in kiosk mode. It restarts Chromium when the page stops pinging `/api/ping` for two minutes (a blank page after a busy boot, or a frozen tab), when a Chromium renderer nears its open-file limit (each unread fetch response holds a 2 MB shared-memory handle, and at 1024 the screen goes white; the page reads every response, so this is a safety net), or when the screen is all white twice in a row. Chromium's errors go to `~/.cache/piboard-chromium.log`, with the previous run's kept as `.log.1`.
- Wi-Fi: `install.sh` turns off Wi-Fi power saving (it made the Pi's Wi-Fi drop most of its packets) and installs `wifi-watchdog.timer`, which runs `bin/wifi-watchdog.sh` every minute. If the Wi-Fi can't reach the router for two checks in a row it reconnects, letting the Pi pick the best access point again; if that keeps failing it restarts NetworkManager. It does nothing while Ethernet is plugged in. Its log: `journalctl -t wifi-watchdog`. Don't pin the Pi to one access point (in NetworkManager or UniFi): when that link falters it has nowhere to go and stops at a Wi-Fi password prompt. If it keeps choosing an access point it hears well but that can't hear it (lots of retries, disconnects with reason=34), list that access point's BSSIDs in `wifi_avoid` in `config.json`, e.g. `"wifi_avoid": ["8c:30:66:88:01:c1", "8c:30:66:88:01:c2"]`. A NetworkManager hook (`bin/wifi-avoid.sh`) applies the list each time the Wi-Fi comes up, and the Pi can still use every other access point. After changing the list, run `sudo bin/wifi-avoid.sh`. Its log: `journalctl -t wifi-avoid`.
- `install.sh` sets up the venv, the systemd service, desktop autostart, autologin and no screen blanking. It's safe to re-run.

## Install on the Pi

```bash
git clone <this repo> ~/piboard   # or copy the folder over
cd ~/piboard
bash install.sh
nano config.json                  # paste the Google "Secret address in iCal format" into calendar.urls
sudo systemctl restart piboard
sudo reboot
```

Put background photos (`.jpg`, `.png`, `.webp`) in `photos/`. With more than one, they crossfade every `photos.rotate_minutes` in a shuffled order, dealt again after each pass. Prepare them first with `tools/prep_photos.py`: it crops to 1920×1080 (full-size photos waste a lot of the Pi's memory) and mutes the colour so the text stands out. Credits for the current set are in `photos/CREDITS.txt`; originals of non-Commons photos are kept in `photos/originals/`, which the dashboard ignores.

## Look and behaviour

- Sections sit on translucent panels; `accent` in `config.json` sets the highlight colour.
- Calendar: `calendar.urls` takes any number of iCal feeds, merged into one grid. Give a person's feed a colour to tell whose events are whose, e.g. `{"url": "<his secret iCal address>", "color": "#5fb4f0"}` and `{"url": "<hers>", "color": "#f08fb8"}`: timed events get a bar in that colour and all-day events a tint. An event on both calendars (both invited) shows once, with a split bar. Feeds without a colour look as before.
- Birthdays from contacts (`calendar.birthdays`, e.g. `{"file": "birthdays.vcf", "color": "#ff7a1a"}`): shows a cake and the name every year for each contact with a birthday in a vCard export. Phones keep these out of the calendar's iCal address. On an iPhone: Contacts, Lists, press and hold All Contacts, Export, with only names and birthdays included. Copy the file to the `piboard` folder (`*.vcf` is ignored by git); it's a snapshot, so export again after adding birthdays.
- Night mode (`night` in `config.json`, default 22:00–06:00) dims the screen and parks the wind map.
- The middle strip shows an hourly forecast, the AQHI (computed from Open-Meteo air quality) and sunrise/sunset.
- Weather icons are Meteocons and fonts are bundled in `web/`, so nothing loads from the internet except data; see `web/THIRD_PARTY.txt`.
- Sky light (`ambience.sky`): the accent colour and a wash over the photo follow the sun through night, dawn, day, golden hour and blue hour.
- Visible weather (`ambience.weather`): rain or snow on the glass, drifting fog and lightning, matching current conditions. Nothing is drawn (and nothing runs) in clear weather; rain and snow pause in night mode.
- Hourly chime (`chime` in `config.json`, off by default): set `"enabled": true` and restart the server to hear a short Westminster chime and one bong per hour, from `start` to `end` (default 08:00 to 21:00, both included). `"half_hour": true` adds the eight-note Westminster half-hour, without bongs. It plays through the Pi's default sound output with PipeWire's `pw-play`, which comes with Raspberry Pi OS desktop. If it's too quiet, turn the Pi up with `wpctl set-volume @DEFAULT_AUDIO_SINK@ 75%`; it remembers.
- Monitor volume and brightness (`monitor` in `config.json`, off by default): `volume`, `brightness` and `night_brightness` (0–100) set the monitor's own controls over the HDMI cable, handy when its buttons are behind a wall mount. `night_brightness` applies during night mode, on top of `night.dim`. Restart the server after a change. Values are sent at startup and when night mode starts or ends, so the monitor's buttons still work in between. The Raspberry Pi Monitor supports this (DDC/CI); others may not, and the server log says so. The Pi's own volume (`wpctl`, above) is separate: set the monitor to 100 and adjust the Pi.
- Seasonal cards rotate with the word of the day (`seasonal` in `config.json`; months and places have defaults in `server/seasonal.py`): an upcoming trip from the calendar with the destination's forecast, wildfires within 150 km (BC Wildfire Service), UV and Okanagan Lake level, Big White snow (new snow, base and temperature from the resort's daily snow report at `ski.report_url`, the 3-day forecast from Open-Meteo; without a report it's all Open-Meteo) with the Pow Cam (`ski.cam`; a `ski` override without it shows no camera; `"ski": null` turns the card off), Coquihalla/Connector webcams with DriveBC closures (`seasonal.roads.cameras`; a camera's `backup` stands in while it's stuck on an old picture), a year-round card for a place far away (`seasonal.away`: its name, coordinates and an optional still webcam `cam`, or a list of such places for one card each; current weather, today's high and low and the local time there, from Open-Meteo), and a northern-lights card on nights when NOAA's Kp forecast reaches `seasonal.aurora.min_kp` (default 5; 7+ means it may be overhead), with Open-Meteo cloud cover.
- A notices row above the cards shows Environment Canada alerts, frost, smoke, aurora tonight (or active now), imminent trips and collection day. Collection day is set in `seasonal.collection`, e.g. `[{"name": "Garbage", "weekday": "Thursday", "every_weeks": 1}, {"name": "Recycling", "weekday": "Thursday", "every_weeks": 2, "next": "2026-10-22"}]`.
- Home Assistant (`home_assistant` in `config.json`: `url`, a long-lived access `token` from your HA profile, and entity ids; see `config.example.json`): an "Inside" card with each thermostat's temperature, humidity and a dot while heating, plus CO₂ and indoor PM2.5; notices for a water leak, a fridge/freezer door left open, an oven on for 90+ minutes, high CO₂, the alarm being armed, a car charging, a package at the door, high indoor PM2.5, low batteries (`batteries`: glob patterns of battery % sensors, checked every 30 minutes, reported under `battery_low`) and any `alerts` entity that turns on, each with its own text (`"level": "danger"` puts smoke and CO alarms in red at the top). When the doorbell rings, its camera takes over the card panel for three minutes. The token stays on the server: the page gets a summary from `/api/home` and snapshots from `/api/camera/camera` (or `package_camera`). Leave `token` empty to turn it off.
- Gas price (`gas` in `config.json`, e.g. `{"city": "Kelowna"}`): today's regular price in ¢/L and tomorrow's predicted change, from Canadians for Affordable Energy's daily city predictions (Dan McTeague; most larger Canadian cities), sharing the currency strip. `currency.symbols` sets which currencies show there.
- UniFi Protect doorbell without Home Assistant (`unifi_protect` in `config.json`: the console's `url`, e.g. `https://192.168.1.1`, and a local UniFi OS `username` and `password`; a view-only Protect role is enough). A ring takes over the card panel and packages show a notice, as with Home Assistant; `doorbell` picks a doorbell by name if there's more than one. The password stays on the server. Home Assistant wins if both are set.
- For testing: `?month=N` previews another season's cards, `?card=fires` (or `wotd`, `trip`, `summer`, `snow`, `roads`, `aurora`, `away`, or `away-1` for the second place) holds one card, `?aurora=N` fakes tonight's Kp, `?night=1` / `?night=0` forces night mode, `?photo=N` shows the photos in name order starting on photo N, `?at=HH:MM` simulates the time of day for the sky light, and `?wx=rain|drizzle|thunder|snow|sleet|fog` forces visible weather. On the Pi, `bin/kiosk.sh '?wx=rain'` runs the kiosk with such a suffix.

## Deploying changes

`~/piboard` on the Pi is a git checkout that you push to directly, so the Pi needs no GitHub access:

```bash
# once, on the Pi
cd ~/piboard && git config receive.denyCurrentBranch updateInstead
ln -sf ../../bin/post-receive .git/hooks/post-receive
# once, on your computer
git remote add pi zoid@piboard:piboard
# then, after committing
git push pi master
```

The push updates the files in place. The hook, `bin/post-receive`, restarts the server when `server/` changes and relaunches Chromium when `web/` changes. Changes to `bin/kiosk.sh` take effect after a reboot; `bin/wifi-watchdog.sh` changes apply at its next run, but new units or settings in `install.sh` need `./install.sh` run on the Pi.

For a quick test you can still copy a file over with `scp`. `git status` on the Pi then shows what differs from the last push, and the next push is refused until you commit the change on your computer or discard it on the Pi with `git checkout -- .`. `config.json`, `cache/`, `.venv/` and the photos are ignored, so they're never touched.

## Handy commands

```bash
journalctl -u piboard -f          # server log
curl -s localhost:8080/api/calendar | head -c 500
pkill -f kiosk.sh; pkill chromium # drop to the desktop until next reboot
```

## Developing

```bash
python -m unittest tests/test_parsers.py
PIBOARD_CONFIG=some-config.json python server/app.py
```

## Licence

MIT for the project code (see [LICENSE](LICENSE)). Bundled icons and fonts keep their own licences; see `web/THIRD_PARTY.txt`.
