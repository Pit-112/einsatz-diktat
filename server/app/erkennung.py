"""Spracherkennung mit faster-whisper und eine Warteschlange, die immer nur eine Umwandlung gleichzeitig ausführt."""
import gc
import logging
import queue
import threading
import time
from pathlib import Path
from typing import Callable

from . import config, db

log = logging.getLogger("einsatz-diktat.erkennung")


def fachbegriffe_lesen(pfad: Path | None = None) -> list[str]:
    pfad = pfad or config.einstellungen.fachbegriffe
    try:
        zeilen = pfad.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    begriffe = []
    for z in zeilen:
        z = z.strip()
        if z and not z.startswith("#"):
            begriffe.append(z)
    return begriffe


def audio_dauer(pfad: Path) -> float | None:
    try:
        import av  # kommt mit faster-whisper
        with av.open(str(pfad)) as c:
            if c.duration:
                return c.duration / 1_000_000
            s = c.streams.audio[0]
            if s.duration and s.time_base:
                return float(s.duration * s.time_base)
    except Exception:  # noqa: BLE001 – Dauer ist nur Zusatzinfo
        return None
    return None


class Erkenner:
    """Hält das Modell im Speicher und entlädt es nach Leerlauf."""

    def __init__(self) -> None:
        self._modell = None
        self._modell_name: str | None = None
        self._sperre = threading.Lock()
        self.letzte_nutzung = 0.0

    @property
    def geladen(self) -> bool:
        return self._modell is not None

    @property
    def modell_name(self) -> str:
        return self._modell_name or config.einstellungen.modell

    def laden(self) -> None:
        e = config.einstellungen
        with self._sperre:
            if self._modell is not None and self._modell_name == e.modell:
                return
            if e.fake:
                self._modell, self._modell_name = object(), e.modell
                return
            from faster_whisper import WhisperModel

            pfad = e.modell_pfad()
            if not (pfad / "model.bin").exists():
                raise RuntimeError(f"Modell fehlt: {pfad} – mit einsatz-diktat-modell herunterladen")
            t0 = time.monotonic()
            log.info("Lade Modell %s (%s, %d Threads)", e.modell, e.compute_type, e.cpu_threads)
            self._modell = WhisperModel(str(pfad), device="cpu", compute_type=e.compute_type, cpu_threads=e.cpu_threads)
            self._modell_name = e.modell
            log.info("Modell geladen in %.1f s", time.monotonic() - t0)

    def entladen(self) -> None:
        with self._sperre:
            if self._modell is None:
                return
            self._modell = None
            self._modell_name = None
        gc.collect()
        log.info("Modell entladen (Leerlauf)")

    def umwandeln(self, audio: Path, prompt_modus: str | None = None) -> str:
        e = config.einstellungen
        self.laden()
        self.letzte_nutzung = time.monotonic()
        if e.fake:
            time.sleep(0.05)
            return "Testtext aus der Umwandlung"
        modus = prompt_modus or e.prompt_modus
        begriffe = fachbegriffe_lesen()
        zusatz = {}
        if begriffe and modus == "hotwords":
            zusatz["hotwords"] = ", ".join(begriffe)
        elif begriffe and modus == "initial_prompt":
            zusatz["initial_prompt"] = "Einsatzbericht Werkfeuerwehr. Begriffe: " + ", ".join(begriffe) + "."
        segmente, _info = self._modell.transcribe(
            str(audio),
            language="de",
            task="transcribe",
            beam_size=e.beam_size,
            vad_filter=True,
            condition_on_previous_text=False,
            **zusatz,
        )
        text = " ".join(s.text.strip() for s in segmente).strip()
        self.letzte_nutzung = time.monotonic()
        return text


