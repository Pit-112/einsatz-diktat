"""Anmeldung: Passwort-Hash (argon2), Sitzungs-Cookie, Begrenzung der Versuche."""
import hashlib
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from . import config, db

COOKIE_NAME = "ed_sitzung"
_ph = PasswordHasher()
# Ein gültiger Hash, damit auch unbekannte Benutzernamen gleich lange prüfen (kein Raten über die Antwortzeit)
_DUMMY_HASH = _ph.hash("dummy-" + secrets.token_hex(8))


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------- Benutzer ----------

def benutzer_anlegen(name: str, passwort: str) -> None:
    name = name.strip()
    if not name or len(name) > 64:
        raise ValueError("Ungültiger Benutzername")
    if len(passwort) < 10:
        raise ValueError("Passwort muss mindestens 10 Zeichen haben")
    with db.verbindung() as con:
        con.execute(
            "INSERT INTO benutzer(name, hash, erstellt) VALUES (?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET hash=excluded.hash",
            (name, _ph.hash(passwort), db.jetzt()),
        )
        # Passwortwechsel beendet alle Sitzungen dieses Benutzers
        con.execute("DELETE FROM sitzungen WHERE benutzer=?", (name,))


def benutzer_loeschen(name: str) -> bool:
    with db.verbindung() as con:
        return con.execute("DELETE FROM benutzer WHERE name=?", (name,)).rowcount > 0


def benutzer_liste() -> list[str]:
    with db.verbindung() as con:
        return [r["name"] for r in con.execute("SELECT name FROM benutzer ORDER BY name")]


def passwort_pruefen(name: str, passwort: str) -> bool:
    with db.verbindung() as con:
        r = con.execute("SELECT hash FROM benutzer WHERE name=?", (name,)).fetchone()
    gespeichert = r["hash"] if r else _DUMMY_HASH
    try:
        ok = _ph.verify(gespeichert, passwort)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        ok = False
    return bool(ok and r)


# ---------- Sitzungen ----------

def sitzung_anlegen(name: str) -> str:
    token = secrets.token_urlsafe(32)
    ablauf = datetime.now(timezone.utc) + timedelta(days=config.einstellungen.sitzung_tage)
    with db.verbindung() as con:
        con.execute("DELETE FROM sitzungen WHERE ablauf < ?", (db.jetzt(),))
        con.execute(
            "INSERT INTO sitzungen(token_hash, benutzer, ablauf, erstellt) VALUES (?,?,?,?)",
            (_token_hash(token), name, ablauf.isoformat(timespec="seconds"), db.jetzt()),
        )
    return token


def sitzung_pruefen(token: str | None) -> str | None:
    if not token:
        return None
    with db.verbindung() as con:
        r = con.execute(
            "SELECT benutzer FROM sitzungen WHERE token_hash=? AND ablauf > ?",
            (_token_hash(token), db.jetzt()),
        ).fetchone()
    return r["benutzer"] if r else None


def sitzung_beenden(token: str | None) -> None:
    if token:
        with db.verbindung() as con:
            con.execute("DELETE FROM sitzungen WHERE token_hash=?", (_token_hash(token),))


# ---------- Begrenzung ----------

class Begrenzer:
    """Gleitendes Fenster: höchstens `anzahl` Ereignisse je Schlüssel in `fenster_s` Sekunden."""

    def __init__(self, anzahl: int, fenster_s: float = 60.0) -> None:
        self.anzahl = anzahl
        self.fenster_s = fenster_s
        self._ereignisse: dict[str, deque] = defaultdict(deque)
        self._sperre = threading.Lock()

    def erlaubt(self, schluessel: str) -> bool:
        jetzt = time.monotonic()
        with self._sperre:
            q = self._ereignisse[schluessel]
            while q and jetzt - q[0] > self.fenster_s:
                q.popleft()
            if len(q) >= self.anzahl:
                return False
            q.append(jetzt)
            if len(self._ereignisse) > 10000:  # Speicher begrenzen
                for k in [k for k, v in self._ereignisse.items() if not v]:
                    del self._ereignisse[k]
            return True

    def zuruecksetzen(self) -> None:
        with self._sperre:
            self._ereignisse.clear()
