#!/usr/bin/env python3
"""Werkstatt-Abfahrtstafel: kleiner Server ohne Zusatzpakete (nur Python 3).

Start:          Windows: Doppelklick auf start.bat     Pi: läuft als Dienst (setup/install.sh)
                von Hand: python server.py   (--demo = Testdaten ohne Internet, --open = Browser öffnen)
Tafel:          http://<rechner>:8080/
Einstellungen:  http://<rechner>:8080/einstellungen   (auch vom Handy)
Kartenleser:    ein USB-NFC-Leser (ACR122U) wird automatisch erkannt, wenn pyscard installiert ist.
Handy-QR:       der Server startet einen Cloudflare-Tunnel (cloudflared lädt er beim ersten Start selbst). Der QR-Code zeigt dann eine
                https-Adresse, die auch mit mobilen Daten geht (Handy muss nicht im gleichen WLAN sein).
"""
import gzip
import json
import os
import random
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE, "config.json")
CARDS_PATH = os.path.join(BASE, "cards.json")  # an der Tafel registrierte Karten
SETTINGS_PATH = os.path.join(BASE, "settings.json")  # was auf /einstellungen geändert wurde (nicht im Git)
DEMO = "--demo" in sys.argv
VERSION = "2.2"
API = "https://transport.opendata.ch/v1/"
FORMATION_API = "https://api.opentransportdata.swiss/formation/v1/formations_stop_based"

_cache = {}
_inflight = {}  # URL -> Event: Abruf läuft schon, weitere Anfragen warten darauf statt doppelt zu laden
_lock = threading.Lock()
_changed = threading.Condition(_lock)  # weckt die Tafel (Push über /api/events), sobald sich _state ändert
_state = {"seq": 0, "cfg": 0, "show": None, "unknown": None, "register": None, "learned": None}
_learn = {"until": 0.0}  # Einstellungsseite wartet auf eine Karte («Karte jetzt hinhalten»)
_reader = {}  # Status des NFC-Lesers (für die Einstellungsseite)
_wake_live = threading.Event()
_seq_time = {}  # seq -> Zeitpunkt des Scans (für die Zeitmessung «Karte bis Anzeige»)
_board_seen = {"t": 0.0}  # wann zuletzt eine Tafel verbunden war (Vorladen nur, wenn die Tafel läuft)
_last_scan = {"code": None, "t": 0.0}
_tokens = {}  # Registrier-Link-Token -> {"code", "prefill", "exp"}
TOKEN_SECONDS = 600
_tunnel = {"url": "", "state": "aus", "proc": None}  # Cloudflare-Tunnel: öffentliche https-Adresse für den Handy-QR-Code


# Alle Einstellungen mit Standardwerten. Reihenfolge beim Lesen:
#   DEFAULTS  <  config.json (im Git, Grundeinstellungen)  <  settings.json (Seite /einstellungen)
DEFAULTS = {
    "station": "Winterthur", "stationId": "8506000", "title": "",
    "transport": ["train"],  # Verkehrsmittel der grossen Tafel: train, tram, bus, ship, cableway
    "filter": {"fern": True, "regio": True, "sbahn": True, "include": "", "exclude": "", "platforms": "",
               "hideCancelled": False},
    "layout": "list", "page_seconds": 10, "rows": 0, "textScale": 100, "orientation": "auto",
    "bus_panel": True, "bus_station": "Winterthur, Technikum", "bus_stationId": "8580430", "bus_title": "",
    "bus_types": ["bus"], "bus_lines": "", "bus_size": 0,
    "departure_animation": "left", "footer": True, "stoerung": "", "glance_seconds": 15,
    "card_hint": "Karte an den Leser halten → deine Verbindung",
    "formation_order": "a_left",
    "card_reader": True,  # Leser, der wie eine Tastatur tippt (Browser)
    "nfc_reader": True,  # PC/SC-Leser (ACR122U) direkt im Server lesen
    "quick_destinations": ["Zürich HB", "Zürich Flughafen", "St. Gallen", "Schaffhausen", "Frauenfeld", "Bern",
                           "Wil SG", "Effretikon"],
    "prefetch_minutes": 5, "prefetch_hours": [6, 20],
    "port": 8080, "public_url": "", "hotspot": {"ssid": "", "password": ""},
    "tunnel": "auto",  # auto = Tunnel starten (cloudflared wird bei Bedarf heruntergeladen); off = nie
    "settings_pin": "",  # optional: PIN für die Einstellungsseite
    "cards": {},
}
# Diese Werte darf die Einstellungsseite ändern (Rest nur in config.json)
EDITABLE = set(DEFAULTS) - {"port", "public_url", "hotspot", "tunnel", "settings_pin", "cards", "prefetch_hours"}
_cfg_cache = {"key": None, "data": None}


def _read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError as e:
        log(f"Achtung: {os.path.basename(path)} ist kein gültiges JSON ({e}), wird ignoriert")
        return {}


def _merge(base, layer):
    out = dict(base)
    for k, v in (layer or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k != "cards":
            out[k] = {**out[k], **v}
        else:
            out[k] = v
    # Station von Hand umbenannt, aber ohne neue Nummer: alte Nummer nicht mehr benutzen
    for name, sid in (("station", "stationId"), ("bus_station", "bus_stationId")):
        if name in (layer or {}) and sid not in layer and layer[name] != base.get(name):
            out[sid] = ""
    return out


def cfg():
    """Einstellungen lesen. Neu eingelesen wird nur, wenn sich eine Datei geändert hat."""
    key = []
    for p in (CONFIG_PATH, SETTINGS_PATH):
        try:
            key.append(os.stat(p).st_mtime_ns)
        except OSError:
            key.append(None)
    if _cfg_cache["key"] != key:
        _cfg_cache["data"] = _merge(_merge(DEFAULTS, _read_json(CONFIG_PATH)), _read_json(SETTINGS_PATH))
        _cfg_cache["key"] = key
    return _cfg_cache["data"]


def save_settings(values):
    """Geänderte Werte in settings.json schreiben und die Tafel per Push informieren."""
    with _lock:
        cur = _read_json(SETTINGS_PATH)
        for k, v in values.items():
            if k in EDITABLE:
                cur[k] = v
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False, indent=2)
        os.replace(tmp, SETTINGS_PATH)
        _state["cfg"] += 1
        _changed.notify_all()
    _wake_live.set()  # Bahnhof geändert? Gleich neu laden


def git_version():
    """Kurze Commit-Nummer aus .git lesen (ohne git-Programm), damit man sieht, welcher Stand läuft."""
    try:
        gd = os.path.join(BASE, ".git")
        with open(os.path.join(gd, "HEAD"), encoding="utf-8") as f:
            head = f.read().strip()
        if head.startswith("ref:"):
            ref = head[4:].strip()
            p = os.path.join(gd, *ref.split("/"))
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as f:
                    return f.read().strip()[:7]
            with open(os.path.join(gd, "packed-refs"), encoding="utf-8") as f:
                for line in f:
                    if line.strip().endswith(" " + ref):
                        return line[:7]
            return ""
        return head[:7]
    except OSError:
        return ""


