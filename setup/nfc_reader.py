#!/usr/bin/env python3
"""Liest Karten-UIDs von einem USB-NFC-Leser (z.B. ACR122U, über PC/SC) und schickt sie an die Tafel.

Nur nötig für Leser, die NICHT wie eine Tastatur tippen. Ein «Keyboard-Emulation»-Leser
funktioniert ohne dieses Programm direkt im Browser.

Voraussetzung:  sudo apt install pcscd python3-pyscard
Start:          python3 nfc_reader.py   (läuft als Dienst, siehe install.sh)
"""
import json
import time
import urllib.request

from smartcard.Exceptions import CardConnectionException, NoCardException
from smartcard.System import readers

TAFEL = "http://localhost:8080/api/scan"
GET_UID = [0xFF, 0xCA, 0x00, 0x00, 0x00]  # PC/SC: UID der Karte im Feld
SAME_CARD_PAUSE = 2.0  # Sekunden, bis dieselbe Karte nochmals zählt (gegen Doppel-Scans)


def send(uid):
    body = json.dumps({"code": uid}).encode()
    req = urllib.request.Request(TAFEL, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            print("Karte", uid, "->", r.read().decode()[:120], flush=True)
    except Exception as e:
        print("Tafel nicht erreichbar:", e, flush=True)


def main():
    last_uid, last_seen, present = None, 0.0, False
    while True:
        rs = readers()
        if not rs:
            print("Kein NFC-Leser gefunden, warte …", flush=True)
            time.sleep(3)
            continue
        conn = rs[0].createConnection()
        try:
            conn.connect()
            data, sw1, sw2 = conn.transmit(GET_UID)
            conn.disconnect()
            if (sw1, sw2) == (0x90, 0x00) and data:
                uid = "".join("%02X" % b for b in data)
                now = time.time()
                # nur beim Hinhalten auslösen, nicht solange die Karte liegen bleibt
                if not present and (uid != last_uid or now - last_seen > SAME_CARD_PAUSE):
                    send(uid)
                last_uid, last_seen, present = uid, now, True
        except (NoCardException, CardConnectionException):
            present = False
        except Exception as e:
            print("Lesefehler:", e, flush=True)
            present = False
            time.sleep(1)
        time.sleep(0.25)


if __name__ == "__main__":
    main()
