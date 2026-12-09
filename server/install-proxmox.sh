#!/usr/bin/env bash
# Einsatz-Diktat: legt auf dem Proxmox-Host (NUC 11) einen neuen LXC-Container an und installiert alles.
# Verändert keine bestehenden VMs oder Container.
#
# Aufruf auf dem Proxmox-Host als root:
#   ED_IP=192.168.80.44/24 BVD_ID=<vmid der BVD-App> bash install-proxmox.sh
#
# Einstellungen (Umgebungsvariablen):
#   ED_IP         feste IP des Containers mit Präfix, z. B. 192.168.80.44/24 (Pflicht)
#   ED_GW         Gateway (Standard 192.168.80.1)
#   ED_DNS        DNS-Server (Standard = Gateway)
#   ED_BRIDGE     Netzwerk-Bridge (Standard vmbr0)
#   ED_STORAGE    Speicher für die Container-Disk (Standard: local-lvm, sonst local-zfs, sonst local)
#   BVD_ID        VMID der BVD-App (für Startreihenfolge und Hinweise)
#   ED_RAM_MB     Arbeitsspeicher (Standard 6144)
#   ED_REPO / ED_BRANCH  Quelle des Codes (Standard: GitHub Pit-112/einsatz-diktat, main)
#   ED_JA=1       keine Rückfrage vor dem Anlegen
set -euo pipefail

REPO="${ED_REPO:-https://github.com/Pit-112/einsatz-diktat.git}"
BRANCH="${ED_BRANCH:-main}"
IP="${ED_IP:-}"
GW="${ED_GW:-192.168.80.1}"
DNS="${ED_DNS:-$GW}"
BRIDGE="${ED_BRIDGE:-vmbr0}"
RAM_MB="${ED_RAM_MB:-6144}"
SWAP_MB=2048
DISK_GB=20
HOSTNAME_CT="einsatz-diktat"

rot() { printf '\033[31m%s\033[0m\n' "$*"; }
gruen() { printf '\033[32m%s\033[0m\n' "$*"; }
gelb() { printf '\033[33m%s\033[0m\n' "$*"; }
abbruch() { rot "FEHLER: $*"; exit 1; }