def version_text():
    g = git_version()
    return VERSION + (f" · {g}" if g else "")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def ms_since(t0):
    return int((time.perf_counter() - t0) * 1000)


def fetch_json(url, headers=None, ttl=20):
    return fetch_json_age(url, headers, ttl)[0]


def fetch_json_age(url, headers=None, ttl=20, stale=0):
    """Wie fetch_json, gibt zusätzlich das Alter der Daten in Sekunden zurück (0 = frisch geladen).
    stale > 0: ältere Daten (bis stale Sekunden) sofort zurückgeben und im Hintergrund neu laden."""
    now = time.time()
    with _lock:
        hit = _cache.get(url)
        if hit and now - hit[0] < ttl:
            return hit[1], now - hit[0]
        if hit and now - hit[0] < stale:
            if url not in _inflight:
                threading.Thread(target=_quiet_fetch, args=(url, headers), daemon=True).start()
            return hit[1], now - hit[0]
        ev = _inflight.get(url)
        owner = ev is None
        if owner:
            ev = _inflight[url] = threading.Event()
    if not owner:
        ev.wait(20)  # derselbe Abruf läuft schon (z.B. vom Vorladen beim Scan): darauf warten
        with _lock:
            hit = _cache.get(url)
        if hit and hit[0] >= now - 1:
            return hit[1], time.time() - hit[0]
        return fetch_json_age(url, headers, ttl)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "werkstatt-tafel/1.0", "Accept": "application/json", **(headers or {})})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.load(r)
        with _lock:
            if len(_cache) > 300:  # älteste Einträge wegwerfen
                for k in sorted(_cache, key=lambda k: _cache[k][0])[:100]:
                    del _cache[k]
            _cache[url] = (time.time(), data)
        return data, 0
    finally:
        with _lock:
            _inflight.pop(url, None)
        ev.set()


def _quiet_fetch(url, headers=None):
    try:
        fetch_json_age(url, headers, ttl=0)
    except Exception as e:
        log("[Vorladen] Fehler:", e)


def connections_url(frm, to, via=None, limit=6):
    """Gleiche URL für Tafel und Vorladen, damit der Cache trifft."""
    params = [("from", frm), ("to", to), ("limit", limit)]
    for v in via_list(via or []):
        params.append(("via[]", v))
    return API + "connections?" + urllib.parse.urlencode(params)


def prefetch_show(show, why):
    """Verbindungen einer Karte im Hintergrund laden, damit die Tafel sie sofort hat."""
    if DEMO or not show:
        return
    url = connections_url(show["from"], show["to"], show.get("via"))

    def run():
        t0 = time.perf_counter()
        try:
            _, age = fetch_json_age(url, ttl=30)
            if age == 0:
                log(f"[{why}] Verbindungen {show['from']} → {show['to']} geladen in {int((time.perf_counter() - t0) * 1000)} ms")
        except Exception as e:
            log(f"[{why}] {show['from']} → {show['to']} fehlgeschlagen: {e}")

    threading.Thread(target=run, daemon=True).start()


def prefetch_loop():
    """Verbindungen aller registrierten Karten regelmässig vorladen, solange eine Tafel offen ist.
    Dann zeigt die Tafel beim Scan sofort etwas und lädt nur noch im Hintergrund nach.
    Sparsam, weil transport.opendata.ch Anfragen pro Tag begrenzt: config prefetch_minutes (0 = aus),
    prefetch_hours (z.B. [6, 20])."""
    while True:
        try:
            c = cfg()
            minutes = float(c.get("prefetch_minutes", 5))
            hours = c.get("prefetch_hours") or [6, 20]
        except Exception:
            minutes, hours = 5, [6, 20]
        if DEMO or minutes <= 0:
            time.sleep(60)
            continue
        cards = all_cards()
        wait = max(minutes, len(cards) * 1.5) * 60  # viele Karten: seltener, um das Tageslimit zu schonen
        h = datetime.now().hour
        if time.time() - _board_seen["t"] < 120 and hours[0] <= h < hours[1]:
            for show in cards.values():
                if show.get("from") and show.get("to"):
                    try:
                        fetch_json_age(connections_url(show["from"], show["to"], show.get("via")), ttl=wait - 30)
                    except Exception as e:
                        log("[Vorladen] Fehler:", e)
                    time.sleep(1)
        time.sleep(wait if time.time() - _board_seen["t"] < 120 else 30)


# ---------------------------------------------------------------- Abfahrten (im Hintergrund aktuell halten)

LIVE_SECONDS = 30  # so oft lädt der Server die Abfahrten neu (gleich oft wie früher die Tafel)


def board_url(which="board"):
    c = cfg()
    bus = which == "bus"
    name = c.get("bus_station" if bus else "station") or ""
    sid = str(c.get("bus_stationId" if bus else "stationId") or "")
    types = c.get("bus_types" if bus else "transport") or []
    params = [("id", sid) if sid else ("station", name), ("limit", 30 if bus else 60)]
    params += [("transportations[]", t) for t in types]
    return API + "stationboard?" + urllib.parse.urlencode(params)


_SLIM = {}  # URL -> (Zeitstempel der Rohdaten, gekürzte Daten)


def _slim_stop(s):
    s = s or {}
    p = s.get("prognosis") or {}
    return {k: v for k, v in {
        "departureTimestamp": s.get("departureTimestamp"), "arrivalTimestamp": s.get("arrivalTimestamp"),
        "delay": s.get("delay"), "platform": s.get("platform"), "cancelled": s.get("cancelled"),
        "prognosis": {k: p.get(k) for k in ("platform", "departure", "status", "cancelled") if p.get(k) is not None},
    }.items() if v is not None}


def slim_board(data):
    """Nur das behalten, was die Tafel braucht (Koordinaten usw. weg): ca. 5× kleiner, schneller auf dem Pi."""
    out = []
    for d in data.get("stationboard") or []:
        e = {k: d.get(k) for k in ("name", "category", "number", "operator", "to", "cancelled", "info") if d.get(k) is not None}
        e["stop"] = _slim_stop(d.get("stop"))
        e["passList"] = [{"station": {"name": ((x.get("station") or {}).get("name"))},
                          "arrivalTimestamp": x.get("arrivalTimestamp"), "departureTimestamp": x.get("departureTimestamp")}
                         for x in (d.get("passList") or [])]
        out.append(e)
    st = data.get("station") or {}
    return {"station": {"name": st.get("name"), "id": st.get("id")}, "stationboard": out}


def live_board(which="board"):
    """Abfahrten für die Tafel: aus dem Speicher (sofort), wenn nötig einmal live laden."""
    if DEMO:
        return demo_bus() if which == "bus" else demo_board()
    url = board_url(which)
    data, age = fetch_json_age(url, ttl=LIVE_SECONDS + 15, stale=300)
    with _lock:
        hit = _SLIM.get(url)
        if not hit or hit[0] is not data:
            hit = _SLIM[url] = (data, slim_board(data))
    return dict(hit[1], _age=int(age))


