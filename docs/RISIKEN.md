# Risiken, Aufwand, Lizenzfragen

## Risiken

| Risiko | Auswirkung | Gegenmaßnahme |
|---|---|---|
| **Upstream-Brüche** | Neue Versionen (z. B. Python-/Qt-Sprünge) brechen Rezepte oder Programme | Alles aus Quellcode in einer festen Toolchain; QEMU-Tests (Boot, Desktop, Installation, Update, Rollback) vor jeder Veröffentlichung; Kanal `testing` → `stable`; Snapshots und `syp rollback` |
| **Eigener Paketmanager** | Bugs treffen das ganze System; kein Ökosystem wie pacman/dnf | ~95 Tests, Transaktionshistorie, Btrfs-Snapshot vor jedem Update, `syp doctor`, Update-/Rollback-Test im installierten System |
| **Konvertierung fremder Binärpakete** | ABI-Mismatch (glibc/Qt/ICU-Versionen), fehlende Abhängigkeiten, Distro-Skripte (debconf, alternatives) | ELF-Sonamen-Prüfung, Mapping-Bericht mit „FEHLT“, `--strict`; Skripte standardmäßig deaktiviert; für Proprietäres Flatpak empfehlen |
| **Konvertierte Fremdpakete** | pacman-/dpkg-Hooks laufen unter syp nicht | syp-Trigger decken die wichtigsten Nacharbeiten ab; Skripte konvertierter Pakete nur mit `--trust-scripts` |
| **Sicherheit der Signaturschlüssel** | Kompromittierter CI-Schlüssel = signierte Schadpakete | Schlüssel nur als GitHub-Secret, Rotation über das Paket `symfonos-keyring` (neuer Schlüssel erst verteilen, dann damit signieren), optionaler Offline-Root-Schlüssel mit ablaufenden Zertifikaten (`syp certify`, in syp umgesetzt; Schlüssel erzeugt der Betreiber offline), reproduzierbare Pakete |
| **Secure Boot** | Viele Geräte booten das ISO nicht ohne Deaktivierung von Secure Boot | shim + MOK bzw. sbctl (Phase 8) |
| **KI-Assistent** | Halluzinierte Befehle; Prompt-Injection über Logs | Befehle nur vorgeschlagen, Einzelbestätigung, Risikoklasse „gefährlich“ verlangt AUSFÜHREN; Logs als Daten markiert; nur lokale Endpunkte erlaubt |
| **Modell-Download** | URL/Datei ändert sich, Integrität | Commit des Hugging-Face-Repos und sha256 in `symfonos-assist-model` festgehalten, wöchentlich geprüft (Workflow »Modell-Pins«); Spiegel im eigenen Repo (offen) |
| **SEB** | Kein offizieller Linux-Support; Prüfungsorganisationen lehnen Alternativen ab | Prüfungsmodus klar als „ohne SEB-Pflicht“ kennzeichnen; VM/Dual-Boot dokumentiert |
| **Rechtliches Branding** | „symfonOS“ ist nicht markenrechtlich geprüft | vor öffentlichem Release recherchieren (DPMA/EUIPO) |

## Aufwandsschätzung

| Phase | Umfang | Aufwand (Personenmonate) |
|---|---|---|
| 1–3 Referenzimplementierung (dieses Repo) | syp, Konverter, Store, Design-Center, Assistent | 2–3 PM bis zur Beta-Reife |
| 4 ISO + Installer bis zum stabilen Release | Hardwaretests, Installer-Feinschliff, Barrierefreiheit | 2 PM |
| 6–7 Repo-Infrastruktur + Staging + Smoke-Tests | ~15 000 Pakete spiegeln, Speicher/CDN, QEMU-Tests | 2 PM, laufend ca. 0,3 PM/Monat |
| 8 Eigenständigkeit (eigene Basis, Secure Boot, Rust-Port syp) | | 4–6 PM |
| 9 Store-Ausbau (AppStream, Screenshots, Flatpak) | | 2 PM |
| **Gesamt bis 1.0** | | **ca. 12–15 PM** (z. B. 3 Personen × 5 Monate) |
| **Betrieb** | Sicherheitsupdates, Support, Repo | 0,5–1 Vollzeitstelle |

Infrastruktur: GitHub Pages reicht für den Start. Bei vollständigen Repos (~60 GB je Snapshot) sind Object Storage und CDN nötig (geschätzt 20–100 €/Monat je nach Traffic).

