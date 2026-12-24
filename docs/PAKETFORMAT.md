# Paketformat `.syp` und Paketmanager `syp`

## Aufbau einer `.syp`-Datei
Unkomprimiertes POSIX-tar (PAX) mit exakt vier Einträgen in fester Reihenfolge:

| Eintrag | Inhalt |
|---|---|
| `.SYPINFO.json` | Metadaten (kanonisches JSON, sortierte Schlüssel) |
| `.FILES.json` | Dateiliste: `path`, `type` (file/dir/link), `mode`, `size`, `sha256`, `target` |
| `data.tar.zst` | Nutzdaten relativ zu `/`; uid/gid 0, mtime = `SOURCE_DATE_EPOCH` → reproduzierbar |
| `.SIGNATURE.json` | `{"key_id", "alg": "ed25519", "sig"}` über `"syp-v1\n" + sha256(info) + sha256(files) + sha256(data)` |

Beim Entpacken werden abgelehnt: absolute Pfade, `..`, Pfade hinter Symlinks, Geräte/FIFOs/Hardlinks, nicht in `.FILES.json` deklarierte Einträge. Jede Datei wird gegen ihre Prüfsumme kontrolliert.

## Metadaten (`.SYPINFO.json`)
```json
{
  "format": 1, "name": "krita", "version": "1:5.2.9-1", "arch": "x86_64",
  "summary": "...", "description": "...", "license": "GPL-3.0-or-later", "url": "...",
  "depends": ["qt6-base>=6.6", "so:libGL.so.1", "python | python-minimal"],
  "optdepends": ["krita-plugin-gmic"], "provides": ["so:libkritaui.so.18"],
  "conflicts": ["krita-git"], "replaces": [], "backup": ["etc/krita.conf"],
  "groups": [], "categories": ["Graphics", "RasterGraphics"],
  "scripts": {"post_install": "...", "pre_remove": "..."},
  "origin": {"format": "arch", "source_version": "5.2.9-1", "scripts_reviewed": true},
  "installed_size": 123456789, "build_date": 1760000000
}
```
- **Versionen**: `epoch:version-release`, Vergleich wie rpm/pacman (`1.0rc1 < 1.0 < 1.0.1`, `~` aus deb/rpm wird zu Vorabversion).
- **Abhängigkeiten**: `name`, `name<op>version` (`= >= <= < >`), Alternativen mit `|`, virtuelle Namen über `provides` (inkl. `so:<soname>`).
- **Skripte**: `pre/post_install`, `pre/post_upgrade`, `pre/post_remove` (sh). Umgebung: `SYP_NEW_VERSION`, `SYP_OLD_VERSION`. Skripte konvertierter Pakete laufen nur, wenn `scripts_reviewed` gesetzt ist oder `--trust-scripts` angegeben wird. `post_install`/`post_upgrade` laufen erst, wenn alle Pakete der Transaktion entpackt sind (danach die Trigger).

## Repository
```
<repo>/index.json.zst          signierter Index: {name, arch, generated, packages:[{info, file, sha256, size}]}
<repo>/index.json.zst.sig      Ed25519-Signatur
<repo>/pool/<a>/<paket>.syp
```
Vertrauen: `/etc/syp/keys/*.pub` (Paket `symfonos-keyring`). `syp sync` verwirft Indizes mit falscher Signatur. Jedes heruntergeladene Paket muss die Prüfsumme aus dem signierten Index **und** eine gültige eigene Signatur haben.

## Abhängigkeitsauflösung
Backtracking-Solver: Kandidaten sortiert nach installierter Version, Namensgleichheit, neuester Version und Repo-Priorität. Konflikte führen zum Zurücksetzen und zur nächsten Alternative. Ersetzt ein Upgrade ein Paket, werden danach alle Rückwärtsabhängigkeiten erneut geprüft und bei Bedarf mit aktualisiert. Fehlermeldungen nennen die fehlende Abhängigkeit und wer sie benötigt.