def live_loop():
    """Hält Zug- und Busabfahrten aktuell, solange eine Tafel offen ist. Die Tafel muss so nie warten."""
    while True:
        _wake_live.wait(LIVE_SECONDS)
        _wake_live.clear()
        if DEMO or time.time() - _board_seen["t"] > 120:
            continue
        for which in ("board", "bus"):
            if which == "bus" and not cfg().get("bus_panel", True):
                continue
            try:
                fetch_json_age(board_url(which), ttl=LIVE_SECONDS - 5)
            except Exception as e:
                log(f"[Fahrplan] {which} nicht erreichbar: {e}")


# ---------------------------------------------------------------- Formation

EVU_BY_OPERATOR = {"SBB": "SBBP", "THURBO": "THURBO", "SOB": "SOB", "BLS": "BLSP", "TPF": "TPF", "ZB": "ZB", "RHB": "RhB"}


def _read_env_file():
    """Einfache .env-Datei neben server.py lesen (KEY=wert pro Zeile). Ist im .gitignore."""
    out = {}
    try:
        with open(os.path.join(BASE, ".env"), encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def formation_key_source():
    """API-Key für die Zugformation suchen. Reihenfolge:
    1. Umgebungsvariable FORMATION_API_KEY
    2. Datei .env neben server.py mit FORMATION_API_KEY=...
    3. Datei formation_key.txt neben server.py (nur der Key)
    4. "formation_api_key" in config.json (nicht empfohlen, config.json ist im Git)
    .env und formation_key.txt sind im .gitignore und landen nie auf GitHub."""
    k = (os.environ.get("FORMATION_API_KEY") or "").strip()
    if k:
        return k, "Umgebungsvariable FORMATION_API_KEY"
    k = (_read_env_file().get("FORMATION_API_KEY") or "").strip()
    if k:
        return k, ".env"
    try:
        with open(os.path.join(BASE, "formation_key.txt"), encoding="utf-8-sig") as f:
            k = f.read().strip()
            if k:
                return k, "formation_key.txt"
    except OSError:
        pass
    k = (cfg().get("formation_api_key") or "").strip()
    if k:
        return k, "config.json"
    return "", ""


def save_formation_key(key):
    """Key von der Einstellungsseite in formation_key.txt speichern (ist im .gitignore)."""
    path = os.path.join(BASE, "formation_key.txt")
    key = (key or "").strip()
    if key:
        with open(path, "w", encoding="utf-8") as f:
            f.write(key + "\n")
    elif os.path.exists(path):
        os.remove(path)


def test_formation_key(key):
    q = urllib.parse.urlencode({"evu": "SBBP", "operationDate": datetime.now().strftime("%Y-%m-%d"), "trainNumber": "1"})
    req = urllib.request.Request(FORMATION_API + "?" + q, headers={"Authorization": "Bearer " + key, "Accept": "application/json",
                                                                 "User-Agent": "werkstatt-tafel/" + VERSION})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return {"ok": True, "msg": f"Key funktioniert (HTTP {r.status})"}
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return {"ok": False, "msg": f"Key wird abgelehnt (HTTP {e.code})"}
        return {"ok": True, "msg": f"Key funktioniert (HTTP {e.code}, Testzug nicht gefunden ist normal)"}
    except Exception as e:
        return {"ok": False, "msg": f"API nicht erreichbar: {e}"}


def formation_key():
    return formation_key_source()[0]


def _stop_text(st):
    sp = (st.get("scheduledStop") or {}).get("stopPoint") or {}
    return " ".join(str(v) for v in sp.values() if isinstance(v, (str, int))).lower()


def _norm_name(n):
    n = str(n or "").strip().lower()
    for suf in (" hb", " hauptbahnhof"):
        if n.endswith(suf):
            n = n[: -len(suf)]
    return n


def find_stop(stops, stop, uic):
    """Den Halt der Tafel finden (über UIC-Nummer oder Namen), sonst den ersten mit Sektoren.
    Wichtig: nur exakte Treffer zählen zuerst, sonst landet man bei «Winterthur» z.B. auf
    «Winterthur Grüze» oder «Oberwinterthur» und zeigt deren Sektoren."""
    uic = str(uic or "").strip().lstrip("0")
    s = _norm_name(stop)
    if uic:
        for st in stops:
            sp = (st.get("scheduledStop") or {}).get("stopPoint") or {}
            vals = [str(v).strip().lstrip("0") for v in sp.values() if isinstance(v, (str, int))]
            # UIC kann 7-stellig (8506000) oder mit Länderpräfix (858506000…) daherkommen
            if any(v == uic or (len(v) > len(uic) and v.endswith(uic) and len(v) - len(uic) <= 2) for v in vals):
                return st
    if s:
        for st in stops:
            sp = (st.get("scheduledStop") or {}).get("stopPoint") or {}
            if _norm_name(sp.get("name")) == s:
                return st
        for st in stops:
            sp = (st.get("scheduledStop") or {}).get("stopPoint") or {}
            if _norm_name(sp.get("name")).startswith(s + " "):
                return st
    for st in stops:
        if "@" in ((st.get("formationShort") or {}).get("formationShortString") or ""):
            return st
    return stops[0]


def formation(train, date, stop, operator, category="", uic="", raw=False):
    train = (train or "").lstrip("0")
    key = formation_key()
    if DEMO:
        return example_formation(category, train, stop, "Demo-Modus")
    if not key:
        return example_formation(category, train, stop, "kein API-Key (siehe ANLEITUNG)")
    if not train:
        return example_formation(category, train, stop, "Zugnummer unbekannt")
    evus = []
    first = EVU_BY_OPERATOR.get((operator or "").upper())
    if first:
        evus.append(first)
    for e in ("SBBP", "THURBO", "SOB", "BLSP"):
        if e not in evus:
            evus.append(e)
    last_err = None
    for evu in evus:
        q = urllib.parse.urlencode({"evu": evu, "operationDate": date, "trainNumber": train})
        try:
            data = fetch_json(FORMATION_API + "?" + q, headers={"Authorization": "Bearer " + key}, ttl=300)
        except Exception as e:  # 404 / 400 = falsches EVU -> nächstes probieren
            last_err = str(e)
            continue
        stops = data.get("formationsAtScheduledStops") or []
        if not stops:
            continue
        if raw:
            return {"evu": evu, "raw": data}
        pick = find_stop(stops, stop, uic)
        sched = pick.get("scheduledStop") or {}
        short = (pick.get("formationShort") or {}).get("formationShortString")
        if not short:
            continue
        return {
            "evu": evu,
            "stop": (sched.get("stopPoint") or {}).get("name"),
            "track": sched.get("track"),
            "short": short,
            "example": False,
        }
    return example_formation(category, train, stop, "keine Daten (" + (last_err or "Zug nicht gefunden") + ")")


# Beispiel-Formationen (gleiches Format wie die echte API), falls kein Key / keine Daten.
# Typen: 1/2 = Klasse, 12 = gemischt, WR = Restaurant, FA = Familienwagen, LK = Lok.
# Attribute nach #: BHP = Rollstuhl, VH = Velohaken, KW = Kinderwagen, BZ = Business, FZ = Familienzone, NF = Niederflur
EXAMPLE_FORMATIONS = {
    # nach echten Daten Winterthur (Dez. 2026): F = leerer Platz am Perron, "X@B" = nach X beginnt Sektor B
    "IC": "@A,F,F@B,[(LK,1:1#BHP;BZ;NF,1:2#NF@C,1:3#NF,2:4#NF@D,2:5#NF@E,2:6#NF,2:7#NF@F,>2:8#NF,FA):9#VH;NF]@G,F,F@H,F,F",
    "EC": "@A,F@B,[(1:1,1:2@C,12:3#BHP,WR:4@D,2:5#VH,2:6#KW@E,2:7,2:8#VH)]@F,F,F@G,F,F@H,F",
    "IR": "@A,F,F@B,F,F,[(2#KW;FZ;NF@C,2#BHP;KW;NF@D,12#BZ;NF,1#VH;BZ;NF@E,2#NF,2)#VH;NF]@F,F,F@G,F,F@H,F,F",
    "RE": "@A,F,F@B,F,F,[(2#NF@C,2#VH;KW;NF,2#BHP;NF@D,1)#NF],F@E,F@F,F,F,F",
    "S": "@A,F,F@B,F,F,[(2#NF@C,12#NF@D,2#VH;KW;NF,2#BHP;NF@E,12#NF,2)#NF]@F,F,F@G,F,F@H,F,F,F",
}


def example_formation(category, train, stop, reason):
    cat = (category or "").upper()
    if cat in ("ICE", "ICN", "TGV", "RJX", "RJ", "EN", "NJ"):
        cat = "EC"
    short = EXAMPLE_FORMATIONS.get(cat) or EXAMPLE_FORMATIONS["S" if cat.startswith("S") else "RE"]
    return {"evu": "", "stop": stop, "track": "", "short": short, "example": True, "reason": reason}


# ---------------------------------------------------------------- Scan / Anzeige

def norm_code(code):
    return (code or "").strip().upper().replace(":", "").replace(" ", "").replace("-", "")


def load_cards():
    try:
        with open(CARDS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write_cards(cards):
    tmp = CARDS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cards, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CARDS_PATH)


def save_card(code, entry, old_code=None):
    with _lock:
        cards = {norm_code(k): v for k, v in load_cards().items()}
        if old_code and norm_code(old_code) != norm_code(code):
            cards.pop(norm_code(old_code), None)
        cards[norm_code(code)] = entry
        _write_cards(cards)


def delete_card(code):
    with _lock:
        cards = {norm_code(k): v for k, v in load_cards().items()}
        found = cards.pop(norm_code(code), None) is not None
        _write_cards(cards)
    return found


def all_cards():
    cards = {norm_code(k): v for k, v in (cfg().get("cards") or {}).items()}
    cards.update({norm_code(k): v for k, v in load_cards().items()})
    return cards


def resolve_scan(code):
    code = (code or "").strip()
    cards = all_cards()
    norm = norm_code(code)
    if norm in cards:
        return cards[norm]
    # Handy-Ausweis (karte.html): "TAFEL" + Hex von "Von>Nach|Name|Via".
    # Hex (0-9, a-f) wird gewählt, weil der Scanner wie eine US-Tastatur tippt und
    # Umlaute, ">" oder "|" auf einer Schweizer Tastatur sonst falsch ankommen.
    if norm.startswith("TAFEL") and len(norm) > 7:
        try:
            body = bytes.fromhex(norm[5:]).decode("utf-8")
            parts = body.split("|")
            a, b = parts[0].split(">", 1)
            return {"from": a.strip(), "to": b.strip(),
                    "name": (parts[1] if len(parts) > 1 else "").strip(),
                    "via": via_list(parts[2] if len(parts) > 2 else "")}
        except (ValueError, UnicodeDecodeError):
            pass
    # QR-Code-Format:  tafel:Winterthur>Bern|Leo   oder eine URL mit ?from=..&to=..
    if code.lower().startswith("tafel:"):
        body = code[6:]
        name = ""
        if "|" in body:
            body, name = body.split("|", 1)
        if ">" in body:
            a, b = body.split(">", 1)
            return {"from": a.strip(), "to": b.strip(), "name": name.strip()}
    if "from=" in code and "to=" in code:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(code).query)
        if q.get("from") and q.get("to"):
            return {"from": q["from"][0], "to": q["to"][0], "name": (q.get("name") or [""])[0]}
    return None


