# Abfahrtstafel als Webseite (ohne Python)

Im Ordner `web/` liegt eine Version der Tafel, die **nur aus HTML und JavaScript** besteht. Man kann sie auf Netlify (oder jedem anderen Webspace) hosten: Seite öffnen, in den **Einstellungen** Bahnhof und Ansicht wählen, fertig. Es braucht keinen Python-Server und keinen Raspberry-Pi-Dienst mehr.

| Seite | Inhalt |
|---|---|
| `index.html` | die Tafel (wie bisher, inkl. «Meine Verbindung» und Wagenreihung) |
| `einstellungen.html` | Einstellungsseite mit Live-Vorschau |
| `tafel-core.js` | Einstellungen speichern, Fahrplan- und Formationsdaten holen, Demo-Daten |

Zum Ausprobieren ohne Internet: `index.html?demo=1` oder in den Einstellungen «Demo-Modus».

## Was geht rein statisch, was braucht eine Function?

Beide APIs erlauben Aufrufe direkt aus dem Browser (CORS geprüft am 6.12.2026), darum geht fast alles ohne Server:

| Funktion | Statisch? |
|---|---|
| Abfahrten, Verspätungen, Gleisänderungen, Ausfälle (transport.opendata.ch) | ✅ ja |
| Bus-/Tram-Spalte, Stationssuche, «Meine Verbindung» | ✅ ja |
| Wagenreihung mit **eigenem API-Key** (in den Einstellungen eingetragen) | ✅ ja, der Key bleibt im Browser |
| Wagenreihung für Besucher **ohne** eigenen Key | ⚙️ Netlify-Function `netlify/functions/formation.mjs` mit dem Key der Webseite |
| Karten registrieren und am USB-Leser hinhalten | ✅ ja, gespeichert im Browser des Tafel-Computers |
| Karte per QR-Code auf dem **Handy** registrieren | ❌ bräuchte einen gemeinsamen Speicher (z.B. Netlify Blobs), noch nicht gebaut |
| ACR122U-Leser über `nfc_reader.py` | ❌ der Browser kann pyscard nicht ansprechen; es braucht einen Leser, der wie eine Tastatur tippt («Keyboard-Wedge») |

## Auf Netlify stellen

**Variante A, schnell zum Testen:** <https://app.netlify.com/drop> öffnen und den Ordner `web` ins Fenster ziehen. Nach ein paar Sekunden gibt es eine Adresse wie `https://xyz.netlify.app`. (Ohne Function, also Wagenreihung nur mit eigenem Key.)

**Variante B, mit GitHub verbunden (aktualisiert sich bei jedem Push):**

1. Auf <https://app.netlify.com> → *Add new site* → *Import an existing project* → GitHub → Repo `sbb-abfahrtstafel` wählen (Netlify fragt einmal nach Zugriff aufs private Repo).
2. Branch wählen. Build-Einstellungen leer lassen, Netlify liest `netlify.toml` (Ordner `web`, Functions in `netlify/functions`).
3. Optional: unter *Site configuration → Environment variables* `FORMATION_API_KEY` mit deinem Key anlegen. Dann sehen alle Besucher echte Wagenreihungen, auch ohne eigenen Key. Achtung: dann läuft jede Abfrage über deinen Key.
4. *Deploy*. Pull Requests bekommen automatisch eine Vorschau-Adresse (Deploy Preview).

## Einstellungen

- **Bahnhof/Haltestelle**: Suche mit Vorschlägen, Titel, Verkehrsmittel (Zug, Tram, Bus, Schiff, Seilbahn).
- **Filter**: Fernverkehr / Regio / S-Bahn, «nur Richtung» (Ziel oder Halt enthält …), Ziele ausblenden, nur bestimmte Gleise, Ausfälle ausblenden.
- **Ansicht**: Automatisch, Quer, Hoch, oder **gedreht** (Bildschirm hängt hochkant, Computer gibt quer aus). Textgrösse 60–180 %, Liste / zwei Spalten / Seiten, Abfahrts-Animation, Detail-Dauer, Störungs-Text, Fusszeile.
- **Bus/Tram-Spalte**: an/aus, Haltestelle, Titel, Verkehrsmittel, nur bestimmte Linien, Breite. Auf der Tafel kann man den Trennbalken zwischen Zug und Bus auch direkt mit der Maus oder dem Finger ziehen (Doppelklick = Standard); das wird pro Bildschirm gespeichert.
- **Zugdetails**: eigener API-Key (mit Test-Knopf), Sektor A links/rechts.
- **Karten**: Liste mit Bearbeiten/Löschen, neue Karte (ins Feld klicken und Karte an den Leser halten). Unbekannte Karte an der Tafel → Knopf öffnet die Einstellungen mit dieser Karten-Nr. Gleiche Karte 2× innert 12 s → Strecke ändern.
- **Sichern & übertragen**: Link kopieren (überträgt alles auf ein anderes Gerät, Key nur wenn angehakt), Export/Import als Datei, Demo-Modus, Zurücksetzen.

Wichtig: Einstellungen und Karten liegen im **Browser** (localStorage). Am einfachsten richtest du alles direkt auf dem Tafel-Computer ein, oder am Laptop und schickst dann den Link rüber.

## Raspberry Pi als Kiosk

Im Kiosk-Skript statt `http://localhost:8080` die Netlify-Adresse eintragen, z.B. `https://xyz.netlify.app/`. Der Python-Dienst `abfahrtstafel.service` ist dann nicht mehr nötig. Ein Leser, der wie eine Tastatur tippt, funktioniert direkt im Browser.

Die Python-Version (`server.py`, `static/`) bleibt unverändert und funktioniert weiter wie bisher.
