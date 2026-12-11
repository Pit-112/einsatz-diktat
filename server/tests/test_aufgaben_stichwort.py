"""Stichwörter im Watch-Diktat und Bereich Aufgaben."""
import pytest

from app import main


@pytest.fixture()
def watch(angemeldet):
    s = angemeldet.post("/api/schluessel", json={"name": "Watch"}).json()
    kopf = {"Authorization": "Bearer " + s["schluessel"]}

    def senden(text, **extra):
        r = angemeldet.post("/api/kurzbefehl", json={"text": text, **extra}, headers=kopf)
        assert r.status_code == 201, r.text
        return r.json()
    return senden


@pytest.mark.parametrize("text,art,rest", [
    ("Alarmübung Räumung Halle 3", "uebung", "Räumung Halle 3"),
    ("Alarm-Übung: Sammelplatz Nord", "uebung", "Sammelplatz Nord"),
    ("alarm übung", "uebung", ""),
    ("Dokumentation, Schaummittel Grundlagen", "doku", "Schaummittel Grundlagen"),
    ("Doku Atemschutz", "doku", "Atemschutz"),
    ("Aufgabe Schläuche nachbestellen", "aufgaben", "Schläuche nachbestellen"),
    ("Aufgaben: Funkgeräte laden", "aufgaben", "Funkgeräte laden"),
    ("Neuer Einsatz Lage: Rauch", "einsatz", "Lage: Rauch"),
    ("Dokumente geprüft", None, "Dokumente geprüft"),
    ("Übung beendet", None, "Übung beendet"),
    ("Aufgabenverteilung klar", None, "Aufgabenverteilung klar"),
])
def test_stichwort_erkennen(text, art, rest):
    assert main.stichwort_erkennen(text) == (art, rest)


def test_watch_legt_uebung_und_doku_an(angemeldet, watch):
    c = angemeldet
    j = watch("Alarmübung Räumung Halle 3")
    assert j["art"] == "uebung" and j["neu_angelegt"] and j["meldung"].startswith("Neue Alarmübung angelegt: Alarmübung ")
    u = c.get(f"/api/einsaetze/{j['einsatz_id']}").json()
    assert u["quelle"] == "watch" and u["titel"].startswith("Alarmübung ")
    assert u["bausteine"][0]["text"] == "Räumung Halle 3" and u["bausteine"][0]["quelle"] == "watch"
    # weitere Diktate ohne Stichwort landen in dieser Übung
    j2 = watch("Lage: alle am Sammelplatz")
    assert j2["einsatz_id"] == u["id"] and j2["abschnitt"] == "Lage"

    d = watch("Dokumentation Lage: Schaummittel")
    assert d["art"] == "doku" and d["neu_angelegt"]
    doku = c.get(f"/api/einsaetze/{d['einsatz_id']}").json()
    assert doku["art"] == "doku" and doku["titel"].startswith("Doku ") and doku["quelle"] == "watch"
    assert doku["bausteine"][0]["text"] == "Lage: Schaummittel"  # Doku ohne Abschnitte
    assert d["einsatz_id"] in [x["id"] for x in c.get("/api/einsaetze?art=doku").json()]

    # nur das Stichwort: leere Übung
    leer = watch("Alarmübung")
    assert c.get(f"/api/einsaetze/{leer['einsatz_id']}").json()["bausteine"] == []


def test_aufgaben(angemeldet, watch):
    c = angemeldet
    a = c.get("/api/aufgaben").json()
    assert a["art"] == "aufgaben" and a["offen"] == 0 and a["bausteine"] == []
    assert c.get("/api/aufgaben").json()["id"] == a["id"]  # immer derselbe Behälter
    j = watch("Aufgabe Schläuche nachbestellen")
    assert j["art"] == "aufgaben" and j["meldung"] == "Aufgabe gespeichert (1 offen)"
    c.post("/api/bausteine", json={"einsatz_id": a["id"], "text": "Funkgeräte laden"})
    a = c.get("/api/aufgaben").json()
    assert a["offen"] == 2 and {b["quelle"] for b in a["bausteine"]} == {"watch", None}
    erste = a["bausteine"][0]
    r = c.patch(f"/api/bausteine/{erste['id']}", json={"erledigt": True}).json()
    assert r["erledigt"] == 1 and r["erledigt_am"]
    assert c.get("/api/aufgaben").json()["offen"] == 1
    c.patch(f"/api/bausteine/{erste['id']}", json={"erledigt": False})
    assert c.get("/api/aufgaben").json()["offen"] == 2
    # Aufgaben tauchen in keiner Liste auf, sind kein Watch-Ziel und nicht löschbar
    for art in ("einsatz", "doku", "uebung"):
        assert a["id"] not in [x["id"] for x in c.get(f"/api/einsaetze?art={art}").json()]
    assert c.post("/api/einsaetze", json={"art": "aufgaben"}).status_code == 422
    assert c.delete(f"/api/einsaetze/{a['id']}").status_code == 409
    c.get(f"/api/einsaetze/{a['id']}")
    assert watch("Wasser marsch")["einsatz_id"] != a["id"]
    # „Aufgabe“ ohne Text wird abgelehnt
    s = c.post("/api/schluessel", json={}).json()
    r = c.post("/api/kurzbefehl", json={"text": "Aufgabe"}, headers={"Authorization": "Bearer " + s["schluessel"]})
    assert r.status_code == 422


def test_schluessel_statt_text_wird_abgelehnt(angemeldet):
    c = angemeldet
    s = c.post("/api/schluessel", json={}).json()
    kopf = {"Authorization": "Bearer " + s["schluessel"]}
    for falsch in ("Bearer " + s["schluessel"], s["schluessel"]):
        r = c.post("/api/kurzbefehl", json={"text": falsch}, headers=kopf)
        assert r.status_code == 422 and "Diktierter Text" in r.json()["meldung"]
    assert c.get("/api/einsaetze").json() == []  # nichts angelegt
