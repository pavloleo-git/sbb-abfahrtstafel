#!/bin/bash
# Macht aus dem Pi einen eigenen WLAN-Hotspot, damit Handys die Tafel ohne Werkstatt-WLAN erreichen.
# Der Pi selbst hängt per LAN-Kabel am Internet und teilt es mit dem Hotspot.
# Aufruf:  bash hotspot.sh <WLAN-Name> <Passwort, mind. 8 Zeichen>
# Danach in config.json bei "hotspot" denselben Namen und dasselbe Passwort eintragen.
set -e
SSID="${1:-Tafel}"
PASS="${2:?Bitte ein Passwort mit mindestens 8 Zeichen angeben}"
sudo nmcli connection delete tafel-hotspot 2>/dev/null || true
sudo nmcli connection add type wifi ifname wlan0 con-name tafel-hotspot autoconnect yes ssid "$SSID" \
  802-11-wireless.mode ap 802-11-wireless.band bg ipv4.method shared \
  wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PASS"
sudo nmcli connection up tafel-hotspot
echo "Hotspot «$SSID» läuft. Die Tafel ist für Handys unter http://10.42.0.1:8080 erreichbar."
