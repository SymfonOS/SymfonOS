#!/usr/bin/env python3
"""symfonOS in einer QEMU-VM bedienen und ansehen – ein Befehl je Schritt, die VM läuft dazwischen weiter.

    vm.py up ISO [--name N] [--firmware direct|uefi|bios]   VM starten (ohne ISO: von der Platte der VM)
    vm.py wait --desktop | --drawn | --changed PNG | --serial RE | --text RE | --cmd CMD | --still SEK   [--timeout SEK]
                                   --still: SEK Sekunden ohne sichtbare Änderung (Cursor und Uhr zählen nicht)
                                   --drawn: grafisches Bild ist da (nicht schwarz) und steht still
                                   --changed: Bild weicht deutlich vom Bild PNG ab (Fenster offen) und steht still
    vm.py shot [NAME]              Bildschirmfoto (PNG), gibt den Pfad aus
    vm.py text                     Text auf dem Bildschirm (Texterkennung)
    vm.py key alt-f2 ret ...       Tasten;   vm.py type "Text" [--enter]
    vm.py click X Y [--right|--double]   Pixel wie im Bildschirmfoto;   vm.py drag X1 Y1 X2 Y2
    vm.py run CMD                  Befehl als root im Gast (serielle Shell), Ausgabe und Exit-Code
    vm.py app CMD                  Programm in der Desktop-Sitzung starten
    vm.py push DATEI ZIEL / pull DATEI ZIEL      Dateien in den Gast / aus dem Gast
    vm.py save NAME / load NAME    Schnappschuss des laufenden Systems (nur --firmware direct)
    vm.py check                    Abstürze, fehlgeschlagene Dienste, SELinux-Verweigerungen
    vm.py sheet                    alle Bildschirmfotos als eine Übersicht
    vm.py status / down [--delete]

Zustand, Protokolle und Bilder: $SYMFONOS_VM_DIR (Standard /var/tmp/symfonos-vm)/NAME.
"""
import argparse
import base64
import contextlib
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
import uuid
from pathlib import Path

BASE = Path(os.environ.get("SYMFONOS_VM_DIR") or "/var/tmp/symfonos-vm")
REPO = Path(__file__).resolve().parents[3]
OVMF = [("/usr/share/OVMF/OVMF_CODE_4M.fd", "/usr/share/OVMF/OVMF_VARS_4M.fd"),
        ("/usr/share/OVMF/OVMF_CODE.fd", "/usr/share/OVMF/OVMF_VARS.fd")]
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Z0-9]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\r")
DRAWN = 60_000       # Byte: ein schwarzes Bild oder reiner Text ist als PNG kleiner, eine Oberfläche größer
# Die Debug-Shell läuft unter SELinux als initrc_t; ein angemeldeter Mensch ist unconfined_t
UNCONFINED = "unconfined_u:unconfined_r:unconfined_t:s0-s0:c0.c1023"
# Emuliert ohne AVX: QEMU liest bei »vpmaskmov« auch ausgeblendete Felder und meldet einen Speicherfehler, den es auf
# echten CPUs nicht gibt (geprüft 22.12.2026); damit stürzten KWin (Qt, llvmpipe) und Plasma ab
CPU_TCG = "max,avx=off,avx2=off"
CRASH = r"Kernel panic|emergency mode|segfault at|general protection fault|Oops|BUG:|dumped core"

# Zeichen → QEMU-Tasten (qcode); Buchstaben und Ziffern stehen nicht in der Tabelle
US = {" ": "spc", "-": "minus", "_": "shift-minus", "=": "equal", "+": "shift-equal", ",": "comma",
      "<": "shift-comma", ".": "dot", ">": "shift-dot", "/": "slash", "?": "shift-slash", ";": "semicolon",
      ":": "shift-semicolon", "'": "apostrophe", '"': "shift-apostrophe", "[": "bracket_left",
      "]": "bracket_right", "{": "shift-bracket_left", "}": "shift-bracket_right", "\\": "backslash",
      "|": "shift-backslash", "`": "grave_accent", "~": "shift-grave_accent", "\n": "ret", "\t": "tab",
      **{c: f"shift-{(i + 1) % 10}" for i, c in enumerate("!@#$%^&*()")}}