def via_list(v):
    if isinstance(v, list):
        return [str(x).strip()[:80] for x in v if str(x).strip()][:5]
    return [x.strip() for x in str(v or "").split("|") if x.strip()][:5]


def base_url():
    c = cfg()
    port = int(c.get("port", 8080))
    if c.get("public_url"):
        return c["public_url"].rstrip("/")
    if _tunnel["url"]:
        return _tunnel["url"]  # geht von überall, auch mit mobilen Daten
    if (c.get("hotspot") or {}).get("ssid"):
        return f"http://10.42.0.1:{port}"  # Standard-Adresse des Pi-Hotspots (NetworkManager)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 80))  # es wird nichts gesendet, nur die eigene LAN-Adresse ermittelt
        ip = s.getsockname()[0]
        s.close()
    except OSError:
        ip = socket.gethostname() + ".local"
    return f"http://{ip}:{port}"


def start_register(code, prefill):
    now = time.time()
    token = secrets.token_urlsafe(6)
    with _lock:
        for t in [t for t, v in _tokens.items() if v["exp"] < now]:
            del _tokens[t]
        _tokens[token] = {"code": code, "prefill": prefill, "exp": now + TOKEN_SECONDS}
        _state["seq"] += 1
        url = base_url()
        _state["register"] = {"code": code, "prefill": prefill, "url": url + "/neu/" + token,
                              "seconds": TOKEN_SECONDS, "public": url.startswith("https://")}
        _changed.notify_all()


def set_show(show):
    with _lock:
        _state["seq"] += 1
        _state["show"] = show
        _state["register"] = None
        if show:
            _state["unknown"] = None
        _seq_time[_state["seq"]] = time.time()
        for k in [k for k in _seq_time if k < _state["seq"] - 20]:
            del _seq_time[k]
        _changed.notify_all()


