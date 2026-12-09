"""Benutzerverwaltung auf der Kommandozeile.

  einsatz-diktat-user add <name> [--admin] [--start]   anlegen (--start: Start-Passwort erzeugen und anzeigen)
  einsatz-diktat-user passwd <name> [--start]          Passwort neu setzen
  einsatz-diktat-user admin <name> an|aus              Admin-Recht geben oder nehmen
  einsatz-diktat-user del <name>                       löschen
  einsatz-diktat-user list                             alle Benutzer
"""
import getpass
import sys

from . import auth, db

BEFEHLE = ("add", "passwd", "admin", "del", "list")


def _passwort_abfragen() -> str | None:
    pw1 = getpass.getpass(f"Passwort (mind. {auth.MIN_LAENGE} Zeichen): ")
    pw2 = getpass.getpass("Passwort wiederholen: ")
    if pw1 != pw2:
        print("Passwörter stimmen nicht überein")
        return None
    return pw1


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    db.einrichten()
    if not argv or argv[0] not in BEFEHLE:
        print(__doc__)
        return 2
    befehl = argv[0]
    schalter = {a for a in argv[1:] if a.startswith("--")}
    rest = [a for a in argv[1:] if not a.startswith("--")]

    if befehl == "list":
        for b in auth.benutzer_details():
            rolle = "Admin" if b["admin"] else "Benutzer"
            zustand = "Start-Passwort noch nicht geändert" if b["muss_aendern"] else "aktiv"
            print(f"{b['name']:<24} {rolle:<9} {zustand}")
        return 0
    if not rest:
        print("Benutzername fehlt")
        return 2
    name = rest[0]
    vorhanden = name in auth.benutzer_liste()

    if befehl == "del":
        if auth.benutzer_loeschen(name):
            print(f"Benutzer {name} gelöscht")
            return 0
        print(f"Benutzer {name} nicht gefunden")
        return 1
    if befehl == "admin":
        if not vorhanden or len(rest) < 2 or rest[1] not in ("an", "aus"):
            print("Aufruf: einsatz-diktat-user admin <name> an|aus  (Benutzer muss existieren)")
            return 1
        auth.admin_setzen(name, rest[1] == "an")
        print(f"{name}: Admin {rest[1]}")
        return 0
    if befehl == "add" and vorhanden:
        print(f"Benutzer {name} gibt es schon – Passwort ändern mit: einsatz-diktat-user passwd {name}")
        return 1
    if befehl == "passwd" and not vorhanden:
        print(f"Benutzer {name} nicht gefunden")
        return 1

    start = "--start" in schalter
    pw = auth.start_passwort_erzeugen() if start else _passwort_abfragen()
    if pw is None:
        return 1
    admin = True if "--admin" in schalter else (None if befehl == "passwd" else False)
    try:
        auth.benutzer_anlegen(name, pw, admin=admin, start=start)
    except ValueError as ex:
        print(ex)
        return 1
    print(f"Benutzer {name} gespeichert" + (" als Admin" if admin else "")
          + (" (alle Sitzungen abgemeldet)" if befehl == "passwd" else ""))
    if start:
        print(f"Start-Passwort: {pw}")
        print("Muss bei der ersten Anmeldung geändert werden.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
