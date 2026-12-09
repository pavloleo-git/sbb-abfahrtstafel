#!/usr/bin/env python3
"""Liest Karten-UIDs von einem USB-NFC-Leser (z.B. ACR122U, über PC/SC) und schickt sie an die Tafel.

Nur nötig für Leser, die NICHT wie eine Tastatur tippen. Ein «Keyboard-Emulation»-Leser
funktioniert ohne dieses Programm direkt im Browser.

Voraussetzung:  Windows: pip install pyscard     Linux/Pi: sudo apt install pcscd python3-pyscard
Start:          python nfc_reader.py   (läuft auf dem Pi als Dienst, siehe install.sh)

Schnell, weil:
- der Leser nicht mehr ständig abgefragt wird, sondern Windows/pcscd meldet, sobald eine Karte
  aufliegt (SCardGetStatusChange). Kein «readers()» und kein Verbindungsversuch pro Runde mehr.
- die Tafel über 127.0.0.1 angesprochen wird. «localhost» kostet unter Windows oft ~2 s pro Anfrage,
  weil zuerst IPv6 (::1) probiert wird.
"""
import json
import os
import sys
import time
import urllib.request

from smartcard import scard as sc

HERE = os.path.dirname(os.path.abspath(__file__))


def tafel_url():
    if os.environ.get("TAFEL_URL"):
        return os.environ["TAFEL_URL"]
    port = 8080
    try:
        with open(os.path.join(HERE, "..", "config.json"), encoding="utf-8") as f:
            port = int(json.load(f).get("port", 8080))
    except (OSError, ValueError):
        pass
    return f"http://127.0.0.1:{port}/api/scan"


TAFEL = tafel_url()
GET_UID = [0xFF, 0xCA, 0x00, 0x00, 0x00]  # PC/SC: UID der Karte im Feld
SAME_CARD_PAUSE = 2.0  # Sekunden, bis dieselbe Karte nochmals zählt (gegen Doppel-Scans)
# ohne Proxy: ein im System eingestellter Proxy würde sonst auch lokale Anfragen bremsen
_http = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def ms(t0):
    return int((time.perf_counter() - t0) * 1000)


def send(uid, t0):
    body = json.dumps({"code": uid}).encode()
    req = urllib.request.Request(TAFEL, data=body, headers={"Content-Type": "application/json"})
    try:
        with _http.open(req, timeout=5) as r:
            answer = r.read().decode()[:120]
        print(f"Karte {uid} -> {answer}   [Leser {t0['read']} ms, an Tafel {ms(t0['start'])} ms]", flush=True)
    except Exception as e:
        print("Tafel nicht erreichbar:", e, "(läuft server.py?)", flush=True)


def read_uid(ctx, reader):
    hr, hcard, proto = sc.SCardConnect(ctx, reader, sc.SCARD_SHARE_SHARED, sc.SCARD_PROTOCOL_T0 | sc.SCARD_PROTOCOL_T1)
    if hr != sc.SCARD_S_SUCCESS:
        return None
    try:
        hr, resp = sc.SCardTransmit(hcard, proto, GET_UID)
        if hr == sc.SCARD_S_SUCCESS and len(resp) > 2 and resp[-2:] == [0x90, 0x00]:
            return "".join("%02X" % b for b in resp[:-2])
        return None
    finally:
        sc.SCardDisconnect(hcard, sc.SCARD_LEAVE_CARD)


def run(ctx):
    """Wartet auf Karten. Kehrt zurück, wenn der Leser weg ist oder der Dienst neu startet."""
    hr, readers = sc.SCardListReaders(ctx, [])
    if hr != sc.SCARD_S_SUCCESS or not readers:
        print("Kein NFC-Leser gefunden, warte …", flush=True)
        time.sleep(2)
        return
    reader = readers[0]
    print("Bereit:", reader, "->", TAFEL, flush=True)
    state = sc.SCARD_STATE_UNAWARE
    last_uid, last_t = None, 0.0
    while True:
        # blockiert, bis sich am Leser etwas ändert (Karte drauf / weg) oder 5 s vorbei sind
        hr, states = sc.SCardGetStatusChange(ctx, 5000, [(reader, state)])
        if hr == sc.SCARD_E_TIMEOUT:
            continue
        if hr != sc.SCARD_S_SUCCESS:
            print("Leser getrennt oder Dienst neu gestartet, suche Leser …", flush=True)
            return
        _, event, _atr = states[0]
        was_present = bool(state & sc.SCARD_STATE_PRESENT)
        state = event & ~sc.SCARD_STATE_CHANGED
        if event & (sc.SCARD_STATE_UNAVAILABLE | sc.SCARD_STATE_UNKNOWN):
            return
        if not (event & sc.SCARD_STATE_PRESENT) or was_present:
            continue  # Karte weg, oder liegt noch auf: nichts tun
        t = {"start": time.perf_counter()}
        uid = None
        for _ in range(3):  # direkt nach dem Auflegen klappt das erste Lesen manchmal nicht
            uid = read_uid(ctx, reader)
            if uid:
                break
            time.sleep(0.05)
        t["read"] = ms(t["start"])
        if not uid:
            print("Karte erkannt, aber UID nicht lesbar", flush=True)
            continue
        now = time.time()
        if uid == last_uid and now - last_t < SAME_CARD_PAUSE:
            continue
        last_uid, last_t = uid, now
        send(uid, t)


def main():
    while True:
        hr, ctx = sc.SCardEstablishContext(sc.SCARD_SCOPE_USER)
        if hr != sc.SCARD_S_SUCCESS:
            print("PC/SC nicht verfügbar:", sc.SCardGetErrorMessage(hr), flush=True)
            time.sleep(3)
            continue
        try:
            run(ctx)
        except KeyboardInterrupt:
            sys.exit(0)
        except Exception as e:
            print("Lesefehler:", e, flush=True)
            time.sleep(1)
        finally:
            sc.SCardReleaseContext(ctx)


if __name__ == "__main__":
    main()