DE = {" ": "spc", "y": "z", "z": "y", "Y": "shift-z", "Z": "shift-y", "ß": "minus", "?": "shift-minus",
      "\\": "alt_r-minus", "ü": "bracket_left", "Ü": "shift-bracket_left", "+": "bracket_right",
      "*": "shift-bracket_right", "~": "alt_r-bracket_right", "ö": "semicolon", "Ö": "shift-semicolon",
      "ä": "apostrophe", "Ä": "shift-apostrophe", "#": "backslash", "'": "shift-backslash", "<": "less",
      ">": "shift-less", "|": "alt_r-less", ",": "comma", ";": "shift-comma", ".": "dot", ":": "shift-dot",
      "-": "slash", "_": "shift-slash", "@": "alt_r-q", "€": "alt_r-e", "{": "alt_r-7", "[": "alt_r-8",
      "]": "alt_r-9", "}": "alt_r-0", "\n": "ret", "\t": "tab",
      **dict(zip('!"§$%&/()=', (f"shift-{(i + 1) % 10}" for i in range(10))))}
ALIAS = {"enter": "ret", "space": "spc", "altgr": "alt_r", "super": "meta_l", "win": "meta_l", "escape": "esc",
         "del": "delete", "pageup": "pgup", "pagedown": "pgdn"}


def die(msg, code=1):
    print(f"Fehler: {msg}", file=sys.stderr)
    sys.exit(code)


class Guest(Exception):
    """Der Gast antwortet nicht wie erwartet; code wird der Exit-Code (»wait --cmd« versucht es weiter)."""
    def __init__(self, msg, code=1):
        super().__init__(msg)
        self.code = code


