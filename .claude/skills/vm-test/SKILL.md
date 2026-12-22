---
name: vm-test
description: symfonOS in einer QEMU-VM starten, ansehen und bedienen (Bildschirmfotos, Tastatur, Maus, Befehle im Gast) oder komplett testen (Start, Oberfläche, Prüfungsmodus und Safe Exam Browser, lokale KI, Installation, Verschlüsselung, TPM, Update, Rollback). Verwenden, wenn das ISO oder eine Änderung an Desktop, Installer, Paketen oder Prüfungsmodus im laufenden System geprüft werden soll, wenn ein VM-Test der CI scheitert, oder bei »teste das OS«, »zeig mir den Desktop«, »läuft das wirklich?«.
---

# symfonOS in der VM testen

Zwei Werkzeuge in diesem Ordner:

| Werkzeug | Wofür |
|---|---|
| `vm.py` | eine VM, die offen bleibt: ein Befehl je Schritt, dazwischen Bilder ansehen und entscheiden |
| `komplett.sh` | alle Teststufen nacheinander, mit Bericht und Bildern |

Beide nutzen die vorhandenen Tests in `tools/` und ersetzen sie nicht. `VM=.claude/skills/vm-test/vm.py` spart Tipparbeit.

## Vorbereitung

```bash
tools/apt-install.sh qemu-system-x86 qemu-utils ovmf xorriso imagemagick tesseract-ocr swtpm swtpm-tools socat genisoimage
ls -l /dev/kvm    # fehlt in Claude-Cloud-Sitzungen: dann wird emuliert (Desktop nach etwa 5 statt 1 Minute)
```

ISO: `komplett.sh` lädt die Nightlies selbst. Von Hand: Release `desktop-nightly` bzw. `source-nightly`, immer mit
`sha256sum -c` prüfen. Das Nightly enthält nur, was auf `main` liegt und gebaut wurde, **nicht deine Änderung**. Die spielst
du in der laufenden VM ein (siehe unten).

## Ansehen und bedienen

```bash
$VM up symfonos-desktop-….iso --fresh     # Direktstart; root-Shell und Protokoll sind eingerichtet
$VM wait --desktop                        # Exit 1 nach --timeout (Standard 540 s): einfach nochmal aufrufen
$VM save bereit                           # Schnappschuss; »load bereit« dauert Sekunden statt eines Neustarts
$VM shot desktop                          # gibt den Pfad aus → Bild mit Read ansehen
$VM app konsole                           # Programm in der Sitzung von »live« starten
$VM type "echo hallo" --enter;  $VM key alt-f2;  $VM click 640 400 --right
$VM run 'journalctl -b -p 3 --no-pager'   # root im Gast, mit Exit-Code
$VM check                                 # Abstürze, Dienste, Coredumps, SELinux
$VM sheet                                 # alle Bilder auf einer Übersicht
$VM down                                  # --delete löscht auch Platte und Bilder
```

Arbeitsweise:

1. **Nach jedem Schritt das Bild wirklich ansehen** (Read auf den Pfad), vor allem vor dem Tippen. Sonst landet Text im
   falschen Fenster. Koordinaten für `click` sind Pixel aus diesem Bild.
2. **Warten statt `sleep`:** `--drawn` (Oberfläche ist gezeichnet), `--changed REF.png` (Fenster ist offen), `--cmd`
   (Zustand im Gast), `--text` (Texterkennung), `--serial`. »Dienst gestartet« heißt noch nicht »auf dem Bildschirm«.
   Bei großen Programmen auf Text aus dem Hauptfenster warten (`--text "Neues Bild"`): Startbildschirme und schwarze
   »Reagiert nicht«-Fenster ändern das Bild auch.
3. **Wirkung prüfen, nicht nur das Bild:** etwas tippen und mit `run` nachsehen, ob es ankam.
4. **Vorher und nachher vergleichen:** `save` vor der Änderung, Fehler zeigen, `load`, Änderung einspielen, nochmal.

Eine Änderung ausprobieren, ohne ein ISO zu bauen:

```bash
$VM push desktop/xdg/kxkbrc /etc/xdg/kxkbrc        # Datei aus dem Repo
$VM run 'systemctl restart sddm'
$VM run 'syp -y install /root/paket.syp'           # gebautes Paket
```

Installiertes System: mit `--firmware uefi --fresh` starten, installieren, `down`, dann `$VM up --firmware uefi` ohne ISO.
Bei UEFI und BIOS gibt es Schnappschüsse nicht und die root-Shell nur mit systemd-boot; beim Rest zählt der Bildschirm.
Mehrere VMs: `--name` **vor** dem Unterbefehl (`$VM --name zwei up …`).

## Kompletter Test

