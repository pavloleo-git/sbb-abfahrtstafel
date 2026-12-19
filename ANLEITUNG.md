# Werkstatt-Abfahrtstafel Winterthur

Eine Abfahrtstafel im Stil der Bahnhofsanzeige für einen Bildschirm in der Werkstatt, plus «Meine Verbindung»: Handy an einen Sticker halten (oder Karte scannen), und die Tafel zeigt deine Verbindung von A nach B mit Verspätungen pro Halt, Zugformation, Auslastung und den späteren Verbindungen.

![Tafel](docs/tafel.png)
![Meine Verbindung](docs/meine-verbindung.png)

## Hardware (Einkaufsliste)

| Teil | Wofür | ca. Preis |
|---|---|---|
| Raspberry Pi 4 (2 GB) oder Pi 5 + Netzteil + 32 GB microSD | Rechner hinter dem Bildschirm | 70–100 CHF |
| Beliebiger Bildschirm/TV mit HDMI (micro-HDMI-Kabel beim Pi) | Anzeige | vorhanden? |
| *Optional:* NFC-Sticker NTAG213/215 | Handy antippen (mit WLAN) | 10 CHF |
| **USB-NFC-Leser ACR122U** (oder Keyboard-Leser 13.56 MHz mit DESFire) | Campuskarte/SwissPass hinhalten | 15–40 CHF |
| *Optional:* 2D-Präsentationsscanner USB | QR-Ausweis vom Handy | 40–60 CHF |

Ein normaler PC/Laptop geht genauso, der Pi ist nur klein und günstig.

## Wie «Karte hinhalten» funktioniert

### Empfohlen: Campuskarte (ZHAW), SwissPass oder Badge an einen USB-NFC-Leser

Neben dem Bildschirm liegt ein USB-NFC-Leser. Die Tafel liest die feste Seriennummer (UID) der Karte.

- **Erstes Mal:** Karte hinhalten. Die Tafel zeigt «Strecke hinzufügen» mit einem QR-Code. Mit der Handy-Kamera scannen, im Formular Von, Nach, beliebig viele Via-Halte (max. 5) und optional den Vornamen eintragen. Unten erscheinen gleich die nächsten Verbindungen zur Kontrolle. «Für meine Karte speichern», fertig.
- **Danach:** Karte hinhalten, die Tafel zeigt sofort deine Verbindung.
- **Strecke ändern:** Karte zweimal kurz hintereinander hinhalten (innert 12 Sekunden), dann kommt wieder der QR-Code.

Der QR-Code gilt 10 Minuten und nur für diese eine Karte.

![Neue Karte](docs/karte-registrieren.png)
![Handy-Formular](docs/handy-formular.png)

Registrierte Karten stehen in `cards.json` auf dem Tafel-Computer. Bearbeiten und löschen geht bequem auf der Seite **Einstellungen → Karten** (`/einstellungen`). Dort kann man eine Karte auch direkt am PC eintragen: «Karte lesen» drücken, Karte an den Leser halten, Strecke eintragen.

#### Wie kommt das Handy zum Pi?

Das Handy muss das Formular auf dem Pi erreichen. Drei Möglichkeiten:

0. **Von überall (Standard, ab v2.1):** Der Server öffnet einen Cloudflare-Tunnel. Das nötige Programm `cloudflared` lädt er beim ersten Start selbst herunter (Windows und Pi), es ist nichts zu installieren. Der QR-Code zeigt dann eine `https://….trycloudflare.com`-Adresse, die auch mit mobilen Daten geht. Von aussen ist nur das Formular mit gültigem Code erreichbar. Details in [RASPBERRY.md](RASPBERRY.md).
1. **Werkstatt-WLAN:** Der Pi ist im gleichen WLAN wie die Handys. Nichts weiter zu tun, die Tafel ermittelt ihre Adresse selbst. Bei Problemen in `config.json` `"public_url": "http://192.168.x.y:8080"` setzen.
2. **Eigener Hotspot vom Pi (wenn es kein WLAN gibt oder Gäste nicht hinein dürfen):** Der Pi hängt per LAN-Kabel am Internet und spannt ein eigenes WLAN auf.
   - Auf dem Pi: `bash ~/abfahrtstafel/setup/hotspot.sh Werkstatt-Tafel einPasswort123`
   - In `config.json`: `"hotspot": { "ssid": "Werkstatt-Tafel", "password": "einPasswort123" }`
   - Die Tafel zeigt dann zuerst einen WLAN-QR-Code (Handy verbindet sich mit einem Scan) und daneben den Code für das Formular.