## Transaktion
1. Pakete laden, Index-Prüfsumme + Signatur prüfen
2. Topologisch sortieren, Dateikonflikte prüfen (gegen DB und unverwaltete Dateien)
3. Platzprüfung, Btrfs-Snapshot `/.snapshots/syp-<Zeit>-pre` (die letzten 10 bleiben), Historieneintrag `running`
4. Entfernen → Entpacken in Staging → atomar platzieren (`rename`, Fallback copy+replace bei EXDEV) → alte Dateien entfernen → DB
5. Konfigdateien (`backup`): unverändert → ersetzen; lokal geändert → `.sypnew`; beim Entfernen geändert → `.sypsave`
6. SELinux-Kontexte der geänderten Dateien noch einmal setzen (restorecon; gekennzeichnet sind sie schon seit dem Auspacken im Staging-Ordner, damit Dienste auch während eines langen Updates starten), Trigger einmalig (ldconfig, systemd, Icons, Schriften, MIME, depmod, initramfs per dracut, GRUB)
7. Historie `done`

## Updates und Rollbacks
- `syp upgrade`: sync + Solver mit `name>=installiert`; Downgrades nur per Rollback.
- `syp rollback [tx]`: stellt den Paketzustand vor `tx` aus dem Cache (Standard: 3 Versionen je Paket) oder dem Repo wieder her – als neue, selbst wieder umkehrbare Transaktion.
- Schutz des Basissystems: Kein Befehl entfernt `symfonos-base` oder ein Paket, das es direkt braucht, auch nicht `remove --cascade` oder der Rollback der Installation selbst. Erlaubt ist nur der Austausch gegen ein Paket, das dieselbe Abhängigkeit erfüllt.
- `syp rollback --system [tx]`: Btrfs-Snapshot vor `tx` wird zum neuen `@` (`/usr/lib/syp/btrfs-rollback`, wirksam nach Neustart; der alte Stand bleibt als `@.vor-rollback-<Zeit>`) – erfasst auch Konfigurationsänderungen außerhalb von syp.
- `syp doctor`: unterbrochene Transaktionen, verletzte Abhängigkeiten, Schlüssel, veraltete Repos, offene `.sypnew`.

## Bau-Rezept (`SYPBUILD.toml`)
Implementierung: `csrc/lib/build.c`; Beispiele unter `distro/recipes/`.

```toml
[package]
name = "openssl"
version = "3.5.2-1"
summary = "TLS/SSL und Kryptographie"
license = "Apache-2.0"                      # SPDX
depends = ["glibc", "zlib", "crypto-policies"]
makedepends = ["perl"]                      # nur zum Bauen, nicht im Paket
provides = ["so:libssl.so.3"]
backup = ["etc/ssl/openssl.cnf"]            # nie still überschreiben (.sypnew)
security = ["CVE-2025-9230"]                # behobene Lücken → syp audit, upgrade --security

[[source]]
url = "https://github.com/openssl/openssl/releases/download/openssl-3.5.2/openssl-3.5.2.tar.gz"
sha256 = "c53a47e5…"                        # Pflicht; "TODO" füllt `syp sums` bzw. die CI
# Signiert das Projekt seine Archive, steht der Schlüssel in distro/source-keys.toml (nicht im Rezept):
# jede neue Version braucht dann eine gültige Signatur davon (tools/source-sigs.py, CI)
[[source]]
path = "@/distro/security/crypto/openssl.cnf"   # "@/" = Wurzel dieses Repositorys

[build]
style = "autotools"                         # autotools | make | meson | cmake | python | perl | meta
configure_flags = "--openssldir=/etc/ssl"
post_install = 'install -m644 "$SRCDIR/openssl.cnf" "$DESTDIR/etc/ssl/openssl.cnf"'
# oder eigene Schritte: prepare / build / check / package (bash)

[options]
strip = true
hardening = "strict"                        # strict (Standard) | warn | off; warn/off nur mit Begründung
hardening_reason = ""
network = false                             # true: Bauschritte dürfen ins Netz (nur mit Grund)
autodeps = true                             # false: keine Abhängigkeiten aus gelinkten Bibliotheken

[scripts]
post_upgrade = "/usr/bin/update-crypto-policies"
```

