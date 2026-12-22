"""Befehlsvorschläge erkennen, Risiko einstufen, nur nach Bestätigung ausführen."""
from __future__ import annotations

import json
import os
import pty
import re
import shlex
import shutil
import signal
import subprocess
import sys
import unicodedata
from dataclasses import dataclass

# Programme, die nur lesen, egal mit welchen Argumenten (Ausnahmen: CHANGING_OPTIONS)
READ_ONLY = {"journalctl", "df", "du", "free", "lsblk", "lspci", "lsusb", "uname", "ping", "cat", "ls", "grep",
             "zramctl", "pw-top", "groups", "id", "findmnt", "sensors", "inxi", "uptime", "which", "file", "head",
             "tail"}
# Programme mit lesenden und ändernden Teilbefehlen: nur was hier steht, gilt als lesend ("" = ohne Teilbefehl,
# * = weitere Angaben dürfen folgen)
READ_ONLY_SUB = {
    "systemctl": {"", "status*", "list-units*", "list-unit-files*", "is-active*", "is-enabled*", "is-failed*", "show*",
                  "cat*", "list-timers*"},
    "syp": {"info*", "search*", "list*", "files*", "owns*", "history*", "doctor", "verify*"},
    "btrfs": {"device stats*", "device usage*", "filesystem show*", "filesystem df*", "filesystem usage*",
              "filesystem du*", "subvolume list*", "subvolume show*"},
    "nmcli": {"", "device", "device status", "device show*", "device wifi", "device wifi list*", "connection",
              "connection show*", "general", "general status"},
    "ip": {"addr", "address", "a", "link", "route", "r", "neigh", "addr show*", "address show*", "a show*",
           "link show*", "route show*", "neigh show*"},
    "hostnamectl": {"", "status"}, "timedatectl": {"", "status", "show", "timesync-status", "list-timezones"},
    "localectl": {"", "status", "list-locales", "list-keymaps"},
    "loginctl": {"", "list-sessions", "list-users", "session-status*", "user-status*", "show-session*", "show-user*"},
    "pactl": {"info", "list*", "stat", "get-default-sink", "get-default-source"},
    "wpctl": {"status", "inspect*", "get-volume*"},
    "rfkill": {"", "list"},
}
# Optionen, mit denen auch ein sonst lesendes Programm etwas verändert
CHANGING_OPTIONS = {
    "journalctl": ("--vacuum", "--rotate", "--flush", "--sync", "--relinquish", "--smart-relinquish", "--update-catalog",
                   "--setup-keys"),
    "zramctl": ("-r", "--reset", "-f", "--find", "-s", "--size"), "sensors": ("-s", "--set"),
    "file": ("-C", "--compile"), "inxi": ("-U", "--update"),
}
_CMD = r"(?:^|[\s;&|(/'\"`])"          # Anfang eines Befehlsworts, auch nach sudo, in Verkettungen und mit Pfad
_DISK = r"/dev/(?!null\b|stdout\b|stderr\b|tty\b|zero\b|fd/)"
DANGER = [_CMD + r"rm\s", _CMD + r"(?:shred|wipefs|mkfs[\w.]*|blkdiscard|parted|[cs]?fdisk|c?gdisk|sgdisk|truncate)\b",
          r"\bfind\b.*\s-(?:delete|exec\w*|ok\w*)\b", r"\bdd\b.*\bof=" + _DISK, r">\s*" + _DISK, r"\btee\b.*\s" + _DISK,
          r"\bmv\b.*\s/dev/null", r"\bcryptsetup\b.*\b(?:luksFormat|reencrypt|erase|luksErase|luksKillSlot|luksRemoveKey)",
          r"\bbtrfs\s+(?:subvolume|su\w*)\s+del", r"\bsnapper\b.*\bdelete\b",
          r"\bchmod\s+(?:-\S+\s+)*-\w*R\w*\s+(?:-\S+\s+)*\S+\s+/", r"\bch(?:own|grp)\s+(?:-\S+\s+)*-\w*R\b.*\s/(?:\s|\w+/?(?:\s|$)|$)",
          r"\b(?:curl|wget)\b.*\|\s*(?:sudo\s+)?\w*sh\b", r"\b\w*sh\b.*<\(\s*(?:curl|wget)\b",
          r"\b\w*sh\s+-c\b.*\$\(\s*(?:curl|wget)\b", r":\(\)\s*\{",
          r"\bsyp\b.*--(?:allow-unsigned|trust-scripts|cascade)", r"\bsyp\b.*\brollback\b.*--system",
          r"\bsystemctl\b.*\b(?:mask|disable)\b.*\b(?:sddm|NetworkManager|systemd)"]