**Welche Karten gehen?** Karten mit fester UID, z.B. die ZHAW-Campuskarte (MIFARE DESFire EV3, 7-Byte-UID `04:…`). Nicht geeignet sind Karten mit Zufalls-UID (4 Bytes, beginnt mit `08`) und ältere LEGIC-prime-Karten. Testen mit der Handy-App «NFC Tools»: zweimal scannen, die Seriennummer muss gleich bleiben. Die Tafel liest nur die Nummer, keine Daten auf der Karte.

**Welcher Leser?**
- **ACR122U** (ca. 40 CHF): zuverlässig, liest DESFire sicher. **Der Server liest ihn selbst**, ein zweites Programm braucht es nicht mehr. Einstecken genügt, auch während die Tafel schon läuft.
  - **Windows:** `start.bat` doppelklicken (oder in VS Code ▶ «Tafel starten»). Fehlt das Paket `pyscard`, installiert der Server es beim ersten Start selbst.
  - **Raspberry Pi:** `setup/install.sh` installiert `pcscd` und `python3-pyscard`.
  - Zum Testen des Lesers allein: `python nfc_reader.py` zeigt die Nummer jeder Karte.
  - In der Server-Konsole steht beim Start, ob der Leser aktiv ist (`[Leser] Bereit: ACS ACR122U …`), und auf der Einstellungsseite unter «Karten».
- **Günstiger Leser mit «Keyboard-Emulation», 13.56 MHz** (ca. 15–25 CHF): tippt die Nummer wie eine Tastatur, braucht kein Zusatzprogramm. Darauf achten, dass er «ISO 14443A / MIFARE DESFire» lesen kann. Manche billigen Modelle lesen nur MIFARE Classic.

**Wie schnell?** Die Karte sollte in unter einer Sekunde auf der Tafel erscheinen. Der Server schreibt mit, wo die Zeit hingeht: `[Scan] Karte …`, `[Tafel] Verbindungen …: aus Vorladen` oder `live geladen in … ms`, und `«Meine Verbindung» angezeigt … ms nach dem Scan`. Damit es schnell geht:
- Der Leser meldet die Karte direkt im Server, ohne Umweg über ein zweites Programm.
- Die Tafel bekommt einen Scan sofort per Push (kein Nachfragen alle 1.5 s mehr).
- Die Abfahrten hält der Server im Hintergrund aktuell (alle 30 s, solange die Tafel offen ist). Die Tafel holt sie nur noch aus seinem Speicher, gekürzt und komprimiert.
- Der Server lädt die Verbindungen aller registrierten Karten im Voraus, solange die Tafel offen ist (alle `prefetch_minutes` Minuten, nur zwischen `prefetch_hours`, Standard 5 Minuten und 6–20 Uhr; `0` schaltet es aus). Beim Scan zeigt die Tafel diese Daten sofort und holt im Hintergrund die neusten nach. transport.opendata.ch begrenzt die Anzahl Abfragen pro Tag, darum nicht zu klein einstellen.

### Alternative: QR-Ausweis auf dem Handy


Unter dem Bildschirm steht ein **2D-Präsentationsscanner** (Tischscanner, wie an der Supermarkt-Selbstkasse). Jede Person hat auf dem Handy einen QR-Ausweis mit ihrer Strecke. Handy drunterhalten, piep, die Tafel zeigt die Verbindung.

1. Ausweis erstellen: Seite `karte.html` öffnen (auf dem Pi unter `http://tafel.local:8080/karte`, oder die veröffentlichte Seite). Name, Von, Nach eintragen.
2. Den weissen Ausweis per Screenshot speichern und als Favorit markieren. Noch bequemer: mit einer Wallet-App wie «Pass2U Wallet» einen Pass mit QR-Code anlegen und den Text unter dem Code (beginnt mit `TAFEL…`) als Inhalt einfügen. Dann reicht Doppelklick auf die Seitentaste wie bei einem Bahnbillett.
3. Handy unter den Scanner halten.

Der Code enthält die Strecke selbst, deshalb muss nichts auf der Tafel eingetragen werden und das Handy braucht keine Verbindung. Er ist als Hex-Zahl codiert, weil der Scanner wie eine US-Tastatur tippt und Umlaute oder Sonderzeichen auf einer Schweizer Tastatur sonst falsch ankämen.

**Scanner-Tipp:** «2D», «Bildschirm/Handy-Display lesbar», «USB HID / Tastatur», am besten mit Auto-Sense (Präsentationsscanner), z.B. von Netum oder Eyoyo, ca. 40–60 CHF.