[[ $(id -u) -eq 0 ]] || abbruch "Bitte als root auf dem Proxmox-Host ausführen."
command -v pct >/dev/null || abbruch "pct nicht gefunden – das ist kein Proxmox-Host."
[[ -n "$IP" ]] || abbruch "ED_IP fehlt, z. B. ED_IP=192.168.80.44/24 bash install-proxmox.sh"
[[ "$IP" == */* ]] || abbruch "ED_IP braucht das Präfix, z. B. 192.168.80.44/24"

if pct list | awk 'NR>1{print $NF}' | grep -qx "$HOSTNAME_CT"; then
  abbruch "Es gibt schon einen Container namens $HOSTNAME_CT. Für Updates im Container: einsatz-diktat-update"
fi
if ping -c1 -W1 "${IP%/*}" >/dev/null 2>&1; then
  abbruch "Die IP ${IP%/*} antwortet schon – bitte eine freie IP wählen."
fi

# ---------- Ressourcen ----------
THREADS=$(nproc)
CORES=$(( THREADS / 2 )); (( CORES > 4 )) && CORES=4; (( CORES < 1 )) && CORES=1
TOTAL_MB=$(free -m | awk '/^Mem:/{print $2}')

zugesagt=0
while read -r id; do
  [[ -z "$id" ]] && continue
  m=$(qm config "$id" 2>/dev/null | awk '/^memory:/{print $2}'); zugesagt=$(( zugesagt + ${m:-512} ))
done < <(qm list 2>/dev/null | awk 'NR>1{print $1}')
while read -r id; do
  [[ -z "$id" ]] && continue
  m=$(pct config "$id" 2>/dev/null | awk '/^memory:/{print $2}'); zugesagt=$(( zugesagt + ${m:-512} ))
done < <(pct list 2>/dev/null | awk 'NR>1{print $1}')
RESERVE_HOST=1024
FREI_MB=$(( TOTAL_MB - zugesagt - RESERVE_HOST ))
if (( FREI_MB < RAM_MB )); then
  NEU=$(( FREI_MB / 512 * 512 ))
  (( NEU < 3072 )) && abbruch "Zu wenig RAM frei: ${TOTAL_MB} MB gesamt, ${zugesagt} MB an VMs/Container vergeben. Mindestens 3072 MB nötig."
  gelb "RAM reduziert: ${RAM_MB} → ${NEU} MB (Host ${TOTAL_MB} MB, vergeben ${zugesagt} MB, Reserve Host ${RESERVE_HOST} MB)"
  RAM_MB=$NEU
fi

# ---------- Speicher ----------
if [[ -z "${ED_STORAGE:-}" ]]; then
  for s in local-lvm local-zfs local; do
    if pvesm status --content rootdir 2>/dev/null | awk 'NR>1{print $1}' | grep -qx "$s"; then ED_STORAGE=$s; break; fi
  done
fi
STORAGE="${ED_STORAGE:?Kein Speicher für Container gefunden – ED_STORAGE setzen}"
TPL_STORAGE=$(pvesm status --content vztmpl 2>/dev/null | awk 'NR>1{print $1}' | head -1)
[[ -n "$TPL_STORAGE" ]] || abbruch "Kein Speicher für Container-Vorlagen (vztmpl) gefunden."

# ---------- Startreihenfolge nach der BVD-App ----------
STARTUP=""
if [[ -n "${BVD_ID:-}" ]]; then
  if qm status "$BVD_ID" >/dev/null 2>&1; then CFG=$(qm config "$BVD_ID"); else CFG=$(pct config "$BVD_ID"); fi
  BVD_ORDER=$(sed -n 's/^startup:.*order=\([0-9]\+\).*/\1/p' <<<"$CFG")
  BVD_CPUUNITS=$(awk '/^cpuunits:/{print $2}' <<<"$CFG")
  if [[ -n "$BVD_ORDER" ]]; then
    STARTUP="--startup order=$(( BVD_ORDER + 1 )),up=30"
  else
    gelb "Die BVD-App hat keine Startreihenfolge. Proxmox startet Gäste ohne Reihenfolge zuletzt –"
    gelb "der Container bekommt deshalb ebenfalls keine, startet also gemeinsam mit der BVD-App."
    gelb "Das Modell wird erst beim ersten Diktat geladen, der Start belastet den Host daher kaum."
  fi
  echo "BVD-App ($BVD_ID): cpuunits=${BVD_CPUUNITS:-Standard 100}, Startreihenfolge=${BVD_ORDER:-keine}"
else
  gelb "BVD_ID nicht gesetzt – keine Startreihenfolge relativ zur BVD-App."
fi

CTID=$(pvesh get /cluster/nextid)

echo
echo "================ Plan ================"
echo "Container-ID     : $CTID (nächste freie)"
echo "Name             : $HOSTNAME_CT, Debian 12, unprivilegiert, nesting=1"
echo "Kerne / RAM      : $CORES von $THREADS Host-Threads / ${RAM_MB} MB + ${SWAP_MB} MB Swap"
echo "cpuunits         : 50 (BVD-App hat Vorrang)"
echo "Disk             : ${DISK_GB} GB auf $STORAGE"
echo "Netz             : $IP, Gateway $GW, DNS $DNS, Bridge $BRIDGE"
echo "Start            : onboot=1 ${STARTUP:-ohne Reihenfolge}"
echo "Code             : $REPO ($BRANCH) → /opt/app-src"
echo "======================================"
if [[ "${ED_JA:-0}" != "1" ]]; then
  read -r -p "Container so anlegen? [j/N] " antwort
  [[ "$antwort" =~ ^[jJyY]$ ]] || abbruch "Abgebrochen."
fi

# ---------- Vorlage ----------
pveam update >/dev/null || gelb "pveam update fehlgeschlagen – versuche vorhandene Vorlage"
TPL=$(pveam list "$TPL_STORAGE" | awk '{print $1}' | grep -o 'debian-12-standard_[^ ]*' | sort -V | tail -1 || true)
if [[ -z "$TPL" ]]; then
  TPL=$(pveam available --section system | awk '{print $2}' | grep '^debian-12-standard' | sort -V | tail -1)
  [[ -n "$TPL" ]] || abbruch "Keine Debian-12-Vorlage gefunden."
  pveam download "$TPL_STORAGE" "$TPL"
fi

# ---------- Container anlegen ----------
# shellcheck disable=SC2086
pct create "$CTID" "$TPL_STORAGE:vztmpl/$TPL" \
  --hostname "$HOSTNAME_CT" --unprivileged 1 --features nesting=1 \
  --cores "$CORES" --cpuunits 50 --memory "$RAM_MB" --swap "$SWAP_MB" \
  --rootfs "$STORAGE:$DISK_GB" \
  --net0 "name=eth0,bridge=$BRIDGE,ip=$IP,gw=$GW" --nameserver "$DNS" \
  --onboot 1 $STARTUP --ostype debian --timezone host \
  --description "Einsatz-Diktat: Diktier-App mit lokalem deutschem Whisper (faster-whisper). Port 8000 nur für den Reverse Proxy."
gruen "Container $CTID angelegt."
pct start "$CTID"

echo "Warte auf Netzwerk im Container …"
for i in $(seq 1 60); do
  if pct exec "$CTID" -- getent hosts github.com >/dev/null 2>&1; then break; fi
  sleep 2
  (( i == 60 )) && abbruch "Container hat kein Internet (DNS $DNS?). Container $CTID bleibt bestehen."
done

pct exec "$CTID" -- bash -c "export DEBIAN_FRONTEND=noninteractive; apt-get update -q && apt-get upgrade -yq && apt-get install -yq --no-install-recommends git ca-certificates"
pct exec "$CTID" -- git clone -q -b "$BRANCH" "$REPO" /opt/app-src
pct exec "$CTID" -- env ED_THREADS="$CORES" ED_BVD_URL="${ED_BVD_URL:-}" bash /opt/app-src/server/scripts/setup-container.sh

CT_IP="${IP%/*}"
echo
gruen "================ Fertig ================"
cat <<EOF
Container $CTID ($HOSTNAME_CT) läuft unter http://$CT_IP:8000 (nur im LAN / für den Reverse Proxy).

Nächste Schritte:
 1. Benutzer anlegen:
      pct exec $CTID -- einsatz-diktat-user add <name>
 2. Test im LAN (ohne HTTPS geht das Mikrofon nicht, Login und Liste schon):
      http://$CT_IP:8000   (für reinen HTTP-Test vorher ED_COOKIE_SECURE=false in
      /etc/einsatz-diktat/config.env setzen und nach dem Test zurück auf true)
 3. Benchmark:
      pct exec $CTID -- einsatz-diktat-benchmark
 4. Nginx Proxy Manager (http://192.168.80.41:81) → Hosts → Proxy Hosts → Add Proxy Host:
      Domain: <neue-subdomain>.duckdns.org (siehe README)
      Scheme http · Forward IP $CT_IP · Port 8000
      Block Common Exploits: an · Websockets: an
      SSL: Request a new SSL Certificate · Force SSL · HTTP/2 · HSTS
      Advanced: client_max_body_size 26m; proxy_buffering off; proxy_read_timeout 1h;
 5. Router: keine neue Portfreigabe nötig, 80/443 laufen schon zum Nginx Proxy Manager.
EOF
