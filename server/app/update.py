"""Update aus der App: Version prüfen und Update-Auftrag ablegen.

Der Dienst selbst läuft ohne Root-Rechte. Er legt nur eine Auftragsdatei ab; die systemd-Einheit
einsatz-diktat-updater.path (root) bemerkt sie und startet einsatz-diktat-updater
(Backup, Code holen, Neustart). Den Fortschritt schreibt der Updater nach status.json.
"""
import json
import re
import subprocess
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import config

QUELLE = Path(__file__).resolve().parents[2]  # Git-Arbeitskopie (auf dem Server /opt/app-src)


def ordner() -> Path:
    return config.einstellungen.daten / "update"


def _git(*args: str, timeout: float = 10) -> str:
    r = subprocess.run(["git", "-c", f"safe.directory={QUELLE}", "-C", str(QUELLE), *args],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "git-Fehler")
    return r.stdout.strip()


def lokal() -> dict:
    """Stand der installierten Version."""
    try:
        commit = _git("rev-parse", "HEAD")
        zweig = _git("rev-parse", "--abbrev-ref", "HEAD")
        datum = _git("log", "-1", "--format=%cI")
        titel = _git("log", "-1", "--format=%s")
        url = _git("remote", "get-url", "origin")
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        return {"version": config.VERSION, "commit": None, "zweig": None, "datum": None, "titel": None, "url": None}
    return {"version": config.VERSION, "commit": commit, "zweig": zweig, "datum": datum, "titel": titel, "url": url}


def _github(url: str | None) -> tuple[str, str] | None:
    m = re.match(r"https://github\.com/([^/]+)/([^/]+?)(?:\.git)?$", url or "")
    return (m.group(1), m.group(2)) if m else None


def pruefen() -> dict:
    """Vergleicht mit GitHub. Liefert die neuen Änderungen (Commit-Titel), falls vorhanden."""
    ich = lokal()
    if not ich["commit"]:
        return {**ich, "neu": None, "aenderungen": [], "fehler": "Keine Git-Arbeitskopie gefunden"}
    try:
        entfernt = _git("ls-remote", "origin", f"refs/heads/{ich['zweig']}", timeout=20).split()[0]
    except (RuntimeError, OSError, subprocess.TimeoutExpired, IndexError) as ex:
        return {**ich, "neu": None, "aenderungen": [], "fehler": f"GitHub nicht erreichbar: {ex}"}
    aenderungen: list[dict] = []
    if entfernt != ich["commit"]:
        gh = _github(ich["url"])
        if gh:
            try:
                api = f"https://api.github.com/repos/{gh[0]}/{gh[1]}/compare/{ich['commit']}...{entfernt}"
                anfrage = urllib.request.Request(api, headers={"Accept": "application/vnd.github+json",
                                                               "User-Agent": "einsatz-diktat-update"})
                with urllib.request.urlopen(anfrage, timeout=15) as antwort:
                    daten = json.load(antwort)
                for c in reversed(daten.get("commits", [])[-20:]):
                    aenderungen.append({"titel": c["commit"]["message"].splitlines()[0],
                                        "datum": c["commit"]["committer"]["date"]})
            except Exception:  # noqa: BLE001 – Liste ist nur Zusatzinfo
                pass
    return {**ich, "neu": entfernt if entfernt != ich["commit"] else None, "aenderungen": aenderungen, "fehler": None}


def auftrag_ablegen(von: str) -> None:
    o = ordner()
    o.mkdir(parents=True, exist_ok=True)
    (o / "auftrag").write_text(json.dumps({"von": von, "zeit": datetime.now(timezone.utc).isoformat()}),
                               encoding="utf-8")


def zustand() -> dict:
    """Fortschritt: wartet (Auftrag liegt noch da), laeuft, fertig, fehler – oder keiner."""
    o = ordner()
    try:
        s = json.loads((o / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        s = {"zustand": "keiner"}
    if (o / "auftrag").exists():
        s = {**s, "zustand": "wartet"}
    try:
        protokoll = (o / "protokoll.txt").read_text(encoding="utf-8", errors="replace").splitlines()[-15:]
    except OSError:
        protokoll = []
    return {**s, "protokoll": protokoll}
