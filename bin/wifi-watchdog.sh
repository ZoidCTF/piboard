#!/bin/bash
# Wi-Fi watchdog: runs as root every minute from wifi-watchdog.timer (see install.sh).
# If the Wi-Fi can't reach the router for two checks in a row, reconnect it, which also
# lets it pick the best access point again. If that keeps failing, restart NetworkManager.
# Nothing to do while Ethernet is plugged in. Messages go to the journal: journalctl -t wifi-watchdog
#
# For testing: WATCHDOG_IGNORE_ETH=1 runs the check with Ethernet plugged in, and
# WATCHDOG_TARGET=<ip> pings that address instead of the router.

STATE=/run/piboard-wifi-watchdog
log() { logger -t wifi-watchdog "$*"; }

[ -z "$WATCHDOG_IGNORE_ETH" ] && [ "$(cat /sys/class/net/eth0/carrier 2>/dev/null)" = 1 ] && exit 0
conn=$(nmcli -t -f NAME,TYPE connection show | awk -F: '$2 == "802-11-wireless" { print $1; exit }')
[ -n "$conn" ] || exit 0

target=${WATCHDOG_TARGET:-$(ip -4 route show default dev wlan0 2>/dev/null | awk '{ print $3; exit }')}
ok=0
if [ -n "$target" ]; then
  got=$(ping -c 5 -i 0.5 -W 2 -I wlan0 "$target" 2>/dev/null | awk '/received/ { print $4 }')
  [ "${got:-0}" -ge 3 ] && ok=1   # 3 of 5 replies is good enough; a bad link loses most of them
fi

fails=$(cat "$STATE" 2>/dev/null || echo 0)
if [ "$ok" = 1 ]; then
  [ "$fails" != 0 ] && log "Wi-Fi reaching ${target} again"
  echo 0 >"$STATE"
  exit 0
fi

fails=$((fails + 1))
echo "$fails" >"$STATE"
if [ "$fails" -lt 2 ]; then
  exit 0   # one bad minute: wait for the next check
elif [ "$fails" -le 5 ]; then
  log "Wi-Fi can't reach ${target:-the router} (${fails} checks in a row); reconnecting '$conn'"
  nmcli --wait 30 connection up "$conn" >/dev/null 2>&1 || log "reconnect failed"
elif [ $((fails % 5)) = 1 ]; then
  log "Wi-Fi still down after ${fails} checks; restarting NetworkManager"
  systemctl restart NetworkManager
fi