SHELLS = {"", "bash", "sh", "shell", "zsh", "console"}
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([\w+-]*)")


def clean(text: str) -> str:
    """Steuerzeichen entfernen: Escape-Folgen aus Logs oder Antworten könnten im Terminal etwas anderes vortäuschen."""
    return "".join(c for c in text if c in "\n\t" or not _hidden(c))


def _hidden(c: str) -> bool:
    return unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp")   # auch unsichtbare und schreibrichtungsändernde Zeichen


@dataclass
class Proposal:
    command: str
    risk: str            # lesend | ändernd | gefährlich
    problem: str = ""    # warum er nicht ausgeführt werden kann (erfundener Befehl, Platzhalter)

    @property
    def needs_strong_confirm(self) -> bool:
        return self.risk == "gefährlich"


def classify(cmd: str) -> str:
    if any(re.search(p, cmd) for p in DANGER):
        return "gefährlich"
    if re.search(r"[;&|<>`\n]|\$\(", cmd.replace("2>&1", "")):
        return "ändernd"            # Verkettung/Umleitung nie als harmlos werten
    try:
        argv = shlex.split(cmd)
    except ValueError:
        return "gefährlich"
    if not argv:
        return "ändernd"
    prog, args = argv[0], argv[1:]
    if any(a.startswith(o) for a in args for o in CHANGING_OPTIONS.get(prog, ())):
        return "ändernd"
    if prog in READ_ONLY:
        return "lesend"
    if prog in READ_ONLY_SUB:
        words = " ".join(a for a in args if not a.startswith("-"))
        for sub in READ_ONLY_SUB[prog]:
            if words == sub.rstrip("*") or (sub.endswith("*") and words.startswith(sub[:-1] + " ")):
                return "lesend"
    return "ändernd"


def extract(text: str) -> list[Proposal]:
    """Befehle aus abgeschlossenen Shell-Blöcken. Andere Blöcke (Ausgaben, Konfiguration) und der Text dazwischen
    sind keine Vorschläge."""
    out, fence, shell, lines = [], None, False, []
    for line in text.splitlines():
        m = _FENCE.match(line)
        if fence is None:
            if m:
                fence, shell, lines = m[1], m[2].lower() in SHELLS, []
        elif m and m[1].startswith(fence) and not m[2]:
            if shell:
                out += _commands(lines)
            fence = None
        else:
            lines.append(line)
    return out


def _commands(lines: list[str]) -> list[Proposal]:
    out = []
    for line in re.sub(r"\\\n\s*", "", "\n".join(lines)).split("\n"):    # fortgesetzte Zeilen (\\ am Ende) verbinden
        line = line.strip().removeprefix("$ ").strip()
        # Unsichtbares im Befehl: angezeigt würde etwas anderes als ausgeführt – gar nicht erst vorschlagen
        if line and not line.startswith("#") and not any(_hidden(c) for c in line.replace("\t", " ")):
            out.append(Proposal(line, classify(line), problem(line)))
    return out


# Befehle von syp für Nutzer (csrc/syp/main.c; tests/test_assist.py vergleicht)
SYP_COMMANDS = {"sync", "install", "in", "remove", "rm", "upgrade", "up", "audit", "autoremove", "search", "s", "info",
                "list", "ls", "files", "owns", "verify", "history", "rollback", "clean", "doctor"}


