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

# Ohne leicht verwechselbare Zeichen (0/O, 1/l/I), damit man das Start-Passwort gut abtippen kann
_ZEICHEN = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
MIN_LAENGE = 10


def start_passwort_erzeugen() -> str:
    """12 Zeichen in drei Vierergruppen, z. B. 'k7Qm-x3Rt-9PaZ'."""
    teile = ["".join(secrets.choice(_ZEICHEN) for _ in range(4)) for _ in range(3)]
    return "-".join(teile)


def _name_pruefen(name: str) -> str:
    name = name.strip()
    if not name or len(name) > 64 or any(c in name for c in r"""/\<>"'""") or not name.isprintable():
        raise ValueError("Ungültiger Benutzername")
    return name


def benutzer_anlegen(name: str, passwort: str, admin: bool | None = None, start: bool = False) -> None:
    """Legt an oder setzt das Passwort neu. start=True: Start-Passwort, muss bei der ersten Anmeldung
    geändert werden und bleibt bis dahin für Admins sichtbar. admin=None lässt die Rolle unverändert."""
    name = _name_pruefen(name)
    if len(passwort) < MIN_LAENGE:
        raise ValueError(f"Passwort muss mindestens {MIN_LAENGE} Zeichen haben")
    with db.verbindung() as con:
        con.execute(
            "INSERT INTO benutzer(name, hash, erstellt, admin, muss_aendern, start_passwort) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET hash=excluded.hash, muss_aendern=excluded.muss_aendern, "
            "start_passwort=excluded.start_passwort"
            + (", admin=excluded.admin" if admin is not None else ""),
            (name, _ph.hash(passwort), db.jetzt(), int(bool(admin)), int(start), passwort if start else None),
        )
        # Passwortwechsel beendet alle Sitzungen dieses Benutzers
        con.execute("DELETE FROM sitzungen WHERE benutzer=?", (name,))


def passwort_aendern(name: str, alt: str, neu: str) -> None:
    """Eigenes Passwort ändern. Andere Sitzungen des Benutzers werden beendet."""
    if not passwort_pruefen(name, alt):
        raise PermissionError("Bisheriges Passwort ist falsch")
    if len(neu) < MIN_LAENGE:
        raise ValueError(f"Neues Passwort muss mindestens {MIN_LAENGE} Zeichen haben")
    if neu == alt:
        raise ValueError("Neues Passwort muss sich vom bisherigen unterscheiden")
    with db.verbindung() as con:
        con.execute("UPDATE benutzer SET hash=?, muss_aendern=0, start_passwort=NULL WHERE name=?",
                    (_ph.hash(neu), name))
        con.execute("DELETE FROM sitzungen WHERE benutzer=?", (name,))


def benutzer_info(name: str) -> dict | None:
    with db.verbindung() as con:
        r = con.execute("SELECT name, admin, muss_aendern FROM benutzer WHERE name=?", (name,)).fetchone()
    return {"name": r["name"], "admin": bool(r["admin"]), "muss_aendern": bool(r["muss_aendern"])} if r else None


def benutzer_details() -> list[dict]:
    with db.verbindung() as con:
        zeilen = con.execute(
            "SELECT b.name, b.admin, b.muss_aendern, b.start_passwort, b.erstellt, "
            "(SELECT MAX(s.erstellt) FROM sitzungen s WHERE s.benutzer=b.name) AS letzte_anmeldung "
            "FROM benutzer b ORDER BY b.name COLLATE NOCASE").fetchall()
    return [{"name": r["name"], "admin": bool(r["admin"]), "muss_aendern": bool(r["muss_aendern"]),
             "start_passwort": r["start_passwort"], "erstellt": r["erstellt"],
             "letzte_anmeldung": r["letzte_anmeldung"]} for r in zeilen]


def admin_setzen(name: str, admin: bool) -> bool:
    with db.verbindung() as con:
        return con.execute("UPDATE benutzer SET admin=? WHERE name=?", (int(admin), name)).rowcount > 0


def anzahl_admins() -> int:
    with db.verbindung() as con:
        return con.execute("SELECT COUNT(*) FROM benutzer WHERE admin=1").fetchone()[0]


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


# ---------- Schlüssel für Kurzbefehle (Apple Watch) ----------
# Ein Kurzbefehl kann sich nicht anmelden. Er schickt stattdessen einen eigenen Schlüssel mit,
# der nur Diktate ablegen darf und jederzeit einzeln widerrufen werden kann.

SCHLUESSEL_PRAEFIX = "ed_"


def schluessel_anlegen(benutzer: str, name: str) -> dict:
    name = (name or "").strip()[:60] or "Apple Watch"
    token = SCHLUESSEL_PRAEFIX + secrets.token_urlsafe(24)
    kennung = _token_hash(token)
    with db.verbindung() as con:
        con.execute("INSERT INTO schluessel(token_hash, benutzer, name, erstellt) VALUES (?,?,?,?)",
                    (kennung, benutzer, name, db.jetzt()))
    return {"id": kennung[:12], "name": name, "schluessel": token}


def schluessel_liste(benutzer: str) -> list[dict]:
    with db.verbindung() as con:
        zeilen = con.execute("SELECT token_hash, name, erstellt, zuletzt FROM schluessel WHERE benutzer=? "
                             "ORDER BY erstellt", (benutzer,)).fetchall()
    return [{"id": r["token_hash"][:12], "name": r["name"], "erstellt": r["erstellt"], "zuletzt": r["zuletzt"]}
            for r in zeilen]


def schluessel_loeschen(benutzer: str, kennung: str) -> bool:
    if len(kennung) != 12 or not all(c in "0123456789abcdef" for c in kennung):
        return False
    with db.verbindung() as con:
        return con.execute("DELETE FROM schluessel WHERE benutzer=? AND substr(token_hash,1,12)=?",
                           (benutzer, kennung)).rowcount > 0


def schluessel_alle_loeschen(benutzer: str) -> None:
    with db.verbindung() as con:
        con.execute("DELETE FROM schluessel WHERE benutzer=?", (benutzer,))


def schluessel_pruefen(token: str | None) -> str | None:
    """Gibt den Benutzer zurück, wenn der Schlüssel gilt und der Benutzer sein Start-Passwort geändert hat."""
    if not token or not token.startswith(SCHLUESSEL_PRAEFIX) or len(token) > 100:
        return None
    kennung = _token_hash(token)
    with db.verbindung() as con:
        r = con.execute("SELECT s.benutzer FROM schluessel s JOIN benutzer b ON b.name=s.benutzer "
                        "WHERE s.token_hash=? AND b.muss_aendern=0", (kennung,)).fetchone()
        if r:
            con.execute("UPDATE schluessel SET zuletzt=? WHERE token_hash=?", (db.jetzt(), kennung))
    return r["benutzer"] if r else None
