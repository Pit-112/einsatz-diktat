"""Doku-Bereich, neuer Abschnitt und Update aus der App."""
import json

from app import auth, update


def test_doku_und_einsatz_getrennt(angemeldet):
    c = angemeldet
    e = c.post("/api/einsaetze", json={}).json()
    d = c.post("/api/einsaetze", json={"art": "doku"}).json()
    assert e["art"] == "einsatz" and e["titel"].startswith("Einsatz ")
    assert d["art"] == "doku" and d["titel"].startswith("Doku ")
    assert [x["id"] for x in c.get("/api/einsaetze").json()] == [e["id"]]
    assert [x["id"] for x in c.get("/api/einsaetze?art=doku").json()] == [d["id"]]
    assert c.get("/api/einsaetze?art=quatsch").status_code == 422
    assert c.post("/api/einsaetze", json={"art": "quatsch"}).status_code == 422
    # Textblock in der Doku
    b = c.post("/api/bausteine", json={"einsatz_id": d["id"], "text": "Wissen über Schaummittel"}).json()
    assert b["status"] == "fertig"
    assert c.get(f"/api/einsaetze/{d['id']}").json()["bausteine"][0]["text"] == "Wissen über Schaummittel"


def test_abschnitt_ansprechpartner(angemeldet):
    e = angemeldet.post("/api/einsaetze", json={}).json()
    r = angemeldet.patch(f"/api/einsaetze/{e['id']}", json={"abschnitt": "Ansprechpartner"}).json()
    assert r["abschnitt"] == "Ansprechpartner"


def _admin(client):
    auth.admin_setzen("test", True)
    assert client.post("/api/anmelden", json={"name": "test", "passwort": "geheim-geheim"}).status_code == 200
    return client


def test_update_nur_fuer_admins(angemeldet):
    assert angemeldet.get("/api/admin/update").status_code == 403
    assert angemeldet.post("/api/admin/update").status_code == 403


def test_update_auftrag_und_zustand(client):
    c = _admin(client)
    z = c.get("/api/admin/update/zustand").json()
    assert z["zustand"] == "keiner" and z["version"]
    r = c.post("/api/admin/update")
    assert r.status_code == 202 and r.json()["zustand"] == "wartet"
    auftrag = json.loads((update.ordner() / "auftrag").read_text(encoding="utf-8"))
    assert auftrag["von"] == "test"
    # zweiter Auftrag während eines laufenden Updates wird abgelehnt
    assert c.post("/api/admin/update").status_code == 409
    # Updater meldet Fortschritt (so wie scripts/einsatz-diktat-updater)
    (update.ordner() / "auftrag").unlink()
    (update.ordner() / "status.json").write_text('{"zustand":"fertig","alt":"a","neu":"b"}', encoding="utf-8")
    (update.ordner() / "protokoll.txt").write_text("Code: a → b\nDienst läuft\n", encoding="utf-8")
    z = c.get("/api/admin/update/zustand").json()
    assert z["zustand"] == "fertig" and z["protokoll"][-1] == "Dienst läuft"


def test_update_pruefen_ohne_netz(client, monkeypatch):
    c = _admin(client)
    def git(*args, timeout=10):
        if args[0] == "ls-remote":
            raise RuntimeError("keine Verbindung")
        return {"rev-parse": "abc1234567", "log": "2026-12-11T08:00:00+01:00", "remote": "https://github.com/x/y.git"}[args[0]]
    monkeypatch.setattr(update, "_git", git)
    u = c.get("/api/admin/update").json()
    assert u["commit"] == "abc1234567" and u["neu"] is None and "nicht erreichbar" in u["fehler"]


def test_update_pruefen_neue_version(client, monkeypatch):
    c = _admin(client)
    def git(*args, timeout=10):
        if args[0] == "ls-remote":
            return "fff9999\trefs/heads/main"
        return {"rev-parse": "abc1234567", "log": "x", "remote": "https://example.org/x.git"}[args[0]]
    monkeypatch.setattr(update, "_git", git)
    u = c.get("/api/admin/update").json()
    assert u["neu"] == "fff9999" and u["fehler"] is None
