"""Alarmübung (eigene Angaben) und Kurzbefehl-Schlüssel für die Apple Watch."""
from app import auth, main


def test_alarmuebung_angaben(angemeldet):
    c = angemeldet
    u = c.post("/api/einsaetze", json={"art": "uebung"}).json()
    assert u["art"] == "uebung" and u["titel"].startswith("Alarmübung ") and u["angaben"] == {}
    assert [x["id"] for x in c.get("/api/einsaetze?art=uebung").json()] == [u["id"]]
    assert c.get("/api/einsaetze").json() == []  # nicht in der Einsatzliste

    angaben = {"teilnehmer_intern": 42, "teilnehmer_kontraktoren": 17, "sammelplatz_vollstaendig": True,
               "werkschutz_vor_ort": True, "strassen_abgesperrt": False}
    r = c.patch(f"/api/einsaetze/{u['id']}", json={"angaben": angaben})
    assert r.status_code == 200 and r.json()["angaben"] == angaben
    assert c.get(f"/api/einsaetze/{u['id']}").json()["angaben"] == angaben
    assert c.get("/api/einsaetze?art=uebung").json()[0]["angaben"]["teilnehmer_kontraktoren"] == 17
    # ungültige Zahlen werden abgelehnt
    assert c.patch(f"/api/einsaetze/{u['id']}", json={"angaben": {"teilnehmer_intern": -1}}).status_code == 422
    # Titel ändern lässt die Angaben stehen
    c.patch(f"/api/einsaetze/{u['id']}", json={"titel": "Räumungsübung Halle 3"})
    assert c.get(f"/api/einsaetze/{u['id']}").json()["angaben"] == angaben


def _schluessel(c):
    r = c.post("/api/schluessel", json={"name": "Watch Peter"})
    assert r.status_code == 201, r.text
    return r.json()


def test_schluessel_verwalten(angemeldet):
    c = angemeldet
    s = _schluessel(c)
    assert s["schluessel"].startswith("ed_") and s["name"] == "Watch Peter"
    liste = c.get("/api/schluessel").json()
    assert [x["id"] for x in liste] == [s["id"]] and "schluessel" not in liste[0]
    assert c.delete(f"/api/schluessel/{s['id']}").status_code == 204
    assert c.get("/api/schluessel").json() == []
    assert c.delete(f"/api/schluessel/{s['id']}").status_code == 404


def test_kurzbefehl_ziel_und_abschnitt(angemeldet):
    c = angemeldet
    s = _schluessel(c)
    kopf = {"Authorization": "Bearer " + s["schluessel"]}

    # Ohne zuletzt geöffneten Einsatz: neuer Einsatz
    r = c.post("/api/kurzbefehl", json={"text": "Lage: Rauch aus Halle 3"}, headers=kopf)
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["neu_angelegt"] and j["abschnitt"] == "Lage" and j["meldung"].startswith("Neuer Einsatz angelegt: Einsatz ")
    b = c.get(f"/api/einsaetze/{j['einsatz_id']}").json()["bausteine"]
    assert b[0]["text"] == "Rauch aus Halle 3" and b[0]["abschnitt"] == "Lage"

    # Zuletzt in der App geöffnete Alarmübung ist das Ziel
    u = c.post("/api/einsaetze", json={"art": "uebung", "titel": "Übung Nord"}).json()
    c.get(f"/api/einsaetze/{u['id']}")
    j = c.post("/api/kurzbefehl", json={"text": "Sammelplatz vollständig gemeldet"}, headers=kopf).json()
    assert j["einsatz_id"] == u["id"] and not j["neu_angelegt"] and j["abschnitt"] == "Allgemein"

    # Doku zählt nicht als Ziel
    d = c.post("/api/einsaetze", json={"art": "doku"}).json()
    c.get(f"/api/einsaetze/{d['id']}")
    assert c.post("/api/kurzbefehl", json={"text": "x"}, headers=kopf).json()["einsatz_id"] == u["id"]

    # neu=True legt immer einen neuen Einsatz an
    j = c.post("/api/kurzbefehl", json={"text": "Alarmierung 10:02", "neu": True}, headers=kopf).json()
    assert j["neu_angelegt"] and j["einsatz_id"] not in (u["id"], d["id"])


def test_kurzbefehl_abgelehnt(angemeldet, client):
    c = angemeldet
    s = _schluessel(c)
    assert c.post("/api/kurzbefehl", json={"text": "x"}).status_code == 401
    assert c.post("/api/kurzbefehl", json={"text": "x"}, headers={"Authorization": "Bearer ed_falsch"}).status_code == 401
    # Schlüssel braucht kein Cookie
    c.post("/api/abmelden")
    assert c.post("/api/kurzbefehl", json={"text": "x"}, headers={"X-Schluessel": s["schluessel"]}).status_code == 201
    # Widerrufen → ungültig
    c.post("/api/anmelden", json={"name": "test", "passwort": "geheim-geheim"})
    c.delete(f"/api/schluessel/{s['id']}")
    assert c.post("/api/kurzbefehl", json={"text": "x"}, headers={"Authorization": "Bearer " + s["schluessel"]}).status_code == 401


def test_reset_widerruft_schluessel(angemeldet):
    s = _schluessel(angemeldet)
    auth.benutzer_anlegen("chef", "chef-passwort-1", admin=True)
    angemeldet.post("/api/anmelden", json={"name": "chef", "passwort": "chef-passwort-1"})
    assert angemeldet.post("/api/admin/benutzer/test/zuruecksetzen").status_code == 200
    assert auth.schluessel_pruefen(s["schluessel"]) is None


def test_abschnitt_erkennen():
    assert main.abschnitt_erkennen("Maßnahmen, zwei Trupps unter PA") == ("Maßnahmen", "zwei Trupps unter PA")
    assert main.abschnitt_erkennen("Abschnitt Stoffe: Ammoniak") == ("Stoffe/Messungen", "Ammoniak")
    assert main.abschnitt_erkennen("Lagerhalle brennt") == (None, "Lagerhalle brennt")
