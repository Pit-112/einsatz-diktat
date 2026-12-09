"""Tests mit dem echten Modell. Nur auf dem Server: ED_ECHTES_MODELL=1 pytest tests/test_echtes_modell.py

Das Test-Audio wird mit espeak-ng (deutsche Stimme) erzeugt.
"""
import os
import shutil
import subprocess
import time

import pytest

from conftest import warte_auf_status

pytestmark = pytest.mark.skipif(
    os.environ.get("ED_ECHTES_MODELL") != "1" or not shutil.which("espeak-ng") or not shutil.which("ffmpeg"),
    reason="nur auf dem Server mit Modell, espeak-ng und ffmpeg",
)

SATZ = ("Die Werkfeuerwehr ist mit einer Staffel an der Rohrbrücke eingetroffen. "
        "Es tritt Salpetersäure aus. Der Bereich wurde abgesperrt und eine Gasmessung durchgeführt. ")


def erzeuge(pfad, text):
    roh = str(pfad) + ".roh.wav"
    subprocess.run(["espeak-ng", "-v", "de", "-s", "150", "-w", roh, text], check=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", roh, "-ac", "1", "-ar", "16000", "-c:a", "aac",
                    str(pfad)], check=True)
    return pfad


def test_kurzes_deutsches_diktat(angemeldet, tmp_path):
    c = angemeldet
    datei = erzeuge(tmp_path / "kurz.m4a", SATZ)
    e = c.post("/api/einsaetze", json={}).json()
    b = c.post(f"/api/einsaetze/{e['id']}/bausteine",
               files={"audio": ("kurz.m4a", datei.read_bytes(), "audio/mp4")}).json()
    fertig = warte_auf_status(c, e["id"], b["id"])
    print("\nERKANNT:", fertig["text"], f"({fertig['verarbeitung_s']} s)")
    assert fertig["status"] == "fertig"
    text = fertig["text"].lower()
    treffer = sum(w in text for w in ["feuerwehr", "rohrbrücke", "salpetersäure", "abgesperrt", "gasmessung"])
    assert treffer >= 3, fertig["text"]


def test_langes_diktat_wird_nicht_abgeschnitten(angemeldet, tmp_path):
    """Über 2 Minuten: prüft condition_on_previous_text=False (Ende muss erkannt werden)."""
    c = angemeldet
    text = SATZ * 12 + "Zum Schluss: Einsatzende um achtzehn Uhr dreißig, Übergabe an den Betreiber."
    datei = erzeuge(tmp_path / "lang.m4a", text)
    e = c.post("/api/einsaetze", json={}).json()
    t0 = time.time()
    b = c.post(f"/api/einsaetze/{e['id']}/bausteine",
               files={"audio": ("lang.m4a", datei.read_bytes(), "audio/mp4")}).json()
    assert b["dauer_s"] and b["dauer_s"] > 120, b["dauer_s"]
    fertig = warte_auf_status(c, e["id"], b["id"], timeout=900)
    print(f"\nLANG: {b['dauer_s']} s Audio in {time.time() - t0:.0f} s, {len(fertig['text'])} Zeichen")
    print("ENDE:", fertig["text"][-200:])
    assert "betreiber" in fertig["text"].lower() or "übergabe" in fertig["text"][-300:].lower()
