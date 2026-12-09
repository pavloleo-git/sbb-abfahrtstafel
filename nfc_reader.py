"""Kartenleser über PC/SC (z.B. ACR122U): liest die UID jeder aufgelegten Karte.

Wird von server.py automatisch in einem eigenen Thread gestartet, sobald pyscard installiert ist.
Ein separates Programm ist nicht mehr nötig.

pyscard installieren:  Windows: start.bat macht das beim ersten Start selbst (oder: py -m pip install pyscard)
                       Raspberry Pi: setup/install.sh (sudo apt install pcscd python3-pyscard)

Leser, die wie eine Tastatur tippen («Keyboard-Wedge»), brauchen das alles nicht:
die tippen direkt in die Tafel im Browser.

Schnell, weil der Leser nicht abgefragt wird: Windows/pcscd melden sich, sobald eine Karte
aufliegt (SCardGetStatusChange), und die UID geht ohne Umweg über HTTP direkt an den Server.
"""
import time

GET_UID = [0xFF, 0xCA, 0x00, 0x00, 0x00]  # PC/SC: UID der Karte im Feld
SAME_CARD_PAUSE = 2.0  # Sekunden, bis dieselbe Karte nochmals zählt (liegt sie länger auf, zählt sie nur einmal)


def available():
    """(True, "") wenn pyscard installiert ist, sonst (False, Grund)."""
    try:
        from smartcard import scard  # noqa: F401
        return True, ""
    except Exception as e:  # ImportError, oder DLL fehlt
        return False, str(e)


def _read_uid(sc, ctx, reader):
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


def _wait_for_cards(sc, ctx, on_uid, log, status):
    """Wartet auf Karten. Kehrt zurück, wenn der Leser weg ist oder der PC/SC-Dienst neu startet."""
    hr, readers = sc.SCardListReaders(ctx, [])
    if hr != sc.SCARD_S_SUCCESS or not readers:
        if status.get("reader") is not None or not status.get("waiting"):
            log("[Leser] Kein NFC-Leser gefunden. Einstecken genügt, er wird automatisch erkannt.")
        status.update(reader=None, waiting=True)
        time.sleep(2)
        return
    reader = readers[0]
    status.update(reader=reader, waiting=False)
    log(f"[Leser] Bereit: {reader}")
    state = sc.SCARD_STATE_UNAWARE
    last_uid, last_t = None, 0.0
    while True:
        # blockiert, bis sich am Leser etwas ändert (Karte drauf / weg) oder 5 s vorbei sind
        hr, states = sc.SCardGetStatusChange(ctx, 5000, [(reader, state)])
        if hr == sc.SCARD_E_TIMEOUT:
            continue
        if hr != sc.SCARD_S_SUCCESS:
            log("[Leser] getrennt, suche Leser …")
            status.update(reader=None)
            return
        _, event, _atr = states[0]
        was_present = bool(state & sc.SCARD_STATE_PRESENT)
        state = event & ~sc.SCARD_STATE_CHANGED
        if event & (sc.SCARD_STATE_UNAVAILABLE | sc.SCARD_STATE_UNKNOWN):
            status.update(reader=None)
            return
        if not (event & sc.SCARD_STATE_PRESENT) or was_present:
            continue  # Karte weg, oder liegt noch auf: nichts tun
        t0 = time.perf_counter()
        uid = None
        for _ in range(3):  # direkt nach dem Auflegen klappt das erste Lesen manchmal nicht
            uid = _read_uid(sc, ctx, reader)
            if uid:
                break
            time.sleep(0.05)
        if not uid:
            log("[Leser] Karte erkannt, aber UID nicht lesbar")
            continue
        now = time.time()
        if uid == last_uid and now - last_t < SAME_CARD_PAUSE:
            continue
        last_uid, last_t = uid, now
        status["last_read_ms"] = int((time.perf_counter() - t0) * 1000)
        on_uid(uid)


def run_forever(on_uid, log=print, status=None):
    """Endlosschleife für einen Hintergrund-Thread: ruft on_uid(uid) für jede aufgelegte Karte auf."""
    from smartcard import scard as sc
    status = status if status is not None else {}
    while True:
        hr, ctx = sc.SCardEstablishContext(sc.SCARD_SCOPE_USER)
        if hr != sc.SCARD_S_SUCCESS:
            if not status.get("no_pcsc"):
                log("[Leser] PC/SC nicht verfügbar:", sc.SCardGetErrorMessage(hr))
            status["no_pcsc"] = True
            time.sleep(3)
            continue
        status["no_pcsc"] = False
        try:
            _wait_for_cards(sc, ctx, on_uid, log, status)
        except Exception as e:
            log("[Leser] Fehler:", e)
            time.sleep(1)
        finally:
            sc.SCardReleaseContext(ctx)


if __name__ == "__main__":
    # Nur zum Testen des Lesers ohne Tafel: zeigt die UID jeder Karte an.
    ok, why = available()
    if not ok:
        raise SystemExit("pyscard fehlt: py -m pip install pyscard   (" + why + ")")
    print("Karte an den Leser halten (Ctrl+C beendet) …")
    run_forever(lambda uid: print("Karte:", uid, flush=True))
