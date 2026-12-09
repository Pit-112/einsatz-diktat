import io
import wave

from conftest import warte_auf_status


def stille_wav(sekunden=1.0) -> bytes:
    puffer = io.BytesIO()
    with wave.open(puffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * sekunden))
    return puffer.getvalue()


# ---------- Anmeldung ----------

def test_ohne_login_kein_zugriff(client):
    for methode, pfad in [("get", "/api/einsaetze"), ("post", "/api/einsaetze"), ("get", "/api/status"),
                          ("get", "/api/ereignisse"), ("post", "/api/bausteine"), ("delete", "/api/einsaetze/1")]:
        r = getattr(client, methode)(pfad)
        assert r.status_code == 401, (methode, pfad, r.status_code)


def test_frontend_ohne_login_erreichbar(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Einsatz-Diktat" in r.text
    assert "Content-Security-Policy" in r.headers
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_login_cookie_eigenschaften(client):
    r = client.post("/api/anmelden", json={"name": "test", "passwort": "geheim-geheim"})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "max-age=2592000" in cookie
    assert client.get("/api/ich").json() == {"name": "test"}


def test_cookie_secure_in_produktion(client, monkeypatch):
    from app import config
    config.einstellungen.cookie_secure = True
    r = client.post("/api/anmelden", json={"name": "test", "passwort": "geheim-geheim"})
    assert "secure" in r.headers["set-cookie"].lower()


def test_falsches_passwort(client):
    r = client.post("/api/anmelden", json={"name": "test", "passwort": "falsch-falsch"})
    assert r.status_code == 401
    r = client.post("/api/anmelden", json={"name": "gibtsnicht", "passwort": "falsch-falsch"})
    assert r.status_code == 401


def test_login_begrenzung(client):
    codes = [client.post("/api/anmelden", json={"name": "test", "passwort": "x" * 12}).status_code for _ in range(7)]
    assert codes[:5] == [401] * 5
    assert codes[5:] == [429, 429]
    # auch das richtige Passwort wird in der Sperrminute abgewiesen
    assert client.post("/api/anmelden", json={"name": "test", "passwort": "geheim-geheim"}).status_code == 429


def test_abmelden(angemeldet):
    assert angemeldet.post("/api/abmelden").status_code == 200
    assert angemeldet.get("/api/einsaetze").status_code == 401


def test_passwortwechsel_beendet_sitzungen(angemeldet):
    from app import auth
    auth.benutzer_anlegen("test", "neues-passwort-1")
    assert angemeldet.get("/api/einsaetze").status_code == 401


# ---------- Einsätze ----------

def test_einsatz_ablauf(angemeldet):
    c = angemeldet
    e = c.post("/api/einsaetze", json={"start": "2026-12-09T17:30:00Z"}).json()
    assert e["titel"].startswith("Einsatz 09.12.2026")
    e2 = c.post("/api/einsaetze", json={"titel": "Brand Halle 3", "start": "2026-12-10T08:00:00Z"}).json()
    liste = c.get("/api/einsaetze").json()
    assert [x["id"] for x in liste] == [e2["id"], e["id"]]  # neueste oben
    assert liste[0]["anzahl"] == 0

    r = c.patch(f"/api/einsaetze/{e['id']}", json={"titel": "Umbenannt", "abschnitt": "Lage"}).json()
    assert r["titel"] == "Umbenannt" and r["abschnitt"] == "Lage"
    assert c.patch(f"/api/einsaetze/{e['id']}", json={"titel": "  "}).status_code == 422

    assert c.delete(f"/api/einsaetze/{e['id']}").status_code == 200
    assert c.get(f"/api/einsaetze/{e['id']}").status_code == 404
    assert len(c.get("/api/einsaetze").json()) == 1


def test_text_baustein_und_bearbeiten(angemeldet):
    c = angemeldet
    e = c.post("/api/einsaetze", json={}).json()
    b = c.post("/api/bausteine", json={"einsatz_id": e["id"], "text": " Lage erkundet ", "abschnitt": "Lage"}).json()
    assert b["status"] == "fertig" and b["text"] == "Lage erkundet" and b["abschnitt"] == "Lage"
    b = c.patch(f"/api/bausteine/{b['id']}", json={"text": "Lage erkundet, keine Verletzten"}).json()
    assert b["text"] == "Lage erkundet, keine Verletzten"
    unbekannt = c.post("/api/bausteine", json={"einsatz_id": e["id"], "text": "x", "abschnitt": "Quatsch"}).json()
    assert unbekannt["abschnitt"] == "Allgemein"
    liste = c.get("/api/einsaetze").json()
    assert liste[0]["anzahl"] == 2
    assert c.delete(f"/api/bausteine/{b['id']}").status_code == 200
    assert len(c.get(f"/api/einsaetze/{e['id']}").json()["bausteine"]) == 1


def test_audio_upload_und_umwandlung(angemeldet):
    c = angemeldet
    e = c.post("/api/einsaetze", json={}).json()
    r = c.post(f"/api/einsaetze/{e['id']}/bausteine",
               files={"audio": ("a.wav", stille_wav(), "audio/wav")},
               data={"abschnitt": "Maßnahmen", "zeit": "2026-12-09T18:00:00Z"})
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["status"] in ("wartet", "laeuft", "fertig")
    assert b["abschnitt"] == "Maßnahmen" and b["audio_vorhanden"]
    assert abs(b["dauer_s"] - 1.0) < 0.2
    fertig = warte_auf_status(c, e["id"], b["id"])
    assert fertig["status"] == "fertig" and fertig["text"]
    assert fertig["verarbeitung_s"] is not None

    # erneut umwandeln
    r = c.post(f"/api/bausteine/{b['id']}/neu-umwandeln")
    assert r.status_code == 200 and r.json()["status"] == "wartet"
    assert warte_auf_status(c, e["id"], b["id"])["status"] == "fertig"


def test_mehrere_diktate_der_reihe_nach(angemeldet):
    c = angemeldet
    e = c.post("/api/einsaetze", json={}).json()
    ids = []
    for i in range(4):
        r = c.post(f"/api/einsaetze/{e['id']}/bausteine",
                   files={"audio": ("a.m4a", stille_wav(0.3), "audio/mp4")},
                   data={"zeit": f"2026-12-09T18:0{i}:00Z"})
        assert r.status_code == 201
        ids.append(r.json()["id"])
    for bid in ids:
        assert warte_auf_status(c, e["id"], bid)["status"] == "fertig"


def test_upload_falsches_format(angemeldet):
    c = angemeldet
    e = c.post("/api/einsaetze", json={}).json()
    r = c.post(f"/api/einsaetze/{e['id']}/bausteine", files={"audio": ("x.txt", b"hallo", "text/plain")})
    assert r.status_code == 415


def test_upload_zu_gross(angemeldet):
    from app import config
    config.einstellungen.max_upload_mb = 1
    c = angemeldet
    e = c.post("/api/einsaetze", json={}).json()
    r = c.post(f"/api/einsaetze/{e['id']}/bausteine",
               files={"audio": ("a.wav", b"\x00" * (2 * 1024 * 1024), "audio/wav")})
    assert r.status_code == 413
    assert list(config.einstellungen.audio_ordner.glob("*")) == []


def test_upload_leer(angemeldet):
    c = angemeldet
    e = c.post("/api/einsaetze", json={}).json()
    r = c.post(f"/api/einsaetze/{e['id']}/bausteine", files={"audio": ("a.wav", b"", "audio/wav")})
    assert r.status_code == 422


def test_einsatz_loeschen_entfernt_audio(angemeldet):
    from app import config
    c = angemeldet
    e = c.post("/api/einsaetze", json={}).json()
    b = c.post(f"/api/einsaetze/{e['id']}/bausteine", files={"audio": ("a.wav", stille_wav(0.2), "audio/wav")}).json()
    warte_auf_status(c, e["id"], b["id"])
    assert len(list(config.einstellungen.audio_ordner.glob("*"))) == 1
    c.delete(f"/api/einsaetze/{e['id']}")
    assert list(config.einstellungen.audio_ordner.glob("*")) == []


def test_audio_nach_7_tagen_geloescht(angemeldet):
    from app import config, db, main
    c = angemeldet
    e = c.post("/api/einsaetze", json={}).json()
    b = c.post(f"/api/einsaetze/{e['id']}/bausteine", files={"audio": ("a.wav", stille_wav(0.2), "audio/wav")}).json()
    warte_auf_status(c, e["id"], b["id"])
    assert main.audio_aufraeumen() == 0
    with db.verbindung() as con:
        con.execute("UPDATE bausteine SET fertig_am='2020-01-01T00:00:00+00:00' WHERE id=?", (b["id"],))
    assert main.audio_aufraeumen() == 1
    assert list(config.einstellungen.audio_ordner.glob("*")) == []
    neu = c.get(f"/api/einsaetze/{e['id']}").json()["bausteine"][0]
    assert neu["audio_vorhanden"] is False and neu["text"]
    assert c.post(f"/api/bausteine/{b['id']}/neu-umwandeln").status_code == 410


def test_status(angemeldet):
    s = angemeldet.get("/api/status").json()
    assert set(s) >= {"modell_geladen", "warteschlange", "cpu_threads", "version", "modell"}


def test_anfragebegrenzung(angemeldet):
    from app import main
    main.anfrage_begrenzer.anzahl = 3
    main.anfrage_begrenzer.zuruecksetzen()
    codes = [angemeldet.get("/api/einsaetze").status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_fachbegriffe_datei():
    from pathlib import Path
    from app.erkennung import fachbegriffe_lesen
    b = fachbegriffe_lesen(Path(__file__).resolve().parent.parent / "fachbegriffe.txt")
    assert "Werkfeuerwehr" in b and not any(x.startswith("#") for x in b)
