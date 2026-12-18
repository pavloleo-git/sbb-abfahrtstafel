#!/bin/bash
# Einmalig auf dem Raspberry Pi ausführen:  bash ~/abfahrtstafel/setup/install.sh
# Darf auch mehrmals laufen (z.B. nach einem Update), es passiert dann nichts doppelt.
set -e
DIR=$(cd "$(dirname "$0")/.." && pwd)
echo "== Abfahrtstafel einrichten in $DIR =="

echo "-- Pakete: Kartenleser (pcscd, pyscard), Browser"
sudo apt-get update -qq
sudo apt-get install -y pcscd pcsc-tools python3-pyscard curl
command -v chromium >/dev/null || command -v chromium-browser >/dev/null || sudo apt-get install -y chromium

echo "-- Kartenleser ACR122U: Linux-NFC-Treiber sperren (der blockiert sonst den Leser)"
printf "blacklist pn533\nblacklist pn533_usb\nblacklist nfc\n" | sudo tee /etc/modprobe.d/blacklist-nfc.conf >/dev/null
sudo rmmod pn533_usb pn533 nfc 2>/dev/null || true
sudo systemctl enable --now pcscd
# pcscd lässt sonst nur die angemeldete Desktop-Sitzung an den Leser, nicht den Dienst im Hintergrund
if [ -d /etc/polkit-1/rules.d ]; then
  sudo tee /etc/polkit-1/rules.d/50-abfahrtstafel-pcsc.rules >/dev/null <<RULE
polkit.addRule(function(action, subject) {
  if ((action.id == "org.debian.pcsc-lite.access_pcsc" || action.id == "org.debian.pcsc-lite.access_card")
      && subject.user == "$USER") { return polkit.Result.YES; }
});
RULE
  sudo systemctl restart pcscd
fi
# Früher lief der Leser als eigener Dienst. Der ist jetzt im Server eingebaut, darum abschalten.
if [ -f /etc/systemd/system/nfc-reader.service ]; then
  sudo systemctl disable --now nfc-reader 2>/dev/null || true
  sudo rm -f /etc/systemd/system/nfc-reader.service
fi

echo "-- cloudflared: damit der Handy-QR-Code auch ohne gleiches WLAN geht"
if ! command -v cloudflared >/dev/null; then
  ARCH=$(dpkg --print-architecture)   # Pi 4 mit 64-Bit-System: arm64, mit 32-Bit: armhf
  TMP=$(mktemp -d)
  if curl -fsSL -o "$TMP/cloudflared.deb" \
      "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$ARCH.deb"; then
    sudo dpkg -i "$TMP/cloudflared.deb"
  else
    echo "   cloudflared konnte nicht geladen werden. Der QR-Code geht dann nur im gleichen WLAN."
  fi
  rm -rf "$TMP"
fi

echo "-- Server als Dienst (startet beim Booten, startet nach Absturz neu)"
sed "s#User=pi#User=$USER#; s#/home/pi/abfahrtstafel#$DIR#g" "$DIR/setup/abfahrtstafel.service" \
  | sudo tee /etc/systemd/system/abfahrtstafel.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable abfahrtstafel
sudo systemctl restart abfahrtstafel

echo "-- Bildschirm: Tafel im Vollbild nach dem Login, Bildschirm nie schwarz"
chmod +x "$DIR/setup/kiosk.sh"
mkdir -p ~/.config/autostart
cat > ~/.config/autostart/tafel.desktop <<DESK
[Desktop Entry]
Type=Application
Name=Abfahrtstafel
Exec=$DIR/setup/kiosk.sh
DESK
if command -v raspi-config >/dev/null; then
  sudo raspi-config nonint do_boot_behaviour B4 || true   # Desktop mit automatischem Login
  sudo raspi-config nonint do_blanking 1 || true          # Bildschirmschoner aus
fi

echo
echo "Fertig. Nach einem Neustart (sudo reboot) läuft die Tafel automatisch."
echo "Einstellungen vom Handy/PC: http://$(hostname).local:8080/einstellungen"
echo "Kontrolle:  journalctl -u abfahrtstafel -f    (zeigt Leser, Tunnel und Scans)"