class VM:
    def __init__(self, name):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name.startswith("."):
            die(f"ungültiger VM-Name {name!r}")
        self.dir = BASE / name
        self.shots = self.dir / "shots"
        self.state = self.dir / "state.json"

    def __getattr__(self, k):      # Werte aus state.json (pid, layout, firmware …)
        if k.startswith("_") or not self.state.exists():
            raise AttributeError(k)
        return json.loads(self.state.read_text()).get(k)

    def alive(self):
        """Läuft genau unser QEMU noch? (PID kann nach dem Ende neu vergeben sein)"""
        try:
            return str(self.dir / "qmp.sock") in Path(f"/proc/{self.pid}/cmdline").read_text()
        except (OSError, AttributeError):
            return False

    @contextlib.contextmanager
    def lock(self, what, block=True):
        """Je VM nur ein »up« bzw. ein Befehl auf der seriellen Shell zur selben Zeit."""
        with open(self.dir / f"{what}.lock", "w") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | (0 if block else fcntl.LOCK_NB))
            except BlockingIOError:
                die(f"VM {self.dir.name!r} wird gerade schon gestartet")
            yield

    def need(self):
        if not self.alive():
            die(f"VM {self.dir.name!r} läuft nicht (vm.py up …); QEMU-Ausgabe: {self.dir / 'qemu.log'}")

    # --- QMP ---
    def qmp(self, *cmds, timeout=120):
        """QMP-Befehle [(name, argumente)] nacheinander in einer Verbindung; gibt das letzte Ergebnis zurück."""
        self.need()
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(timeout)
            s.connect(str(self.dir / "qmp.sock"))
            f = s.makefile("rw")
            f.readline()                                     # Begrüßung
            res = None
            for name, args in [("qmp_capabilities", None), *cmds]:
                f.write(json.dumps({"execute": name, **({"arguments": args} if args else {})}) + "\n")
                f.flush()
                while True:
                    line = f.readline()
                    if not line:
                        die("QEMU hat die Verbindung beendet")
                    r = json.loads(line)
                    if "error" in r:
                        die(f"QMP {name}: {r['error']['desc']}")
                    if "return" in r:
                        res = r["return"]
                        break
            return res

    def hmp(self, line):
        out = self.qmp(("human-monitor-command", {"command-line": line}), timeout=600)
        if out.strip():
            die(out.strip())

    # --- Bildschirm ---
    def shot(self, label="bild", keep=True):
        self.shots.mkdir(exist_ok=True)
        if keep:
            n = 1 + max((int(m.group(1)) for p in self.shots.glob("*.png")
                         if (m := re.match(r"(\d+)-", p.name))), default=0)
            path = self.shots / f"{n:03d}-{re.sub(r'[^A-Za-z0-9_.-]+', '-', label)}.png"
        else:
            path = self.dir / "aktuell.png"
        self.qmp(("screendump", {"filename": str(path), "format": "png"}))
        return path

    def text(self):
        path = self.shot(keep=False)
        big = self.dir / "ocr.png"       # doppelt so groß: kleine Schrift erkennt tesseract sonst schlecht
        subprocess.run(["convert", str(path), "-colorspace", "Gray", "-resize", "200%", str(big)], check=True)
        r = subprocess.run(["tesseract", str(big), "-", "--psm", "11"], capture_output=True, text=True, check=False)
        return "\n".join(x for x in r.stdout.splitlines() if x.strip())

    # --- Tastatur und Maus ---
    def chord(self, combo):
        keys = [ALIAS.get(k.lower(), k) for k in combo.split("-")]
        ev = [{"type": "key", "data": {"down": d, "key": {"type": "qcode", "data": k}}}
              for d, ks in ((True, keys), (False, keys[::-1])) for k in ks]
        for e in ev:                     # einzeln: der Gast sieht Umschalttaste und Taste in fester Reihenfolge
            self.qmp(("input-send-event", {"events": [e]}))
        time.sleep(self.delay or 0.05)

    def type(self, text):
        table = DE if self.layout == "de" else US
        # erst alles prüfen: sonst steht bei einem unbekannten Zeichen schon der halbe Text im Gast
        if bad := {c for c in text if c not in table and not (c.isascii() and c.isalnum())}:
            die(f"Zeichen {' '.join(sorted(bad))!r} fehlen in der Belegung {self.layout}")
        for c in text:
            if c in table:
                self.chord(table[c])
            else:
                self.chord(f"shift-{c.lower()}" if c.isupper() else c)

    def pointer(self, x, y, *buttons):
        """Zeiger auf Pixel (x, y) setzen, danach die Tastenfolge [(taste, gedrückt)]."""
        w, h = struct.unpack(">II", self.shot(keep=False).read_bytes()[16:24])
        if not (0 <= x < w and 0 <= y < h):
            die(f"({x}, {y}) liegt außerhalb des Bildschirms {w}x{h}")
        ab = [{"type": "abs", "data": {"axis": a, "value": round(v * 32767 / (m - 1))}}
              for a, v, m in (("x", x, w), ("y", y, h))]
        self.qmp(("input-send-event", {"events": ab}))
        for b, down in buttons:
            time.sleep(0.1)
            self.qmp(("input-send-event", {"events": [{"type": "btn", "data": {"button": b, "down": down}}]}))

    # --- serielle Konsole ---
    def serial(self, start=0):
        try:
            return ANSI.sub("", (self.dir / "serial0.log").read_bytes()[start:].decode(errors="replace"))
        except OSError:
            return ""

    def run(self, cmd, timeout=120):
        """Befehl als root in der Debug-Shell auf ttyS1; gibt (Exit-Code, Ausgabe) zurück."""
        self.need()
        with self.lock("run"), socket.socket(socket.AF_UNIX) as s:
            s.connect(str(self.dir / "ser1.sock"))
            s.settimeout(0.5)
            try:
                return self._run(s, cmd, timeout)
            except BaseException:            # auch Strg+C hier: Shell im Gast für den nächsten Befehl freimachen
                with contextlib.suppress(OSError):
                    s.sendall(b"\x03\n")
                raise

    @staticmethod
    def _run(s, cmd, timeout):
        tag, buf = uuid.uuid4().hex[:10], b""
        f, b64 = f"/run/vm-{tag}", base64.b64encode(cmd.encode()).decode()
        end = time.time() + timeout

        def until(pat, limit):
            nonlocal buf
            while time.time() < limit:
                m = re.search(pat, buf, re.S)
                if m:
                    buf = buf[m.end():]
                    return m
                try:
                    d = s.recv(65536)
                    if not d:
                        raise Guest("serielle Verbindung beendet")
                    buf += d
                except socket.timeout:
                    pass
            return None

        def line(x):
            s.sendall(x.encode() + b"\n")

        # »printf %s« trennt die Markierung vom Echo der Eingabe. Mehrere Versuche: ein liegen gebliebener Befehl
        # wird mit Strg+C beendet, und beim Hochfahren gibt es die Shell erst nach einer Weile
        ready, wait = min(end, time.time() + 60), 1
        while time.time() < ready:
            s.sendall(b"\x03")
            time.sleep(0.3)
            line(f"stty -echo; printf 'V%s\\n' M-{tag}")
            if until(rb"VM-" + tag.encode(), min(ready, time.time() + wait)):
                break
            wait = min(10, wait * 2)         # nach Strg+C verschluckt die Shell manchmal die nächste Zeile: bald nochmal
        else:
            raise Guest("keine Root-Shell auf ttyS1 (System noch nicht so weit, oder ohne debug_shell gestartet)", 3)
        for i in range(0, len(b64), 900):                    # Zeilen im tty sind auf 4096 Zeichen begrenzt
            line(f"printf %s {b64[i:i + 900]} >> {f}")
            line(f"printf 'P%s\\n' {i}-{tag}")
            if not until(f"P{i}-{tag}".encode(), end):
                raise Guest("Übertragung in den Gast hängt", 124)
        # Skript über fd 3 (Datei schon gelöscht), stdin leer: ein Befehl, der liest, frisst sonst den Rest
        line(f"base64 -d {f} > {f}.sh; exec 3<{f}.sh; rm -f {f} {f}.sh; printf 'A%s\\n' {tag}; "
             f"c={UNCONFINED}; runcon $c true 2>/dev/null && c=\"runcon $c\" || c=; "
             f"TERM=dumb $c bash /dev/fd/3 </dev/null 2>&1; r=$?; exec 3<&-; printf '\\nE%s=%s;\\n' {tag} $r")
        if not until(rb"A" + tag.encode() + rb"\r*\n", end):
            raise Guest("Shell antwortet nicht", 124)
        m = until(rb"^(.*?)\r*\n?E" + tag.encode() + rb"=(\d+);", end)
        if not m:
            print(ANSI.sub("", buf.decode(errors="replace")))
            raise Guest(f"Zeitüberschreitung nach {timeout:g} s (Befehl abgebrochen)", 124)
        return int(m.group(2)), ANSI.sub("", m.group(1).decode(errors="replace"))


