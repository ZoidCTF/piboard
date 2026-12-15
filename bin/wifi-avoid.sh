#!/bin/bash
# Keeps the Pi off access points listed in config.json's "wifi_avoid" (BSSIDs).
# Use it for an access point the Pi hears well but that can't hear the Pi: the Pi keeps
# choosing it for its strong signal and then loses the link. Unlike pinning one access point,
# the Pi can still use any other.
#
# Runs as root from NetworkManager's dispatcher each time the Wi-Fi comes up (see install.sh),
# because the setting lasts only until wpa_supplicant restarts. If the Pi is on an avoided
# access point it drops it and reconnects elsewhere within seconds. An empty or missing list
# clears it. Log: journalctl -t wifi-avoid
# Run by hand (sudo bin/wifi-avoid.sh) to apply a config change without waiting for a reconnect.

[ $# -eq 0 ] || { [ "$1" = wlan0 ] && [ "$2" = up ]; } || exit 0

DIR="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
list=$(python3 - "$DIR/config.json" <<'EOF'
import json, re, sys
try:
    avoid = json.load(open(sys.argv[1])).get("wifi_avoid") or []
except (OSError, ValueError):
    avoid = []
print(" ".join(f"bssid {b.lower()}" for b in avoid
               if isinstance(b, str) and re.fullmatch(r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}", b)))
EOF
)

if out=$(wpa_cli -i wlan0 set disallow_aps "$list" 2>&1) && [ "$out" = OK ]; then
  if [ -n "$list" ]; then logger -t wifi-avoid "avoiding ${list//bssid /}"; fi
else
  logger -t wifi-avoid "couldn't set the avoid list: $out"
fi
