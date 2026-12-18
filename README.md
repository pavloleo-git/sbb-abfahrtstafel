# Werkstatt-Abfahrtstafel Winterthur

Eine Abfahrtstafel im Stil der Bahnhofsanzeige für einen Bildschirm in der Werkstatt. Sie zeigt die nächsten Züge ab **Winterthur** mit Gleis, Verspätung und Ausfällen (Daten von [transport.opendata.ch](https://transport.opendata.ch)).

Dazu gibt es **«Meine Verbindung»**: Wer seine Karte (Campuskarte, SwissPass, Badge) an den USB-NFC-Leser hält, sieht auf der Tafel seine persönliche Verbindung von A nach B, mit Verspätung pro Halt, Auslastung und den nächsten Alternativen. Beim ersten Mal zeigt die Tafel einen QR-Code, mit dem man die Strecke auf dem Handy einträgt.

![Tafel](docs/tafel.png)

Die ausführliche Anleitung (Hardware, NFC-Leser, Hotspot, Einstellungen) steht in **[ANLEITUNG.md](ANLEITUNG.md)**.

## Was ist wo?

| Datei / Ordner | Inhalt |
|---|---|
| `start.bat` | Windows: Doppelklick startet alles |
| `server.py` | Der Server (nur Python), liest auch den NFC-Kartenleser |
| `nfc_reader.py` | Kartenleser ACR122U (PC/SC), wird vom Server benutzt |
| `config.json` | Grundeinstellungen (Port, Hotspot, PIN). Der Rest geht über die Seite `/einstellungen` |
| `static/` | Die Webseiten: Tafel (`board.html`), Einstellungen, Handy-Formular |
| `setup/` | Skripte für den Raspberry Pi (Autostart, Kiosk, Hotspot) |
| `docs/` | Screenshots |

## Lokal starten (Laptop / PC mit VS Code)

Voraussetzung: [Python 3](https://www.python.org/downloads/) und [Git](https://git-scm.com/downloads).

**Am einfachsten:** im Ordner `start.bat` doppelklicken. Die Tafel startet samt Kartenleser und öffnet sich im Browser. Beenden: Fenster schliessen.

**In VS Code:** *Datei → Ordner öffnen* → `sbb-abfahrtstafel`. Dann links «Ausführen und Debuggen» (▶), oben «Tafel starten» wählen und auf den grünen Pfeil klicken. «Tafel starten (Testdaten)» läuft ohne Internet.

Von Hand im Terminal:

```bash
python server.py --demo      # mit Testdaten, ohne Internet
python server.py             # mit echten SBB-Daten
```

Tafel: <http://127.0.0.1:8080>, Einstellungen: <http://127.0.0.1:8080/einstellungen>. Beenden mit `Ctrl+C`.

## Auf dem Raspberry Pi

Schritt-für-Schritt-Anleitung mit Kartenleser und Handy-QR ohne gleiches WLAN: **[RASPBERRY.md](RASPBERRY.md)**.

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

Wichtig: Die Karten landen in `cards.json`, die Einstellungen in `settings.json`, der API-Key in `formation_key.txt`. Diese Dateien sind absichtlich **nicht** im Repo und bleiben bei `git pull` erhalten.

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

Schreib keine echten Passwörter oder API-Keys in `config.json`, wenn du sie committest. Den Formation-API-Key trägst du auf der Einstellungsseite ein, er landet in `formation_key.txt` (im `.gitignore`, siehe ANLEITUNG). Diese Dateien kommen beim Klonen auf ein neues Gerät nicht mit, dort also einmal neu anlegen. Den Key und das Hotspot-Passwort trägst du am besten nur direkt auf dem Pi ein. Falls Git dann beim `git pull` meckert, weil `config.json` lokal geändert ist: `git stash`, `git pull`, `git stash pop`.