```bash
.claude/skills/vm-test/komplett.sh                       # alle Stufen, im Hintergrund starten
.claude/skills/vm-test/komplett.sh start oberflaeche     # nur einzelne
```

Ergebnis in `/var/tmp/symfonos-vm/komplett/bericht.md`. Stufen: `start`, `oberflaeche` (jedes Programm öffnen und
fotografieren), `installation` (mit Update und Rollback; braucht root, Loop-Geräte und einen Host-Kernel mit vfat und
btrfs, in Claude-Cloud-Sitzungen deshalb »übersprungen«) sowie die Matrix der CI: `bios-grub`,
`uefi-grub`, `bios-grub-luks`, `uefi-systemd-boot-luks`, `uefi-systemd-boot-tpm`, `desktop-luks` (mit Prüfungsmodus und SEB).

**Netz in Claude-Cloud-Sitzungen:** Der Proxy ersetzt TLS-Zertifikate, das Gastsystem lehnt das zu Recht ab. In den
`uefi-`/`bios-`Stufen scheitern dort deshalb immer DNS, HTTPS, `syp sync` und »Paket installieren« samt den Prüfungen,
die darauf aufbauen. Das ist kein Fehler von symfonOS: Diese Prüfungen in der CI ansehen, und nie die
Zertifikatsprüfung im Gast abschalten.

`PROGRAMME="krita blender" komplett.sh oberflaeche` öffnet nur diese Programme.

`pruefung` testet den Prüfungsmodus mit einer Prüfungsseite im Gast (ohne Internet) und startet den Safe Exam Browser.
Der lehnt eine VM absichtlich ab; diese Sperre nie umgehen, weiter lässt er sich nur auf echter Hardware prüfen.
`EXAM=exam/symfonos-exam komplett.sh pruefung` nimmt das Skript aus dem Arbeitsstand statt dem auf dem ISO.

**Ohne KVM** dauern alle Stufen zusammen Stunden. Dann lokal nur `start` und `oberflaeche` oder die eine Stufe, um die es
geht, und den Rest die CI machen lassen (dort gibt es KVM, rund 10 Minuten):

```bash
gh api -X POST repos/SymfonOS/SymfonOS/actions/workflows/vm-tests.yml/dispatches -f ref=main
gh api 'repos/SymfonOS/SymfonOS/actions/workflows/vm-tests.yml/runs?per_page=3' -q '.workflow_runs[]|[.id,.status,.conclusion]|@tsv'
gh api repos/SymfonOS/SymfonOS/actions/runs/<id>/jobs -q '.jobs[]|[.id,.name,.conclusion]|@tsv'
gh api repos/SymfonOS/SymfonOS/actions/jobs/<job-id>/logs
```

Bilder der CI: Release `desktop-nightly` (`*.png`) und Branch `ci-diag`. Die Artefakte der Läufe liegen auf Azure und sind
aus Claude-Cloud-Sitzungen meist gesperrt.

## Ergebnisse richtig lesen

- **Emuliert ohne AVX:** QEMU behandelt den AVX-Befehl `vpmaskmov` falsch, Qt und llvmpipe stürzen damit ab. `vm.py` schaltet AVX
  deshalb ohne KVM ab. Stürzt trotzdem etwas ab, erst die Stelle ansehen (`dmesg | grep segfault`), dann urteilen.
- **Lokale KI:** `MODELL=datei.gguf BAUEN=1 komplett.sh assistent` prüft den Assistenten aus dem Arbeitsstand. `up --attach DATEI`
  hängt große Dateien als Laufwerk an (`/dev/disk/by-id/virtio-extra`). Ohne KVM rechnet das Modell nur 0,1 Wörter je Sekunde: Im
  Fenster antwortet dann `antwort.py` mit festem Text, das echte Modell wird mit drei Wörtern geprüft.
- **Emulation ist kein Systemfehler:** Ohne KVM laufen Dienste in ihre Zeitgrenze (`systemctl show UNIT -p Result` →
  `timeout`), KWin meldet »main thread was hanging«, der erste KRunner-Start braucht über zwei Minuten. Verdacht auf einen
  echten Fehler erst melden, wenn das Journal einen anderen Grund nennt oder der Vergleich vorher/nachher ihn zeigt.
- **Andersherum nichts wegerklären:** Bleibt der Fehler nach `load` und erneutem Versuch, ist er echt.
- SELinux-Verweigerungen von `initrc_t` stammen von der Debug-Shell dieses Skills.
- Passwörter im Gast brauchen mindestens 12 Zeichen (Passwortrichtlinie).

Zum Schluss: Bilder, die etwas belegen, dem Nutzer schicken; sagen, welche Stufen liefen, welche nicht und warum;
`$VM down` nicht vergessen. Findet der Test einen Fehler, den die CI übersah, gehört eine Prüfung dafür in `tools/`.