def handle_scan(code, source="Leser"):
    """Eine Karte wurde gelesen (NFC-Leser im Server, Tastatur-Leser im Browser oder QR)."""
    code = str(code or "").strip()[:300]
    n = norm_code(code)
    now = time.time()
    if _last_scan["code"] == n and now - _last_scan["t"] < 1.5:
        return {"ok": True, "duplicate": True}  # z.B. zwei Leseprogramme gleichzeitig: nur einmal zählen
    again = _last_scan["code"] == n and now - _last_scan["t"] < 12
    _last_scan.update(code=n, t=now)
    if _learn["until"] > now and len(n) >= 4:
        # Einstellungsseite wartet auf eine Karte: nur die Nummer melden, Tafel bleibt ruhig
        with _lock:
            _learn["until"] = 0
            _state["learned"] = {"code": n, "t": now, "known": n in all_cards()}
            _changed.notify_all()
        log(f"[Scan] Karte …{n[-4:]} für die Einstellungen übernommen")
        return {"ok": True, "learned": n}
    show = resolve_scan(code)
    log(f"[Scan/{source}] Karte …{n[-4:]}: " + (f"{show.get('name') or ''} {show['from']} → {show['to']}" if show else "unbekannt"))
    if show and not again:
        prefetch_show(show, "Scan")
    if show and again and n in all_cards():
        start_register(n, show)  # gleiche Karte nochmals innert 12 s: Strecke ändern
        return {"ok": True, "register": True}
    if show:
        set_show(show)
        return {"ok": True, "show": show}
    if len(n) >= 4:
        start_register(n, None)
    else:
        with _lock:
            _state["seq"] += 1
            _state["unknown"] = code
            _changed.notify_all()
    return {"ok": False, "unknown": code}


TUNNEL_RE = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com(?![\w/.-])")


def find_cloudflared():
    for name in ("cloudflared", "cloudflared.exe"):
        local = os.path.join(BASE, name)
        if os.path.isfile(local):
            return local
    return shutil.which("cloudflared")


def start_tunnel():
    """Cloudflare «Quick Tunnel»: gratis, ohne Konto, nur ausgehende Verbindung (kein Port im Router öffnen).
    Die Adresse (https://….trycloudflare.com) ändert sich bei jedem Start. Das macht nichts, weil der
    QR-Code bei jedem Scan neu erzeugt wird. Über den Tunnel ist nur das Handy-Formular erreichbar."""
    mode = str(cfg().get("tunnel", "auto")).lower()
    if mode in ("off", "aus", "false", "0", "no") or DEMO and mode == "auto":
        _tunnel["state"] = "aus"
        return
    port = int(cfg().get("port", 8080))
    import atexit
    atexit.register(lambda: _tunnel["proc"] and _tunnel["proc"].poll() is None and _tunnel["proc"].terminate())

    def run():
        exe = find_cloudflared() or download_cloudflared()
        if not exe:
            return
        _tunnel_loop(exe, port)
    threading.Thread(target=run, daemon=True, name="tunnel").start()


CLOUDFLARED_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/"


def download_cloudflared():
    """cloudflared fehlt: einmalig neben server.py herunterladen (Windows und Linux), damit Start genügt."""
    import platform
    mach = platform.machine().lower()
    arch = {"amd64": "amd64", "x86_64": "amd64", "aarch64": "arm64", "arm64": "arm64",
            "armv7l": "arm", "armv6l": "arm", "x86": "386", "i386": "386", "i686": "386"}.get(mach)
    if os.name == "nt":
        name, target = f"cloudflared-windows-{arch or 'amd64'}.exe", os.path.join(BASE, "cloudflared.exe")
    elif sys.platform.startswith("linux") and arch:
        name, target = f"cloudflared-linux-{arch}", os.path.join(BASE, "cloudflared")
    else:
        _tunnel["state"] = "cloudflared nicht installiert"
        return None
    _tunnel["state"] = "lädt cloudflared herunter …"
    log(f"[Tunnel] cloudflared fehlt, lade {name} herunter (einmalig, ca. 40 MB) …")
    part = target + ".part"
    try:
        req = urllib.request.Request(CLOUDFLARED_URL + name, headers={"User-Agent": "werkstatt-tafel/" + VERSION})
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        if os.path.getsize(part) < 5_000_000:
            raise OSError("Datei zu klein, Download unvollständig")
        os.replace(part, target)
        if os.name != "nt":
            os.chmod(target, 0o755)
        log("[Tunnel] cloudflared heruntergeladen.")
        return target
    except Exception as e:
        try:
            os.remove(part)
        except OSError:
            pass
        _tunnel["state"] = "cloudflared-Download fehlgeschlagen"
        log(f"[Tunnel] Download fehlgeschlagen ({e}). QR-Code geht dann nur im gleichen WLAN. "
            "Neuer Versuch beim nächsten Start.")
        return None


def _tunnel_loop(exe, port):
    wait = 5
    while True:
        _tunnel["state"] = "startet …"
        t0 = time.time()
        try:
            proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _tunnel["proc"] = proc
            last = ""
            for line in proc.stdout:
                if line.strip():
                    last = line.strip()
                m = TUNNEL_RE.search(line)
                if m and not _tunnel["url"]:
                    _tunnel.update(url=m.group(0), state="aktiv")
                    log(f"[Tunnel] Handy-Formular von überall erreichbar: {m.group(0)}")
            proc.wait()
            log(f"[Tunnel] beendet (Code {proc.returncode}): {last[-200:]} · neuer Versuch in {wait} s")
        except OSError as e:
            log("[Tunnel] konnte nicht starten:", e)
        _tunnel.update(url="", state="getrennt, neuer Versuch …")
        if time.time() - t0 > 300:
            wait = 5
        time.sleep(wait)
        wait = min(wait * 2, 300)


def start_nfc():
    """NFC-Leser (PC/SC) im Hintergrund starten, falls pyscard installiert ist."""
    if not cfg().get("nfc_reader", True):
        _reader.update(state="aus (config nfc_reader)")
        return
    try:
        import nfc_reader
    except ImportError as e:
        _reader.update(state=f"nfc_reader.py fehlt ({e})")
        return
    ok, why = nfc_reader.available()
    if not ok and os.name == "nt":
        # Windows: pyscard einmalig selbst installieren, damit «Start» genügt (im Hintergrund, Tafel läuft schon)
        threading.Thread(target=_install_pyscard, args=(nfc_reader,), daemon=True).start()
        return
    if not ok:
        _reader.update(state="pyscard nicht installiert")
        print("Kein PC/SC-Kartenleser aktiv (pyscard fehlt). Auf dem Pi: bash setup/install.sh, sonst "
              "«python3 -m pip install pyscard». Leser, die wie eine Tastatur tippen, gehen auch so.")
        return
    _run_nfc(nfc_reader)


def _run_nfc(nfc_reader):
    _reader.update(state="aktiv")
    threading.Thread(target=nfc_reader.run_forever, args=(lambda uid: handle_scan(uid, "NFC"), log, _reader),
                     daemon=True, name="nfc").start()


def _install_pyscard(nfc_reader):
    import importlib
    import site
    import subprocess
    _reader.update(state="installiere pyscard …")
    log("[Leser] pyscard fehlt, wird einmalig installiert (pip install pyscard) …")
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q", "pyscard"] + ([] if in_venv else ["--user"])
    try:
        subprocess.run(cmd, check=True, timeout=300)
    except Exception as e:
        _reader.update(state="pyscard konnte nicht installiert werden")
        log(f"[Leser] Installation fehlgeschlagen ({e}). Von Hand: py -m pip install pyscard")
        return
    if not in_venv:
        site.addsitedir(site.getusersitepackages())
    importlib.invalidate_caches()
    ok, why = nfc_reader.available()
    if ok:
        log("[Leser] pyscard installiert.")
        _run_nfc(nfc_reader)
    else:
        _reader.update(state="pyscard installiert, Neustart nötig")
        log(f"[Leser] pyscard installiert, bitte Tafel neu starten ({why})")


