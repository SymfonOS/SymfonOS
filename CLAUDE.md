# CLAUDE.md – Übergabe für Agents

Diese Datei liest ein neuer Claude-Agent automatisch. Sie fasst zusammen, wie das Projekt
aufgebaut ist, wie gearbeitet wird und was offen ist. Mit dem Nutzer wird **Deutsch** gesprochen.

## Was ist symfonOS

Eigenständige Quellcode-Linux-Distribution für kreative Arbeit (Überblick in `README.md`).
Eigenes Paketsystem `syp` (C, `csrc/`), Toolchain nach LFS, über 600 Rezepte in `distro/recipes/`,
KDE Plasma 6, SELinux, Secure Boot, Prüfungsmodus mit cog und Safe Exam Browser.

| Pfad | Inhalt |
|---|---|
| `csrc/` | `syp` (Paketmanager), `syp-convert`, gemeinsame Bibliothek (`lib/crypto.c` u. a.) |
| `src/` | Python-Frontends: Store, Design-Center, Assistent, Konverter-GUI, gemeinsame UI |
| `distro/recipes/` | Paketrezepte; `distro/bootstrap/` LFS-Bootstrap; `distro/installer/`, `distro/security/`, `distro/selinux/` |
| `distro/source-keys.toml` | Upstream-GPG-Schlüssel je Paket (geprüft von `tools/source-sigs.py`) |
| `distro/needles/` | Referenzausschnitte für den Bildvergleich im Desktop-Test (`tools/needle.py`) |
| `exam/` | Prüfungsmodus (`symfonos-exam`) |
| `system/`, `desktop/` | Dateien, die ins System bzw. in den Desktop kommen |
| `tools/` | CI-/Release-Werkzeuge (vm-test, nachbau, promote, karma-page, desktop-recipes …) |
| `tests/` | pytest-Suite |
| `docs/` | `QUALITAET.md` (mit **»Offene Punkte«**), `SICHERHEIT.md`, `RISIKEN.md`, `SEB.md`, `DESKTOP.md`, `APPS.md`, `PAKETFORMAT.md`, `handbuch/` |

## Lokal testen

```sh
QT_QPA_PLATFORM=offscreen SYP_SKIP_BUILD=1 python3 -m pytest -q -p no:cacheprovider tests
make lint
```
Letzter Stand (02.01.2027): 277 bestanden, 2 übersprungen.

Regeln für Änderungen an Paketen:
- Jede Änderung an einem Rezept oder einer lokalen Quelle braucht eine **Versions- bzw. Revisionserhöhung** (`rel`),
  sonst baut die CI nicht neu bzw. der Nachbau weicht ab.
- Nach Änderungen an lokalen Quellen: `python3 tools/local-sources.py` (aktualisiert Prüfsummen).
- Die Desktop-Rezepte werden **generiert**: Änderungen in `tools/desktop-recipes.py`, nicht in den erzeugten Dateien.

## Git- und PR-Ablauf

Auf `main` wird nie direkt gepusht. Ablauf:
1. `git fetch origin && git checkout -B <arbeitsbranch> origin/main`
2. Ändern, lokal testen, committen.
3. Pushen. Falls der Remote-Branch schon existiert und nicht vorwärts geht:
   `git merge -s ours origin/<arbeitsbranch> -m merge` und dann pushen.
4. PR anlegen: `gh api repos/SymfonOS/SymfonOS/pulls -f title=… -f head=<arbeitsbranch> -f base=main -f body=…`
5. Auf den Check-Run **`test`** warten: `gh api repos/SymfonOS/SymfonOS/commits/<sha>/check-runs`.
6. Ist er grün: Squash-Merge mit `gh api -X PUT repos/SymfonOS/SymfonOS/pulls/<n>/merge -f merge_method=squash`.

Bisher wurde `claude/vigilant-maxwell-hwhr1f` als Arbeitsbranch genutzt. Ein neuer Agent nimmt den Branch,
den ihm seine Sitzung vorgibt.

