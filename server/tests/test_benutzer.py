"""Admin-Rolle, Start-Passwort und Benutzerverwaltung."""
import sqlite3

from app import auth, benutzer_cli


def _als_admin(client):
    auth.admin_setzen("test", True)
    r = client.post("/api/anmelden", json={"name": "test", "passwort": "geheim-geheim"})
    assert r.status_code == 200 and r.json()["admin"] is True
    return client


def test_nicht_admin_hat_keinen_zugriff(angemeldet):
    assert angemeldet.get("/api/admin/benutzer").status_code == 403
    assert angemeldet.post("/api/admin/benutzer", json={"name": "x"}).status_code == 403


def test_admin_legt_benutzer_mit_start_passwort_an(client):
    c = _als_admin(client)
    r = c.post("/api/admin/benutzer", json={"name": "Anna", "admin": False})
    assert r.status_code == 201
    start = r.json()["start_passwort"]
    assert len(start) == 14 and start.count("-") == 2
    liste = {b["name"]: b for b in c.get("/api/admin/benutzer").json()}
    assert liste["Anna"]["start_passwort"] == start and liste["Anna"]["muss_aendern"] is True
    # gleicher Name (auch andere Schreibweise) geht nicht
    assert c.post("/api/admin/benutzer", json={"name": "anna"}).status_code == 409
    assert c.post("/api/admin/benutzer", json={"name": "<b>"}).status_code == 422


def test_start_passwort_muss_geaendert_werden(client):
    c = _als_admin(client)
    start = c.post("/api/admin/benutzer", json={"name": "Anna"}).json()["start_passwort"]
    c.post("/api/abmelden")

    r = c.post("/api/anmelden", json={"name": "Anna", "passwort": start})
    assert r.status_code == 200 and r.json()["muss_aendern"] is True
    # bis zum Wechsel ist nichts erlaubt außer ich/passwort/abmelden
    assert c.get("/api/einsaetze").status_code == 403
    assert c.get("/api/ich").json()["muss_aendern"] is True
    assert c.post("/api/passwort", json={"alt": "falsch-falsch", "neu": "anna-neu-12345"}).status_code == 403
    assert c.post("/api/passwort", json={"alt": start, "neu": "kurz"}).status_code == 422
    assert c.post("/api/passwort", json={"alt": start, "neu": start}).status_code == 422
    r = c.post("/api/passwort", json={"alt": start, "neu": "anna-neu-12345"})
    assert r.status_code == 200 and r.json()["muss_aendern"] is False
    # bleibt angemeldet (neue Sitzung) und darf jetzt arbeiten
    assert c.get("/api/einsaetze").status_code == 200
    # Start-Passwort gilt nicht mehr und ist für den Admin nicht mehr sichtbar
    c.post("/api/abmelden")
    assert c.post("/api/anmelden", json={"name": "Anna", "passwort": start}).status_code == 401
    zeile = sqlite3.connect(str(__import__("app.config", fromlist=["x"]).einstellungen.db_pfad)).execute(
        "SELECT start_passwort, muss_aendern FROM benutzer WHERE name='Anna'").fetchone()
    assert zeile == (None, 0)


def test_zuruecksetzen_beendet_sitzungen(client):
    c = _als_admin(client)
    auth.benutzer_anlegen("Bernd", "bernd-passwort-1")
    token = auth.sitzung_anlegen("Bernd")
    r = c.post("/api/admin/benutzer/Bernd/zuruecksetzen")
    assert r.status_code == 200 and r.json()["start_passwort"]
    assert auth.sitzung_pruefen(token) is None
    assert auth.benutzer_info("Bernd")["muss_aendern"] is True
    # eigenes Passwort nicht über Zurücksetzen
    assert c.post("/api/admin/benutzer/test/zuruecksetzen").status_code == 409


def test_admin_recht_und_loeschen(client):
    c = _als_admin(client)
    c.post("/api/admin/benutzer", json={"name": "Carla"})
    assert c.patch("/api/admin/benutzer/Carla", json={"admin": True}).json()["admin"] is True
    assert c.patch("/api/admin/benutzer/test", json={"admin": False}).status_code == 409
    assert c.delete("/api/admin/benutzer/test").status_code == 409
    assert c.delete("/api/admin/benutzer/Carla").status_code == 204
    assert c.delete("/api/admin/benutzer/Carla").status_code == 404


def test_eigenes_passwort_aendern(angemeldet):
    c = angemeldet
    assert c.post("/api/passwort", json={"alt": "geheim-geheim", "neu": "noch-geheimer-1"}).status_code == 200
    assert c.get("/api/einsaetze").status_code == 200
    c.post("/api/abmelden")
    assert c.post("/api/anmelden", json={"name": "test", "passwort": "noch-geheimer-1"}).status_code == 200


def test_kommandozeile_start_passwort(client, capsys):
    assert benutzer_cli.main(["add", "Peter", "--admin", "--start"]) == 0
    ausgabe = capsys.readouterr().out
    assert "Start-Passwort:" in ausgabe and "als Admin" in ausgabe
    info = auth.benutzer_info("Peter")
    assert info == {"name": "Peter", "admin": True, "muss_aendern": True}
    assert benutzer_cli.main(["list"]) == 0
    assert "Start-Passwort noch nicht geändert" in capsys.readouterr().out
    # passwd --start lässt die Admin-Rolle unverändert
    assert benutzer_cli.main(["passwd", "Peter", "--start"]) == 0
    assert auth.benutzer_info("Peter")["admin"] is True


def test_alte_datenbank_wird_ergaenzt(tmp_path, monkeypatch):
    """Datenbank aus Version 1.0.0 ohne die neuen Spalten."""
    monkeypatch.setenv("ED_BASIS", str(tmp_path))
    from app import config, db
    monkeypatch.setattr(config, "einstellungen", config.Einstellungen())
    pfad = config.einstellungen.db_pfad
    pfad.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(pfad))
    con.execute("CREATE TABLE benutzer (name TEXT PRIMARY KEY, hash TEXT NOT NULL, erstellt TEXT NOT NULL)")
    con.execute("INSERT INTO benutzer VALUES ('alt', 'x', '2026-01-01')")
    con.commit(); con.close()
    db.einrichten()
    assert auth.benutzer_info("alt") == {"name": "alt", "admin": False, "muss_aendern": False}
