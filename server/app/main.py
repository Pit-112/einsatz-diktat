"""Einsatz-Diktat-Server: API, Anmeldung, Server-Sent Events und statisches Frontend."""
import asyncio
import json
import logging
import re
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, config, db, update
from .erkennung import Erkenner, Warteschlange, audio_dauer

log = logging.getLogger("einsatz-diktat")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

ABSCHNITTE = ["Allgemein", "Alarmierung", "Lage", "Maßnahmen", "Stoffe/Messungen", "Personen", "Schäden/Umwelt",
              "Übergabe", "Ansprechpartner"]
ARTEN = ("einsatz", "doku", "uebung")
TITEL = {"einsatz": "Einsatz ", "doku": "Doku ", "uebung": "Alarmübung "}
AUFGABEN = "aufgaben"  # ein einziger Sammelbehälter; jeder Baustein ist eine Aufgabe
ZIEL_STUNDEN = 12  # Kurzbefehl: so lange gilt der zuletzt geöffnete Einsatz noch als „laufend“
ERLAUBTE_TYPEN = {
    "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/aac": ".m4a",
    "audio/webm": ".webm",
    "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/wave": ".wav",
    "audio/mpeg": ".mp3",
}
STATIC = Path(__file__).resolve().parent.parent / "static"


# ---------- Ereignisse (Server-Sent Events) ----------

class Ereignisse:
    def __init__(self) -> None:
        self.hoerer: set[asyncio.Queue] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    def melden(self, ereignis: dict) -> None:
        """Darf aus jedem Thread aufgerufen werden."""
        if self.loop is None:
            return
        self.loop.call_soon_threadsafe(self._verteilen, ereignis)

    def _verteilen(self, ereignis: dict) -> None:
        for q in list(self.hoerer):
            if q.qsize() < 100:
                q.put_nowait(ereignis)


ereignisse = Ereignisse()
erkenner = Erkenner()
warteschlange = Warteschlange(erkenner, ereignisse.melden)
login_begrenzer = auth.Begrenzer(config.einstellungen.login_pro_minute)
anfrage_begrenzer = auth.Begrenzer(config.einstellungen.anfragen_pro_minute)
upload_begrenzer = auth.Begrenzer(config.einstellungen.uploads_pro_minute)


def begrenzer_neu() -> None:
    """Für Tests und nach Änderung der Einstellungen."""
    login_begrenzer.anzahl = config.einstellungen.login_pro_minute
    anfrage_begrenzer.anzahl = config.einstellungen.anfragen_pro_minute
    upload_begrenzer.anzahl = config.einstellungen.uploads_pro_minute
    for b in (login_begrenzer, anfrage_begrenzer, upload_begrenzer):
        b.zuruecksetzen()


# ---------- Aufräumen ----------

def audio_aufraeumen() -> int:
    e = config.einstellungen
    grenze_fertig = (datetime.now(timezone.utc) - timedelta(days=e.audio_tage)).isoformat(timespec="seconds")
    grenze_fehler = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")
    geloescht = 0
    with db.verbindung() as con:
        zeilen = con.execute(
            "SELECT id, audio_pfad FROM bausteine WHERE audio_pfad IS NOT NULL AND "
            "((status='fertig' AND fertig_am < ?) OR (status='fehler' AND zeit < ?))",
            (grenze_fertig, grenze_fehler),
        ).fetchall()
        for r in zeilen:
            Path(r["audio_pfad"]).unlink(missing_ok=True)
            con.execute("UPDATE bausteine SET audio_pfad=NULL WHERE id=?", (r["id"],))
            geloescht += 1
    if geloescht:
        log.info("%d alte Aufnahmen gelöscht", geloescht)
    return geloescht


async def _aufraeum_schleife() -> None:
    while True:
        try:
            await asyncio.to_thread(audio_aufraeumen)
        except Exception:  # noqa: BLE001
            log.exception("Aufräumen fehlgeschlagen")
        await asyncio.sleep(3600)


@asynccontextmanager
async def lebenszyklus(app: FastAPI):
    db.einrichten()
    config.einstellungen.audio_ordner.mkdir(parents=True, exist_ok=True)
    ereignisse.loop = asyncio.get_running_loop()
    warteschlange.starten()
    aufraeumen = asyncio.create_task(_aufraeum_schleife())
    yield
    aufraeumen.cancel()
    warteschlange.stoppen()


app = FastAPI(title="Einsatz-Diktat", version=config.VERSION, lifespan=lebenszyklus,
              docs_url=None, redoc_url=None, openapi_url=None)


# ---------- Middleware: Sicherheits-Header, Begrenzung, Upload-Größe ----------

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "media-src 'self' blob:; connect-src 'self'; manifest-src 'self'; worker-src 'self'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'")