**GitHub-Zugriff in Claude-Cloud-Sitzungen:** Nur `gh api` mit REST funktioniert. GraphQL und
`gh pr`/`gh run`/`gh release` werden abgewiesen. Einen Lauf abbrechen (`cancel`) lehnt der
Auto-Modus ab, also nicht versuchen.

## CI und Zeitpläne

| Workflow | Datei | Zeitplan (UTC) | Zweck |
|---|---|---|---|
| Bootstrap (aus Quellcode) | `bootstrap.yml` | `41 */6` | Toolchain + alle Pakete bauen, ISOs, Repro-Gate, Eingabe- und Upgrade-Tests, veröffentlicht nach testing |
| VM-Tests | `vm-tests.yml` | nach Bootstrap | Boot, Desktop (Needles), Installation, Update + Rollback, Update vom alten Stand (Basis und Desktop), Plasma-Anmeldung, Audio, **Prüfungsmodus mit cog und SEB** |
| CI | `ci.yml` | `17 3` + PRs | pytest, lint (Check-Run `test`) |
| Karma-Seite | `karma-page.yml` | `23 */3` | GitHub-Pages-Seite für Karma/Freigaben testing → stable |
| Quellsignaturen | `quellsignaturen.yml` | `23 4 * * 1` | Upstream-GPG-Prüfung aller Pakete |
| Updates | `updates.yml` | `47 4 * * 1` | veraltete Pakete gegen Upstream-Tags (`tools/upstream-updates.py`); rot = Sicherheitsupdate fehlt |
| Nachbau | `nachbau.yml` | `37 3 * * 3` | unabhängiger Nachbau (Umgebung aus testing, Vergleich mit stable); Eingabe `pakete` |
| Nachbau-Berichte | `nachbau-berichte.yml` | Issues | wertet Nachbau-Berichte Dritter aus |
| Modell-Pins | `modell-pins.yml` | `17 5 * * 2` | prüft die festgelegten KI-Modelle des Assistenten |

Nützliche Befehle:
```sh
# letzte Läufe
gh api 'repos/SymfonOS/SymfonOS/actions/runs?per_page=15' \
  -q '.workflow_runs[]|[.id,.name,.event,.status,.conclusion,.created_at]|@tsv'
# Bootstrap von Hand starten (nur wenn keiner läuft oder wartet)
gh api -X POST repos/SymfonOS/SymfonOS/actions/workflows/bootstrap.yml/dispatches -f ref=main
# fehlgeschlagene Jobs einmal neu starten (nur bei Infrastrukturfehlern vor dem ersten Test)
gh api -X POST repos/SymfonOS/SymfonOS/actions/runs/<id>/rerun-failed-jobs
# Paketversion in stable bzw. testing
gh api repos/SymfonOS/SymfonOS/releases/tags/repo-x86_64 -q '.assets[].name' | grep <paket>
gh api repos/SymfonOS/SymfonOS/releases/tags/repo-x86_64-testing -q '.assets[].name' | grep <paket>
# Nachbau für bestimmte Pakete
gh api -X POST repos/SymfonOS/SymfonOS/actions/workflows/nachbau.yml/dispatches -f ref=main -f 'inputs[pakete]=<paket>'
```

GitHub lässt Bootstrap-Slots oft aus oder startet sie Stunden zu spät. Fehlt ein Slot etwa
2,5 Stunden nach der geplanten Zeit, wird er von Hand gestartet. Kommt der verspätete Lauf
danach doch noch, läuft er einmal doppelt. Das schadet nicht.

Kanäle: Die CI veröffentlicht nach **testing** (`repo-x86_64-testing`). `tools/promote.py` hebt Pakete
nach 7 Tagen nach **stable** (`repo-x86_64`), Sicherheitsupdates sofort samt allem, was sie dafür brauchen.

Große Pakete (Qt WebEngine, WebKit, Krita) passen nicht in eine Etappe: Der Bootstrap hört nach 250 bis 270 Minuten
auf, sichert den Zwischenstand (Release `bootstrap-state`, mit ccache), und der nächste Lauf baut weiter. Ein solcher
Lauf ist grün, veröffentlicht aber nichts.