Umgebung der Schritte: `SRCDIR`, `S` (entpackte Hauptquelle), `DESTDIR`, `RECIPEDIR`, `PKGNAME`, `PKGVER`,
`PKGREL`, `CFLAGS`/`LDFLAGS` (gehärtet), `MAKEFLAGS`, `NPROC`, `SOURCE_DATE_EPOCH`.

Die Schritte laufen **ohne Netz**: syp lädt und prüft die Quellen vorher und startet jeden Schritt in einem
eigenen Netz-Namensraum, in dem nur `lo` existiert. Ein Bau kann so nichts nachladen, was nicht im Rezept steht.
Geht das nicht (kein Namensraum möglich), warnt syp und baut mit Netz; `SYP_BUILD_NET=strict` macht daraus
einen Fehler (so im Bootstrap), `SYP_BUILD_NET=on` schaltet die Isolation ab.

Nach `package` räumt `syp build` auf: libtool-Archive (`.la`) fallen weg, ELF-Dateien werden gestrippt
(`strip = false` schaltet das ab), und die Kopfzeilen von ar-Archiven (`.a`) werden deterministisch gemacht
(Zeit, uid, gid 0, Modus 644 – wie `ar D`), damit ein Paket nicht vom ar der Bauumgebung abhängt.

Danach prüft `syp build` jede ELF-Datei (PIE, RELRO, BIND_NOW, NX-Stack, TEXTREL, RPATH) und
alle Dateirechte (beschreibbar für alle → Fehler, setuid/setgid → Übersicht). Das Ergebnis steht
im Paket unter `origin.hardening`.

Danach trägt `syp build` für jede gelinkte Bibliothek (`DT_NEEDED`), die das Paket nicht selbst mitbringt, das
Paket als Abhängigkeit ein, dem `usr/lib/<soname>` in der Bauumgebung gehört („Abhängigkeiten aus gelinkten
Bibliotheken: …“). Configure-Skripte schalten Funktionen ein, sobald eine Bibliothek in der Bauumgebung liegt
(systemd und libseccomp, file und libseccomp); ohne diesen Schritt fehlte sie später auf Systemen, die nur
die Abhängigkeiten installieren. Soll eine solche Funktion nicht ins Paket, schaltet das Rezept sie ab
(groff `--without-x`), statt die Abhängigkeit zu verschweigen.

Bauen: `syp build REZEPT -k SCHLÜSSEL` (`--chroot WURZEL` für einen isolierten Bau), alle Rezepte
in Abhängigkeitsreihenfolge mit `syp buildall distro/recipes --repo REPO`. Index ansehen:
`syp repo-show REPO --pub SCHLÜSSEL.pub`.

`buildall` überspringt Pakete, die schon im Pool liegen, und baut sie nur in drei Fällen neu: mit einem
fremden Schlüssel signiert, Dateien außerhalb von `/usr` (vor dem usr-merge) oder eine ältere Bau-Revision.
Die Bau-Revision (`SYP_BUILD_REV` in `csrc/lib/build.h`, im Paket `origin.build_rev`, fehlt sie: 1) wird
erhöht, wenn sich bei gleichem Rezept der Paketinhalt ändert (Vorlagen, Standardoptionen). So entspricht das
Repo dem, was die Rezepte heute ergeben. Scheitert ein solcher Neubau, bleibt das bisherige Paket liegen
(„Neubau fehlgeschlagen … alte Pakete behalten“) und Abhängige bauen weiter. Installierte Systeme bekommen
neu gebaute Pakete gleicher Version nicht als Update, nur neue Installationen und Abbilder.