@app.middleware("http")
async def sicherheit(request: Request, call_next):
    e = config.einstellungen
    ip = request.client.host if request.client else "?"
    pfad = request.url.path
    if pfad.startswith("/api/"):
        if not anfrage_begrenzer.erlaubt(ip):
            return JSONResponse({"detail": "Zu viele Anfragen – bitte kurz warten"}, status_code=429,
                                headers={"Retry-After": "30"})
        laenge = request.headers.get("content-length")
        if laenge and laenge.isdigit() and int(laenge) > e.max_upload_bytes + 64 * 1024:
            return JSONResponse({"detail": f"Datei zu groß (max. {e.max_upload_mb} MB)"}, status_code=413)
    antwort: Response = await call_next(request)
    h = antwort.headers
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "no-referrer"
    h["X-Frame-Options"] = "DENY"
    h["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
    h["Content-Security-Policy"] = CSP
    if e.hsts:
        h["Strict-Transport-Security"] = "max-age=31536000"
    if pfad.startswith("/api/"):
        h["Cache-Control"] = "no-store"
    elif pfad in ("/", "/index.html", "/sw.js", "/app.js", "/manifest.json", "/anleitung.html", "/anleitung.js"):
        h["Cache-Control"] = "no-cache"
    return antwort


# ---------- Anmeldung ----------

def sitzung(request: Request) -> dict:
    """Angemeldet, auch wenn das Start-Passwort noch geändert werden muss."""
    name = auth.sitzung_pruefen(request.cookies.get(auth.COOKIE_NAME))
    info = auth.benutzer_info(name) if name else None
    if not info:
        raise HTTPException(status_code=401, detail="Nicht angemeldet")
    return info


def angemeldet(info: dict = Depends(sitzung)) -> str:
    """Angemeldet und Start-Passwort bereits geändert."""
    if info["muss_aendern"]:
        raise HTTPException(status_code=403, detail="Bitte zuerst das Start-Passwort ändern")
    return info["name"]


def admin(info: dict = Depends(sitzung)) -> str:
    if info["muss_aendern"]:
        raise HTTPException(status_code=403, detail="Bitte zuerst das Start-Passwort ändern")
    if not info["admin"]:
        raise HTTPException(status_code=403, detail="Nur für Administratoren")
    return info["name"]


class Anmeldung(BaseModel):
    name: str = Field(max_length=64)
    passwort: str = Field(max_length=256)


@app.post("/api/anmelden")
def anmelden(daten: Anmeldung, request: Request, response: Response):
    ip = request.client.host if request.client else "?"
    if not login_begrenzer.erlaubt(ip):
        log.warning("LOGIN GESPERRT ip=%s", ip)
        raise HTTPException(status_code=429, detail="Zu viele Anmeldeversuche – bitte eine Minute warten")
    if not auth.passwort_pruefen(daten.name.strip(), daten.passwort):
        log.warning("LOGIN FEHLGESCHLAGEN ip=%s name=%r", ip, daten.name[:64])
        raise HTTPException(status_code=401, detail="Benutzer oder Passwort falsch")
    token = auth.sitzung_anlegen(daten.name.strip())
    response.set_cookie(
        auth.COOKIE_NAME, token, max_age=config.einstellungen.sitzung_tage * 86400,
        httponly=True, secure=config.einstellungen.cookie_secure, samesite="strict", path="/",
    )
    log.info("Login ok ip=%s name=%s", ip, daten.name.strip())
    return auth.benutzer_info(daten.name.strip())


@app.post("/api/abmelden")
def abmelden(request: Request, response: Response):
    auth.sitzung_beenden(request.cookies.get(auth.COOKIE_NAME))
    response.delete_cookie(auth.COOKIE_NAME, path="/", secure=config.einstellungen.cookie_secure,
                           httponly=True, samesite="strict")
    return {"ok": True}


@app.get("/api/ich")
def ich(info: dict = Depends(sitzung)):
    return info


class PasswortWechsel(BaseModel):
    alt: str = Field(max_length=256)
    neu: str = Field(max_length=256)


@app.post("/api/passwort")
def passwort_aendern(daten: PasswortWechsel, request: Request, response: Response, info: dict = Depends(sitzung)):
    ip = request.client.host if request.client else "?"
    # Formfehler zählen nicht als Versuch, nur die Prüfung des bisherigen Passworts
    if len(daten.neu) < auth.MIN_LAENGE:
        raise HTTPException(status_code=422, detail=f"Neues Passwort muss mindestens {auth.MIN_LAENGE} Zeichen haben")
    if daten.neu == daten.alt:
        raise HTTPException(status_code=422, detail="Neues Passwort muss sich vom bisherigen unterscheiden")
    if not login_begrenzer.erlaubt(ip):
        raise HTTPException(status_code=429, detail="Zu viele Versuche – bitte eine Minute warten")
    try:
        auth.passwort_aendern(info["name"], daten.alt, daten.neu)
    except PermissionError as ex:
        log.warning("PASSWORTWECHSEL FEHLGESCHLAGEN ip=%s name=%s", ip, info["name"])
        raise HTTPException(status_code=403, detail=str(ex)) from ex
    except ValueError as ex:
        raise HTTPException(status_code=422, detail=str(ex)) from ex
    # Alle Sitzungen wurden beendet; diese Sitzung neu anlegen, damit man angemeldet bleibt
    token = auth.sitzung_anlegen(info["name"])
    response.set_cookie(
        auth.COOKIE_NAME, token, max_age=config.einstellungen.sitzung_tage * 86400,
        httponly=True, secure=config.einstellungen.cookie_secure, samesite="strict", path="/",
    )
    log.info("Passwort geändert ip=%s name=%s", ip, info["name"])
    return auth.benutzer_info(info["name"])


# ---------- Benutzerverwaltung (nur Admins) ----------

class BenutzerNeu(BaseModel):
    name: str = Field(max_length=64)
    admin: bool = False


class BenutzerAenderung(BaseModel):
    admin: bool | None = None


@app.get("/api/admin/benutzer")
def admin_benutzer_liste(_: str = Depends(admin)):
    return auth.benutzer_details()


@app.post("/api/admin/benutzer", status_code=201)
def admin_benutzer_anlegen(daten: BenutzerNeu, wer: str = Depends(admin)):
    name = daten.name.strip()
    if name.lower() in (n.lower() for n in auth.benutzer_liste()):
        raise HTTPException(status_code=409, detail=f"Benutzer {name} gibt es schon")
    start = auth.start_passwort_erzeugen()
    try:
        auth.benutzer_anlegen(name, start, admin=daten.admin, start=True)
    except ValueError as ex:
        raise HTTPException(status_code=422, detail=str(ex)) from ex
    log.info("Benutzer angelegt name=%s admin=%s von=%s", name, daten.admin, wer)
    return {"name": name, "admin": daten.admin, "start_passwort": start}


@app.post("/api/admin/benutzer/{name}/zuruecksetzen")
def admin_passwort_zuruecksetzen(name: str, wer: str = Depends(admin)):
    if name not in auth.benutzer_liste():
        raise HTTPException(status_code=404, detail="Benutzer nicht gefunden")
    if name == wer:
        raise HTTPException(status_code=409, detail="Eigenes Passwort bitte über „Passwort ändern“")
    start = auth.start_passwort_erzeugen()
    auth.benutzer_anlegen(name, start, start=True)
    auth.schluessel_alle_loeschen(name)
    log.info("Start-Passwort neu name=%s von=%s", name, wer)
    return {"name": name, "start_passwort": start}


@app.patch("/api/admin/benutzer/{name}")
def admin_benutzer_aendern(name: str, daten: BenutzerAenderung, wer: str = Depends(admin)):
    if name not in auth.benutzer_liste():
        raise HTTPException(status_code=404, detail="Benutzer nicht gefunden")
    if daten.admin is not None:
        if not daten.admin and name == wer:
            raise HTTPException(status_code=409, detail="Du kannst dir die Admin-Rechte nicht selbst entziehen")
        auth.admin_setzen(name, daten.admin)
        log.info("Admin-Recht name=%s admin=%s von=%s", name, daten.admin, wer)
    return next(b for b in auth.benutzer_details() if b["name"] == name)


@app.delete("/api/admin/benutzer/{name}", status_code=204)
def admin_benutzer_loeschen(name: str, wer: str = Depends(admin)):
    if name == wer:
        raise HTTPException(status_code=409, detail="Du kannst dich nicht selbst löschen")
    if not auth.benutzer_loeschen(name):
        raise HTTPException(status_code=404, detail="Benutzer nicht gefunden")
    log.info("Benutzer gelöscht name=%s von=%s", name, wer)
    return Response(status_code=204)


# ---------- Hilfsfunktionen ----------

def _zeit(wert: str | None) -> str:
    if not wert:
        return db.jetzt()
    try:
        d = datetime.fromisoformat(wert.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=422, detail="Ungültige Zeitangabe")
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat(timespec="seconds")


def _abschnitt(wert: str | None) -> str:
    return wert if wert in ABSCHNITTE else "Allgemein"


def _baustein_aus(r) -> dict:
    d = dict(r)
    d["audio_vorhanden"] = bool(d.pop("audio_pfad", None))
    return d


def _einsatz_aus(r) -> dict:
    d = dict(r)
    try:
        d["angaben"] = json.loads(d.get("angaben") or "{}")
    except ValueError:
        d["angaben"] = {}
    return d


def _einsatz_holen(con, eid: int) -> dict:
    r = con.execute("SELECT * FROM einsaetze WHERE id=?", (eid,)).fetchone()
    if r is None:
        raise HTTPException(status_code=404, detail="Einsatz nicht gefunden")
    return _einsatz_aus(r)


def _baustein_holen(con, bid: int):
    r = con.execute("SELECT * FROM bausteine WHERE id=?", (bid,)).fetchone()
    if r is None:
        raise HTTPException(status_code=404, detail="Baustein nicht gefunden")
    return r


def _beruehrt(con, eid: int) -> None:
    con.execute("UPDATE einsaetze SET geaendert=? WHERE id=?", (db.jetzt(), eid))


# ---------- Einsätze ----------

class EinsatzNeu(BaseModel):
    titel: str | None = Field(default=None, max_length=200)
    start: str | None = None
    abschnitt: str | None = None
    art: str = "einsatz"  # "einsatz" (Einsatzbericht), "doku" (Doku-Bereich) oder "uebung" (Alarmübung)


class UebungAngaben(BaseModel):
    """Feste Angaben einer Alarmübung (zusätzlich zu den Diktaten)."""
    teilnehmer_intern: int | None = Field(default=None, ge=0, le=9999)
    teilnehmer_kontraktoren: int | None = Field(default=None, ge=0, le=9999)
    sammelplatz_vollstaendig: bool = False
    werkschutz_vor_ort: bool = False
    strassen_abgesperrt: bool = False


class EinsatzAenderung(BaseModel):
    titel: str | None = Field(default=None, max_length=200)
    abschnitt: str | None = None
    angaben: UebungAngaben | None = None


@app.get("/api/einsaetze")
def einsaetze_liste(art: str = "einsatz", _: str = Depends(angemeldet)):
    """Übersicht, neueste Aktivität zuerst.

    `aktiv` ist der spätere Zeitpunkt von Beginn und jüngstem Eintrag: Kommt in
    einem alten Einsatz ein Eintrag dazu, rutscht er wieder nach oben.
    art=alle liefert Einsätze, Alarmübungen und Dokus gemischt (ohne Aufgaben).
    """
    if art == "alle":
        arten = ARTEN
    elif art in ARTEN:
        arten = (art,)
    else:
        raise HTTPException(status_code=422, detail="Unbekannte Art")
    platz = ",".join("?" * len(arten))
    with db.verbindung() as con:
        zeilen = con.execute(
            f"""SELECT * FROM (
                 SELECT e.*,
                   (SELECT COUNT(*) FROM bausteine b WHERE b.einsatz_id=e.id) AS anzahl,
                   (SELECT b.text FROM bausteine b WHERE b.einsatz_id=e.id AND b.status='fertig' AND b.text<>''
                      ORDER BY b.zeit DESC, b.id DESC LIMIT 1) AS letzter_text,
                   MAX(e.start, COALESCE((SELECT MAX(b.zeit) FROM bausteine b WHERE b.einsatz_id=e.id), e.start)) AS aktiv
                 FROM einsaetze e WHERE e.art IN ({platz}))
               ORDER BY aktiv DESC, id DESC""", arten
        ).fetchall()
    return [_einsatz_aus(z) for z in zeilen]


@app.post("/api/einsaetze", status_code=201)
def einsatz_anlegen(daten: EinsatzNeu, _: str = Depends(angemeldet)):
    if daten.art not in ARTEN:
        raise HTTPException(status_code=422, detail="Unbekannte Art")
    start = _zeit(daten.start)
    titel = (daten.titel or "").strip()
    if not titel:
        lokal = datetime.fromisoformat(start).astimezone()
        titel = TITEL[daten.art] + lokal.strftime("%d.%m.%Y %H:%M")
    with db.verbindung() as con:
        cur = con.execute(
            "INSERT INTO einsaetze(titel, start, abschnitt, erstellt, geaendert, art) VALUES (?,?,?,?,?,?)",
            (titel, start, _abschnitt(daten.abschnitt), db.jetzt(), db.jetzt(), daten.art),
        )
        e = _einsatz_holen(con, cur.lastrowid)
    e["bausteine"] = []
    ereignisse.melden({"typ": "einsatz", "einsatz_id": e["id"]})
    return e


@app.get("/api/einsaetze/{eid}")
def einsatz_lesen(eid: int, wer: str = Depends(angemeldet)):
    with db.verbindung() as con:
        e = _einsatz_holen(con, eid)
        if e["art"] in ("einsatz", "uebung"):  # Ziel für Diktate von der Apple Watch
            con.execute("UPDATE benutzer SET zuletzt_einsatz=? WHERE name=?", (eid, wer))
        e["bausteine"] = [_baustein_aus(r) for r in con.execute(
            "SELECT * FROM bausteine WHERE einsatz_id=? ORDER BY zeit, id", (eid,))]
    return e


@app.patch("/api/einsaetze/{eid}")
def einsatz_aendern(eid: int, daten: EinsatzAenderung, _: str = Depends(angemeldet)):
    with db.verbindung() as con:
        _einsatz_holen(con, eid)
        if daten.titel is not None:
            t = daten.titel.strip()
            if not t:
                raise HTTPException(status_code=422, detail="Titel darf nicht leer sein")
            con.execute("UPDATE einsaetze SET titel=? WHERE id=?", (t, eid))
        if daten.abschnitt is not None:
            con.execute("UPDATE einsaetze SET abschnitt=? WHERE id=?", (_abschnitt(daten.abschnitt), eid))
        if daten.angaben is not None:
            con.execute("UPDATE einsaetze SET angaben=? WHERE id=?",
                        (json.dumps(daten.angaben.model_dump(), ensure_ascii=False), eid))
        _beruehrt(con, eid)
        e = _einsatz_holen(con, eid)
    ereignisse.melden({"typ": "einsatz", "einsatz_id": eid})
    return e


@app.delete("/api/einsaetze/{eid}")
def einsatz_loeschen(eid: int, _: str = Depends(angemeldet)):
    with db.verbindung() as con:
        if _einsatz_holen(con, eid)["art"] == AUFGABEN:
            raise HTTPException(status_code=409, detail="Der Bereich Aufgaben kann nicht gelöscht werden")
        for r in con.execute("SELECT audio_pfad FROM bausteine WHERE einsatz_id=? AND audio_pfad IS NOT NULL", (eid,)):
            Path(r["audio_pfad"]).unlink(missing_ok=True)
        con.execute("DELETE FROM einsaetze WHERE id=?", (eid,))
    ereignisse.melden({"typ": "einsatz_geloescht", "einsatz_id": eid})
    return {"ok": True}


# ---------- Bausteine ----------

@app.post("/api/einsaetze/{eid}/bausteine", status_code=201)
async def baustein_audio(
    eid: int,
    request: Request,
    audio: UploadFile = File(...),
    abschnitt: str = Form("Allgemein"),
    zeit: str | None = Form(None),
    _: str = Depends(angemeldet),
):
    e = config.einstellungen
    ip = request.client.host if request.client else "?"
    if not upload_begrenzer.erlaubt(ip):
        raise HTTPException(status_code=429, detail="Zu viele Uploads – bitte kurz warten")
    typ = (audio.content_type or "").split(";")[0].strip().lower()
    if typ not in ERLAUBTE_TYPEN:
        raise HTTPException(status_code=415, detail=f"Audioformat nicht erlaubt: {typ or 'unbekannt'}")
    zeit_iso = _zeit(zeit)
    with db.verbindung() as con:
        _einsatz_holen(con, eid)

    e.audio_ordner.mkdir(parents=True, exist_ok=True)
    ziel = e.audio_ordner / f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(6)}{ERLAUBTE_TYPEN[typ]}"
    groesse = 0
    try:
        with ziel.open("wb") as f:
            while True:
                stueck = await audio.read(1024 * 1024)
                if not stueck:
                    break
                groesse += len(stueck)
                if groesse > e.max_upload_bytes:
                    raise HTTPException(status_code=413, detail=f"Datei zu groß (max. {e.max_upload_mb} MB)")
                f.write(stueck)
        if groesse == 0:
            raise HTTPException(status_code=422, detail="Leere Aufnahme")
    except HTTPException:
        ziel.unlink(missing_ok=True)
        raise

    dauer = await asyncio.to_thread(audio_dauer, ziel)
    with db.verbindung() as con:
        cur = con.execute(
            "INSERT INTO bausteine(einsatz_id, zeit, abschnitt, text, status, audio_pfad, dauer_s) "
            "VALUES (?,?,?,?, 'wartet', ?, ?)",
            (eid, zeit_iso, _abschnitt(abschnitt), "", str(ziel), round(dauer, 1) if dauer else None),
        )
        bid = cur.lastrowid
        _beruehrt(con, eid)
        b = _baustein_aus(_baustein_holen(con, bid))
    warteschlange.einreihen(bid)
    ereignisse.melden({"typ": "baustein", "id": bid, "einsatz_id": eid})
    return b


