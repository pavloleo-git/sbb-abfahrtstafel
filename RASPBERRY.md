# Tafel auf dem Raspberry Pi 4 (mit Kartenleser)

Von der leeren SD-Karte bis zur laufenden Tafel mit ACR122U-Kartenleser. Dauer ca. 30 Minuten.

## 1. SD-Karte vorbereiten (am PC)

1. **Raspberry Pi Imager** installieren: <https://www.raspberrypi.com/software/>
2. Gerät: *Raspberry Pi 4*. System: **Raspberry Pi OS (64-bit)**, die Version **mit Desktop**.
3. Bei «Einstellungen anpassen» (Zahnrad / «Edit settings»):
   - Hostname: `tafel`
   - Benutzername und Passwort (z.B. `leo`)
   - WLAN der Werkstatt (oder später LAN-Kabel)
   - Zeitzone `Europe/Zurich`, Tastatur `ch`
   - Reiter «Dienste»: **SSH aktivieren** (dann kannst du alles vom PC aus machen)
4. Schreiben, Karte in den Pi, Bildschirm (micro-HDMI, **Anschluss HDMI0** neben dem Strom) und Kartenleser einstecken, Strom an.

## 2. Code auf den Pi holen

Am PC ein Terminal öffnen (Windows: PowerShell) und verbinden:

```bash
ssh leo@tafel.local
```

Dann auf dem Pi:

```bash
git clone -b raspberry https://github.com/pavloleo-git/sbb-abfahrtstafel.git ~/abfahrtstafel
```

Das Repo ist privat, Git fragt nach Benutzername und Passwort. Als Passwort brauchst du ein **Token**:
GitHub → Settings → Developer settings → *Fine-grained tokens* → «Generate new token», nur das Repo
`sbb-abfahrtstafel`, Berechtigung *Contents: Read-only*. Damit der Pi es sich merkt, vorher einmal:

```bash
git config --global credential.helper store
```

(Sobald der Branch `raspberry` in `main` gemerged ist, geht es auch ohne `-b raspberry`.)

## 3. Einrichten

```bash
bash ~/abfahrtstafel/setup/install.sh
```

Das Skript macht alles auf einmal:

- installiert den Kartenleser-Dienst (`pcscd`, `pyscard`) und sperrt den Linux-Treiber, der den ACR122U sonst blockiert
- erlaubt dem Tafel-Dienst den Zugriff auf den Leser
- installiert **cloudflared** (für den Handy-QR-Code ohne gleiches WLAN, siehe unten)
- richtet den Server als Dienst ein (startet beim Booten, startet nach Absturz neu)
- startet Chromium nach dem Login im Vollbild, schaltet automatisches Login an und den Bildschirmschoner aus

Danach: `sudo reboot`. Die Tafel erscheint nach ca. 1 Minute von selbst.

## 4. API-Key für die Wagenreihung

Der Key kommt nicht über GitHub mit. Entweder auf der Einstellungsseite eintragen
(vom PC/Handy: `http://tafel.local:8080/einstellungen` → Zugdetails), oder auf dem Pi:

```bash
echo "DEIN-KEY" > ~/abfahrtstafel/formation_key.txt
sudo systemctl restart abfahrtstafel
```

Deine Karten (`cards.json`) und Einstellungen (`settings.json`) vom Windows-PC kannst du mitnehmen:
Einstellungen → Sichern → Export am PC, Import auf `http://tafel.local:8080/einstellungen`.
Oder die zwei Dateien per `scp cards.json settings.json leo@tafel.local:abfahrtstafel/` kopieren.

## 5. Prüfen

```bash
journalctl -u abfahrtstafel -f
```

Dort sollte stehen:

- `[Leser] Bereit: ACS ACR122U …` → Kartenleser läuft. Karte hinhalten, es erscheint `[Scan/NFC] Karte …`.
- `[Tunnel] Handy-Formular von überall erreichbar: https://….trycloudflare.com` → QR-Code geht auch mit mobilen Daten.

Leser allein testen: `pcsc_scan` (zeigt, ob der Leser erkannt wird, Ctrl+C beendet).
Auf der Einstellungsseite unter «Karten» siehst du beides ebenfalls (grüner Punkt = ok).

## Handy-QR-Code ohne gleiches WLAN

Bisher musste das Handy im gleichen WLAN wie die Tafel sein, damit das Formular nach dem Scan des QR-Codes lädt.
Jetzt startet der Server einen **Cloudflare-Tunnel** (gratis, ohne Konto, ohne Port im Router):

- Der Pi baut selbst eine Verbindung nach aussen auf und bekommt eine Adresse wie `https://irgendwas.trycloudflare.com`.
- Der QR-Code zeigt diese Adresse. Das Handy kann im WLAN sein oder mobile Daten nutzen, egal.
- Über diese Adresse ist **nur das Formular** erreichbar, und nur mit dem Code, der 10 Minuten gilt und nur für die eine Karte.
  Tafel, Einstellungen und Kartenliste sind von aussen gesperrt.
- Die Adresse ändert sich bei jedem Neustart. Das macht nichts, der QR-Code wird bei jedem Scan neu erzeugt.

Steuern in `config.json` mit `"tunnel"`: `"auto"` (Standard: an, cloudflared wird bei Bedarf geladen) oder `"off"`.
Ist `public_url` gesetzt, gewinnt diese. Klappt der Tunnel nicht (kein Internet), fällt die Tafel auf die
WLAN-Adresse bzw. den Hotspot zurück.

Auf Windows geht das genauso, ohne etwas zu installieren: Fehlt cloudflared, lädt der Server es beim ersten
Start selbst von GitHub herunter (`cloudflared.exe` neben `server.py`, ca. 40 MB, ist im `.gitignore`).

## Neuen Stand holen

```bash
cd ~/abfahrtstafel && git pull && sudo systemctl restart abfahrtstafel
```

Wenn sich etwas an `setup/` geändert hat, nochmals `bash ~/abfahrtstafel/setup/install.sh`.

## Probleme

| Problem | Lösung |
|---|---|
| Bildschirm bleibt schwarz | Kabel in HDMI0 (näher beim Strom-Anschluss) |
| Tafel zeigt «Seite nicht erreichbar» | `systemctl status abfahrtstafel`, dann `journalctl -u abfahrtstafel -n 50` |
| `[Leser] Kein NFC-Leser gefunden` | Leser neu einstecken; `pcsc_scan` muss ihn zeigen. Sonst `sudo reboot` (Treibersperre wirkt erst danach sicher) |
| `PC/SC nicht verfügbar` | `sudo systemctl restart pcscd`, dann `sudo systemctl restart abfahrtstafel` |
| Kein `[Tunnel]` im Log | `cloudflared --version` prüfen; Werkstatt-Netz blockiert evtl. ausgehende Verbindungen → Hotspot (ANLEITUNG.md) |
| Bildschirm geht nach 10 min aus | `sudo raspi-config` → Display Options → Screen Blanking → No |