def problem(cmd: str) -> str:
    """Kleine Sprachmodelle erfinden Befehle und lassen Platzhalter stehen: das gar nicht erst ausführen."""
    if re.search(r"<[^<>\s/|&;][^<>|&;]*>|\[[A-ZÄÖÜ][\w-]+\]|…|\.{3}(?=\s|$)|\bpfad/zu\b|/path/to\b", cmd):
        return "Platzhalter zuerst durch die richtige Angabe ersetzen"
    try:
        argv = shlex.split(cmd)
    except ValueError:
        return "Anführungszeichen passen nicht zusammen"
    while argv and (argv[0] in ("sudo", "pkexec", "env") or re.match(r"\w+=", argv[0])):
        argv.pop(0)
    if not argv or not re.fullmatch(r"[\w./+-]+", argv[0]):
        return ""                                   # Shell-Konstrukt: nicht zu beurteilen
    if shutil.which(argv[0], path=os.environ.get("PATH", "") + ":/usr/sbin:/sbin") is None and \
            subprocess.run(["bash", "-c", 'type -t -- "$1"', "-", argv[0]], capture_output=True).returncode:
        return f"»{argv[0]}« gibt es auf diesem Rechner nicht"
    words = [a for a in argv[1:] if not a.startswith("-")]
    if argv[0] == "syp" and words and words[0] not in SYP_COMMANDS:
        return f"syp kennt »{words[0]}« nicht"
    return ""


def confirm_cli(p: Proposal, ask=input) -> bool:
    """Ausdrückliche Bestätigung; gefährliche Befehle verlangen das Wort AUSFÜHREN."""
    print(f"\n  Vorschlag ({p.risk}): {p.command}")
    try:
        if p.needs_strong_confirm:
            print("  ⚠ Dieser Befehl kann Daten unwiderruflich verändern.")
            return ask("  Zum Ausführen exakt AUSFÜHREN eingeben: ").strip() == "AUSFÜHREN"
        return ask("  Ausführen? [j/N] ").strip().lower() in ("j", "ja", "y", "yes")
    except (EOFError, KeyboardInterrupt):     # keine Antwort ist keine Zustimmung
        print()
        return False


def run(cmd: str, timeout: int | None = 120, max_chars: int = 6000) -> tuple[int, str]:
    """Führt einen bestätigten Befehl ohne Terminal aus und sammelt die Ausgabe (für lesende Befehle).

    Er bekommt keine Eingabe: eine Rückfrage, die niemand sieht, würde sonst bis zur Zeitüberschreitung warten."""
    p = subprocess.Popen(["bash", "-c", cmd], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
    try:
        out, _ = p.communicate(timeout=timeout)
        return p.returncode, clean(out).strip()[-max_chars:]
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)      # auch Kindprozesse beenden
        out, _ = p.communicate()
        return 124, (clean(out).strip()[-max_chars:] + f"\nNach {timeout} s abgebrochen").strip()


def run_in_terminal(cmd: str, max_chars: int = 6000) -> tuple[int, str]:
    """Führt einen bestätigten Befehl im aktuellen Terminal aus: Passwortabfrage und Rückfragen (sudo, syp) sind
    sichtbar und beantwortbar, die Ausgabe wird mitgeschrieben. Ohne Zeitgrenze, damit kein Update abgewürgt wird."""
    seen = bytearray()

    def read(fd: int) -> bytes:
        data = os.read(fd, 4096)
        seen.extend(data)
        return data

    status = pty.spawn(["bash", "-c", cmd], read)
    text = re.sub(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])", "", seen.decode(errors="replace"))
    lines = (line.rstrip("\r").rsplit("\r", 1)[-1] for line in text.split("\n"))     # Fortschrittsbalken: nur der Endstand
    return os.waitstatus_to_exitcode(status), clean("\n".join(lines)).strip()[-max_chars:]


def run_cli(p: Proposal) -> tuple[int, str]:
    if p.risk == "lesend" or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return run(p.command, 120 if p.risk == "lesend" else None)
    return run_in_terminal(p.command)


def main(argv: list[str] | None = None) -> int:
    """Für das Fenster (gui.py): Befehl in einem eigenen Terminalfenster ausführen, Ergebnis in eine Datei."""
    cmd, result = argv or sys.argv[1:]
    print(f"$ {cmd}\n", flush=True)
    code, out = run_in_terminal(cmd)
    with open(result, "w") as f:
        json.dump([code, out], f)
    try:
        input(f"\n[Exit {code}] Eingabetaste schließt das Fenster.")
    except (EOFError, KeyboardInterrupt):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