class TextBaustein(BaseModel):
    einsatz_id: int
    text: str = Field(min_length=1, max_length=20000)
    abschnitt: str | None = None
    zeit: str | None = None


class BausteinAenderung(BaseModel):
    text: str | None = Field(default=None, max_length=20000)
    abschnitt: str | None = None
    erledigt: bool | None = None  # Aufgaben abhaken


@app.post("/api/bausteine", status_code=201)
def baustein_text(daten: TextBaustein, _: str = Depends(angemeldet)):
    with db.verbindung() as con:
        _einsatz_holen(con, daten.einsatz_id)
        cur = con.execute(
            "INSERT INTO bausteine(einsatz_id, zeit, abschnitt, text, status, fertig_am) VALUES (?,?,?,?, 'fertig', ?)",
            (daten.einsatz_id, _zeit(daten.zeit), _abschnitt(daten.abschnitt), daten.text.strip(), db.jetzt()),
        )
        _beruehrt(con, daten.einsatz_id)
        b = _baustein_aus(_baustein_holen(con, cur.lastrowid))
    ereignisse.melden({"typ": "baustein", "id": b["id"], "einsatz_id": daten.einsatz_id})
    return b


@app.patch("/api/bausteine/{bid}")
def baustein_aendern(bid: int, daten: BausteinAenderung, _: str = Depends(angemeldet)):
    with db.verbindung() as con:
        r = _baustein_holen(con, bid)
        if daten.text is not None:
            if r["status"] in ("wartet", "laeuft", "hochgeladen"):
                raise HTTPException(status_code=409, detail="Baustein wird gerade umgewandelt")
            t = daten.text.strip()
            if not t:
                raise HTTPException(status_code=422, detail="Text darf nicht leer sein – Baustein stattdessen löschen")
            con.execute("UPDATE bausteine SET text=?, status='fertig', fehlertext=NULL, "
                        "fertig_am=COALESCE(fertig_am, ?) WHERE id=?", (t, db.jetzt(), bid))
        if daten.abschnitt is not None:
            con.execute("UPDATE bausteine SET abschnitt=? WHERE id=?", (_abschnitt(daten.abschnitt), bid))
        if daten.erledigt is not None:
            con.execute("UPDATE bausteine SET erledigt=?, erledigt_am=? WHERE id=?",
                        (int(daten.erledigt), db.jetzt() if daten.erledigt else None, bid))
        _beruehrt(con, r["einsatz_id"])
        b = _baustein_aus(_baustein_holen(con, bid))
    ereignisse.melden({"typ": "baustein", "id": bid, "einsatz_id": b["einsatz_id"]})
    return b


