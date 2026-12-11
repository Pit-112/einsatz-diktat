#!/usr/bin/env bash
# Richtet Einsatz-Diktat im Container ein. Wird von install-proxmox.sh und einsatz-diktat-update aufgerufen.
# Mehrfaches Ausführen ist unschädlich: Daten, Konfiguration und Fachbegriffe bleiben erhalten.
set -euo pipefail

SRC=/opt/app-src/server
BASIS=/opt/einsatz-diktat
KONF=/etc/einsatz-diktat/config.env
NUTZER=einsatz-diktat
export DEBIAN_FRONTEND=noninteractive

[[ -d "$SRC" ]] || { echo "Code fehlt unter $SRC"; exit 1; }

echo "== Pakete"
apt-get install -yq --no-install-recommends \
  python3 python3-venv python3-pip git ffmpeg espeak-ng sqlite3 curl ca-certificates time >/dev/null

echo "== Benutzer und Ordner"
id "$NUTZER" >/dev/null 2>&1 || useradd --system --home-dir "$BASIS" --shell /usr/sbin/nologin "$NUTZER"
mkdir -p "$BASIS/data/audio" "$BASIS/data/update" "$BASIS/models" /opt/backups /etc/einsatz-diktat
[[ -f "$BASIS/data/fachbegriffe.txt" ]] || cp "$SRC/fachbegriffe.txt" "$BASIS/data/fachbegriffe.txt"

if [[ ! -f "$KONF" ]]; then
  echo "== Konfiguration anlegen ($KONF)"
  cat >"$KONF" <<EOF
# Einsatz-Diktat – Konfiguration. Nach Änderungen: systemctl restart einsatz-diktat
ED_BASIS=$BASIS
ED_MODELL=jimmymeister/whisper-large-v3-turbo-german-ct2
ED_COMPUTE_TYPE=int8
ED_CPU_THREADS=${ED_THREADS:-$(nproc)}
ED_BEAM_SIZE=5
# hotwords | initial_prompt | aus
ED_PROMPT_MODUS=hotwords
ED_ENTLADEN_NACH_S=1800
ED_AUDIO_TAGE=7
ED_COOKIE_SECURE=true
ED_HSTS=true
ED_MAX_UPLOAD_MB=25
ED_LOGIN_PRO_MINUTE=5
ED_ANFRAGEN_PRO_MINUTE=240
ED_UPLOADS_PRO_MINUTE=20
# IP des Reverse Proxy (Nginx Proxy Manager). Nur von dort werden X-Forwarded-For-Angaben geglaubt.
ED_PROXY_IPS=192.168.80.41
# Für einsatz-diktat-benchmark: Adressen der BVD-Apps im LAN (Komma-getrennt)
ED_BVD_URL=${ED_BVD_URL:-http://192.168.80.40,http://192.168.80.43}
EOF
  chmod 640 "$KONF"; chgrp "$NUTZER" "$KONF"
fi

echo "== Python-Umgebung"
[[ -x "$BASIS/venv/bin/python" ]] || python3 -m venv "$BASIS/venv"
"$BASIS/venv/bin/pip" install -q --upgrade pip
"$BASIS/venv/bin/pip" install -q -r "$SRC/requirements.txt"

echo "== Programme und Dienste"
# Auch nach /usr/sbin verlinken: "pct exec" nutzt einen Suchpfad ohne /usr/local/bin.
for f in "$SRC"/scripts/einsatz-diktat-*; do
  install -m 755 "$f" /usr/local/bin/
  ln -sf "/usr/local/bin/$(basename "$f")" /usr/sbin/
done
install -m 644 "$SRC"/systemd/*.service "$SRC"/systemd/*.timer "$SRC"/systemd/*.path /etc/systemd/system/
chown -R "$NUTZER:$NUTZER" "$BASIS/data" "$BASIS/models"
chmod 750 "$BASIS/data"
systemctl daemon-reload
systemctl enable -q einsatz-diktat.service einsatz-diktat-backup.timer einsatz-diktat-updater.path
systemctl start einsatz-diktat-backup.timer einsatz-diktat-updater.path

echo "== Sprachmodell"
# shellcheck disable=SC1090
set -a; . "$KONF"; set +a
ZIEL="$BASIS/models/${ED_MODELL//\//__}"
if [[ ! -f "$ZIEL/model.bin" ]]; then
  /usr/local/bin/einsatz-diktat-modell "$ED_MODELL" --nur-laden
else
  echo "Modell vorhanden: $ED_MODELL"
fi

systemctl restart einsatz-diktat.service
sleep 3
if systemctl is-active -q einsatz-diktat.service; then
  echo "Dienst läuft: http://$(hostname -I | awk '{print $1}'):8000"
else
  echo "Dienst startet nicht – Details: journalctl -u einsatz-diktat -n 50"; exit 1
fi
