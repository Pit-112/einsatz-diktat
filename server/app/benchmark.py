"""Lastmessung: wandelt ein 60-s-Test-Audio um, misst Dauer, RAM, CPU und die Antwortzeit der BVD-App.

Aufruf über einsatz-diktat-benchmark [--audio datei] [--vergleich] [--modell id]
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import psutil

TEXT = (
    "Einsatzbericht. Um vierzehn Uhr zwölf Alarmierung der Werkfeuerwehr durch die Leitstelle. "
    "Gemeldet wurde ein Austritt von Salpetersäure im Bereich der Rohrbrücke. "
    "Die Staffel ist um vierzehn Uhr achtzehn eingetroffen. Erkundung durch den Einsatzleiter. "
    "Der Bereich wurde weiträumig abgesperrt, eine Riegelstellung mit dem Wasserwerfer aufgebaut. "
    "Zwei Trupps unter Atemschutz im Chemikalienschutzanzug haben die Leckage abgedichtet. "
    "Gasmessung an der Grenze des Absperrbereichs ohne Befund. Keine Personen verletzt. "
    "Auslaufende Flüssigkeit wurde mit Bindemittel aufgenommen, kein Eintrag in die Kanalisation. "
    "Übergabe der Einsatzstelle an den Betreiber um fünfzehn Uhr vierzig. "
)


def erzeuge_testaudio(ziel: Path, sekunden: int = 60) -> str:
    """Erzeugt mit espeak-ng ganze Sätze, bis mindestens `sekunden` erreicht sind. Gibt den gesprochenen Text zurück."""
    import wave
    roh = ziel.with_suffix(".roh.wav")
    saetze = [s.strip() + "." for s in TEXT.split(".") if s.strip()]
    text, i = "", 0
    while True:
        text += saetze[i % len(saetze)] + " "
        i += 1
        subprocess.run(["espeak-ng", "-v", "de", "-s", "145", "-w", str(roh), text], check=True)
        with wave.open(str(roh)) as w:
            if w.getnframes() / w.getframerate() >= sekunden or i > 200:
                break
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(roh),
                    "-ac", "1", "-ar", "16000", "-c:a", "aac", str(ziel)], check=True)
    roh.unlink(missing_ok=True)
    return text


def wer(referenz: str, hypothese: str) -> float:
    import re
    def w(s):
        return re.sub(r"[^\wäöüß ]", " ", s.lower()).split()
    r, h = w(referenz), w(hypothese)
    if not r:
        return 0.0
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = d[j]
            d[j] = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev = cur
    return d[len(h)] / len(r)


class BvdSonde(threading.Thread):
    def __init__(self, url: str) -> None:
        super().__init__(daemon=True)
        self.url, self.zeiten, self.fehler = url, [], 0
        self.stop = threading.Event()

    def run(self) -> None:
        while not self.stop.is_set():
            t0 = time.monotonic()
            try:
                with urllib.request.urlopen(self.url, timeout=5) as r:
                    r.read(1024)
                self.zeiten.append((time.monotonic() - t0) * 1000)
            except Exception:  # noqa: BLE001
                self.fehler += 1
            self.stop.wait(0.5)

    def werte(self) -> str:
        if not self.zeiten:
            return f"keine Antwort ({self.fehler} Fehler)"
        z = sorted(self.zeiten)
        p95 = z[min(len(z) - 1, int(len(z) * 0.95))]
        return f"Median {statistics.median(z):.0f} ms · p95 {p95:.0f} ms · max {z[-1]:.0f} ms · Fehler {self.fehler}"


class CpuSonde(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.werte, self.stop = [], threading.Event()
        psutil.cpu_percent(None)

    def run(self) -> None:
        while not self.stop.is_set():
            self.stop.wait(1)
            self.werte.append(psutil.cpu_percent(None))


KIND = r"""
import json, sys, time
from app import config
from app.erkennung import Erkenner
modus, audio, modell = sys.argv[1], sys.argv[2], sys.argv[3]
if modell: config.einstellungen.modell = modell
e = Erkenner()
t0 = time.monotonic(); e.laden(); laden = time.monotonic() - t0
t0 = time.monotonic(); text = e.umwandeln(__import__("pathlib").Path(audio), prompt_modus=modus); dauer = time.monotonic() - t0
print("ERGEBNIS" + json.dumps({"laden_s": laden, "umwandeln_s": dauer, "text": text}))
"""


def lauf(modus: str, audio: Path, modell: str) -> dict:
    p = subprocess.Popen(["nice", "-n", "10", sys.executable, "-c", KIND, modus, str(audio), modell],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=str(Path(__file__).parent.parent))
    proc = psutil.Process(p.pid)
    spitze = 0
    while p.poll() is None:
        try:
            rss = proc.memory_info().rss + sum(c.memory_info().rss for c in proc.children(recursive=True))
            spitze = max(spitze, rss)
        except psutil.Error:
            pass
        time.sleep(0.2)
    aus, err = p.communicate()
    zeile = next((z for z in aus.splitlines() if z.startswith("ERGEBNIS")), None)
    if p.returncode != 0 or not zeile:
        raise SystemExit(f"Umwandlung fehlgeschlagen:\n{err[-2000:]}")
    erg = json.loads(zeile[len("ERGEBNIS"):])
    erg["ram_mb"] = spitze / 1048576
    return erg


def main() -> int:
    from app import config
    from app.erkennung import audio_dauer
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", help="eigene Audiodatei statt Test-Audio (dann ohne Fehlerquote)")
    ap.add_argument("--vergleich", action="store_true", help="hotwords / initial_prompt / aus vergleichen")
    ap.add_argument("--modell", default="", help="anderes (bereits geladenes) Modell testen")
    ap.add_argument("--bvd-url", default=os.environ.get("ED_BVD_URL", "http://192.168.80.40,http://192.168.80.43"),
                    help="eine oder mehrere Adressen, Komma-getrennt")
    a = ap.parse_args()

    tmp = Path(tempfile.mkdtemp())
    if a.audio:
        audio, referenz = Path(a.audio), None
    else:
        audio = tmp / "test60.m4a"
        referenz = erzeuge_testaudio(audio)
    laenge = audio_dauer(audio) or 0
    modell = a.modell or config.einstellungen.modell
    print(f"Modell {modell} · {config.einstellungen.cpu_threads} Threads · Audio {laenge:.0f} s · "
          f"CPU-Kerne sichtbar {psutil.cpu_count()} · RAM {psutil.virtual_memory().total / 2**30:.1f} GB")

    urls = [u.strip() for u in a.bvd_url.split(",") if u.strip()]
    print(f"Messe Antwortzeit der BVD-Apps ohne Last (10 s): {', '.join(urls)} …")
    ruhe = [BvdSonde(u) for u in urls]
    for s in ruhe:
        s.start()
    time.sleep(10)
    for s in ruhe:
        s.stop.set()
        s.join()

    modi = ["hotwords", "initial_prompt", "aus"] if a.vergleich else [config.einstellungen.prompt_modus]
    zeilen = []
    for modus in modi:
        print(f"Umwandlung ({modus}) …")
        last, cpu = [BvdSonde(u) for u in urls], CpuSonde()
        for s in last:
            s.start()
        cpu.start()
        erg = lauf(modus, audio, a.modell)
        cpu.stop.set()
        cpu.join()
        for s in last:
            s.stop.set()
            s.join()
        q = f"{wer(referenz, erg['text']) * 100:.1f} %" if referenz else "–"
        zeilen.append((modus, erg, cpu, last, q))

    print()
    print("| Variante | Laden | Umwandeln | Faktor | RAM max | CPU Ø / max | Fehlerquote (WER) | BVD-Apps während Umwandlung |")
    print("|---|---|---|---|---|---|---|---|")
    for modus, erg, cpu, last, q in zeilen:
        c = cpu.werte or [0]
        faktor = erg["umwandeln_s"] / laenge if laenge else 0
        bvd = " · ".join(s.url.split("//")[-1] + ": " + s.werte() for s in last)
        print(f"| {modus} | {erg['laden_s']:.1f} s | {erg['umwandeln_s']:.1f} s | {faktor:.2f}× Echtzeit | "
              f"{erg['ram_mb']:.0f} MB | {statistics.mean(c):.0f} % / {max(c):.0f} % | {q} | {bvd} |")
    for s in ruhe:
        print(f"BVD-App {s.url} ohne Last: {s.werte()}")
    print("Hinweis: CPU-Werte aus Sicht des Containers (lxcfs). Host-Sicht: auf dem Proxmox-Host parallel 'top' oder die Proxmox-Übersicht.")
    ziel = zeilen[0][1]["umwandeln_s"]
    print(f"Abnahme: 60 s Diktat in {ziel:.1f} s → {'OK (< 60 s)' if ziel < 60 else 'ZU LANGSAM'}"
          f"{' · Ziel < 45 s erreicht' if ziel < 45 else ''}")
    for modus, erg, *_ in zeilen:
        print(f"\n[{modus}] {erg['text'][:600]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
