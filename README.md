# Einsatz-Diktat (Test)

Kleine Web-App zum abschnittsweisen Diktieren von Einsatzberichten auf dem iPhone.

- Diktat per Whisper-Spracherkennung direkt auf dem Gerät (Modell wird einmalig von Hugging Face geladen, Ton verlässt das Gerät nicht) oder per Tastatur-Mikrofon
- Übernahme von Text aus einem iOS-Kurzbefehl per `?text=...`
- Mehrere Einsätze: Übersicht, je Einsatz ein Verlauf (neueste Bausteine oben)
- Bausteine mit Uhrzeit und Abschnitt, bearbeiten und löschen
- Übergabe: „Für Copilot kopieren“, Teilen, Export als .txt
- Daten bleiben ausschließlich im Browser-Speicher des Geräts. Dieses Repo enthält nur Programmcode, keine Einsatzdaten.

**Wichtig:** Das Repo ist öffentlich. Keine internen Informationen (Fahrzeuge, Baunummern, Namen, Abteilungscodes) in den Code aufnehmen.

## Installation auf dem iPhone

1. Die GitHub-Pages-Adresse in Safari öffnen.
2. Teilen → „Zum Home-Bildschirm“.

## Update

Dateien ändern, in `sw.js` die `VERSION` erhöhen, pushen. Die App lädt das Update beim nächsten Start mit Netz.

## Deutsches Sprachmodell

Standardmodell ist [primeline/whisper-tiny-german-1224](https://huggingface.co/primeline/whisper-tiny-german-1224) (Apache-2.0), ein auf Deutsch nachtrainiertes Whisper-tiny.
Der GitHub-Workflow `.github/workflows/modell.yml` lädt die ONNX-Fassung, quantisiert sie auf 8 bit (ca. 40 MB) und legt sie unter `models/` ab.
Die App lädt das Modell dann direkt von GitHub Pages. Andere Modelle können über „Run workflow“ mit einer anderen Modell-ID vorbereitet werden.