@app.delete("/api/bausteine/{bid}")
def baustein_loeschen(bid: int, _: str = Depends(angemeldet)):
    with db.verbindung() as con:
        r = _baustein_holen(con, bid)
        if r["audio_pfad"]:
            Path(r["audio_pfad"]).unlink(missing_ok=True)
        con.execute("DELETE FROM bausteine WHERE id=?", (bid,))
        _beruehrt(con, r["einsatz_id"])
    ereignisse.melden({"typ": "baustein_geloescht", "id": bid, "einsatz_id": r["einsatz_id"]})
    return {"ok": True}


@app.post("/api/bausteine/{bid}/neu-umwandeln")
def baustein_neu(bid: int, _: str = Depends(angemeldet)):
    with db.verbindung() as con:
        r = _baustein_holen(con, bid)
        if r["status"] in ("wartet", "laeuft", "hochgeladen"):
            raise HTTPException(status_code=409, detail="Baustein ist schon in der Warteschlange")
        if not r["audio_pfad"] or not Path(r["audio_pfad"]).exists():
            raise HTTPException(status_code=410, detail="Aufnahme nicht mehr vorhanden – bitte neu diktieren")
        con.execute("UPDATE bausteine SET status='wartet', fehlertext=NULL WHERE id=?", (bid,))
        b = _baustein_aus(_baustein_holen(con, bid))
    warteschlange.einreihen(bid)
    ereignisse.melden({"typ": "baustein", "id": bid, "einsatz_id": b["einsatz_id"]})
    return b


