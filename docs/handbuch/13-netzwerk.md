# Internet und Netzwerk

## Mit dem WLAN verbinden (ins Internet kommen)
Oben rechts in der Leiste auf das Netzwerk-Symbol klicken, das WLAN auswählen und das Passwort eingeben. Mit Netzwerkkabel ist der Rechner automatisch verbunden. Ohne grafische Oberfläche (Basissystem): `iwctl station wlan0 scan`, `iwctl station wlan0 get-networks`, dann `iwctl station wlan0 connect <Name>`.

## Im Terminal verbinden (NetworkManager)
- `nmcli device wifi list` – Netze in Reichweite
- `nmcli device wifi connect <Name> --ask` – verbinden, das Passwort wird abgefragt
- `nmcli connection show` – gespeicherte Verbindungen

## Verbindung prüfen
- `nmcli device` bzw. `networkctl status` – Zustand der Schnittstellen
- `ping -c 3 9.9.9.9` – erreicht der Rechner das Internet?
- `resolvectl query symfonos.org` – funktioniert die Namensauflösung (DNS)?

## Kein WLAN zu sehen
WLAN abgeschaltet? `rfkill list` zeigt Sperren, `rfkill unblock wifi` hebt eine Software-Sperre auf. Fehlende Firmware: `journalctl -k | grep -i firmware`. Im Prüfungsmodus ist das Netz gesperrt: `symfonos-exam status`.

## VPN und Mobilfunk
VPN-Verbindungen (OpenVPN, WireGuard, L2TP, OpenConnect) lassen sich im Netzwerk-Symbol über „Verbindung hinzufügen“ einrichten. Mobilfunkmodems (LTE/5G) erkennt ModemManager automatisch; die Verbindung erscheint ebenfalls im Netzwerk-Symbol.