def session(user):
    """Vorspann für Befehle, die als Benutzer mit dem Bus seiner Sitzung sprechen."""
    u = shlex.quote(user)
    return f"sudo -u {u} env XDG_RUNTIME_DIR=/run/user/$(id -u {u})"


def extract(iso, src, dst):
    subprocess.run(["xorriso", "-osirrox", "on", "-indev", iso, "-extract", src, str(dst)],
                   capture_output=True, check=True)
    os.chmod(dst, 0o644)


def cmd_up(vm, a):
    miss = [t for t in ("qemu-system-x86_64", "qemu-img", "xorriso", "convert", "tesseract") if not shutil.which(t)]
    if miss:
        die(f"es fehlen {', '.join(miss)} – installieren: tools/apt-install.sh qemu-system-x86 qemu-utils ovmf "
            "xorriso imagemagick tesseract-ocr swtpm swtpm-tools socat genisoimage")
    if vm.alive():
        die(f"VM {vm.dir.name!r} läuft schon (PID {vm.pid})")
    # alles prüfen, bevor --fresh etwas löscht
    if a.firmware == "direct" and not a.iso:
        die("ohne ISO von der Platte starten: --firmware uefi oder bios")
    if a.fresh and not a.iso:
        die("--fresh löscht die Platte und braucht ein ISO für die neue Installation")
    iso = os.path.realpath(a.iso) if a.iso else None
    if iso and (not os.path.isfile(iso) or "," in iso):
        die(f"ISO {iso} nicht gefunden (oder Komma im Pfad)")
    vm.dir.mkdir(parents=True, exist_ok=True)
    with vm.lock("up", block=False):
        start(vm, a, iso)


