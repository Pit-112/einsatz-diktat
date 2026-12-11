"""Startübersicht: alle Kategorien gemischt, zuletzt bearbeitet oben."""


def _neu(c, art, start):
    r = c.post("/api/einsaetze", json={"art": art, "start": start})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_uebersicht_mischt_und_sortiert_nach_letztem_eintrag(angemeldet):
    c = angemeldet
    alt = _neu(c, "einsatz", "2026-01-01T08:00:00Z")
    uebung = _neu(c, "uebung", "2026-03-01T08:00:00Z")
    doku = _neu(c, "doku", "2026-06-01T08:00:00Z")
    aufgaben = c.get("/api/aufgaben").json()["id"]

    ids = [e["id"] for e in c.get("/api/einsaetze?art=alle").json()]
    assert ids == [doku, uebung, alt]          # nach Beginn, Aufgaben nicht dabei
    assert aufgaben not in ids

    # neuer Eintrag im alten Einsatz → rutscht nach oben
    r = c.post("/api/bausteine", json={"einsatz_id": alt, "text": "Nachtrag", "zeit": "2026-07-01T10:00:00Z"})
    assert r.status_code == 201, r.text
    liste = c.get("/api/einsaetze?art=alle").json()
    assert [e["id"] for e in liste] == [alt, doku, uebung]
    assert liste[0]["aktiv"] == "2026-07-01T10:00:00+00:00"
    assert {e["art"] for e in liste} == {"einsatz", "uebung", "doku"}

    # Einzellisten sortieren genauso, unbekannte Art wird abgelehnt
    assert [e["id"] for e in c.get("/api/einsaetze?art=einsatz").json()] == [alt]
    assert c.get("/api/einsaetze?art=quatsch").status_code == 422
