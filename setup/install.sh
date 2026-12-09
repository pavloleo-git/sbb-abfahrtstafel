#!/bin/bash
# Einmalig auf dem Raspberry Pi ausführen:  bash ~/abfahrtstafel/setup/install.sh
set -e
DIR=$HOME/abfahrtstafel
sudo cp "$DIR/setup/abfahrtstafel.service" /etc/systemd/system/
sudo sed -i "s/User=pi/User=$USER/; s#/home/pi#$HOME#g" /etc/systemd/system/abfahrtstafel.service
sudo systemctl daemon-reload
sudo systemctl enable --now abfahrtstafel
chmod +x "$DIR/setup/kiosk.sh"
mkdir -p ~/.config/autostart
cat > ~/.config/autostart/tafel.desktop <<DESK
[Desktop Entry]
Type=Application
Name=Abfahrtstafel
Exec=$DIR/setup/kiosk.sh
DESK

# NFC-Leser über PC/SC (z.B. ACR122U). server.py liest ihn selbst, sobald pyscard da ist.
sudo apt-get install -y pcscd python3-pyscard
# Der Linux-NFC-Treiber blockiert sonst den ACR122U
printf "blacklist pn533\nblacklist pn533_usb\nblacklist nfc\n" | sudo tee /etc/modprobe.d/blacklist-nfc.conf >/dev/null
sudo rmmod pn533_usb pn533 nfc 2>/dev/null || true
sudo systemctl enable --now pcscd
# Früher lief der Leser als eigener Dienst. Der ist jetzt im Server eingebaut, darum abschalten.
if [ -f /etc/systemd/system/nfc-reader.service ]; then
  sudo systemctl disable --now nfc-reader 2>/dev/null || true
  sudo rm -f /etc/systemd/system/nfc-reader.service
  sudo systemctl daemon-reload
fi
sudo systemctl restart abfahrtstafel
echo "Fertig. Nach einem Neustart läuft die Tafel automatisch. Einstellungen: http://$(hostname).local:8080/einstellungen"
