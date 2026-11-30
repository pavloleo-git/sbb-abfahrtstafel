#!/bin/bash
# Startet Chromium im Vollbild auf der Tafel. Wird per Autostart beim Login ausgeführt.
sleep 8
xset s off 2>/dev/null; xset -dpms 2>/dev/null; xset s noblank 2>/dev/null
BROWSER=$(command -v chromium-browser || command -v chromium)
exec "$BROWSER" --kiosk --noerrdialogs --disable-infobars --incognito \
  --check-for-update-interval=31536000 --overscroll-history-navigation=0 \
  http://localhost:8080/