# ---------- Kurzbefehl / Apple Watch ----------

def abschnitt_erkennen(text: str) -> tuple[str | None, str]:
    """„Lage: Rauch im 2. OG“ → ("Lage", "Rauch im 2. OG"). Gleiche Regel wie in der App."""
    t = text.strip()
    klein = t.lower()
    if klein.startswith("abschnitt "):
        klein = klein[len("abschnitt "):]
    for a in ABSCHNITTE:
        k = a.lower()
        for v in (k, k.split("/")[0]):
            if klein.startswith(v):
                rest = klein[len(v):]
                if rest == "" or rest[0] in " :,.-":
                    return a, t[len(t) - len(rest):].lstrip(" :,.-")
    return None, t


class SchluesselNeu(BaseModel):
    name: str = Field(default="Apple Watch", max_length=60)


@app.get("/api/schluessel")
def schluessel_liste(wer: str = Depends(angemeldet)):
    return auth.schluessel_liste(wer)


@app.post("/api/schluessel", status_code=201)
def schluessel_anlegen(daten: SchluesselNeu, wer: str = Depends(angemeldet)):
    if len(auth.schluessel_liste(wer)) >= 10:
        raise HTTPException(status_code=409, detail="Höchstens 10 Schlüssel – bitte alte widerrufen")
    s = auth.schluessel_anlegen(wer, daten.name)
    log.info("Kurzbefehl-Schlüssel angelegt name=%s von=%s", s["name"], wer)
    return s