def start(vm, a, iso):
    for f in ("qmp.sock", "ser0.sock", "ser1.sock", "serial0.log", "serial1.log"):
        (vm.dir / f).unlink(missing_ok=True)
    disk = vm.dir / "disk.qcow2"
    if a.fresh:
        disk.unlink(missing_ok=True)
        (vm.dir / "OVMF_VARS.fd").unlink(missing_ok=True)
        shutil.rmtree(vm.shots, ignore_errors=True)
    if not disk.exists():
        if not a.iso:
            die(f"keine Platte {disk}: zuerst mit ISO starten und installieren")
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(disk), a.disk], check=True)
    kvm = os.access("/dev/kvm", os.W_OK)
    cmd = ["qemu-system-x86_64", "-machine", "q35", "-accel", "kvm" if kvm else "tcg,thread=multi",
           "-cpu", a.cpu or ("host" if kvm else CPU_TCG), "-m", str(a.memory), "-smp", str(a.smp),
           "-drive", f"file={disk},format=qcow2,if=none,id=hd0", "-device", "virtio-blk-pci,drive=hd0,bootindex=2",
           "-device", "virtio-vga", "-display", "none", "-device", "virtio-tablet-pci", "-device", "virtio-keyboard-pci",
           "-netdev", "user,id=n0", "-device", "virtio-net-pci,netdev=n0",
           "-audiodev", "none,id=snd0", "-device", "ich9-intel-hda", "-device", "hda-output,audiodev=snd0",
           "-qmp", f"unix:{vm.dir}/qmp.sock,server=on,wait=off", "-no-reboot"]
    for i in (0, 1):             # logfile: QEMU schreibt mit, auch wenn gerade niemand verbunden ist
        cmd += ["-chardev", f"socket,id=ser{i},path={vm.dir}/ser{i}.sock,server=on,wait=off,"
                            f"logfile={vm.dir}/serial{i}.log", "-serial", f"chardev:ser{i}"]
    console = ("console=ttyS0,115200 systemd.journald.forward_to_console=1 "
               f"systemd.debug_shell=ttyS1 {a.append}").strip()
    if iso:
        cmd += ["-drive", f"file={iso},format=raw,if=none,media=cdrom,readonly=on,id=cd0",
                "-device", "ide-cd,drive=cd0,bootindex=1"]
    if a.attach:
        extra = os.path.realpath(a.attach)
        if not os.path.isfile(extra) or "," in extra or os.path.getsize(extra) % 512:
            die(f"{extra} fehlt, hat ein Komma im Pfad oder keine durch 512 teilbare Größe (truncate -s %512 DATEI)")
        cmd += ["-drive", f"file={extra},format=raw,if=none,readonly=on,id=extra0",
                "-device", "virtio-blk-pci,drive=extra0,serial=extra"]
    if a.firmware == "direct":
        out = subprocess.run(["xorriso", "-indev", iso, "-pvd_info"], capture_output=True, text=True, check=True).stdout
        label = re.search(r"Volume Id\s*:\s*(\S+)", out).group(1)
        extract(iso, "/boot/vmlinuz", vm.dir / "vmlinuz")
        extract(iso, "/boot/initramfs.img", vm.dir / "initrd")
        cmd += ["-kernel", str(vm.dir / "vmlinuz"), "-initrd", str(vm.dir / "initrd"),
                "-append", f"root=live:CDLABEL={label} rd.live.image {console}"]
    elif a.firmware == "uefi":
        pair = next((p for p in OVMF if all(map(os.path.exists, p))), None) or die("OVMF fehlt (Paket ovmf)")
        if not (vm.dir / "OVMF_VARS.fd").exists():
            shutil.copyfile(pair[1], vm.dir / "OVMF_VARS.fd")
        cmd += ["-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={pair[0]}",
                "-drive", f"if=pflash,format=raw,unit=1,file={vm.dir}/OVMF_VARS.fd",
                # wirkt nur bei systemd-boot/UKI ohne Secure Boot; bei GRUB bleibt der Bildschirm
                "-smbios", "type=11,value=io.systemd.stub.kernel-cmdline-extra=" + console.replace(",", ",,")]
    with open(vm.dir / "qemu.log", "w") as log:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    vm.state.write_text(json.dumps({"pid": p.pid, "layout": a.layout, "firmware": a.firmware, "kvm": kvm,
                                    "iso": iso, "log_from": 0, "start": time.time(), "delay": 0.05 if kvm else 0.12}, indent=1))
    for _ in range(50):
        if p.poll() is not None:
            die(f"QEMU startet nicht:\n{(vm.dir / 'qemu.log').read_text()[-1500:]}")
        if (vm.dir / "ser1.sock").exists() and (vm.dir / "qmp.sock").exists():
            break
        time.sleep(0.1)
    else:
        die(f"QEMU legt seine Sockets nicht an; {vm.dir / 'qemu.log'}")
    if not vm.qmp(("query-status", None))["running"]:
        die(f"QEMU läuft, aber die VM steht; {vm.dir / 'qemu.log'}")
    print(f"VM {vm.dir.name} läuft (PID {p.pid}, {'KVM' if kvm else 'emuliert ohne KVM, deutlich langsamer'}); "
          f"Ordner {vm.dir}")


