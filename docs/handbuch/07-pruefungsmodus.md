# Prüfungsmodus und Safe Exam Browser

## Prüfungsmodus
`sudo symfonos-exam start --url https://moodle.schule.de --allow moodle.schule.de` startet eine abgeschottete Sitzung:
- eigener Benutzer `exam` ohne Zugriff auf persönliche Dateien
- Kiosk-Compositor (cage) mit genau einem Vollbildfenster, kein Taskwechsel, keine Zwischenablage-Manager
- Kiosk-Browser cog: keine Adressleiste, keine Menüs, keine Entwicklerwerkzeuge; ein Inhaltsfilter lässt nur die freigegebenen Domains (und ihre Subdomains) zu
- Firewall erlaubt nur die freigegebenen Domains (nftables), DNS nur über den lokalen Resolver
- Bildschirmaufnahme, Fernzugriff, Assistent, Bluetooth und USB-Datenträger werden gestoppt bzw. gesperrt
- neu eingesteckte USB-Geräte werden nicht zugelassen (gegen Zweittastaturen und Tasten-Emulatoren); Tastatur und Maus vor dem Start anschließen – ein während der Prüfung abgezogenes Gerät funktioniert erst nach `symfonos-exam stop` wieder
- Beenden mit `sudo symfonos-exam stop` (Rechner wird in den Normalzustand zurückgesetzt), oder automatisch mit `--minutes N`
Status: `symfonos-exam status`. Vorab ansehen, was gesperrt und freigegeben wird: `symfonos-exam render --url … --allow …`.

## Safe Exam Browser (SEB) direkt im System
Für Prüfungen mit SEB-Pflicht ist der Linux-Client seb-linux (Paket `seb-linux`) vorinstalliert:
- `sudo symfonos-exam start --seb pruefung.seb` – unverschlüsselte .seb-Datei von der Prüfungsorganisation
- `sudo symfonos-exam start --seb sebs://…` – Prüfungslink
Die Startadresse der Prüfung wird automatisch in der Firewall freigegeben; weitere Adressen mit `--allow`. seb-linux berechnet Browser Exam Key und Config Key wie der offizielle SEB. Ob der Linux-Client zugelassen ist, entscheidet die Prüfungsorganisation. Wie der offizielle SEB startet er nicht in einer virtuellen Maschine.

## Windows mit dem offiziellen SEB in einer VM
Verlangt die Prüfung den offiziellen SEB unter Windows:
1. `sudo syp install qemu swtpm`
2. `sudo symfonos-exam vm --image windows.qcow2 --allow DOMAIN` – startet Windows mit UEFI, Secure Boot und TPM 2.0 im Kiosk (`--bios` für ältere Abbilder)
Das funktioniert nur, wenn die SEB-Konfiguration virtuelle Maschinen erlaubt. Sonst: Windows im Dual-Boot.

Wine wird nicht unterstützt (SEB verweigert den Start bzw. ist nicht lauffähig).
