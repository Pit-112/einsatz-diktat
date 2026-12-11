"""SQLite-Speicher für Einsätze, Bausteine, Benutzer, Sitzungen und Kurzbefehl-Schlüssel."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS einsaetze (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    titel       TEXT NOT NULL,
    start       TEXT NOT NULL,
    abschnitt   TEXT NOT NULL DEFAULT 'Allgemein',
    erstellt    TEXT NOT NULL,
    geaendert   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bausteine (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    einsatz_id      INTEGER NOT NULL REFERENCES einsaetze(id) ON DELETE CASCADE,
    zeit            TEXT NOT NULL,
    abschnitt       TEXT NOT NULL,
    text            TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL CHECK (status IN ('hochgeladen','wartet','laeuft','fertig','fehler')),
    fehlertext      TEXT,
    audio_pfad      TEXT,
    dauer_s         REAL,
    verarbeitung_s  REAL,
    fertig_am       TEXT
);
CREATE INDEX IF NOT EXISTS idx_bausteine_einsatz ON bausteine(einsatz_id);
CREATE INDEX IF NOT EXISTS idx_bausteine_status ON bausteine(status);
CREATE TABLE IF NOT EXISTS benutzer (
    name        TEXT PRIMARY KEY,
    hash        TEXT NOT NULL,
    erstellt    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sitzungen (
    token_hash  TEXT PRIMARY KEY,
    benutzer    TEXT NOT NULL REFERENCES benutzer(name) ON DELETE CASCADE,
    ablauf      TEXT NOT NULL,
    erstellt    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schluessel (
    token_hash  TEXT PRIMARY KEY,
    benutzer    TEXT NOT NULL REFERENCES benutzer(name) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    erstellt    TEXT NOT NULL,
    zuletzt     TEXT
);
"""


def jetzt() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def verbinden() -> sqlite3.Connection:
    pfad = config.einstellungen.db_pfad
    pfad.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(pfad), timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("PRAGMA busy_timeout = 15000")
    return con


@contextmanager
def verbindung():
    con = verbinden()
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


# Spalten, die nach Version 1.0.0 dazugekommen sind (bestehende Datenbanken werden ergänzt)
NACHTRAEGE = {
    "benutzer": {
        "admin": "INTEGER NOT NULL DEFAULT 0",
        "muss_aendern": "INTEGER NOT NULL DEFAULT 0",
        # Nur solange der Benutzer sein Start-Passwort noch nicht geändert hat, damit der Admin es weitergeben kann
        "start_passwort": "TEXT",
        # Zuletzt geöffneter Einsatz/Übung: Ziel für Diktate von der Apple Watch (Kurzbefehl)
        "zuletzt_einsatz": "INTEGER",
    },
    "einsaetze": {
        "art": "TEXT NOT NULL DEFAULT 'einsatz'",  # einsatz | doku | uebung | aufgaben (genau einer, Sammelbehälter)
        "angaben": "TEXT",  # JSON, z. B. Teilnehmerzahlen und Haken der Alarmübung
        "quelle": "TEXT",   # 'watch' = per Kurzbefehl von der Apple Watch angelegt
    },
    "bausteine": {
        "quelle": "TEXT",   # 'watch' = per Kurzbefehl diktiert
        "erledigt": "INTEGER NOT NULL DEFAULT 0",  # nur im Bereich Aufgaben
        "erledigt_am": "TEXT",
    },
}


def einrichten() -> None:
    with verbindung() as con:
        con.executescript(SCHEMA)
        for tabelle, spalten in NACHTRAEGE.items():
            vorhanden = {r["name"] for r in con.execute(f"PRAGMA table_info({tabelle})")}
            for spalte, typ in spalten.items():
                if spalte not in vorhanden:
                    con.execute(f"ALTER TABLE {tabelle} ADD COLUMN {spalte} {typ}")


def zeile(r: sqlite3.Row | None) -> dict | None:
    return dict(r) if r is not None else None
