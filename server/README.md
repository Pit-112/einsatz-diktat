# Einsatz-Diktat – Server-Version (NUC 11, Proxmox)

Selbst gehostete Fassung der Diktier-App. Das iPhone nimmt nur auf. Die Umwandlung in Text läuft auf dem
NUC 11 mit einem großen, auf Deutsch trainierten Whisper-Modell (faster-whisper / CTranslate2).
Einsätze und Bausteine liegen in einer SQLite-Datenbank auf dem Server und sind auf iPhone und PC gleich.

Die GitHub-Pages-Version (`index.html` im Hauptordner) bleibt unverändert und funktioniert weiter.

```
iPhone (Safari, PWA) ──HTTPS──► FRITZ!Box ─► UniFi-Gateway ─► Nginx Proxy Manager 192.168.80.41 (Let's Encrypt)
                                                                   │ http
                                                                   ▼
                                     LXC „einsatz-diktat“ :8000  (FastAPI + faster-whisper + SQLite)
```

## Inhalt

| Pfad | Zweck |
|---|---|
| `app/main.py` | API, Anmeldung, Server-Sent Events, Sicherheits-Header, statisches Frontend |
| `app/erkennung.py` | Modell laden/entladen, Warteschlange (immer nur eine Umwandlung gleichzeitig) |
| `app/auth.py` | argon2-Passwort-Hash, Sitzungen (30 Tage), Begrenzung der Login-Versuche |
| `app/benchmark.py` | Lastmessung (`einsatz-diktat-benchmark`) |
| `app/update.py` | Update aus der App: Version mit GitHub vergleichen, Auftrag für den Updater ablegen |
| `static/` | Frontend (PWA): Einsätze (rot), Doku-Bereich (blau), Diktat, Verlauf, Übergabe, Einstellungen |
| `werkzeuge/icon_erzeugen.py` | erzeugt App-Symbol und Banner-Logo (Mikrofon mit Flammen) als SVG/PNG |
| `install-proxmox.sh` | legt auf dem Proxmox-Host den Container an und installiert alles |
| `scripts/` | `setup-container.sh` und die Befehle `einsatz-diktat-*` |
| `systemd/` | Dienst, täglicher Backup-Timer, Updater (`einsatz-diktat-updater.path/.service`) |
| `fachbegriffe.txt` | Vorlage für die Fachbegriff-Liste |
| `tests/` | pytest (API, Login-Schutz, Upload) und Test mit echtem Modell |

## Installation

Voraussetzung: Zugang zur Proxmox-Shell des NUC 11 (Proxmox-Oberfläche → Node „WebApp“ → Shell,
oder per SSH aus dem WLAN „Pfalz-TV“ mit dem freigegebenen Laptop).

1. Freie feste IP im VLAN 80 wählen (außerhalb des DHCP-Bereichs), z. B. `192.168.80.44`.
2. VMID der BVD-App nachsehen: `qm list` bzw. `pct list`.
3. Auf dem Proxmox-Host:
   ```bash
   curl -fsSLO https://raw.githubusercontent.com/Pit-112/einsatz-diktat/main/server/install-proxmox.sh
   less install-proxmox.sh        # vorher lesen
   ED_IP=192.168.80.44/24 BVD_ID=<vmid> bash install-proxmox.sh
   ```
   Das Skript zeigt vorher den Plan (ID, Kerne, RAM, Disk, Netz) und fragt nach.
   Es nimmt die nächste freie CT-ID, 4 Kerne (höchstens die Hälfte der Host-Threads), 6 GB RAM (weniger, wenn der Host
   nicht genug frei hat), 2 GB Swap, 20 GB Disk, `cpuunits=50`, `onboot=1`, Start nach der BVD-App.
   Das Modell (ca. 1,6 GB) wird einmalig heruntergeladen.
4. Ersten Administrator anlegen. Das Start-Passwort wird angezeigt und muss bei der ersten Anmeldung geändert werden:
   ```bash
   pct exec <ctid> -- einsatz-diktat-user add <name> --admin --start
   ```
   Alle weiteren Benutzer legt der Administrator in der App unter **Einstellungen** an.