def differs(a, b, share=0.03):
    """Unterscheiden sich zwei PNG in mehr als share der Fläche? 3 %: ein Fenster ist aufgegangen;
    0,1 %: es bewegt sich noch etwas (blinkender Textcursor, Uhr und Mauszeiger liegen darunter)."""
    if a == b:
        return False
    fds = [os.memfd_create(n) for n in "ab"]
    try:
        for fd, data in zip(fds, (a, b)):
            os.write(fd, data)
        r = subprocess.run(["compare", "-metric", "AE", "-fuzz", "8%", *(f"png:/proc/self/fd/{fd}" for fd in fds),
                            "null:"], pass_fds=fds, capture_output=True, text=True, check=False)
    finally:
        for fd in fds:
            os.close(fd)
    if r.returncode > 1:                     # andere Bildgröße: auf jeden Fall verschieden
        return True
    w, h = struct.unpack(">II", b[16:24])
    return float(r.stderr.split()[0]) > share * w * h


def cmd_wait(vm, a):
    vm.need()
    t0, last, since = time.time(), None, time.time()
    what = next((k for k in ("desktop", "drawn", "changed", "serial", "text", "cmd", "still") if getattr(a, k)), None) or \
        die("Bedingung fehlt: --desktop, --drawn, --changed, --serial, --text, --cmd oder --still")
    while time.time() - t0 < a.timeout:
        ok = False
        if what in ("desktop", "serial"):
            s = vm.serial(vm.log_from or 0)          # nach »load« nur neue Meldungen
            # erst die Benutzerdienste der Sitzung zählen (wie tools/desktop-test.sh)
            ok = all(re.search(p, s) for p in ([r"systemd\[\d+\]: Started KDE Plasma Workspace",
                                                r"systemd\[\d+\]: Started KDE Window Manager"]
                                               if what == "desktop" else [a.serial]))
            # die Dienste melden sich, bevor etwas gezeichnet ist: ein (fast) schwarzes Bild ist als PNG winzig
            if ok and what == "desktop":
                ok = vm.shot(keep=False).stat().st_size > DRAWN
            if not ok and (m := re.search(r"Kernel panic|emergency mode", s)):
                die(f"{m.group(0)} – Bild: {vm.shot('fehler')}")
        elif what == "text":
            ok = bool(re.search(a.text, vm.text(), re.I))
        elif what == "cmd":
            with contextlib.suppress(Guest):         # System noch nicht so weit: weiter warten
                ok = vm.run(a.cmd, 60)[0] == 0
        else:
            cur = vm.shot(keep=False).read_bytes()
            if last is None or differs(last, cur, 0.001) or (a.drawn and len(cur) <= DRAWN) or (a.changed and not differs(Path(a.changed).read_bytes(), cur)):
                last, since = cur, time.time()
            ok = time.time() - since >= (a.still or 3)
        if ok:
            print(f"erfüllt nach {time.time() - t0:.0f} s (VM seit {time.time() - vm.start:.0f} s an)")
            return 0
        if not vm.alive():
            die(f"VM hat sich beendet; {vm.dir / 'qemu.log'}")
        time.sleep(1)
    print(f"noch nicht erfüllt nach {a.timeout} s – Bild: {vm.shot('warten')}\nletzte serielle Zeilen:")
    print("\n".join(vm.serial().splitlines()[-8:]))
    return 1