# ---------------------------------------------------------------- Demo-Daten

DEMO_STOERUNG = ("Störung: Beeinträchtigung zwischen Winterthur und Frauenfeld. Grund: Reparatur an der Fahrleitung. "
                 "Es ist mit Verspätungen und Zugausfällen zu rechnen. (Demo-Text)")

DEMO_LINES = [
    ("IC", "1", "St. Gallen", ["Wil SG", "Uzwil", "Flawil", "Gossau SG"], "5", "SBB"),
    ("S", "12", "Brugg AG", ["Effretikon", "Stettbach", "Zürich Stadelhofen"], "3", "SBB"),
    ("IR", "75", "Konstanz", ["Frauenfeld", "Weinfelden", "Kreuzlingen"], "6", "THURBO"),
    ("IC", "5", "Lausanne", ["Zürich Flughafen", "Zürich HB", "Biel/Bienne"], "4", "SBB"),
    ("S", "33", "Schaffhausen", ["Hettlingen", "Henggart", "Andelfingen"], "8", "SBB"),
    ("S", "41", "Bülach", ["Töss", "Wülflingen", "Pfungen"], "9", "THURBO"),
    ("EC", "", "München Hbf", ["St. Gallen", "Lindau-Reutin", "Memmingen"], "5", "SBB"),
    ("S", "7", "Rapperswil SG", ["Effretikon", "Zürich HB", "Meilen"], "7", "SBB"),
    ("RE", "48", "Wil SG", ["Elgg", "Aadorf", "Eschlikon"], "2", "THURBO"),
    ("S", "11", "Aarau", ["Kemptthal", "Effretikon", "Zürich HB"], "3", "SBB"),
    ("IR", "36", "Basel SBB", ["Zürich Flughafen", "Zürich HB", "Brugg AG"], "4", "SBB"),
    ("S", "35", "Wil SG", ["Räterschen", "Elgg", "Aadorf"], "1", "THURBO"),
]


DEMO_BUSES = [
    ("1", "Winterthur, Oberwinterthur"), ("1", "Winterthur, Töss"), ("2", "Winterthur, Seen"), ("2", "Winterthur, Wülflingen"),
    ("3", "Winterthur, Rosenberg"), ("3", "Winterthur, Oberseen"), ("5", "Winterthur, Technorama"), ("7", "Elsau, Melcher"), ("4", "Winterthur, Archstrasse/HB"),
]


