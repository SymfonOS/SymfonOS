# Updates testen und abstimmen

Neue Pakete landen zuerst im Kanal *testing* und kommen erst nach einer Wartezeit (meist 7 Tage, Sicherheitsupdates kürzer) in den normalen Kanal *stable*. Wer Updates früher bekommen und dabei helfen möchte, schaltet *testing* ein und stimmt ab, ob ein Update funktioniert.

## Testkanal einschalten
In `/etc/syp/syp.toml` den Abschnitt `testing` einkommentieren (die Raute `#` vor den fünf Zeilen `[[repo]]`, `name = "testing"`, `url = …`, `flat = true` und `priority = 5` entfernen), zum Beispiel mit `sudo nano /etc/syp/syp.toml`. Danach:

- `sudo syp sync` – Paketlisten neu laden
- `sudo syp upgrade` – Updates aus testing installieren

Vor jedem Update legt syp einen Snapshot an. Geht etwas kaputt: `sudo syp rollback --system` (siehe Kapitel „Snapshots und Rollback“).

## Abstimmen (Karma)
Für jedes Update in testing gibt es ein Issue mit dem Label `testing` im symfonOS-Repository auf GitHub, dazu eine Übersichtsseite mit allen wartenden Updates (Karma-Seite, mit Atom-Feed für den Feedreader).

- 👍 am Issue: das Paket funktioniert bei mir
- 👎 am Issue: das Paket ist kaputt – bitte im Kommentar beschreiben, was nicht geht

Abgestimmt wird mit einem GitHub-Konto, je Konto zählt eine Stimme. Ab Karma +3 kommt ein Update schon nach einem Tag nach stable, ab Karma -2 bleibt es in testing, bis es behoben ist.

## Testkanal wieder ausschalten
Die Zeilen wieder mit `#` auskommentieren und `sudo syp sync` ausführen. Bereits installierte neuere Versionen bleiben, bis stable sie einholt.