### Warum nicht NFC direkt am Handy?

- **iPhone:** Ein NFC-Leser sieht beim iPhone keine feste Kennung. Eigene NFC-Pässe in Apple Wallet gibt es nur mit einer NFC-Zertifizierung von Apple, die Firmen beantragen müssen.
- **Android:** Ein Leser bekommt bei jedem Antippen eine zufällige Nummer. Fest geht es nur mit einer selbst gebauten App (Kartenemulation), und das nur auf Android.
- **Bluetooth:** Handys wechseln ihre Bluetooth-Adresse ständig. Mit einmaligem Koppeln liesse sich ein iPhone wiedererkennen, aber die Reichweite ist Meter statt Zentimeter, und es würde auslösen, wenn jemand nur vorbeiläuft.

### Weitere Varianten

**NFC-Sticker neben dem Bildschirm.** Funktioniert mit iPhone und Android ohne App, braucht aber WLAN.

1. Mit einer App wie «NFC Tools» (gratis) auf den Sticker eine URL schreiben: `http://tafel.local:8080/handy?auto=1` (statt `tafel` den Hostnamen oder die IP-Adresse des Pi).
2. Jede Person hält ihr Handy einmal an den Sticker, gibt «Von/Nach» ein und speichert.
3. Ab dann: Handy an den Sticker halten, Link antippen, fertig.

**Badge/Schlüsselanhänger mit USB-RFID-Leser.** Der Leser «tippt» die Kartennummer wie eine Tastatur. Das läuft genau gleich wie beim NFC-Leser: unbekannte Karte → QR-Code, oder in den Einstellungen eintragen.

## Installation auf dem Raspberry Pi

Ausführlich, Schritt für Schritt: **[RASPBERRY.md](RASPBERRY.md)**. Kurz:

1. Mit dem «Raspberry Pi Imager» **Raspberry Pi OS (mit Desktop)** auf die SD-Karte schreiben. Dort Hostname `tafel`, WLAN und Benutzer setzen.
2. Den Ordner `abfahrtstafel` in den Home-Ordner kopieren (USB-Stick oder `scp -r abfahrtstafel tafel.local:`).
3. Im Terminal auf dem Pi: `bash ~/abfahrtstafel/setup/install.sh`
4. Neu starten. Die Tafel startet von selbst im Vollbild.

## Starten auf Windows / Laptop

- **Doppelklick auf `start.bat`**: startet die Tafel samt Kartenleser und öffnet sie im Browser (F11 = Vollbild).
- **In VS Code:** links «Ausführen und Debuggen» (▶), oben «Tafel starten» wählen, grüner Pfeil. «Tafel starten (Testdaten)» geht ohne Internet.
- Von Hand: `python server.py` (mit `--demo` Testdaten, mit `--open` öffnet sich der Browser).

## Zugformation (optional, gratis)

Abfahrten, Verspätungen, Gleise und Auslastung kommen ohne Anmeldung von transport.opendata.ch. Die **Zugformation** (welcher Wagen wo, 1./2. Klasse, Speisewagen, Velo, Rollstuhl, Sektoren) kommt von opentransportdata.swiss und braucht einen kostenlosen Schlüssel:

1. Auf https://api-manager.opentransportdata.swiss registrieren (gratis).
2. Unter «APIs» das Abo für «Train Formation Service» lösen und den API-Key (Token) kopieren.
3. Auf der Tafel **Einstellungen → Zugdetails** öffnen, den Key einfügen, «Speichern» und «Testen». Der Server legt ihn in `formation_key.txt` neben `server.py` ab. Diese Datei ist im `.gitignore` und landet nie auf GitHub. Du kannst die Datei auch von Hand anlegen (nur der Key, eine Zeile).

   Andere Wege, falls dir das lieber ist (der Server nimmt den ersten, den er findet):
   - Umgebungsvariable `FORMATION_API_KEY`
   - Datei `.env` neben `server.py` mit der Zeile `FORMATION_API_KEY=dein-key` (Vorlage: `.env.example`, `.env` ist ebenfalls im `.gitignore`)
   - `formation_key.txt` (siehe oben)
   - `"formation_api_key"` in `config.json` (nicht empfohlen, weil `config.json` auf GitHub liegt)

   Beim Start schreibt der Server in die Konsole, ob und wo er den Key gefunden hat (nur die letzten 4 Zeichen).

   **Wichtig:** Der Key wird nicht über Git zwischen deinen Geräten verteilt. Auf jedem PC bzw. dem Pi, wo die Tafel läuft, musst du `formation_key.txt` einmal selbst anlegen.