def demo_bus():
    rnd = random.Random(int(time.time() // 3600) + 7)
    now = int(time.time() // 60 * 60)
    out = []
    t = now - 60
    for i in range(24):
        num, dest = DEMO_BUSES[i % len(DEMO_BUSES)]
        t += rnd.choice([60, 60, 120, 180])
        delay = rnd.choice([0, 0, 0, 1, 1, 2, 3, 4])
        out.append({"stop": {"departure": _iso(t), "departureTimestamp": t, "delay": delay, "platform": "",
                             "prognosis": {}},
                    "name": "B " + num, "category": "B", "number": num, "operator": "SW", "to": dest})
    return {"station": {"name": "Winterthur, Technikum"}, "stationboard": out}


def _iso(ts):
    return datetime.fromtimestamp(ts).astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")


def demo_board():
    rnd = random.Random(int(time.time() // 3600))
    now = int(time.time() // 60 * 60)
    out = []
    t = now - 60
    for i in range(36):
        cat, num, dest, via, pl, op = DEMO_LINES[i % len(DEMO_LINES)]
        t += rnd.choice([60, 120, 120, 180, 240])
        delay = rnd.choice([0, 0, 0, 0, 1, 2, 3, 5, 7])
        newpl = pl if rnd.random() > 0.08 else str(int(pl) + 1)
        cancelled = i == 3
        info = ""
        if cancelled:
            info = f"Nach {dest}: Ersatz mit dem nächsten Zug, umsteigen in Zürich HB"
        elif newpl != pl:
            info = f"Gleisänderung: Abfahrt heute auf Gleis {newpl}"
        nr = str(700 + 2 * i) if cat in ("IC", "IR", "EC") else str(18000 + 100 * (int(num or 0)) + i)
        pass_list = [{"station": {"name": "Winterthur"}, "departureTimestamp": t}] + [
            {"station": {"name": n}, "arrivalTimestamp": t + 300 * (k + 1)} for k, n in enumerate(via)
        ] + [{"station": {"name": dest}, "arrivalTimestamp": t + 300 * (len(via) + 1)}]
        out.append({
            "stop": {"departure": _iso(t), "departureTimestamp": t, "delay": delay, "platform": pl,
                     "prognosis": {"platform": newpl if newpl != pl else None,
                                   "departure": _iso(t + delay * 60) if delay else None}},
            "name": nr, "category": cat, "number": num, "operator": op, "to": dest,
            "passList": pass_list, "cancelled": cancelled, "info": info,
        })
    return {"station": {"name": "Winterthur"}, "stationboard": out}


def demo_connections(frm, to, limit):
    now = int(time.time() // 60 * 60)
    rnd = random.Random(int(time.time() // 3600))
    conns = []
    for i in range(limit):
        dep = now + 240 + i * 1800
        d1 = rnd.choice([0, 0, 3, 6])
        mid = "Zürich HB" if to != "Zürich HB" else "Effretikon"
        a1 = dep + 22 * 60
        d2 = dep + 32 * 60
        arr = d2 + 56 * 60
        stops1 = [("Winterthur", None, dep, d1), ("Zürich Flughafen", dep + 12 * 60, dep + 14 * 60, d1),
                  (mid, a1, None, max(0, d1 - 1))]
        stops2 = [(mid, None, d2, 0), ("Aarau", d2 + 25 * 60, d2 + 26 * 60, 2),
                  ("Olten", d2 + 34 * 60, d2 + 36 * 60, 2), (to, arr, None, 1)]

        def pl(stops):
            return [{"station": {"name": n}, "arrivalTimestamp": a, "departureTimestamp": d, "delay": dl,
                     "platform": ""} for n, a, d, dl in stops]

        sec1 = {"journey": {"name": "IC 5 7" + str(10 + i), "category": "IC", "number": "5", "operator": "SBB",
                            "to": "Lausanne", "passList": pl(stops1), "capacity1st": 1, "capacity2nd": rnd.choice([1, 2, 3])},
                "walk": None,
                "departure": {"station": {"name": frm}, "departureTimestamp": dep, "delay": d1, "platform": "4",
                              "prognosis": {"platform": None}},
                "arrival": {"station": {"name": mid}, "arrivalTimestamp": a1, "delay": max(0, d1 - 1), "platform": "33"}}
        sec2 = {"journey": {"name": "IC 1 7" + str(20 + i), "category": "IC", "number": "1", "operator": "SBB",
                            "to": "Genève-Aéroport", "passList": pl(stops2), "capacity1st": 2, "capacity2nd": rnd.choice([2, 3])},
                "walk": None,
                "departure": {"station": {"name": mid}, "departureTimestamp": d2, "delay": 0, "platform": "31",
                              "prognosis": {"platform": None}},
                "arrival": {"station": {"name": to}, "arrivalTimestamp": arr, "delay": 1, "platform": "7"}}
        conns.append({
            "from": {"station": {"name": frm}, "departureTimestamp": dep, "delay": d1, "platform": "4",
                     "prognosis": {"platform": None}},
            "to": {"station": {"name": to}, "arrivalTimestamp": arr, "delay": 1, "platform": "7"},
            "duration": "00d0%d:%02d:00" % ((arr - dep) // 3600, (arr - dep) % 3600 // 60),
            "transfers": 1, "products": ["IC 5", "IC 1"],
            "capacity1st": 1, "capacity2nd": sec1["journey"]["capacity2nd"],
            "sections": [sec1, sec2],
        })
    return {"connections": conns}


# ---------------------------------------------------------------- HTTP

MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
        ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        gz = len(body) > 4000 and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:
            body = gzip.compress(body, 5)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, name):
        path = os.path.normpath(os.path.join(BASE, "static", name))
        if not path.startswith(os.path.join(BASE, "static")) or not os.path.isfile(path):
            self.send_error(404)
            return
        with open(path, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(os.path.splitext(path)[1], "application/octet-stream"))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def pin_ok(self):
        pin = str(cfg().get("settings_pin") or "")
        return not pin or self.headers.get("X-Pin", "") == pin

    def read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 50000:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def via_tunnel(self):
        """Anfrage kam über den Cloudflare-Tunnel (also aus dem Internet)? Cloudflare setzt diese Header immer."""
        return bool(self.headers.get("Cf-Ray") or self.headers.get("Cf-Connecting-Ip"))

    def public_allowed(self, method, p, token):
        """Aus dem Internet geht nur das Handy-Formular, und nur mit einem gültigen QR-Token."""
        t = _tokens.get(token or "")
        valid = bool(t and t["exp"] >= time.time())
        if method == "GET":
            if p.startswith("/neu/"):
                return True  # die Seite selbst; sie zeigt «abgelaufen», wenn das Token nicht stimmt
            if p in ("/api/reg", "/api/locations", "/api/connections"):
                return valid
            return False
        return p == "/api/register"  # prüft das Token selbst

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        p = u.path
        if self.via_tunnel() and not self.public_allowed("GET", p, q.get("token")):
            return self.send_error(404)
        try:
            if p in ("/", "/index.html"):
                return self.send_file("board.html")
            if p in ("/handy", "/handy/"):
                return self.send_file("handy.html")
            if p in ("/karte", "/karte/"):
                return self.send_file("karte.html")
            if p.startswith("/neu/"):
                return self.send_file("neu.html")
            if p in ("/einstellungen", "/einstellungen/", "/settings"):
                return self.send_file("einstellungen.html")
            if p == "/api/reg":
                t = _tokens.get(q.get("token", ""))
                if not t or t["exp"] < time.time():
                    return self.send_json({"error": "Link abgelaufen. Karte nochmals an den Leser halten."}, 404)
                c = cfg()
                return self.send_json({"ok": True, "prefill": t["prefill"], "card": t["code"][-4:],
                                       "station": c.get("station"), "quick": c.get("quick_destinations", [])})
            if p.startswith("/static/"):
                return self.send_file(p[len("/static/"):])
            if p == "/api/config":
                return self.send_json(public_config())
            if p == "/api/settings":
                return self.send_json(settings_info())
            if p == "/api/board":
                _board_seen["t"] = time.time()
                return self.send_json(live_board("board"))
            if p == "/api/bus":
                return self.send_json(live_board("bus"))
            if p == "/api/connections":
                frm, to = q.get("from", ""), q.get("to", "")
                if not frm or not to:
                    return self.send_json({"error": "from/to fehlt"}, 400)
                limit = max(1, min(int(q.get("limit", 6)), 10))
                if DEMO:
                    return self.send_json(demo_connections(frm, to, limit))
                url = connections_url(frm, to, urllib.parse.parse_qs(u.query).get("via", []), limit)
                t0 = time.perf_counter()
                # fast=1 (erste Anzeige nach dem Scan): vorgeladene Daten bis 15 min alt sofort nehmen
                data, age = fetch_json_age(url, ttl=30, stale=900 if q.get("fast") else 0)
                if q.get("fast"):
                    log(f"[Tafel] Verbindungen {frm} → {to}: " + (f"aus Vorladen ({int(age)} s alt)" if age else
                        f"live geladen in {int((time.perf_counter() - t0) * 1000)} ms"))
                return self.send_json(dict(data, _age=int(age)))
            if p == "/api/locations":
                if DEMO:
                    names = sorted({l[2] for l in DEMO_LINES} | {"Winterthur", "Zürich HB", "Bern", "Winterthur, Technikum"})
                    s = q.get("query", "").lower()
                    return self.send_json({"stations": [{"name": n, "id": str(8506000 + i)} for i, n in enumerate(names) if s in n.lower()][:8]})
                url = API + "locations?" + urllib.parse.urlencode({"query": q.get("query", ""), "type": "station"})
                return self.send_json(fetch_json(url, ttl=3600))
            if p == "/api/formation":
                return self.send_json(formation(q.get("train", ""), q.get("date", ""), q.get("stop", ""),
                                                q.get("operator", ""), q.get("category", ""), q.get("uic", ""),
                                                q.get("raw") == "1"))
            if p == "/api/state":
                if not q.get("settings"):
                    _board_seen["t"] = time.time()
                with _lock:
                    return self.send_json(dict(_state))
            if p == "/api/events":
                return self.events()
            self.send_error(404)
        except Exception as e:
            self.send_json({"error": str(e)}, 502)

    def events(self):
        """Server-Sent Events: die Tafel bekommt Scans sofort, statt alle 1.5 s nachzufragen."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        last = None
        try:
            while True:
                _board_seen["t"] = time.time()
                with _changed:
                    if last == (_state["seq"], _state["cfg"]):
                        _changed.wait(15)
                    st = dict(_state)
                if (st["seq"], st["cfg"]) != last:
                    last = (st["seq"], st["cfg"])
                    self.wfile.write(("data: " + json.dumps(st, ensure_ascii=False) + "\n\n").encode("utf-8"))
                else:
                    self.wfile.write(b": ping\n\n")  # hält die Verbindung offen
                self.wfile.flush()
        except (OSError, ValueError):
            pass  # Tafel neu geladen / geschlossen
        self.close_connection = True

    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        if self.via_tunnel() and not self.public_allowed("POST", p, None):
            return self.send_error(404)
        body = self.read_body()
        if p == "/api/timing":
            with _lock:
                t = _seq_time.get(body.get("seq"))
            if t:
                log(f"[Tafel] «Meine Verbindung» {body.get('what', 'angezeigt')} {(time.time() - t) * 1000:.0f} ms nach dem Scan")
            return self.send_json({"ok": True})
        if p == "/api/show":
            if not body.get("from") or not body.get("to"):
                return self.send_json({"error": "from/to fehlt"}, 400)
            show = {"from": str(body["from"])[:80], "to": str(body["to"])[:80],
                    "name": str(body.get("name") or "")[:40], "via": via_list(body.get("via"))}
            set_show(show)
            return self.send_json({"ok": True, "show": show})
        if p == "/api/scan":
            return self.send_json(handle_scan(body.get("code"), "Browser"))
        if p == "/api/settings":
            values = body.get("values") or {}
            # die Tafel selbst darf nur die Breite der Bus-Spalte speichern (Trennbalken), alles andere braucht die PIN
            if not (body.get("from") == "board" and set(values) <= {"bus_size"}) and not self.pin_ok():
                return self.send_json({"error": "PIN falsch", "pin": True}, 403)
            if not isinstance(values, dict):
                return self.send_json({"error": "values fehlt"}, 400)
            save_settings(values)
            return self.send_json({"ok": True})
        if p in ("/api/cards", "/api/cards/delete", "/api/learn", "/api/key", "/api/key/test", "/api/settings/reset") and not self.pin_ok():
            return self.send_json({"error": "PIN falsch", "pin": True}, 403)
        if p == "/api/cards":
            code = norm_code(body.get("code"))
            frm, to = str(body.get("from") or "").strip()[:80], str(body.get("to") or "").strip()[:80]
            if len(code) < 4:
                return self.send_json({"error": "Karten-Nr. fehlt (mind. 4 Zeichen)"}, 400)
            if not frm or not to:
                return self.send_json({"error": "Von und Nach angeben"}, 400)
            save_card(code, {"name": str(body.get("name") or "").strip()[:40], "from": frm, "to": to,
                             "via": via_list(body.get("via"))}, body.get("old_code"))
            return self.send_json({"ok": True})
        if p == "/api/cards/delete":
            return self.send_json({"ok": delete_card(body.get("code"))})
        if p == "/api/learn":
            with _lock:
                _learn["until"] = time.time() + 60 if body.get("on", True) else 0
                _state["learned"] = None
            return self.send_json({"ok": True})
        if p == "/api/key":
            save_formation_key(body.get("key"))
            return self.send_json({"ok": True, "key": key_info()})
        if p == "/api/key/test":
            key = str(body.get("key") or "").strip() or formation_key()
            if not key:
                return self.send_json({"ok": False, "msg": "Kein Key eingetragen"})
            return self.send_json(test_formation_key(key))
        if p == "/api/settings/reset":
            with _lock:
                if os.path.exists(SETTINGS_PATH):
                    os.replace(SETTINGS_PATH, SETTINGS_PATH + ".bak")
                _state["cfg"] += 1
                _changed.notify_all()
            return self.send_json({"ok": True})
        if p == "/api/register":
            with _lock:
                t = _tokens.get(str(body.get("token") or ""))
            if not t or t["exp"] < time.time():
                return self.send_json({"error": "Link abgelaufen. Karte nochmals an den Leser halten."}, 410)
            frm = str(body.get("from") or "").strip()[:80]
            to = str(body.get("to") or "").strip()[:80]
            if not frm or not to:
                return self.send_json({"error": "Von und Nach angeben"}, 400)
            entry = {"name": str(body.get("name") or "").strip()[:40], "from": frm, "to": to,
                     "via": via_list(body.get("via"))}
            save_card(t["code"], entry)
            with _lock:
                _tokens.pop(str(body.get("token")), None)
            set_show(entry)
            return self.send_json({"ok": True, "show": entry})
        if p == "/api/clear":
            set_show(None)
            return self.send_json({"ok": True})
        self.send_error(404)


class DualStackServer(ThreadingHTTPServer):
    """Hört auf IPv4 UND IPv6. Sonst dauert unter Windows jede Anfrage an «localhost» ~2 s,
    weil Windows zuerst ::1 (IPv6) probiert und erst nach Fehlversuchen auf 127.0.0.1 wechselt."""
    address_family = socket.AF_INET6
    daemon_threads = True

    def server_bind(self):
        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        except (AttributeError, OSError):
            pass
        super().server_bind()


def make_server(port):
    if socket.has_ipv6:
        try:
            return DualStackServer(("::", port), Handler)
        except OSError:
            pass
    return ThreadingHTTPServer(("0.0.0.0", port), Handler)


def key_info():
    k, src = formation_key_source()
    return {"set": bool(k), "source": src, "end": k[-4:] if k else ""}


def public_config():
    """Was die Tafel braucht (ohne Karten, Keys, PIN)."""
    c = cfg()
    out = {k: v for k, v in c.items() if k in EDITABLE and k not in ("quick_destinations", "prefetch_minutes")}
    out.update(version=version_text(), demo=DEMO, formation_key=bool(formation_key()),
               quick=c.get("quick_destinations", []),
               stoerung=c.get("stoerung", "") or (DEMO_STOERUNG if DEMO else ""),
               wifi={k: v for k, v in (c.get("hotspot") or {}).items() if k in ("ssid", "password") and v} or None)
    return out


def settings_info():
    """Alles für die Einstellungsseite."""
    c = cfg()
    own = {norm_code(k) for k in load_cards()}
    cards = [dict(v, code=k, fixed=k not in own) for k, v in sorted(all_cards().items(), key=lambda kv: (kv[1].get("name") or "").lower())]
    return {"settings": {k: c.get(k) for k in sorted(EDITABLE)}, "defaults": {k: DEFAULTS[k] for k in sorted(EDITABLE)},
            "cards": cards, "key": key_info(), "version": version_text(), "demo": DEMO,
            "pin": bool(c.get("settings_pin")), "reader": dict(_reader), "base_url": base_url(),
            "tunnel": {k: v for k, v in _tunnel.items() if k != "proc"}}


def main():
    port = int(cfg().get("port", 8080))
    srv = make_server(port)
    threading.Thread(target=prefetch_loop, daemon=True).start()
    threading.Thread(target=live_loop, daemon=True).start()
    start_nfc()
    start_tunnel()
    print(f"Abfahrtstafel v{version_text()} läuft auf http://127.0.0.1:{port}/   Einstellungen: /einstellungen"
          f"{'  [DEMO]' if DEMO else ''}")
    if "--open" in sys.argv:
        import webbrowser
        threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{port}/")).start()
    key, src = formation_key_source()
    if key:
        print(f"Formation-API-Key gefunden ({src}, endet auf …{key[-4:]}).")
        if src == "config.json":
            print("  Achtung: config.json ist im Git. Den Key besser in formation_key.txt oder .env legen.")
    else:
        print("Kein Formation-API-Key gefunden: Wagenreihung zeigt Beispiele. Key in formation_key.txt "
              "oder .env (FORMATION_API_KEY=...) neben server.py legen.")
    srv.serve_forever()


if __name__ == "__main__":
    main()
