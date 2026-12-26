# Snapshots und Rollback

Das Systemlaufwerk nutzt Btrfs mit den Subvolumes `@` (System, eingehängt als `/`), `@home`, `@snapshots` (`/.snapshots`), `@var_log` und `@cache`. Vor jeder syp-Transaktion legt syp selbst einen schreibgeschützten Snapshot des Systems an: `/.snapshots/syp-<Zeit>-pre`. Die letzten zehn bleiben erhalten, ältere löscht syp automatisch.

## Eine Paketänderung zurücknehmen (Update rückgängig machen)
1. `syp history` zeigt alle Transaktionen mit Nummer.
2. `sudo syp rollback 42` stellt den Paketzustand **vor** Transaktion 42 wieder her (aus dem Paket-Cache).
3. Ohne Nummer wird die letzte erfolgreiche Transaktion zurückgenommen.

Die erste Transaktion ist die Installation des Systems. Sie lässt sich nicht zurücknehmen: syp bricht dann ab und ändert nichts.

Der Paket-Cache behält standardmäßig drei Versionen je Paket (`sudo syp clean --keep 3`).

## Ganzes System zurücksetzen
`sudo syp rollback --system` setzt das System auf den Snapshot vor der letzten Transaktion zurück, `sudo syp rollback --system 42` auf den vor Transaktion 42. Danach neu starten.

Was dabei passiert:
- Das bisherige `@` wird in `@.vor-rollback-<Zeit>` umbenannt und bleibt vollständig erhalten.
- Eine beschreibbare Kopie des Snapshots wird zum neuen `@`. Das laufende System ändert sich bis zum Neustart nicht.
- `/home`, `/var/log` und `/var/cache` sind eigene Subvolumes und bleiben unberührt.
- Mit GRUB liegen Kernel und initramfs in `/boot` innerhalb von `@` und werden mit zurückgesetzt. Mit systemd-boot liegen sie auf der EFI-Partition und bleiben auf dem neuen Stand. War ein Kernel-Update dabei, beim nächsten Start im Startmenü den vorigen Kernel wählen: Nur er passt zu den zurückgesetzten Modulen.

Läuft der zurückgesetzte Stand, kann der alte gelöscht werden: Oberste Ebene einhängen (`sudo mount -o subvolid=5 /dev/<wurzel> /mnt`), dann `sudo btrfs subvolume delete /mnt/@.vor-rollback-<Zeit>` und `sudo umount /mnt`.

Startet das System nach einem Update nicht mehr, vom Installationsmedium starten, die oberste Ebene wie oben einhängen und `@` von Hand tauschen: `mv /mnt/@ /mnt/@.kaputt` und `btrfs subvolume snapshot /mnt/@snapshots/syp-<Zeit>-pre /mnt/@`.

## Speicherplatz
Ein Snapshot hält ersetzte Dateien fest. syp prüft deshalb vor jeder Transaktion den freien Platz und bricht ab, bevor etwas verändert wird. Die Meldung „Zu wenig Speicherplatz“ nennt Bedarf und freien Platz. Dann hilft:
- `sudo syp clean --keep 1` leert den Paket-Cache bis auf eine Version je Paket.
- Alte Snapshots löschen: `sudo btrfs subvolume delete /.snapshots/syp-<Zeit>-pre`.
- Alte `@.vor-rollback-*` löschen (siehe oben).

## Der neue Kernel startet nicht
Nach einem Kernel-Update bleibt der vorige Kernel sieben Tage als Reserve im Startmenü.

Mit systemd-boot (UEFI, Standard) geht der Rückweg von selbst: Der neue Kernel hat drei Startversuche. Kommt das System dreimal nicht bis zur Anmeldung, startet beim vierten Mal der vorige Kernel. Nach einem Absturz startet das Gerät nach 30 Sekunden selbst neu. Bleibt das Bild länger stehen, ausschalten und wieder einschalten; jedes Mal zählt als Versuch. Der Desktop und `syp doctor` melden danach, dass der neue Kernel nicht startet. Ein späteres Kernel- oder Firmware-Update versucht es erneut.

GRUB zählt nicht mit. Dort, oder wenn nach dem Update nur etwas fehlt (WLAN, Ton, Bild), den vorigen Kernel von Hand wählen:
1. Gerät neu starten. Das Startmenü erscheint für drei Sekunden; eine Pfeiltaste hält es an.
2. systemd-boot (UEFI): den Eintrag mit der älteren Kernelnummer wählen. GRUB: „Erweiterte Optionen“ öffnen und dort den älteren Kernel wählen.
3. Läuft das System damit, holt `sudo syp rollback` das alte Kernel-Paket zurück, wenn das Kernel-Update die letzte Transaktion war (`syp history` zeigt die Nummer, `sudo syp rollback <Nummer>` nimmt eine bestimmte zurück).

Solange der alte Kernel läuft, wird er nicht entfernt, auch nicht nach sieben Tagen. `uname -r` zeigt, welcher Kernel läuft.

## Automatische Aktualisierung
Der Timer `syp-sync.timer` gleicht die Paketquellen regelmäßig ab; `syp upgrade` zeigt dann verfügbare Updates. Die Paketquelle ist das GitHub-Release `repo-x86_64` (Kanal stable) des symfonOS-Projekts: Pakete kommen dorthin erst, wenn sie 7 Tage im Testkanal lagen, Sicherheitsupdates sofort. Index und Pakete sind signiert, der Schlüssel kommt mit dem Paket `symfonos-keyring`.