## Lizenzfragen

- **Eigener Code**: GPL-3.0-or-later. Artwork: CC-BY-SA-4.0.
- **Korrespondierender Quellcode (GPL/LGPL)**: symfonOS baut alle Pakete selbst aus Quellcode (keine Arch-Binärpakete mehr). Jedes Quellarchiv, das ein Rezept nennt, liegt unter seiner sha256 im GitHub-Release »sources« (`tools/lookaside-sync.sh`, bei jedem Bootstrap; Stand 08.12.2026: 637 von 637), die Rezepte und Patches im Repo. Zusätzlich dürfen keine Arch-Marken im Branding auftauchen.
- **Lizenzprüfung**: `tools/license-report.py` markiert unklare oder unfreie Lizenzen. In der CI blockiert der Bericht neue Unfrei-Pakete im Standard-Image.
- **Proprietäre Software** ist nicht vorinstalliert:
  - *NVIDIA*: Die Kernelmodule sind offen (MIT/GPL), der Userspace ist proprietär. Er wird erst auf dem Zielgerät per `symfonos-hwsetup` installiert, analog zu Fedora/Ubuntu (Opt-in).
  - *DaVinci Resolve, Steam, Spotify*: keine Weiterverteilung erlaubt bzw. nicht nötig → Flathub oder Herstellerinstaller. `syp-convert` erzeugt nur lokale Pakete für den eigenen Gebrauch, keine Redistribution.
  - *Microsoft Core Fonts*: EULA verbietet Weitergabe → nicht enthalten; Liberation-Schriften sind metrisch kompatibel.
- **Patentbelastete Codecs** (H.264/H.265/AAC über FFmpeg/x264/x265): in der EU in der Regel unproblematisch. Für Verteilung in den USA oder mit kommerziellem Vertrieb rechtlich prüfen (Fedora liefert sie deshalb nicht aus).
- **KI-Modell**: Qwen3-4B-Instruct-2507 und Qwen3-1.7B stehen unter Apache-2.0 und dürfen weitergegeben werden. Alternativen wie Gemma (eigene Nutzungsbedingungen) oder Llama (Community-Lizenz mit Einschränkungen) wären für die Weitergabe im ISO ungünstiger.
- **SEB**: Der Windows-SEB steht unter MPL-2.0. Für die VM-Variante braucht jedes Gerät eine Windows-Lizenz. Community-Ports haben eigene Lizenzen und werden nicht mitgeliefert.

## Eigenständig ergänzt (über die Anforderungen hinaus)

| Ergänzung | Warum |
|---|---|
| Konfigdatei-Schutz (`.sypnew`/`.sypsave`), `syp verify`, `syp doctor` | Updates dürfen Nutzeranpassungen nicht zerstören; Manipulation/Beschädigung erkennen |
| Trigger-System (ldconfig, Icons, initramfs, GRUB …) | Pakete brauchen Nacharbeiten (ldconfig, Icons, initramfs …), die sonst Paket-Hooks erledigen |
| Skripte fremder Pakete standardmäßig aus, setuid-Bits entfernt | Sicherheit: fremde Maintainer-Skripte laufen als root |
| Firewall (nftables, eingehend gesperrt), SELinux enforcing, wöchentliches fstrim | sichere und flotte Grundkonfiguration |
| Eigene Btrfs-Subvolumes für KI-Modelle | mehrere GB pro Modell nicht in jedem Snapshot |
| Live-Boot mit Bildschirmleser, „sichere Grafik“, Reduzierte Bewegung | Barrierefreiheit und Hardware-Kompatibilität ab dem ersten Start |
| Farbneutraler „Studio“-Modus, ICC-Workflow, Tablet-Treiber-Erkennung | kreative Arbeit: farbtreue Darstellung, Stiftgeräte |
| `symfonos-hwsetup` (NVIDIA, ROCm/CUDA für den Assistenten, Huion/XP-Pen) | Treiber automatisch passend zur Hardware |
| Update-Hinweise (Timer + Benachrichtigung), tägliches `syp sync` | Updates sichtbar, ohne ungefragt zu installieren |
| Lizenzbericht, CI mit Tests/Lint/ISO/Repo/Release | Nachvollziehbarkeit, Lizenz-Compliance, reproduzierbare Releases |
| Handbuch (12 Kapitel) | Grundlage für Nutzer und für die RAG-Suche des Assistenten |