def cmd_check(vm, _a):
    s, bad = vm.serial(), 0
    if not s.strip():
        die(f"kein serielles Protokoll in {vm.dir}: VM {vm.dir.name!r} nie gestartet?")
    if not vm.alive():
        print("VM läuft nicht: nur das Protokoll wird ausgewertet")
    for title, pat in (("Abstürze", CRASH), ("Fehlgeschlagene Units beim Start", r"\[FAILED\]")):
        hits = list(dict.fromkeys(x.strip() for x in s.splitlines() if re.search(pat, x)))
        bad += len(hits)
        print(f"{'✗' if hits else '✓'} {title}: {len(hits)}", *hits[:15], sep="\n    ")
    if vm.alive():
        for title, cmd in (("Fehlgeschlagene Units jetzt", "systemctl --failed --no-legend --plain; "
                                                          f"id live >/dev/null 2>&1 && {session('live')} systemctl --user --failed --no-legend --plain"),
                           ("Coredumps", "coredumpctl list --no-legend --no-pager 2>/dev/null")):
            out = [x for x in vm.run(cmd, 120)[1].splitlines() if x.strip()]
            bad += len(out)
            print(f"{'✗' if out else '✓'} {title}: {len(out)}", *out[:15], sep="\n    ")
        if not vm.kvm:
            print("  Hinweis: ohne KVM laufen Dienste oft in ihre Zeitgrenze (systemctl show UNIT -p Result: timeout);"
                  " das ist die Emulation, kein Fehler von symfonOS")
        print("  SELinux enforcing:", vm.run("cat /sys/fs/selinux/enforce 2>/dev/null || echo aus")[1].strip())
    r = subprocess.run([sys.executable, str(REPO / "tools/avc-summary.py"), str(vm.dir / "serial0.log")],
                       capture_output=True, text=True, check=False)
    print("  SELinux-Verweigerungen (Hinweis, kein Fehler):", *r.stdout.splitlines()[-12:], sep="\n    ")
    return 1 if bad else 0


