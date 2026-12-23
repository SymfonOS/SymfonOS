# Datensicherung

Snapshots ersetzen keine Sicherung – sie liegen auf demselben Datenträger.
- **Pika Backup** (als Flatpak: `flatpak install flathub org.gnome.World.PikaBackup`): verschlüsselte Sicherung (Backup) von `~` auf eine USB-Platte oder einen Server, auf Wunsch nach Zeitplan
- **Ohne Zusatzprogramm**: USB-Platte einstecken, in Dolphin öffnen und die eigenen Ordner dorthin kopieren
- **Kreativprojekte**: große Mediendateien bei Bedarf ausschließen und separat archivieren
- **Systemkonfiguration**: `syp list --explicit > ~/paketliste.txt` sichert die Liste selbst installierter Pakete; Wiederherstellung mit `xargs -a ~/paketliste.txt sudo syp install`
- Prüfe Sicherungen regelmäßig durch eine Test-Wiederherstellung.
