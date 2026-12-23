# Der lokale Assistent

Der Assistent (`symfonos-assist`, App „Assistent“) läuft vollständig lokal mit einem kleinen Open-Source-Modell (im symfonOS-Desktop über llama.cpp, in der Arch-Variante über Ollama). Es werden keine Daten ins Internet gesendet: Der Dienst hat gar keinen Netzzugang. Nur Programme auf diesem Rechner erreichen ihn, über eine Datei (`/run/symfonos-assist/llm.sock`), Webseiten im Browser nicht.

## Einrichten
Das Modell ist nicht im ISO enthalten (rund 2,5 GB). Einmalig laden und den Dienst starten:
```
sudo symfonos-assist-model
```
Das Skript wählt nach Arbeitsspeicher das Standardmodell oder das kleine Modell, lädt einen festen Stand und prüft ihn per sha256 (eine veränderte Datei wird verworfen), legt es ab nach `/var/lib/symfonos-assist/models/` und startet den Dienst `symfonos-assist-llm` (bzw. `ollama`). Ohne Modell funktionieren Handbuchsuche und Systemprüfung trotzdem.

- Fragen stellen: einfach tippen, z. B. „Wie mache ich ein Update rückgängig?“
- **System prüfen** bzw. `/diagnose`: liest Fehler aus dem Journal, fehlgeschlagene Dienste und `syp doctor` und schlägt Lösungen vor
- `/docs <frage>`: nur im Handbuch suchen (funktioniert auch ohne Modell)
- Befehle schlägt der Assistent nur vor. Jeder Befehl muss einzeln bestätigt werden; gefährliche Befehle (z. B. Löschen, Formatieren) nur durch Eingabe von AUSFÜHREN. Ändernde Befehle laufen in einem Terminalfenster: dort sind Passwortabfrage und der Plan von syp zu sehen.
- Kleine Sprachmodelle irren sich. Befehle, die es auf diesem Rechner nicht gibt, und Platzhalter wie `<Name>` bietet der Assistent nicht zum Ausführen an. Im Zweifel gilt das Handbuch (`/docs`).
- **Stopp** (im Terminal Strg+C) bricht eine Antwort ab.

## Modell wechseln
`/etc/symfonos/assist.toml` bzw. `~/.config/symfonos/assist.toml`:
```
model = "symfonos-assist"   # Standard: Qwen3 4B Instruct (Q4_K_M)
```
Für schwache Hardware (4 GB RAM): `sudo symfonos-assist-model small` (Qwen3 1.7B); eine eigene GGUF-Datei: `sudo symfonos-assist-model /pfad/modell.gguf` (sie wird kopiert). Der Dienst muss laufen: `systemctl status symfonos-assist-llm` (Arch-Variante: `systemctl status ollama`).