5. In UniFi den Container (`einsatz-diktat`) als Client mit fester IP eintragen, damit die Adresse nicht doppelt vergeben wird.

## Erreichbarkeit: DuckDNS und Nginx Proxy Manager

Vorhanden: FRITZ!Box (DynDNS an DuckDNS, Freigabe an das UCG) → UniFi-Portweiterleitung 80/443 → Nginx Proxy Manager
`192.168.80.41`. **Es ist keine neue Portfreigabe nötig.**

DuckDNS löst jede Unter-Subdomain auf dieselbe IP auf. Für die Diktier-App reicht deshalb ein neuer Hostname, z. B.
`diktat.<deine-domain>.duckdns.org`. Bei DuckDNS muss dafür nichts eingetragen werden.

Nginx Proxy Manager (`http://192.168.80.41:81`) → Hosts → Proxy Hosts → **Add Proxy Host**:

| Feld | Wert |
|---|---|
| Domain Names | `diktat.<deine-domain>.duckdns.org` |
| Scheme / Forward IP / Port | `http` / `192.168.80.44` / `8000` |
| Block Common Exploits | an |
| Websockets Support | an |
| SSL | Request a new SSL Certificate (Let's Encrypt, HTTP-Challenge wie bei der BVD-App), Force SSL, HTTP/2, HSTS |
| Advanced → Custom Nginx Configuration | siehe unten |

```nginx
client_max_body_size 26m;
proxy_buffering off;          # Server-Sent Events sofort durchreichen
proxy_read_timeout 1h;
proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
```

Das Zertifikat verlängert NPM selbst. Test: iPhone **ohne WLAN** (Mobilfunk) → `https://diktat.<deine-domain>.duckdns.org`
→ Anmelden → Einsatz anlegen → Diktieren.

**Eigene Domain später (z. B. Strato):** Nur den Proxy Host in NPM auf die neue Domain umstellen. Im Code und in der
App steht keine Adresse. Die App nutzt nur relative Pfade.

**Firmen-Firewall:** DuckDNS-Adressen sind im Werks-WLAN gesperrt (wie bei der BVD-App). Dort Mobilfunk nutzen.
Aufnahmen, die nicht hochgeladen werden können, bleiben auf dem iPhone und werden später automatisch gesendet.

## Betrieb

| Befehl (im Container, `pct enter <ctid>`) | Wirkung |
|---|---|
| `einsatz-diktat-user add <name> [--admin] [--start]` | Konto anlegen; `--start` erzeugt ein Start-Passwort und zeigt es an |
| `einsatz-diktat-user passwd <name> [--start]`, `admin <name> an\|aus`, `del <name>`, `list` | Passwort neu setzen, Admin-Recht, löschen, auflisten. Ein Passwortwechsel meldet alle Sitzungen ab |
| `einsatz-diktat-update` | Backup → Code von GitHub → Abhängigkeiten → Neustart |
| `einsatz-diktat-backup` | Backup sofort (läuft sonst täglich 03:15, 14 Tage nach `/opt/backups`) |
| `einsatz-diktat-modell <id>` | weiteres Modell laden und umschalten |
| `einsatz-diktat-benchmark [--vergleich]` | Lastmessung, siehe unten |
| `systemctl status einsatz-diktat`, `journalctl -u einsatz-diktat -f` | Dienst und Protokoll |

### Update aus der App

Administratoren finden unter **Einstellungen → App-Update** die installierte Version, „Nach Updates suchen“
(Vergleich mit GitHub, Liste der neuen Änderungen) und „Jetzt aktualisieren“. Technik wie bei der Zeiterfassung:
Der Dienst (ohne Root-Rechte) legt nur `/opt/einsatz-diktat/data/update/auftrag` ab; `einsatz-diktat-updater.path`
(root) startet `einsatz-diktat-updater`, der `einsatz-diktat-update` ausführt (Backup, Code, Neustart) und
Fortschritt nach `status.json` / `protokoll.txt` schreibt. Die App lädt danach von selbst neu.

### Bereiche

- **Einsätze** (rot): Startseite mit den letzten 5 Einsätzen, ältere in einer scrollbaren Liste. Abschnitte im
  Ablauf Alarmierung → Lage → Maßnahmen, darunter Allgemein, Stoffe/Messungen, Personen, Schäden/Umwelt, Übergabe,
  Ansprechpartner. „Für Copilot kopieren“ überträgt Datum, Uhrzeit, Abschnitt und Text.
- **Doku-Bereich** (blau): gleiche Spracheingabe, aber nur Textblöcke ohne Abschnitt und Uhrzeit. „Für KI kopieren“
  übergibt die Blöcke mit einer Anweisung für einen Wissensdatenbank-Eintrag. Technisch Einsätze mit `art = doku`.

Konfiguration: `/etc/einsatz-diktat/config.env` (danach `systemctl restart einsatz-diktat`).
Fachbegriffe: `/opt/einsatz-diktat/data/fachbegriffe.txt`, eine Zeile je Begriff, wirkt ohne Neustart.
Interne Begriffe (z. B. Abkürzungen, Zugbezeichnungen) nur dort pflegen und nicht im öffentlichen Repo.

### Modell wechseln

```bash
einsatz-diktat-modell tnfru/whisper-large-v3-german-ct2              # genauer, 2–3× langsamer
einsatz-diktat-modell jimmymeister/whisper-large-v3-turbo-german-ct2 # zurück zum Standard
```

### Lastmessung

`einsatz-diktat-benchmark` erzeugt mit espeak-ng ein deutsches Test-Audio von 60 s und wandelt es mit `nice -n 10`
um. Gemessen werden Ladezeit, Umwandlungszeit, höchster RAM und CPU-Last. Gleichzeitig wird die Antwortzeit der BVD-App
(`ED_BVD_URL`) abgefragt, vorher ohne Last zum Vergleich. `--vergleich` testet `hotwords`, `initial_prompt` und ohne
Fachbegriffe gegeneinander und zeigt die Fehlerquote. Die bessere Variante in `ED_PROMPT_MODUS` eintragen.
Mit `--audio datei.m4a` lässt sich eine echte Aufnahme messen.

Hinweis: Die Fehlerquote ist mit der Computerstimme nur ein Vergleichswert. Zahlen wie „vierzehn Uhr“ schreibt
das Modell oft als „14 Uhr“, was als Fehler zählt.

### Tests

```bash
cd /opt/app-src/server
/opt/einsatz-diktat/venv/bin/python -m pytest -q                         # API, Login-Schutz, Upload (simulierte Erkennung)
ED_ECHTES_MODELL=1 /opt/einsatz-diktat/venv/bin/python -m pytest -q -s tests/test_echtes_modell.py   # echtes Modell, > 2 min Audio
```

## Aufgaben

Violetter Streifen über „Alarmübung“ und „Doku-Bereich“. Jede Aufnahme (oder Tastatur-Eingabe) wird eine
Aufgabe; mit dem Haken als erledigt markieren. „Offene für Copilot kopieren“ kopiert nur die nicht
erledigten. „Erledigte Aufgaben löschen“ räumt auf. Technisch ist das ein einziger Eintrag in `einsaetze`
mit `art='aufgaben'`; jeder Baustein ist eine Aufgabe (`bausteine.erledigt`).

## Alarmübung und Apple Watch

**Alarmübung (gelb):** Startseite → „Alarmübung ›“. Diktat wie beim Einsatz (Abschnitte, Uhrzeiten), dazu
Zähler für firmeninterne Teilnehmer und Kontraktoren sowie Haken für „Sammelplatz vollständig“,
„Werkschutz vor Ort“ und „Straßen abgesperrt“. Die Angaben stehen in `einsaetze.angaben` (JSON) und
kommen mit in „Für Copilot kopieren“ und die .txt-Datei.

**Apple Watch über einen Kurzbefehl:** Einstellungen → „Schlüssel für Apple Watch erzeugen“. Die App zeigt
den Schlüssel einmal an und erklärt die Einrichtung des Kurzbefehls. Er diktiert per Siri und schickt
`POST /api/kurzbefehl` mit dem Header `Authorization: Bearer ed_…` und dem JSON `{"text": "…"}`
(optional `"neu": true` für einen neuen Einsatz, `"abschnitt": "Lage"`).

- **Ziel:** der zuletzt in der App geöffnete Einsatz bzw. die Alarmübung, wenn sie in den letzten
  12 Stunden geändert wurde. Sonst wird ein neuer Einsatz angelegt.
- **Abschnitt:** Beginnt das Diktat mit einem Abschnitt („Lage: …“), wird er übernommen.
- **Was der Schlüssel darf:** nur Diktate ablegen, nichts lesen. Er gilt nur für Benutzer, die ihr
  Start-Passwort geändert haben. Einzeln widerrufbar; „Neues Start-Passwort“ widerruft alle Schlüssel
  dieses Benutzers.
- **Spracherkennung:** übernimmt bei diesem Weg Apple (Siri), nicht das Whisper-Modell auf dem NUC.
- **Stichwörter am Anfang:** „Aufgabe …“ → neue Aufgabe; „Alarmübung …“ → neue Alarmübung;
  „Dokumentation …“ / „Doku …“ → neue Doku; „Neuer Einsatz …“ → neuer Einsatz. Der Rest wird der erste
  Baustein. Von der Watch angelegte Einträge und Bausteine tragen `quelle='watch'` und das Kennzeichen
  „⌚ Apple Watch“.
- **Anleitung:** `static/anleitung.html` (in der App: Einstellungen → „Schritt-für-Schritt-Anleitung öffnen“).
  Die Seite trägt die Adresse des Servers selbst ein und erzeugt den Schlüssel an der passenden Stelle.

## Erkennung

- Standardmodell `jimmymeister/whisper-large-v3-turbo-german-ct2` (CTranslate2-Fassung von
  `primeline/whisper-large-v3-turbo-german`, 809 Mio. Parameter, Apache-2.0), `int8`, `cpu_threads` = Container-Kerne.
- `language="de"`, `beam_size=5`, `vad_filter=True`, `condition_on_previous_text=False` (längere Diktate werden sonst
  abgeschnitten, Test mit über 2 min Audio in `tests/test_echtes_modell.py`).
- Fachbegriffe als `hotwords` (Standard) oder `initial_prompt`. Die Modellbeschreibung nennt keine Probleme mit
  `initial_prompt`, entschieden wird per `einsatz-diktat-benchmark --vergleich`.
- Das Modell bleibt geladen und wird nach 30 min ohne Diktat entladen. Das erste Diktat danach braucht 10–20 s länger.
- Immer nur eine Umwandlung gleichzeitig, weitere warten der Reihe nach. Diktieren ist jederzeit möglich.
- Aufnahmen werden nach erfolgreicher Umwandlung 7 Tage behalten (für „Erneut umwandeln“), fehlgeschlagene 30 Tage.

## Sicherheit

- Jede API-Anfrage braucht eine Anmeldung. Das Sitzungs-Cookie ist `HttpOnly`, `Secure` und `SameSite=Strict` und gilt
  30 Tage. Passwörter werden mit argon2 gespeichert.
- Benutzerverwaltung in der App (**Einstellungen**, nur für Administratoren): Benutzer anlegen, Start-Passwort neu
  vergeben, Admin-Recht geben oder nehmen, löschen. Ein Start-Passwort (12 Zeichen, zufällig) muss bei der ersten
  Anmeldung geändert werden; bis dahin ist außer dem Passwortwechsel nichts erlaubt. Solange es nicht geändert ist,
  steht es für Administratoren lesbar in der Datenbank – danach nur noch als argon2-Hash.
- Alle Benutzer sehen und bearbeiten dieselben Einsätze (gemeinsames Wachbuch).
- Login: höchstens 5 Versuche pro Minute je IP. Danach kommt 429, auch beim richtigen Passwort. Fehlversuche stehen als
  `LOGIN FEHLGESCHLAGEN ip=…` im Journal.
- Begrenzung: 240 API-Anfragen und 20 Uploads pro Minute je IP. Uploads höchstens 25 MB, nur `audio/mp4`, `audio/webm`,
  `audio/wav`, `audio/mpeg`.
- Header: HSTS, `X-Content-Type-Options: nosniff`, Content-Security-Policy (nur eigene Skripte), `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer`.
- Die echte Client-IP kommt aus `X-Forwarded-For`, aber nur, wenn die Anfrage vom Nginx Proxy Manager (`ED_PROXY_IPS`) kommt.
- Port 8000 ist nur im LAN erreichbar. Keine Verwaltungsoberfläche nach außen (NPM :81 und Proxmox :8006 bleiben intern).

### Optional: fail2ban im Container

```bash
apt-get install -y fail2ban
cat >/etc/fail2ban/filter.d/einsatz-diktat.conf <<'EOF'
[Definition]
failregex = LOGIN FEHLGESCHLAGEN ip=<HOST>
EOF
cat >/etc/fail2ban/jail.d/einsatz-diktat.conf <<'EOF'
[einsatz-diktat]
enabled  = true
backend  = systemd
journalmatch = _SYSTEMD_UNIT=einsatz-diktat.service
filter   = einsatz-diktat
maxretry = 10
findtime = 10m
bantime  = 1h
EOF
systemctl restart fail2ban
```
Achtung: Die Sperre wirkt im Container auf die Verbindung vom Proxy. Gesperrt wird darum nur, wenn die echte IP im
Log steht, also bei korrekt gesetztem `ED_PROXY_IPS`. Wirksamer ist eine Sperre am Nginx Proxy Manager.

## Datenschutz – vor dem produktiven Einsatz klären

Die Diktate enthalten Einsatzdaten mit Namen und Betriebsangaben. Sie liegen auf einem **privaten Server zu Hause**
und laufen über eine öffentlich erreichbare Adresse. Vorher mit der Firma (Vorgesetzte, Datenschutzbeauftragte, IT) klären:

1. Dürfen Einsatzdaten (personenbezogen, betriebliche Angaben) auf privater Hardware verarbeitet und gespeichert werden?
2. Reicht ein Testbetrieb ohne echte Namen (Platzhalter beim Diktieren) bis zur Freigabe?
3. Aufbewahrung: Wie lange dürfen Einsätze auf dem Server bleiben? (Aufnahmen werden nach 7 Tagen gelöscht,
   Texte erst, wenn der Einsatz gelöscht wird.)
4. Ist langfristig ein Server im Werk (wie für die BVD-App geplant) der richtige Ort?

Technisch gilt: Die Spracherkennung läuft vollständig lokal, es gehen keine Audiodaten an Dritte. Nach dem einmaligen
Herunterladen des Modells braucht die Erkennung kein Internet (`HF_HUB_OFFLINE=1`).

## Fehlersuche

| Problem | Prüfen |
|---|---|
| Mikrofon-Knopf grau | Seite nur über HTTPS öffnen, nicht über `http://IP:8000` |
| Login klappt im LAN über http nicht | Cookie ist `Secure`. Zum Testen `ED_COOKIE_SECURE=false`, danach wieder `true` |
| „Server nicht erreichbar“ | Werks-WLAN? Mobilfunk nutzen. Sonst `systemctl status einsatz-diktat`, NPM-Proxy-Host, Zertifikat |
| Bausteine bleiben auf „wartet“ | `journalctl -u einsatz-diktat -n 100`, Modell vorhanden? `ls /opt/einsatz-diktat/models` |
| Status kommt verzögert | NPM: `proxy_buffering off;` im Advanced-Feld. Die App fragt sonst alle 2 s nach |
| Zertifikat schlägt fehl | Port 80 in UniFi → 192.168.80.41? DuckDNS zeigt auf die aktuelle IP? Echte öffentliche IPv4? |
| Upload abgelehnt (413) | `client_max_body_size 26m;` in NPM |
| Dienst startet nicht im Container | `journalctl -u einsatz-diktat`. Bei „namespace“-Fehlern `nesting=1` prüfen (`pct config <ctid>`) |