## Arbeitsweise, die der Nutzer will

- Selbstständig weiterarbeiten, bis alles fertig ist, ohne ständig nachzufragen. Nicht nur prüfen,
  sondern offene Punkte wirklich umsetzen: Änderung + Tests + PR + Merge.
- Auf das Usage-Limit achten: Bei 95 % oder mehr warten, bis es zurückgesetzt ist.
- Sicherheit hat Vorrang: Niemand soll etwas tun können, das schadet. Keine Abkürzungen,
  die Signatur- oder Prüfketten schwächen. Zum Beispiel wurde der Test-Override `SYP_TODAY`
  bewusst entfernt.
- Kurz auf Deutsch berichten, was erledigt wurde.
- Fehlerbehebung: Ursache finden, nicht „Flake“ sagen; Tests nie abschalten.

Routine pro Durchgang:
1. Letzte Läufe ansehen. Abgeschlossene Bootstrap- und VM-Test-Läufe auswerten: Repro-Gate,
   Eingabetest, Upgrade-Tests, Prüfungsmodus mit cog und SEB.
2. Fehlende Slots von Hand starten. Fehler über PR beheben.
3. Am nächsten offenen Punkt weiterarbeiten.

## Stand bei der Übergabe (28.12.2026)

- Seit dem 22.12. erledigt: Rückstand bei Sicherheitsupdates (Kernel 6.18, WebKit 2.54.6, Qt WebEngine 6.140.1,
  libjxl 0.13.0, bubblewrap 0.13.0 u. a.), Reserve-Kernel mit automatischem Rückfall, Kernel-Update- und
  Update-Test vom alten Stand in der CI, mehrere SELinux-Fehler (LUKS-Sticks, Abbilder, Pipes über den System-Bus).
  Einzelheiten: `git log` und `docs/QUALITAET.md`.
- Bootstrap 52182338456 (28.12.) grün: 649 Pakete in testing, 631 in stable, Stichprobe 12 von 12 reproduzierbar.
- Der Workflow »Updates« ist rot, solange `bubblewrap` 0.13.1 fehlt: Das Tag hat ein anderer Betreuer signiert,
  dessen Schlüssel nicht eingetragen ist. Es enthält keine Sicherheitskorrektur.

### Offen und selbst machbar
- Punkte unter `docs/QUALITAET.md` → »Offene Punkte« und `docs/SEB.md`, z. B. ein allgemeiner ABI-Vergleich (libabigail).
- Quellsignaturen per `tools/source-sigs.py discover` für Pakete ohne Eintrag in `distro/source-keys.toml`
  (Stand 394 von 649).
- Pakete, deren Quellen auf gitlab.freedesktop.org liegen (libinput, pipewire, wireplumber, wayland, wlroots):
  Der Host ist im Netz der Cloud-Umgebung gesperrt.
- Läufe weiter beobachten und Fehler beheben.

### Nur der Nutzer kann das
- GitHub Pages aktivieren (für die Karma-Seite).
- Doppeltes Ruleset aufräumen (»main schützen« und »main schützen1«).
- Actions erlauben, PRs zu erstellen (Repo-Einstellungen → Actions → Workflow permissions).
- Den Offline-Root-Schlüssel erzeugen und sicher verwahren (Anleitung: `docs/SICHERHEIT.md`, `syp certify`).
- Neue Signaturschlüssel freigeben: Neuere Fassungen von `libseccomp`, `tpm2-tss` und `xl2tpd` haben andere
  Betreuer signiert als die eingetragenen. Bis dahin bleiben die alten Fassungen.
- Auf echter Hardware testen, auch eine echte Prüfung mit dem Safe Exam Browser.

### Von hier aus nicht machbar
- OpenConnect für plasma-nm (siehe `docs/DESKTOP.md`).
- Nachbauten durch Dritte: Sie müssen von außen kommen.
- Eigene Karma-Anmeldung: Das bräuchte einen eigenen Server.
- Pakete, deren Upstream weder Archive noch Tags signiert.
