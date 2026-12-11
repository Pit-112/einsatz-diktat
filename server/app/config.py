"""Einstellungen aus Umgebungsvariablen (systemd liest /etc/einsatz-diktat/config.env).

Adressen, Domains und Pfade stehen nur hier bzw. in der config.env, nie im Code.
"""
import os
from pathlib import Path

VERSION = "1.2.0"


def _bool(name: str, standard: bool) -> bool:
    wert = os.environ.get(name)
    if wert is None:
        return standard
    return wert.strip().lower() in ("1", "true", "ja", "yes", "on")


def _int(name: str, standard: int) -> int:
    try:
        return int(os.environ.get(name, standard))
    except ValueError:
        return standard


class Einstellungen:
    def __init__(self) -> None:
        self.basis = Path(os.environ.get("ED_BASIS", "/opt/einsatz-diktat"))
        self.daten = Path(os.environ.get("ED_DATEN", str(self.basis / "data")))
        self.db_pfad = Path(os.environ.get("ED_DB", str(self.daten / "einsatz.db")))
        self.audio_ordner = Path(os.environ.get("ED_AUDIO", str(self.daten / "audio")))
        self.modell_ordner = Path(os.environ.get("ED_MODELLE", str(self.basis / "models")))
        self.fachbegriffe = Path(os.environ.get("ED_FACHBEGRIFFE", str(self.daten / "fachbegriffe.txt")))

        # Sprachmodell
        self.modell = os.environ.get("ED_MODELL", "jimmymeister/whisper-large-v3-turbo-german-ct2")
        self.compute_type = os.environ.get("ED_COMPUTE_TYPE", "int8")
        self.cpu_threads = _int("ED_CPU_THREADS", 0) or (os.cpu_count() or 4)
        self.beam_size = _int("ED_BEAM_SIZE", 5)
        # hotwords | initial_prompt | aus
        self.prompt_modus = os.environ.get("ED_PROMPT_MODUS", "hotwords")
        self.leerlauf_entladen_s = _int("ED_ENTLADEN_NACH_S", 30 * 60)
        # Nur für Tests: keine echte Erkennung, liefert festen Text
        self.fake = _bool("ED_FAKE_TRANSKRIPTION", False)

        # Aufbewahrung
        self.audio_tage = _int("ED_AUDIO_TAGE", 7)

        # Sicherheit
        self.cookie_secure = _bool("ED_COOKIE_SECURE", True)
        self.sitzung_tage = _int("ED_SITZUNG_TAGE", 30)
        self.login_pro_minute = _int("ED_LOGIN_PRO_MINUTE", 5)
        self.anfragen_pro_minute = _int("ED_ANFRAGEN_PRO_MINUTE", 240)
        self.uploads_pro_minute = _int("ED_UPLOADS_PRO_MINUTE", 20)
        self.max_upload_mb = _int("ED_MAX_UPLOAD_MB", 25)
        self.hsts = _bool("ED_HSTS", True)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    def modell_pfad(self, modell: str | None = None) -> Path:
        m = modell or self.modell
        return self.modell_ordner / m.replace("/", "__")


einstellungen = Einstellungen()
