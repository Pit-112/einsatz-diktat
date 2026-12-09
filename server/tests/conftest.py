import os
import sys
import time
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """Frischer Server mit leerer Datenbank. Ohne ED_ECHTES_MODELL=1 wird die Erkennung simuliert."""
    monkeypatch.setenv("ED_BASIS", str(tmp_path))
    monkeypatch.setenv("ED_COOKIE_SECURE", "false")
    monkeypatch.setenv("ED_ANFRAGEN_PRO_MINUTE", "100000")
    monkeypatch.setenv("ED_FACHBEGRIFFE", str(SERVER / "fachbegriffe.txt"))
    if os.environ.get("ED_ECHTES_MODELL") != "1":
        monkeypatch.setenv("ED_FAKE_TRANSKRIPTION", "1")
    else:
        monkeypatch.setenv("ED_MODELLE", os.environ.get("ED_MODELLE", "/opt/einsatz-diktat/models"))

    from app import config
    config.einstellungen = config.Einstellungen()
    from app import auth, db, main
    main.begrenzer_neu()
    db.einrichten()
    auth.benutzer_anlegen("test", "geheim-geheim")

    from fastapi.testclient import TestClient
    with TestClient(main.app, base_url="http://testserver") as c:
        yield c
    main.erkenner.entladen()


@pytest.fixture()
def angemeldet(client):
    r = client.post("/api/anmelden", json={"name": "test", "passwort": "geheim-geheim"})
    assert r.status_code == 200, r.text
    return client


def warte_auf_status(client, eid, bid, ziel=("fertig", "fehler"), timeout=600):
    ende = time.time() + timeout
    while time.time() < ende:
        r = client.get(f"/api/einsaetze/{eid}")
        assert r.status_code == 200, r.text
        e = r.json()
        b = next(x for x in e["bausteine"] if x["id"] == bid)
        if b["status"] in ziel:
            return b
        time.sleep(0.5)
    raise AssertionError("Zeitüberschreitung bei der Umwandlung")
