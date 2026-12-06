# Werkstatt-Abfahrtstafel Winterthur

Eine Abfahrtstafel im Stil der Bahnhofsanzeige für einen Bildschirm in der Werkstatt. Sie zeigt die nächsten Züge ab **Winterthur** mit Gleis, Verspätung und Ausfällen (Daten von [transport.opendata.ch](https://transport.opendata.ch)).

Dazu gibt es **«Meine Verbindung»**: Wer seine Karte (Campuskarte, SwissPass, Badge) an den USB-NFC-Leser hält, sieht auf der Tafel seine persönliche Verbindung von A nach B, mit Verspätung pro Halt, Auslastung und den nächsten Alternativen. Beim ersten Mal zeigt die Tafel einen QR-Code, mit dem man die Strecke auf dem Handy einträgt.

![Tafel](docs/tafel.png)

Die ausführliche Anleitung (Hardware, NFC-Leser, Hotspot, Einstellungen) steht in **[ANLEITUNG.md](ANLEITUNG.md)**.

**Neu (Test): Webseiten-Version ohne Python** im Ordner `web/`, mit Einstellungsseite, hostbar auf Netlify. Siehe **[WEBSEITE.md](WEBSEITE.md)**.

## Was ist wo?

| Datei / Ordner | Inhalt |
|---|---|
| `server.py` | Der Server (nur Python, keine Zusatzpakete nötig) |
| `config.json` | Einstellungen: Bahnhof, Port, Hotspot, API-Key für Zugformation |
| `static/` | Die Webseiten: Tafel (`board.html`), Handy-Seiten |
| `setup/` | Skripte für den Raspberry Pi (Autostart, Kiosk, NFC-Leser, Hotspot) |
| `docs/` | Screenshots |

## Lokal starten (Laptop / PC mit VS Code)

Voraussetzung: [Python 3](https://www.python.org/downloads/) und [Git](https://git-scm.com/downloads).

```bash
git clone https://github.com/pavloleo-git/sbb-abfahrtstafel.git
cd sbb-abfahrtstafel
python3 server.py --demo      # mit Testdaten, ohne Internet
python3 server.py             # mit echten SBB-Daten
```

Dann im Browser öffnen: <http://localhost:8080> (Tafel) und <http://localhost:8080/handy> (Handy-Seite).
Unter Windows heisst der Befehl oft `python` statt `python3`. Beenden mit `Ctrl+C`.

In VS Code: *Datei → Ordner öffnen* und den Ordner `sbb-abfahrtstafel` wählen. Unten links bzw. im Tab «Quellcodeverwaltung» siehst du deine Änderungen.

## Auf dem Raspberry Pi

**Einmalig einrichten** (in den Ordner `~/abfahrtstafel` klonen, weil die Setup-Skripte diesen Pfad erwarten):

```bash
git clone https://github.com/pavloleo-git/sbb-abfahrtstafel.git ~/abfahrtstafel
bash ~/abfahrtstafel/setup/install.sh
```

Da das Repo privat ist, fragt Git nach Benutzername und Passwort. Als Passwort brauchst du ein **Personal Access Token** (GitHub → Settings → Developer settings → Personal access tokens), nicht dein normales Passwort. Mit `git config --global credential.helper store` merkt sich der Pi das Token.

**Neuen Stand holen**, nachdem du am Laptop etwas geändert und hochgeladen hast:

```bash
cd ~/abfahrtstafel
git pull
sudo systemctl restart abfahrtstafel
```

Wichtig: Die Karten, die an der Tafel registriert werden, landen in `cards.json`. Diese Datei ist absichtlich **nicht** im Repo (persönliche Daten) und bleibt bei `git pull` erhalten.

## Mit mehreren Geräten arbeiten

Immer der gleiche Ablauf:

1. **Vor dem Arbeiten:** `git pull` (oder in VS Code «Synchronisieren»), damit du den neusten Stand hast.
2. Ändern, testen.
3. **Speichern auf GitHub:**
   ```bash
   git add .
   git commit -m "Kurz beschreiben, was du geändert hast"
   git push
   ```
   In VS Code geht das auch per Klick: Nachricht eingeben, «Commit», dann «Synchronisieren».

## Geheimnisse

Schreib keine echten Passwörter oder API-Keys in `config.json`, wenn du sie committest. Der Formation-API-Key gehört in `formation_key.txt` oder `.env` (beide im `.gitignore`, siehe ANLEITUNG). Diese Dateien kommen beim Klonen auf ein neues Gerät nicht mit, dort also einmal neu anlegen. Den Key und das Hotspot-Passwort trägst du am besten nur direkt auf dem Pi ein. Falls Git dann beim `git pull` meckert, weil `config.json` lokal geändert ist: `git stash`, `git pull`, `git stash pop`.