class Warteschlange:
    """Ein Arbeits-Thread, der die Bausteine der Reihe nach umwandelt."""

    def __init__(self, erkenner: Erkenner, melden: Callable[[dict], None]) -> None:
        self.erkenner = erkenner
        self.melden = melden
        self._q: "queue.Queue[int]" = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.aktuell: int | None = None

    def starten(self) -> None:
        # Nach einem Neustart: alles, was nicht fertig wurde, wieder einreihen
        with db.verbindung() as con:
            offen = con.execute(
                "SELECT id, audio_pfad FROM bausteine WHERE status IN ('hochgeladen','wartet','laeuft') ORDER BY id"
            ).fetchall()
            for r in offen:
                if r["audio_pfad"] and Path(r["audio_pfad"]).exists():
                    con.execute("UPDATE bausteine SET status='wartet', fehlertext=NULL WHERE id=?", (r["id"],))
                    self._q.put(r["id"])
                else:
                    con.execute(
                        "UPDATE bausteine SET status='fehler', fehlertext='Aufnahme nicht mehr vorhanden' WHERE id=?",
                        (r["id"],),
                    )
        self._stop.clear()
        self._thread = threading.Thread(target=self._schleife, name="umwandlung", daemon=True)
        self._thread.start()

    def stoppen(self) -> None:
        self._stop.set()
        self._q.put(-1)  # weckt den Thread sofort
        if self._thread:
            self._thread.join(timeout=5)

    def einreihen(self, baustein_id: int) -> None:
        self._q.put(baustein_id)

    def laenge(self) -> int:
        with db.verbindung() as con:
            return con.execute("SELECT COUNT(*) FROM bausteine WHERE status IN ('wartet','laeuft')").fetchone()[0]

    def _schleife(self) -> None:
        while not self._stop.is_set():
            try:
                bid = self._q.get(timeout=5)
            except queue.Empty:
                e = config.einstellungen
                if (
                    self.erkenner.geladen
                    and time.monotonic() - self.erkenner.letzte_nutzung > e.leerlauf_entladen_s
                ):
                    self.erkenner.entladen()
                continue
            if bid < 0:
                self._q.task_done()
                continue
            try:
                self._bearbeiten(bid)
            except Exception:  # noqa: BLE001 – der Thread darf nie sterben
                log.exception("Unerwarteter Fehler bei Baustein %s", bid)
            finally:
                self.aktuell = None
                self._q.task_done()

    def _bearbeiten(self, bid: int) -> None:
        with db.verbindung() as con:
            r = con.execute("SELECT * FROM bausteine WHERE id=?", (bid,)).fetchone()
            if r is None or r["status"] not in ("wartet", "hochgeladen"):
                return
            con.execute("UPDATE bausteine SET status='laeuft', fehlertext=NULL WHERE id=?", (bid,))
        self.aktuell = bid
        self.melden({"typ": "baustein", "id": bid, "einsatz_id": r["einsatz_id"]})

        t0 = time.monotonic()
        status, text, fehler = "fertig", "", None
        try:
            pfad = Path(r["audio_pfad"] or "")
            if not pfad.exists():
                raise RuntimeError("Aufnahme nicht mehr vorhanden")
            text = self.erkenner.umwandeln(pfad)
            if not text:
                status, fehler = "fehler", "Nichts erkannt"
        except Exception as ex:  # noqa: BLE001
            log.exception("Umwandlung von Baustein %s fehlgeschlagen", bid)
            status, fehler = "fehler", str(ex)[:500]
        dauer = round(time.monotonic() - t0, 2)

        with db.verbindung() as con:
            if status == "fertig":
                con.execute(
                    "UPDATE bausteine SET status='fertig', text=?, fehlertext=NULL, verarbeitung_s=?, fertig_am=? "
                    "WHERE id=? AND status='laeuft'",
                    (text, dauer, db.jetzt(), bid),
                )
            else:
                con.execute(
                    "UPDATE bausteine SET status='fehler', fehlertext=?, verarbeitung_s=? WHERE id=? AND status='laeuft'",
                    (fehler, dauer, bid),
                )
            con.execute("UPDATE einsaetze SET geaendert=? WHERE id=?", (db.jetzt(), r["einsatz_id"]))
        log.info("Baustein %s: %s in %.1f s", bid, status, dauer)
        self.melden({"typ": "baustein", "id": bid, "einsatz_id": r["einsatz_id"]})