@app.delete("/api/schluessel/{kennung}", status_code=204)
def schluessel_widerrufen(kennung: str, wer: str = Depends(angemeldet)):
    if not auth.schluessel_loeschen(wer, kennung):
        raise HTTPException(status_code=404, detail="Schlüssel nicht gefunden")
    log.info("Kurzbefehl-Schlüssel widerrufen von=%s", wer)
    return Response(status_code=204)


# Stichwort am Anfang des Watch-Diktats → neuer Eintrag im passenden Bereich
STICHWOERTER = [
    ("aufgaben", r"aufgaben?"),
    ("uebung", r"(?:alarm[\s-]*|neue\s+)übung"),
    ("doku", r"doku(?:mentation)?|neue\s+doku"),
    ("einsatz", r"neuer\s+einsatz"),
]


SCHLUESSEL_IM_TEXT = re.compile(r"(?:^|\s)(?:bearer\s+)?ed_[A-Za-z0-9_-]{20,}", re.IGNORECASE)


def stichwort_erkennen(text: str) -> tuple[str | None, str]:
    """„Alarmübung Räumung Halle 3“ → ("uebung", "Räumung Halle 3")."""
    for art, muster in STICHWOERTER:
        m = re.match(rf"\s*(?:{muster})(?=$|[\s:,.;!\-])[\s:,.;!\-]*", text, re.IGNORECASE)
        if m:
            return art, text[m.end():].strip()
    return None, text.strip()


