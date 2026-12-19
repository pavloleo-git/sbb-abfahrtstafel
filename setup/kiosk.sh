#!/bin/bash
# Startet Chromium im Vollbild auf der Tafel. Wird per Autostart beim Login ausgeführt.
# Wartet, bis der Server antwortet (statt fix zu warten), damit nach dem Booten keine Fehlerseite kommt.
for i in $(seq 1 60); do
  curl -fs -o /dev/null http://127.0.0.1:8080/api/config && break
  sleep 1
done
xset s off 2>/dev/null; xset -dpms 2>/dev/null; xset s noblank 2>/dev/null   # nur unter X11, Wayland: raspi-config
BROWSER=$(command -v chromium || command -v chromium-browser)
exec "$BROWSER" --kiosk --noerrdialogs --disable-infobars --incognito --password-store=basic \
  --check-for-update-interval=31536000 --overscroll-history-navigation=0 --disable-session-crashed-bubble \
  http://127.0.0.1:8080/