Ohne Key zeigt die Tafel eine **Beispiel-Reihung** (gelb angeschrieben mit «Beispiel-Reihung · kein API-Key»), damit man sieht, wie es aussieht. Die Spalte «Sektor» bleibt dann leer. Mit Key kommen die echten Wagen, Sektoren und Symbole.

Die Wagenreihung erscheint, wenn man eine Abfahrt antippt/anklickt (schliesst nach 15 Sekunden von selbst), und bei «Meine Verbindung» für den ersten Zug: Sektoren, Wagennummern, 1. Klasse (weiss mit gelbem Streifen), 2. Klasse (blau) und Symbole für Velo, Rollstuhl, Kinderwagen, Familie, Business und Restaurant.

## Einstellungen

Alles Wichtige stellt man auf der Seite **`/einstellungen`** ein (Zahnrad unten rechts auf der Tafel, erscheint wenn man die Maus bewegt, oder `http://tafel.local:8080/einstellungen` vom Handy). Änderungen gelten sofort, die Tafel muss nicht neu geladen werden. Rechts sieht man eine Live-Vorschau.

| Bereich | Was |
|---|---|
| Bahnhof | Station mit Suche, Titel, Verkehrsmittel (Zug, Tram, Bus, Schiff, Seilbahn) |
| Filter | Fernverkehr / Regio / S-Bahn, «nur Richtung», Ziele ausblenden, nur bestimmte Gleise, Ausfälle ausblenden |
| Ansicht | Querformat, Hochformat oder **gedreht** (Bildschirm hängt hochkant, Computer gibt quer aus), Textgrösse, Liste / zwei Spalten / Seiten, Abfahrts-Animation, Detail-Dauer, Störungs-Text, Fusszeile, Kartenleser-Hinweis |
| Bus / Tram | Spalte an/aus, Haltestelle, Verkehrsmittel, nur bestimmte Linien, Breite. Auf der Tafel kann man den Trennbalken zwischen Zug und Bus auch direkt ziehen (Doppelklick = Standard). |
| Zugdetails | API-Key für die Wagenreihung (mit Test-Knopf), Sektor A links/rechts |
| Karten | Liste mit Bearbeiten/Löschen, neue Karte mit «Karte lesen», Status des NFC-Lesers |
| Sichern | Export/Import als Datei, alles zurücksetzen |

Gespeichert wird in `settings.json` neben `server.py` (nicht im Git, bleibt bei `git pull` erhalten).

**Nur in `config.json`** (selten nötig): `port`, `public_url` (Adresse für den Handy-QR-Code, falls die automatische nicht stimmt), `tunnel` (`auto`/`off`, Handy-QR über Cloudflare), `hotspot`, `prefetch_minutes` / `prefetch_hours` (Vorladen der Karten-Verbindungen), `quick_destinations` (Knöpfe im Handy-Formular) und `settings_pin`: Ist hier eine PIN gesetzt, fragt die Einstellungsseite einmal danach. Sinnvoll, wenn die Tafel in einem offenen Netz hängt.

Zum Ausprobieren ohne etwas zu speichern: `?layout=columns`, `?layout=pages`, `?anim=off`, `?bus=0` an die Adresse der Tafel hängen.

## Bedienung

- **Esc** auf einer Tastatur schliesst «Meine Verbindung» sofort.
- Unten links steht die **Version** (z.B. `v2.0 · d2210de`). So siehst du, ob die Tafel den neusten Stand von GitHub hat.
- Handy-Seite direkt: `http://tafel.local:8080/handy`

## Was angezeigt wird

- **Tafel:** Abfahrtszeit, Linie, Ziel mit den nächsten Halten, Gleis (gelb bei Gleisänderung), Verspätung gelb «ca. +X'».
- **Bus-Spalte:** Abfahrten ab Winterthur, Technikum mit Linie, Endhaltestelle, Abfahrt und Verspätung (gelb).
- **Meine Verbindung:** Abfahrt/Ankunft mit Verspätung, Dauer, Umstiege, jeder Teilzug mit allen Halten und Verspätung pro Halt, Auslastung 1./2. Klasse, Zugformation mit Sektoren, und die nächsten 5 Verbindungen.

Gestaltet im Stil der Bahnhofsanzeigen, ohne Logo der SBB. Hinweis zur Karte: Gespeichert wird nur die Kartennummer mit Strecke und Vorname, lokal auf dem Tafel-Computer.

Daten: transport.opendata.ch und opentransportdata.swiss.