def _aufgaben_behaelter(con) -> dict:
    r = con.execute("SELECT * FROM einsaetze WHERE art=? ORDER BY id LIMIT 1", (AUFGABEN,)).fetchone()
    if r is None:
        jetzt = db.jetzt()
        cur = con.execute("INSERT INTO einsaetze(titel, start, abschnitt, erstellt, geaendert, art) "
                          "VALUES ('Aufgaben', ?, 'Allgemein', ?, ?, ?)", (jetzt, jetzt, jetzt, AUFGABEN))
        r = con.execute("SELECT * FROM einsaetze WHERE id=?", (cur.lastrowid,)).fetchone()
    return _einsatz_aus(r)


def _offene_aufgaben(con, eid: int) -> int:
    return con.execute("SELECT COUNT(*) FROM bausteine WHERE einsatz_id=? AND erledigt=0", (eid,)).fetchone()[0]


@app.get("/api/aufgaben")
def aufgaben_lesen(_: str = Depends(angemeldet)):
    with db.verbindung() as con:
        e = _aufgaben_behaelter(con)
        e["offen"] = _offene_aufgaben(con, e["id"])
        e["bausteine"] = [_baustein_aus(r) for r in con.execute(
            "SELECT * FROM bausteine WHERE einsatz_id=? ORDER BY zeit, id", (e["id"],))]
    return e


