"""einsatz-diktat-user add|passwd|del|list <name>"""
import getpass
import sys

from . import auth, db


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    db.einrichten()
    if not argv or argv[0] not in ("add", "passwd", "del", "list"):
        print("Aufruf: einsatz-diktat-user add|passwd|del <name>  |  einsatz-diktat-user list")
        return 2
    befehl = argv[0]
    if befehl == "list":
        for n in auth.benutzer_liste():
            print(n)
        return 0
    if len(argv) < 2:
        print("Benutzername fehlt")
        return 2
    name = argv[1]
    if befehl == "del":
        if auth.benutzer_loeschen(name):
            print(f"Benutzer {name} gelöscht")
            return 0
        print(f"Benutzer {name} nicht gefunden")
        return 1
    if befehl == "add" and name in auth.benutzer_liste():
        print(f"Benutzer {name} gibt es schon – Passwort ändern mit: einsatz-diktat-user passwd {name}")
        return 1
    if befehl == "passwd" and name not in auth.benutzer_liste():
        print(f"Benutzer {name} nicht gefunden")
        return 1
    pw1 = getpass.getpass("Passwort (mind. 10 Zeichen): ")
    pw2 = getpass.getpass("Passwort wiederholen: ")
    if pw1 != pw2:
        print("Passwörter stimmen nicht überein")
        return 1
    try:
        auth.benutzer_anlegen(name, pw1)
    except ValueError as ex:
        print(ex)
        return 1
    print(f"Benutzer {name} gespeichert" + (" (alle Sitzungen abgemeldet)" if befehl == "passwd" else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