def cmd_down(vm, a):
    if vm.alive():
        pid = vm.pid
        os.kill(pid, signal.SIGTERM)
        for _ in range(100):
            if not vm.alive():
                break
            time.sleep(0.1)
        else:
            os.kill(pid, signal.SIGKILL)
    if a.delete and vm.state.exists():
        shutil.rmtree(vm.dir)
        print(f"{vm.dir} gelöscht")
    else:
        print(f"VM beendet; Protokolle und Bilder bleiben in {vm.dir}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", default="desktop", help="mehrere VMs nebeneinander (Standard: desktop)")
    sub = ap.add_subparsers(dest="c", required=True)

    def add(n, *args):
        p = sub.add_parser(n)
        for names, kw in args:
            p.add_argument(*names.split(), **kw)
    num = {"type": float}
    add("up", ("iso", {"nargs": "?"}), ("--firmware", {"choices": ["direct", "uefi", "bios"], "default": "direct"}),
        ("--memory", {"type": int, "default": 6144}), ("--smp", {"type": int, "default": min(4, os.cpu_count() or 2)}),
        ("--disk", {"default": "20G"}), ("--layout", {"choices": ["de", "us"], "default": "de"}),
        ("--cpu", {"help": "QEMU-CPU statt der üblichen, z. B. Skylake-Client für ein Intel-System"}),
        ("--append", {"default": "", "help": "zusätzliche Kernel-Parameter"}),
        ("--attach", {"metavar": "DATEI", "help": "Datei nur lesbar als weitere Platte /dev/disk/by-id/virtio-extra"}),
        ("--fresh", {"action": "store_true", "help": "leere Platte, UEFI-Variablen und Bilder zurücksetzen"}))
    add("wait", ("--desktop", {"action": "store_true"}), ("--drawn", {"action": "store_true"}),
        ("--changed", {"metavar": "PNG"}), ("--serial", {}), ("--text", {}), ("--cmd", {}),
        ("--still", num), ("--timeout", {"type": float, "default": 540}))
    add("shot", ("label", {"nargs": "?", "default": "bild"}))
    add("key", ("keys", {"nargs": "+"}))
    add("type", ("text", {}), ("--enter", {"action": "store_true"}))
    add("click", ("x", {"type": int}), ("y", {"type": int}), ("--right", {"action": "store_true"}),
        ("--double", {"action": "store_true"}))
    add("drag", *[(n, {"type": int}) for n in ("x1", "y1", "x2", "y2")])
    add("run", ("cmd", {}), ("--timeout", {"type": float, "default": 120}))
    add("app", ("cmd", {}), ("--user", {"default": "live"}))
    add("push", ("src", {}), ("dst", {}))
    add("pull", ("src", {}), ("dst", {}))
    add("save", ("snap", {}))
    add("load", ("snap", {}))
    add("down", ("--delete", {"action": "store_true", "help": "Ordner der VM samt Platte löschen"}))
    for n in ("text", "check", "sheet", "status"):
        add(n)
    a = ap.parse_args()
    vm = VM(a.name)
    if a.c in ("up", "wait", "check", "down"):
        return globals()[f"cmd_{a.c}"](vm, a)
    if a.c == "status":
        print("läuft" if vm.alive() else "aus", vm.state.read_text() if vm.state.exists() else "")
        return 0 if vm.alive() else 1
    if a.c == "sheet":
        pics = sorted(vm.shots.glob("[0-9]*.png")) or die("noch keine Bildschirmfotos")
        out = vm.dir / "uebersicht.png"
        subprocess.run(["montage", "-label", "%t", *map(str, pics), "-geometry", "640x400+6+6", "-tile", "3x",
                        str(out)], check=True)
        print(out)
        return 0
    vm.need()
    if a.c == "shot":
        print(vm.shot(a.label))
    elif a.c == "text":
        print(vm.text())
    elif a.c == "key":
        for k in a.keys:
            vm.chord(k)
    elif a.c == "type":
        vm.type(a.text + ("\n" if a.enter else ""))
    elif a.c == "click":
        b = "right" if a.right else "left"
        vm.pointer(a.x, a.y, *[(b, True), (b, False)] * (2 if a.double else 1))
    elif a.c == "drag":
        vm.pointer(a.x1, a.y1, ("left", True))
        time.sleep(0.2)
        vm.pointer((a.x1 + a.x2) // 2, (a.y1 + a.y2) // 2)
        time.sleep(0.2)
        vm.pointer(a.x2, a.y2, ("left", False))
    elif a.c == "run":
        rc, out = vm.run(a.cmd, a.timeout)
        print(out)
        return rc
    elif a.c == "app":
        # über den Benutzer-Manager: gleiche Umgebung und SELinux-Domäne wie ein Start aus dem Menü
        rc, out = vm.run(f"{session(a.user)} systemd-run --user --collect -- sh -c {shlex.quote(a.cmd)}", 60)
        print(out.strip())
        return rc
    elif a.c == "push":
        data = base64.b64encode(Path(a.src).read_bytes()).decode()
        if len(data) > 4 << 20:
            die("über 3 MB: im Gast per curl laden (Host erreichbar unter 10.0.2.2)")
        rc, out = vm.run(f"base64 -d > {shlex.quote(a.dst)} <<'E'\n{data}\nE", 600)
        print(out, end="")
        return rc
    elif a.c == "pull":
        rc, out = vm.run(f"base64 -w0 {shlex.quote(a.src)}", 600)
        if rc:
            die(out.strip())
        Path(a.dst).write_bytes(base64.b64decode(out))
        print(a.dst)
    elif a.c in ("save", "load"):
        if vm.firmware != "direct":
            die("Schnappschüsse gehen nur mit --firmware direct (UEFI-Variablen liegen in einer raw-Datei)")
        if not re.fullmatch(r"[A-Za-z0-9_]+", a.snap):
            die("Name: nur Buchstaben, Ziffern, _")
        vm.hmp(f"{a.c}vm {a.snap}")
        if a.c == "load":
            st = json.loads(vm.state.read_text())
            st["log_from"] = (vm.dir / "serial0.log").stat().st_size
            vm.state.write_text(json.dumps(st, indent=1))
        print(f"Schnappschuss {a.snap} {'gesichert' if a.c == 'save' else 'geladen'}")
    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)      # »vm.py … | head« ohne Traceback
    try:
        sys.exit(main())
    except Guest as e:
        die(str(e), e.code)