class KurzbefehlDiktat(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    abschnitt: str | None = None
    neu: bool = False  # True: immer einen neuen Einsatz anlegen


@app.post("/api/kurzbefehl", status_code=201)
def kurzbefehl(daten: KurzbefehlDiktat, request: Request):
    """Diktat von der Apple Watch (Kurzbefehl „Text diktieren“ → POST mit Schlüssel).

    Stichwort am Anfang: „Aufgabe …“ → neue Aufgabe; „Alarmübung …“ → neue Alarmübung;
    „Dokumentation …“ → neue Doku; „Neuer Einsatz …“ → neuer Einsatz. Der Rest wird der erste Baustein.
    Ohne Stichwort: zuletzt in der App geöffneter Einsatz bzw. Alarmübung (wenn in den letzten
    12 Stunden geändert), sonst ein neuer Einsatz. Alles wird als „Apple Watch“ gekennzeichnet."""
    ip = request.client.host if request.client else "?"
    kopf = request.headers.get("authorization", "")
    token = kopf[7:].strip() if kopf.lower().startswith("bearer ") else request.headers.get("x-schluessel")
    wer = auth.schluessel_pruefen(token)
    if not wer:
        if not login_begrenzer.erlaubt(ip):
            raise HTTPException(status_code=429, detail="Zu viele Versuche – bitte eine Minute warten")
        log.warning("KURZBEFEHL ABGELEHNT ip=%s", ip)
        raise HTTPException(status_code=401, detail="Schlüssel ungültig oder widerrufen")

    # Häufiger Einrichtungsfehler: im JSON-Feld „text“ steht der Schlüssel statt der Variable „Diktierter Text“
    if SCHLUESSEL_IM_TEXT.search(daten.text):
        log.warning("KURZBEFEHL: Schlüssel statt Text gesendet von=%s", wer)
        hinweis = ("Falsch eingerichtet: Im Feld „text“ steht der Schlüssel. Im Kurzbefehl unter „Haupttext anfordern“ "
                   "rechts die Variable „Diktierter Text“ wählen. Nichts gespeichert.")
        return JSONResponse({"ok": False, "detail": hinweis, "meldung": hinweis}, status_code=422)
    art, text = stichwort_erkennen(daten.text)
    if art is None and daten.neu:
        art = "einsatz"
    jetzt = db.jetzt()

    def baustein(con, eid: int, abschnitt: str, inhalt: str) -> int:
        cur = con.execute(
            "INSERT INTO bausteine(einsatz_id, zeit, abschnitt, text, status, fertig_am, quelle) "
            "VALUES (?,?,?,?, 'fertig', ?, 'watch')", (eid, jetzt, abschnitt, inhalt, jetzt))
        _beruehrt(con, eid)
        return cur.lastrowid

    with db.verbindung() as con:
        if art == AUFGABEN:
            if not text:
                raise HTTPException(status_code=422, detail="Nach „Aufgabe“ fehlt der Text")
            ziel = _aufgaben_behaelter(con)
            bid = baustein(con, ziel["id"], "Allgemein", text)
            offen = _offene_aufgaben(con, ziel["id"])
            ergebnis = {"art": AUFGABEN, "abschnitt": "Allgemein", "neu_angelegt": False,
                        "meldung": f"Aufgabe gespeichert ({offen} offen)"}
        else:
            abschnitt = daten.abschnitt if daten.abschnitt in ABSCHNITTE else None
            if abschnitt is None and art != "doku":
                erkannt, rest = abschnitt_erkennen(text)
                if erkannt and rest:
                    abschnitt, text = erkannt, rest
            ziel = None
            if art is None:
                grenze = (datetime.now(timezone.utc) - timedelta(hours=ZIEL_STUNDEN)).isoformat(timespec="seconds")
                r = con.execute(
                    "SELECT e.* FROM einsaetze e JOIN benutzer b ON b.zuletzt_einsatz=e.id "
                    "WHERE b.name=? AND e.art IN ('einsatz','uebung') AND e.geaendert>=?", (wer, grenze)).fetchone()
                ziel = _einsatz_aus(r) if r else None
            neu_angelegt = ziel is None
            if ziel is None:
                art = art or "einsatz"
                titel = TITEL[art] + datetime.now().astimezone().strftime("%d.%m.%Y %H:%M")
                cur = con.execute(
                    "INSERT INTO einsaetze(titel, start, abschnitt, erstellt, geaendert, art, quelle) "
                    "VALUES (?,?,?,?,?,?, 'watch')", (titel, jetzt, abschnitt or "Allgemein", jetzt, jetzt, art))
                if art in ("einsatz", "uebung"):
                    con.execute("UPDATE benutzer SET zuletzt_einsatz=? WHERE name=?", (cur.lastrowid, wer))
                ziel = _einsatz_holen(con, cur.lastrowid)
            abschnitt = abschnitt or ziel["abschnitt"] or "Allgemein"
            bid = baustein(con, ziel["id"], abschnitt, text) if text else None
            name = {"uebung": "Alarmübung", "doku": "Doku"}.get(ziel["art"], "Einsatz")
            if neu_angelegt:
                meldung = f"Neue {name} angelegt: {ziel['titel']}" if ziel["art"] != "einsatz" \
                    else f"Neuer Einsatz angelegt: {ziel['titel']}"
            else:
                meldung = f"Gespeichert in {ziel['titel']} · {abschnitt}"
            ergebnis = {"art": ziel["art"], "abschnitt": abschnitt, "neu_angelegt": neu_angelegt, "meldung": meldung}
    if bid:
        ereignisse.melden({"typ": "baustein", "id": bid, "einsatz_id": ziel["id"]})
    else:
        ereignisse.melden({"typ": "einsatz", "einsatz_id": ziel["id"]})
    log.info("Kurzbefehl-Diktat art=%s einsatz=%s von=%s", ergebnis["art"], ziel["id"], wer)
    return {"ok": True, "einsatz_id": ziel["id"], "einsatz": ziel["titel"], **ergebnis}


# ---------- Status und Ereignisse ----------

# ---------- Update (nur Admins) ----------

@app.get("/api/admin/update")
async def update_pruefen(_: str = Depends(admin)):
    return await asyncio.to_thread(update.pruefen)


@app.post("/api/admin/update", status_code=202)
def update_starten(wer: str = Depends(admin)):
    if update.zustand()["zustand"] in ("wartet", "laeuft"):
        raise HTTPException(status_code=409, detail="Ein Update läuft bereits")
    update.auftrag_ablegen(wer)
    log.info("Update angefordert von=%s", wer)
    return update.zustand()


@app.get("/api/admin/update/zustand")
def update_zustand(_: str = Depends(admin)):
    return {**update.zustand(), "version": config.VERSION, "commit": update.lokal()["commit"]}


@app.get("/api/status")
def status(_: str = Depends(angemeldet)):
    e = config.einstellungen
    return {
        "version": config.VERSION,
        "modell": erkenner.modell_name,
        "modell_geladen": erkenner.geladen,
        "warteschlange": warteschlange.laenge(),
        "cpu_threads": e.cpu_threads,
        "prompt_modus": e.prompt_modus,
    }


@app.get("/api/ereignisse")
async def ereignis_strom(request: Request, _: str = Depends(angemeldet)):
    q: asyncio.Queue = asyncio.Queue()
    ereignisse.hoerer.add(q)

    async def strom():
        try:
            yield "retry: 3000\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {json.dumps(ev)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            ereignisse.hoerer.discard(q)

    return StreamingResponse(strom(), media_type="text/event-stream",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})


@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PATCH", "DELETE", "PUT"])
def unbekannt(rest: str):
    raise HTTPException(status_code=404, detail="Unbekannter Endpunkt")


# Frontend (muss zuletzt eingehängt werden)
app.mount("/", StaticFiles(directory=str(STATIC), html=True), name="static")
