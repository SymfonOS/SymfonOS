#!/usr/bin/env python3
"""VM-Test wie auf echter Hardware: Start über die Firmware, Installation im laufenden Live-System, Neustart von der Platte.

Die übrigen Tests (smoke-test.sh, install-test.sh, desktop-test.sh) starten den Kernel direkt (qemu -kernel) und
installieren aus einem chroot auf dem CI-Rechner. Dieser Test bedient die VM dagegen wie ein Mensch:

  1. ISO über die Firmware starten (SeaBIOS oder UEFI/OVMF): El-Torito-Start, GRUB vom Medium, Kernel, Initramfs.
     Im GRUB-Menü wird der erste Eintrag mit »e« bearbeitet und console=ttyS0 angehängt, damit der Test mitlesen kann.
  2. An der seriellen Konsole als »live« anmelden, sudo symfonos-install auf die leere Platte (/dev/vda);
     bei Verschlüsselung die LUKS-Passphrase an den Eingabeaufforderungen von cryptsetup eintippen.
  3. Ohne ISO neu starten: Firmware → installierter Bootloader (GRUB bzw. systemd-boot mit UKI) → Initramfs
     (Passphrase eintippen) → Anmeldeprompt; als Benutzer anmelden und den Systemzustand prüfen.

    tools/vm-test.py ISO --firmware bios|uefi --boot grub|systemd-boot [--encrypt] [--out DIR]

Die serielle Konsole des installierten Systems: bei GRUB wird console=ttyS0 vor dem Neustart in grub.cfg
eingetragen (Testvorbereitung, wie ein Admin eine serielle Konsole einrichtet); beim UKI (systemd-stub) kommt sie
ohne Änderung am System über SMBIOS Typ 11 (io.systemd.stub.kernel-cmdline-extra, nur ohne Secure Boot).
Rückgabewert 0 = bestanden. Bei einem Fehler liegen serielles Protokoll und Bildschirmfotos im Ausgabeordner.
"""
import argparse
import base64
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import zlib

USER_PW = "Blauer-Wal-7-Segelt"
LUKS_PW = "Gruene-Robbe-4-Taucht"
OVMF_CODE = ["/usr/share/OVMF/OVMF_CODE_4M.fd", "/usr/share/OVMF/OVMF_CODE.fd"]
OVMF_VARS = ["/usr/share/OVMF/OVMF_VARS_4M.fd", "/usr/share/OVMF/OVMF_VARS.fd"]
ANSI = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Z0-9]|\r")
# QEMU-sendkey-Namen für Zeichen, die keine Buchstaben/Ziffern sind (US-Belegung, wie GRUB sie liest)
KEYS = {" ": "spc", "=": "equal", ",": "comma", ".": "dot", "/": "slash", "-": "minus", "_": "shift-minus",
        ":": "shift-semicolon", "@": "shift-2"}
KEYS_DE = {"y": "z", "z": "y", "Y": "shift-z", "Z": "shift-y", "-": "slash", "_": "shift-slash", "/": "shift-7",
           "=": "shift-0", ":": "shift-dot"}


class Fail(Exception):
    pass


def log(msg):
    print(f"\033[1;35m::\033[0m {msg}", flush=True)


class Port:
    """Serielle Schnittstelle der VM (QEMU-Socket) mit eigenem Puffer und Protokoll."""
    def __init__(self, path, log_path):
        self.path, self.sock, self.buf, self.pos = path, None, b"", 0
        self.raw = open(log_path, "wb")

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(self.path)
        self.sock.setblocking(False)


class VM:
    def __init__(self, out, name, args, timeout_scale, ports=2):
        self.out, self.name, self.scale = out, name, timeout_scale
        self.mon_path = os.path.join(out, f"{name}.mon.sock")
        # ttyS0: Kernel-Konsole; ttyS1: Anmeldung wie an einem Terminal (getrennt von Kernel-Meldungen)
        self.ports = [Port(os.path.join(out, f"{name}.ser{i}.sock"),
                           os.path.join(out, f"{name}-serial{'' if i == 0 else i}.log")) for i in range(ports)]
        for p in [self.mon_path] + [p.path for p in self.ports]:
            if os.path.exists(p):
                os.unlink(p)
        chars = []
        for i, p in enumerate(self.ports):
            chars += ["-chardev", f"socket,id=ser{i},path={p.path},server=on,wait=off", "-serial", f"chardev:ser{i}"]
        cmd = ["qemu-system-x86_64", *args, *chars,
               "-monitor", f"unix:{self.mon_path},server=on,wait=off",
               "-display", "none", "-no-reboot"]
        log(f"{name}: {' '.join(cmd)}")
        self.proc = subprocess.Popen(cmd, stdout=open(os.path.join(out, f"{name}-qemu.log"), "w"),
                                     stderr=subprocess.STDOUT)
        for _ in range(100):
            if all(os.path.exists(p) for p in [self.mon_path] + [p.path for p in self.ports]):
                break
            if self.proc.poll() is not None:
                with open(os.path.join(out, f"{name}-qemu.log")) as f:
                    raise Fail(f"{name}: QEMU startet nicht: {f.read()[-1500:]}")
            time.sleep(0.1)
        for p in self.ports:
            p.connect()
        self.cur = self.ports[0]
        self.shots = 0

    def use(self, i):
        """Folgende expect/send/run gelten der seriellen Schnittstelle i (0 = ttyS0, 1 = ttyS1)."""
        self.cur = self.ports[i]

    @property
    def buf(self):
        return self.cur.buf

    @property
    def pos(self):
        return self.cur.pos

    @pos.setter
    def pos(self, v):
        self.cur.pos = v

    # --- serielle Konsole: alle Schnittstellen leeren, damit keine den Gast blockiert ---
    def pump(self):
        for p in self.ports:
            while True:
                try:
                    d = p.sock.recv(65536)
                except BlockingIOError:
                    break
                if not d:
                    break
                p.raw.write(d)
                p.raw.flush()
                p.buf += ANSI.sub(b"", d)

    def alive(self):
        return self.proc.poll() is None

    def expect(self, patterns, timeout, on_wait=None, fatal=rb"Kernel panic|emergency mode|You are in emergency"):
        """Wartet, bis eines der Muster hinter der aktuellen Position steht; gibt (index, match) zurück."""
        pats = [re.compile(p) for p in patterns]
        end = time.time() + timeout * self.scale
        while time.time() < end:
            self.pump()
            rest = self.buf[self.pos:]
            for i, p in enumerate(pats):
                m = p.search(rest)
                if m:
                    self.pos += m.end()
                    return i, m
            if fatal and re.search(fatal, rest):
                raise Fail(f"{self.name}: {re.search(fatal, rest).group(0).decode(errors='replace')}")
            if not self.alive():
                raise Fail(f"{self.name}: QEMU hat sich beendet (Exit {self.proc.returncode})")
            if on_wait:
                on_wait()
            time.sleep(0.2)
        tail = self.buf[-1500:].decode(errors="replace")
        raise Fail(f"{self.name}: Zeitüberschreitung beim Warten auf {[p.pattern for p in pats]}\n"
                   f"--- Ende der seriellen Ausgabe ---\n{tail}")

    def send(self, text):
        self.cur.sock.setblocking(True)
        self.cur.sock.sendall(text.encode())
        self.cur.sock.setblocking(False)

    def run(self, cmd, timeout=120, answers=None):
        """Befehl in der angemeldeten Shell; gibt (Exit-Code, Ausgabe) zurück. answers: {Muster: Eingabe}."""
        start = len(self.buf)
        self.send(cmd + '; echo "__RC=$?__"\n')
        pats = [rb"__RC=(\d+)__"] + [k for k in (answers or {})]
        vals = list((answers or {}).values())
        while True:
            i, m = self.expect(pats, timeout)
            if i == 0:
                out = self.buf[start:self.pos].decode(errors="replace")
                return int(m.group(1)), out
            self.send(vals[i - 1])

    # --- Monitor: Tastatur und Bildschirm ---
    def monitor(self, cmd):
        s = socket.socket(socket.AF_UNIX)
        s.connect(self.mon_path)
        s.sendall(cmd.encode() + b"\n")
        time.sleep(0.15)
        s.close()

    def key(self, k):
        self.monitor(f"sendkey {k}")
        time.sleep(0.08)

    def type(self, text, de=False):
        """Text tippen; de=True: auf deutscher Belegung (Desktop), sonst US (GRUB)"""
        for c in text:
            if de and c in KEYS_DE:
                self.key(KEYS_DE[c])
            elif c.isalnum():
                self.key(f"shift-{c.lower()}" if c.isupper() else c)
            else:
                self.key(KEYS[c])

    def shot(self, label):
        """Bildschirmfoto über den Monitor; gibt den Pfad zurück (PNG, sonst PPM) oder None."""
        self.shots += 1
        ppm = os.path.join(self.out, f"{self.name}-{self.shots:02d}-{label}.ppm")
        try:
            self.monitor(f"screendump {ppm}")
            time.sleep(1)
            if shutil.which("convert") and os.path.exists(ppm):
                subprocess.run(["convert", ppm, ppm[:-4] + ".png"], check=False)
                os.unlink(ppm)
                return ppm[:-4] + ".png"
        except OSError:
            return None
        return ppm if os.path.exists(ppm) else None

    def expect_needle(self, name, timeout):
        """Wartet, bis die Referenzausschnitte distro/needles/NAME zu sehen sind; gibt den Fehler zurück, sonst ""."""
        import needle
        ppm = os.path.join(self.out, f"{self.name}-needle.ppm")
        end, meldung = time.time() + timeout * self.scale, "kein Bildschirmfoto"
        while time.time() < end:
            self.pump()
            try:
                self.monitor(f"screendump {ppm}")
                time.sleep(1)
                ok, meldungen = needle.match(ppm, name)
                if ok:
                    return ""
                meldung = "\n".join(meldungen)
            except (OSError, ValueError, IndexError) as e:      # Bild noch nicht (ganz) geschrieben
                meldung = str(e)
            finally:
                if os.path.exists(ppm):
                    os.unlink(ppm)
            time.sleep(3)
        return meldung

    def screen_text(self, label):
        """Text auf dem Bildschirm (Texterkennung mit tesseract), für Ausgaben vor der seriellen Konsole."""
        path = self.shot(label)
        if not path or not shutil.which("tesseract"):
            return None
        r = subprocess.run(["tesseract", path, "-", "--psm", "6"], capture_output=True, text=True, check=False)
        return r.stdout

    def expect_screen(self, pattern, timeout, label):
        """Wartet, bis das Muster auf dem Bildschirm steht; ohne tesseract nur eine feste Wartezeit."""
        if not shutil.which("tesseract"):
            time.sleep(20 * self.scale)
            return None
        end = time.time() + timeout * self.scale
        text = None
        while time.time() < end:
            self.pump()
            if not self.alive():
                raise Fail(f"{self.name}: QEMU hat sich beendet (Exit {self.proc.returncode})")
            text = self.screen_text(label)
            if text and re.search(pattern, text):
                return text
            time.sleep(2)
        raise Fail(f"{self.name}: Zeitüberschreitung beim Warten auf {pattern!r} am Bildschirm\n"
                   f"--- Bildschirm ---\n{text}")

    def stop(self):
        if self.alive():
            self.proc.terminate()
            try:
                self.proc.wait(20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        for p in self.ports:
            p.raw.close()

    def wait_exit(self, timeout):
        end = time.time() + timeout * self.scale
        while time.time() < end:
            self.pump()
            if not self.alive():
                return True
            time.sleep(0.5)
        return False


def login(vm, user, password, timeout):
    """Anmeldung an der seriellen Konsole, danach eine eindeutige Eingabeaufforderung."""
    vm.expect([rb"login: *$"], timeout)
    time.sleep(1)
    vm.send(user + "\n")
    i, _ = vm.expect([rb"[Pp]asswor[dt]: *$", rb"[$#] *$"], 60)
    if i == 0:
        vm.send(password + "\n")
        vm.expect([rb"[$#] *$"], 60, fatal=rb"Login incorrect|Anmeldung fehlgeschlagen|inkorrekt")
    # PS1 so setzen, dass das Echo des Befehls die Aufforderung nicht enthält
    vm.send("export TERM=dumb PS1='V''MT> '; stty -echo cols 200\n")
    vm.expect([rb"VMT> "], 30)


def system_state(vm, label, strict):
    rc, out = vm.run("systemctl is-system-running --wait", 300)
    state = out.strip().splitlines()[-2] if len(out.strip().splitlines()) >= 2 else out.strip()
    _, failed = vm.run("systemctl --failed --no-legend --plain --no-pager", 30)
    log(f"{label}: Systemzustand {state.strip()}")
    failed = "\n".join(u for u in failed.splitlines() if ".service" in u or ".mount" in u or ".socket" in u)
    if failed.strip():
        log(f"{label}: fehlgeschlagene Units:\n{failed}")
    if strict and "running" not in state:
        raise Fail(f"{label}: Systemzustand »{state.strip()}« statt »running«\n{failed}")


def linux_line(iso):
    """Zeile der linux-Anweisung im GRUB-Editor für den ersten Menüeintrag des ISO (0 = »setparams …«)."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["xorriso", "-osirrox", "on", "-indev", iso, "-extract", "/boot/grub/grub.cfg", f"{d}/grub.cfg"],
                       capture_output=True, check=True)
        cfg = open(f"{d}/grub.cfg").read()
    body = cfg[cfg.index("{", cfg.index("menuentry")) + 1:]
    body = body[:body.index("}")]
    # der Editor zeigt den Text nach »{« bis zum Zeilenende als erste Zeile nach setparams (hier leer)
    return 1 + next(i for i, line in enumerate(body.split("\n")) if line.strip().startswith("linux"))


def grub_add_console(vm, wait, downs, extra):
    """Im GRUB-Menü des Mediums den ersten Eintrag bearbeiten und console=ttyS0 (und extra) anhängen."""
    # Pfeil hoch hält die Wartezeit des Menüs an (Eintrag 0 bleibt gewählt) und stört die Firmware nicht
    end = time.time() + wait * vm.scale
    while time.time() < end:
        vm.key("up")
        time.sleep(1)
    vm.shot("grub-menue")
    vm.key("e")
    time.sleep(1)
    for _ in range(downs):        # zur Zeile »linux /boot/vmlinuz …«
        vm.key("down")
    vm.key("end")
    vm.type(" console=ttyS0,115200" + extra)
    vm.shot("grub-bearbeitet")
    vm.key("ctrl-x")


# Handbuch und feste Regeln des Assistenten nennen nur Programme, die es auf dem System gibt
HANDBUCH = r"""
import pathlib, re
from symfonos_assist import safety, system
cmds = [c.replace("{1}", "x") for r in system.RULES for c in r.commands]
for f in sorted(pathlib.Path("/usr/share/doc/symfonos").rglob("*.md")):
    cmds += re.findall(r"`((?:sudo )?[a-z][\w.-]* (?!= )[^`\n]+)`", f.read_text())   # nicht »name = …« (TOML)
probleme = [(c, safety.problem(re.sub(r"<[^>]*>|…|\.\.\.", "x", c))) for c in cmds]
bad = [f"{c}: {p}" for c, p in probleme if p]
print("\n".join(bad) if bad else f"alle {len(cmds)} vorhanden")
"""

# LUKS-Abbild über udisks als Schleifengerät einrichten (wie ein ISO aus dem Dateimanager), entsperren, einhängen, beschreiben, aushängen und wieder sperren
LUKS = r"""
f=/var/tmp/stick.img; p=/run/stick.pw; printf Probe-Stick-2026 > $p; truncate -s 64M $f
systemctl start udisks2; sleep 2; d=$(udisksctl loop-setup --no-user-interaction -f $f | grep -o '/dev/loop[0-9]*')
[ -n "$d" ] || { echo "Schleifengerät über udisks nicht eingerichtet"; exit 1; }
weg() { set +e; umount /dev/mapper/stick 2>/dev/null; cryptsetup close stick 2>/dev/null; losetup -d $d; rm -f $f $p; }
trap weg EXIT
set -e
# mkfs -F: die Zufallsbytes eines frischen LUKS-Geräts sehen manchmal wie eine bekannte Datei aus, dann fragte es nach
# per Pipe: Dateien in /run darf cryptsetup unter enforcing nicht lesen
cat $p | cryptsetup luksFormat -q --pbkdf-memory 65536 --iter-time 200 $d -
cat $p | cryptsetup open -d - $d stick; mkfs.ext4 -qF /dev/mapper/stick; cryptsetup close stick
udevadm trigger --settle $d; sleep 2
udisksctl unlock --no-user-interaction -b $d --key-file $p
m=$(lsblk -nro PATH,TYPE $d | awk '$2 == "crypt" {print $1}')
udisksctl mount --no-user-interaction -b $m
touch "$(findmnt -no TARGET $m)/probe"
udisksctl unmount --no-user-interaction -b $m
udisksctl lock --no-user-interaction -b $d
echo luks-ok
"""

# Funktionsprüfungen im installierten System: (Name, Befehl, Zeitlimit, Muster in der Ausgabe oder None,
# nur für »desktop«/»base«/None = beide). Ohne Muster zählt der Exit-Code 0.
CHECKS = [
    ("DNS", "getent hosts github.com", 60, None, None),
    ("HTTPS (Zertifikate)", "curl -fsS -o /dev/null -w 'HTTP %{http_code}\\n' https://github.com", 90, r"HTTP 200", None),
    ("Firewall aktiv", "sudo nft list ruleset | grep -c 'policy drop'", 30, r"^[1-9]", None),
    # offene Pipes reicht der System-Bus an systemd weiter (unter enforcing trennte er früher die Verbindung)
    ("Pipe über den System-Bus", "echo pipe-ok | sudo systemd-run -q --wait --pipe cat | cat", 60, r"^pipe-ok", None),
    ("syp doctor", "sudo syp doctor", 180, None, None),
    ("syp sync", "sudo syp sync", 300, None, None),
    ("Paket installieren", "sudo syp -y install bc && echo '6*7' | bc", 300, r"^42$", None),
    ("Paket entfernen", "sudo syp -y remove bc && ! command -v bc", 180, None, None),
    # nur wenn die letzte Transaktion wirklich bc entfernt hat: sonst träfe der Rollback etwas anderes
    ("Rollback der Entfernung", "syp history --limit 1 | grep -qE '^ +- bc$' && sudo syp -y rollback && echo '6*7' | bc",
     300, r"^42$", None),
    # wie bei einem Kernel-, Firmware- oder dracut-Update per »sudo syp upgrade« und unter enforcing: Scheitert das,
    # startet der neue Kernel nicht (depmod durfte das temporäre Verzeichnis von dracut nicht lesen, Dezember 2026)
    ("Initramfs wie beim Kernel-Update", "sudo /usr/lib/syp/kernel-hook > /tmp/hook.log 2>&1 && echo hook-ok || "
     "{ tail -n 5 /tmp/hook.log; false; }", 600, r"^hook-ok$", None),
    # Installer: setfiles überging die Btrfs-Subvolumes, Heimverzeichnisse blieben auf home_root_t (Dezember 2026)
    ("SELinux-Kontext des Heimverzeichnisses", "stat -c %C ~", 30, r":user_home_dir_t:", None),
    # der SSH-Server ist aus, muss aber funktionieren: startet mit der Krypto-Richtlinie, nimmt unter enforcing eine
    # Anmeldung mit Schlüssel an, weist root ab und zählt Fehlversuche (lief bis Dezember 2026 nie)
    ("SSH-Server (nur zum Test eingeschaltet)",
     "s='-o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -i /tmp/sshk'; "
     "systemctl is-enabled sshd; mkdir -p -m 700 ~/.ssh; ssh-keygen -q -t ed25519 -N '' -f /tmp/sshk && "
     "cat /tmp/sshk.pub >> ~/.ssh/authorized_keys && sudo systemctl start sshd && "
     "ssh $s 127.0.0.1 'id -Z' && ! ssh $s root@127.0.0.1 true && stat -c %C /run/faillock && echo ssh-ok; "
     "journalctl -u sshd -o cat --no-pager | tail -n 4; sudo systemctl stop sshd; rm -f /tmp/sshk*", 120,
     r"(?s)^disabled\b.*unconfined_t.*faillog_t.*^ssh-ok$", None),
    ("ping", "ping -c 1 127.0.0.1", 30, r"1 packets received", None),      # brauchte /etc/protocols (iana-etc)
    # OpenVPN lief ohne CONFIG_TUN nie; die übrigen braucht NetworkManager für IPsec, L2TP, DSL und Mobilfunk
    ("Kernelmodule für VPN und Mobilfunk", "f=; for m in tun esp4 l2tp_ppp pppoe ppp_mppe qmi_wwan cdc_mbim; do "
     "sudo modprobe $m || f=\"$f $m\"; done; [ -z \"$f\" ] && [ -c /dev/net/tun ] && echo alle-da || echo \"fehlt:$f\"",
     60, r"^alle-da$", None),
    ("Dienste Basis", "systemctl is-active systemd-networkd systemd-resolved systemd-timesyncd auditd", 60,
     None, "base"),
    ("Dienste Desktop", "systemctl is-active sddm NetworkManager systemd-resolved avahi-daemon cups.socket", 60,
     None, "desktop"),
    ("Grafischer Start", "systemctl get-default", 30, r"graphical\.target", "desktop"),
    ("Zeitdienst (timedatectl)", "timedatectl show -p Timezone -p NTP --value", 60, None, None),
    ("Safe Exam Browser startet", "QT_QPA_PLATFORM=offscreen safe-exam-browser --version 2>&1 | tail -n 1", 60,
     r"Safe Exam Browser", "desktop"),
    ("Keine fehlgeschlagenen Dienste", "systemctl --failed --no-legend --plain; systemctl --failed --no-legend | wc -l",
     60, r"^0$", None),
    ("Netzwerk im Panel (NetworkManager)", "nmcli -t -f STATE general", 60, r"^connected", "desktop"),
    ("Rechteverwaltung (polkit)", "sudo busctl status org.freedesktop.PolicyKit1 >/dev/null && echo polkit-ok", 60, r"^polkit-ok$", "desktop"),
    # wie ein Klick auf einen LUKS-Stick in Dolphin: SELinux ließ udisks nicht entsperren (Dezember 2026)
    ("Verschlüsselter Datenträger (udisks)", f"sudo bash -c \"$(echo {base64.b64encode(LUKS.encode()).decode()} | base64 -d)\"",
     180, r"^luks-ok$", "desktop"),
    ("Assistent ohne Modell", "printf 'wie komme ich ins internet\\n/exit\\n' | symfonos-assist 2>&1 | head -40", 120,
     r"Netzwerk-Symbol", "desktop"),
    ("Handbuch: Updates testen", "printf 'wie kann ich updates testen und abstimmen\\n/exit\\n' | symfonos-assist 2>&1 | head -40",
     120, r"▸ (Updates testen|Abstimmen)", "desktop"),
    ("Handbuch: Befehle vorhanden", f"echo {base64.b64encode(HANDBUCH.encode()).decode()} | base64 -d | python3 -", 120,
     r"^alle \d+ vorhanden$", "desktop"),
    # Audio: HDA-Soundkarte der Desktop-VM, PipeWire-Ausgang, ein Systemklang über PipeWire (seit drei sauberen
    # Läufen am 08.12.2026 ein Gate; Verweigerungen beim Abspielen erscheinen in den AVC-Meldungen danach)
    ("Audio (PipeWire)", "cat /proc/asound/cards 2>&1 | head -n 4; export XDG_RUNTIME_DIR=/run/user/$(id -u); "
                         "wpctl status 2>&1 | sed -n '/^Audio/,/^Video/p' | head -n 20; "
                         "f=$(ls /usr/share/sounds/*/stereo/*.og[ag] 2>/dev/null | head -n 1); echo \"Klang: $f\"; "
                         "[ -n \"$f\" ] && { timeout 15 pw-play \"$f\"; echo pw-play-rc=$?; }", 60,
     r"HDA[\s\S]*Sinks:\s*\n.*\d+\.[\s\S]*pw-play-rc=0", "desktop"),
    # zuletzt: startet die Kiosk-Sitzung (Neustart des Display-Managers, Firewall-Allowlist) und beendet sie wieder
    ("Prüfungsmodus (Kiosk mit cog)",
     "sudo symfonos-exam start --url https://github.com --yes --minutes 10 >/dev/null 2>&1; sleep 45; "
     "{ systemctl is-active display-manager; cat /etc/sddm.conf.d/90-symfonos-exam.conf; "
     "ls -l /usr/share/wayland-sessions/; loginctl list-sessions --no-legend; pgrep -a -u exam; "
     "u=$(id -u exam); sudo ls /run/user/$u; w=$(sudo ls /run/user/$u 2>/dev/null | grep -m1 '^wayland-[0-9]*$'); "
     "sudo -u exam env XDG_RUNTIME_DIR=/run/user/$u WAYLAND_DISPLAY=$w timeout 15 cog --platform=wl "
     "https://github.com 2>&1 | tail -n 25; sudo tail -n 25 /var/lib/symfonos-exam/session.log; } "
     "> /tmp/exam-diag.txt 2>&1; "
     # neue USB-Geräte sind während der Prüfung gesperrt (0), danach gilt wieder der alte Wert
     "echo usb=$(cat /sys/module/usbcore/parameters/authorized_default 2>/dev/null || echo fehlt); "
     "pgrep -u exam -x cage >/dev/null && pgrep -u exam -x cog >/dev/null && echo kiosk-ok; "
     "sudo symfonos-exam stop --yes >/dev/null 2>&1; sleep 3; "
     "sudo nft list table inet symfonos_exam >/dev/null 2>&1 && echo sperre-noch-aktiv || echo sperre-aufgehoben; "
     "echo usb=$(cat /sys/module/usbcore/parameters/authorized_default 2>/dev/null || echo fehlt)",
     300, r"usb=(0|fehlt)\s+kiosk-ok\s+sperre-aufgehoben\s+usb=(-1|[12]|fehlt)\b", "desktop"),
    # Safe Exam Browser direkt im System: unverschlüsselte .seb-Datei mit Startadresse, Kiosk mit seb-linux
    ("Prüfungsmodus mit Safe Exam Browser",
     "printf '%s\\n' '<?xml version=\"1.0\" encoding=\"UTF-8\"?>' '<plist version=\"1.0\"><dict>' "
     "'<key>startURL</key><string>https://github.com/</string>' '</dict></plist>' > /tmp/pruefung.seb; "
     "sudo symfonos-exam start --seb /tmp/pruefung.seb --yes --minutes 10 >/dev/null 2>&1; sleep 45; "
     # seb-linux verweigert (wie der offizielle SEB) den Betrieb in einer VM: läuft er oder ist er bis zu dieser
     # Sicherheitsprüfung gekommen (Qt WebEngine geladen, .seb gelesen), gilt der Start als gelungen
     "pgrep -u exam -x cage >/dev/null && { pgrep -u exam -f safe-exam-browser >/dev/null || "
     "sudo grep -q 'virtual machine is not allowed' /var/lib/symfonos-exam/session.log; } && echo seb-ok; "
     "sudo tail -n 15 /var/lib/symfonos-exam/session.log > /tmp/seb-diag.txt 2>&1; "
     "sudo symfonos-exam stop --yes >/dev/null 2>&1; sleep 3; "
     "sudo nft list table inet symfonos_exam >/dev/null 2>&1 && echo sperre-noch-aktiv || echo sperre-aufgehoben",
     300, r"seb-ok\s+sperre-aufgehoben", "desktop"),
]
# nur berichten, nicht scheitern lassen
INFO = [
    ("SELinux (1 = enforcing)", "cat /sys/fs/selinux/enforce"),
    ("AVC-Meldungen seit Start", "sudo ausearch -m avc -ts boot 2>/dev/null | grep -o 'avc:  denied.*' | "
                                 "sed -E 's/ pid=[0-9]+//; s/ ino=[0-9]+//' | sort | uniq -c | sort -rn | head -n 15"),
    ("D-Bus-Verweigerungen (USER_AVC)", "sudo ausearch -m user_avc -ts boot 2>/dev/null | grep -o 'avc:  denied.*' | "
                                        "sed -E 's/ pid=[0-9]+//' | sort | uniq -c | sort -rn | head -n 10"),
    ("Fehler im Journal", "journalctl -b -p 3 --no-pager -o short | cut -d' ' -f5- | tail -n 15"),
    ("Zeit synchronisiert (NTP)", "timedatectl show -p NTPSynchronized -p Timezone --value 2>&1 | paste -sd' '; "
                                  "timedatectl status 2>&1 | head -n 8; "
                                  "sudo timedatectl show -p NTPSynchronized --value 2>&1; "
                                  "busctl get-property org.freedesktop.timedate1 /org/freedesktop/timedate1 "
                                  "org.freedesktop.timedate1 NTPSynchronized 2>&1"),
    ("Diagnose timedated (dontaudit kurz aus)",
     "sudo busctl call org.freedesktop.timedate1 /org/freedesktop/timedate1 org.freedesktop.DBus.Properties GetAll "
     "s org.freedesktop.timedate1 2>&1 | head -c 300; echo; ls -lZ /dev/rtc* 2>&1 | head -3; "
     "sudo semodule -DB && echo semodule-DB-ok; timedatectl status >/dev/null 2>&1; sudo systemctl restart uuidd.socket 2>/dev/null; "
     "sudo systemd-tmpfiles --create 2>&1 | tail -n 3; "
     "sleep 2; sudo ausearch -m avc,user_avc -ts recent 2>/dev/null | grep -o 'avc:  denied.*' | sed -E "
     "'s/.*denied  (\\{[^}]*\\}) for .*comm=\"([^\"]*)\".*scontext=[^:]*:[^:]*:([^:]*):.*tcontext=[^:]*:[^:]*:([^:]*):.*tclass=([a-z_]*).*/"
     "\\1 \\2 \\3 -> \\4:\\5/' | sort | uniq -c | sort -rn | head -n 20; sudo semodule -B && echo semodule-B-ok; "
     "sudo journalctl -b -u systemd-timedated --no-pager -o cat | tail -n 5", 400),
    ("Diagnose Safe Exam Browser", "cat /tmp/seb-diag.txt 2>/dev/null | tr -d '_' | tail -n 15"),
    ("Diagnose Prüfungsmodus", "cat /tmp/exam-diag.txt 2>/dev/null | tr -d '_' | tail -n 60", 60),
    ("Startzeit", "systemd-analyze 2>/dev/null | head -n 1"),
]


SUDO = {rb"(?i)\[sudo\][^\n]*: *$": USER_PW + "\n"}     # Passwortabfrage von sudo für »tester«


def exam_page(vm) -> str:
    """Prüfungsmodus mit einer Prüfungsseite im Gast (ohne Internet): Ist sie ganz zu sehen, stimmt die Tastatur,
    sperrt der Filter fremde Seiten? Gibt den Fehler zurück, sonst ""."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "exam-testseite.py"), "rb") as f:
        seite = base64.b64encode(zlib.compress(f.read(), 9)).decode()
    logf = "/run/pruefseite.log"
    vm.run(": > /tmp/seite.b64", 30)
    for i in range(0, len(seite), 700):                # kurze Zeilen: die serielle Konsole verschluckt lange
        vm.run(f"printf %s {seite[i:i + 700]} >> /tmp/seite.b64", 30)
    vm.run("python3 -c 'import base64,zlib;print(zlib.decompress(base64.b64decode(open(\"/tmp/seite.b64\").read())).decode())'"
           " > /tmp/exam-testseite.py; sudo install -m 755 /tmp/exam-testseite.py /usr/local/bin/exam-testseite; "
           f"sudo systemd-run -q --unit=pruefseite /usr/bin/python3 /usr/local/bin/exam-testseite {logf}", 60, SUDO)
    vm.run("sudo symfonos-exam start --url http://localhost:8000/ --yes --minutes 20 >/dev/null 2>&1", 120, SUDO)
    try:
        ende, text = time.time() + 240, ""
        while time.time() < ende and "Zypern" not in text:     # steht rechts: eine halb gezeichnete Seite fällt auf
            time.sleep(5)
            text = vm.screen_text("pruefungsseite") or ""
        vm.key("y")                                    # Tasten nach Lage: auf deutscher Belegung »zy«
        vm.key("z")
        time.sleep(10)
        _, abrufe = vm.run(f"cat {logf}", 30)
    finally:
        vm.run("sudo symfonos-exam stop --yes >/dev/null 2>&1; sudo systemctl stop pruefseite", 120, SUDO)
    fehler = []
    if "/geladen" not in abrufe:
        fehler.append("Seite nicht geladen")
    if "Zypern" not in text:
        fehler.append("Seite nicht vollständig auf dem Bildschirm")
    if "/eingabe?zy" not in abrufe:
        fehler.append("Tastatur nicht deutsch oder keine Eingabe")
    if "127.0.0.2 " in abrufe:
        fehler.append("fremde Seite wurde abgerufen")
    return "; ".join(fehler) + (f"\n{abrufe}" if fehler else "")


# Plasma läuft für tester: Sitzung, Leiste und Fensterverwaltung, und keines davon ist seit dem Start abgestürzt
PLASMA = r"""for i in $(seq 60); do pgrep -u tester -x plasmashell >/dev/null && break; sleep 2; done; sleep 20
loginctl list-sessions --no-legend; for p in plasmashell kwin_wayland ksmserver kded6; do
pgrep -u tester -x $p >/dev/null && echo "$p: läuft" || { echo "$p: FEHLT"; f=1; }; done
echo "== Abstürze"; coredumpctl list --no-pager --no-legend -b 2>/dev/null | grep -E 'plasma|kwin|ks|kded|sddm|startplasma' && f=1
[ -z "$f" ] && echo plasma-ok"""


def plasma_login(vm) -> str:
    """Am grafischen Anmeldebildschirm mit dem Passwort anmelden, wie ein Mensch: Startet Plasma? Gibt den Fehler
    zurück, sonst "". Fällt auf, wenn nach einem Update Anmeldung, Grafik oder Plasma nicht mehr zusammenpassen.
    Laufende Prozesse genügen nicht (der Bildschirm kann schwarz sein): Dock und Symbolleiste müssen zu sehen sein."""
    vm.run("sudo systemctl restart display-manager", 60, SUDO)
    time.sleep(20 * vm.scale)
    vm.shot("anmeldebildschirm")
    vm.type(USER_PW, de=True)
    vm.key("ret")
    bild = vm.expect_needle("desktop", 180)
    vm.run(f"echo {base64.b64encode(PLASMA.encode()).decode()} | base64 -d > /tmp/plasma.sh", 30)
    _, text = vm.run("sudo bash /tmp/plasma.sh", 300, SUDO)
    vm.shot("plasma")
    vm.run("sudo systemctl restart display-manager", 60, SUDO)      # Sitzung wieder beenden
    text = re.sub(r"__RC=\d+__", "", text).replace("VMT> ", "").strip()
    if bild:
        return f"Dock und Symbolleiste nicht zu sehen:\n{bild}\n{text}"
    return "" if re.search(r"^plasma-ok$", text, re.M) else text


def functional_checks(vm, variant: str) -> list[str]:
    """Funktionsprüfungen; gibt die Namen der fehlgeschlagenen zurück und protokolliert jede Prüfung."""
    failed = []
    for name, cmd, timeout, pattern, only in CHECKS:
        if only and only != variant:
            continue
        rc, out = vm.run(cmd, timeout, SUDO)
        text = re.sub(r"__RC=\d+__", "", out).replace("VMT> ", "").strip()     # stty -echo: kein Echo
        ok = bool(re.search(pattern, text, re.M)) if pattern else rc == 0
        log(f"Prüfung {'✓' if ok else '✗'} {name}" + ("" if ok else f" (Exit {rc}):\n{text[-1500:]}"))
        if not ok:
            failed.append(name)
    if variant == "desktop":
        fehler = exam_page(vm)
        log(f"Prüfung {'✗' if fehler else '✓'} Prüfungsseite (Bild, Tastatur, Filter)" + (f":\n{fehler}" if fehler else ""))
        if fehler:
            failed.append("Prüfungsseite")
        fehler = plasma_login(vm)
        log(f"Prüfung {'✗' if fehler else '✓'} Anmeldung am Bildschirm, Plasma startet" + (f":\n{fehler}" if fehler else ""))
        if fehler:
            failed.append("Anmeldung am Bildschirm")
    for name, cmd, *opt in INFO:
        _, out = vm.run(cmd, opt[0] if opt else 60, SUDO)
        text = re.sub(r"__RC=\d+__", "", out).replace("VMT> ", "")
        log(f"Info {name}:\n{text.strip()[-1500:]}")
    return failed


# Neuer Kernel nach einem Update: Der laufende wird als Reserve unter anderem Namen abgelegt, sein Startabbild
# erzeugt der echte kernel-hook neu – also das, was nach »syp upgrade« beim nächsten Start läuft.
# Protokoll in /root: /tmp/hook.log gehört nach den Funktionsprüfungen tester, root darf sie dort nicht überschreiben
# (fs.protected_regular=2).
KERNEL_NEU = r"""set -eu; cd /efi/EFI/Linux; k=$(uname -r); r=0.1-reserve-symfonos; m=/usr/lib/modules
cp -al $m/$k $m/$r; touch $m/$r/.syp-reserve; mv symfonos-$k.efi symfonos-$r.efi
/usr/lib/syp/kernel-hook >/root/hook.log 2>&1 || { tail -n 5 /root/hook.log; exit 1; }
ls; test -e symfonos-$k+3.efi && echo neu-ok"""
# Startabbild, das sicher abstürzt (kein init im Initramfs, Neustart nach einer Sekunde)
KERNEL_KAPUTT = r"""set -eu; cd /efi/EFI/Linux; k=$(uname -r)
dracut --force --quiet --uefi --kver $k --kernel-cmdline "$(tr -s "\n" " " < /etc/kernel/cmdline) rdinit=/fehlt panic=1" /tmp/k.efi
if command -v symfonos-secureboot >/dev/null; then symfonos-secureboot sign --if-keys /tmp/k.efi; fi
rm symfonos-$k.efi; cp /tmp/k.efi symfonos-$k+3.efi; ls; echo kaputt-ok"""


# Update eines alten Stands (ISO von vor Wochen) auf das Repo URL. Die Fehler, die das findet, sieht kein anderer Test:
# Sie hängen daran, dass noch das alte syp und die alten SELinux-Regeln laufen (Dezember 2026: auditd, polkit, semodule).
ALTSTAND = r"""set -eu; url=$1
printf '\n[[repo]]\nname = "testing"\nurl = "%s"\nflat = true\npriority = 5\n' "$url" >> /etc/syp/syp.toml
getenforce; syp info syp | grep Version; syp sync; syp -y upgrade > /tmp/update.log 2>&1 || { tail -n 30 /tmp/update.log; exit 1; }
grep -E '^->' /tmp/update.log | tail -n 100
echo "== Meldungen"; grep -nE 'Permission denied|Fehler|Warnung|fehlgeschlagen|Failed' /tmp/update.log && exit 1
echo "== falsch gekennzeichnet"; restorecon -Rnv /usr /etc /boot > /tmp/label.log 2>&1 || { tail -n 5 /tmp/label.log; exit 1; }
grep -v 'Regex version' /tmp/label.log | head -n 20; test "$(grep -c '^Would relabel' /tmp/label.log)" = 0
echo aktuell-ok"""
ALTSTAND_NACHHER = r"""set -eu; getenforce | grep -q Enforcing; systemctl is-active auditd dbus
syp -n upgrade | grep -q 'Nichts zu tun' || { echo "noch nicht alles aktualisiert"; syp -n upgrade | head -n 20; exit 1; }
echo "== Verweigerungen seit dem Start"; ausearch -m avc -ts boot 2>/dev/null | grep denied | cut -c1-300 | sort -u | head -n 20 || true
echo nachher-ok"""


def update_altstand(vm, url, start, login_installed, strict):
    """syp upgrade vom alten Stand unter enforcing, dann Neustart: Alles muss laufen und richtig gekennzeichnet sein."""
    def im_gast(titel, skript, muster, timeout, arg=""):
        vm.run(f"echo {base64.b64encode(skript.encode()).decode()} | base64 -d > /tmp/s.sh", 30)
        _, text = vm.run(f"sudo bash /tmp/s.sh {arg}", timeout, SUDO)
        text = re.sub(r"__RC=\d+__", "", text).replace("VMT> ", "").strip()
        if not re.search(muster, text, re.M):
            raise Fail(f"{titel}:\n{text[-3000:]}")
        log(f"Prüfung ✓ {titel}:\n{text[-3000:]}")

    im_gast("Update vom alten Stand", ALTSTAND, r"^aktuell-ok$", 1800, shlex.quote(url))
    vm.run("sudo sh -c '(sleep 2; systemctl reboot) >/dev/null 2>&1 &'", 60, SUDO)
    if not vm.wait_exit(300):
        raise Fail("Neustart nach dem Update: Das System fährt nicht herunter")
    vm.stop()
    vm = start("aktualisiert")
    login_installed(vm)
    system_state(vm, "Nach dem Update", strict)
    im_gast("Neustart nach dem Update", ALTSTAND_NACHHER, r"^nachher-ok$", 300)
    return vm


def kernel_update(vm, start, login_installed):
    """Kernel-Update auf systemd-boot: Der neue Kernel startet und gilt danach als bewährt; startet er nicht, läuft
    nach drei Versuchen ohne Zutun die Reserve. start(LABEL) startet die Platte neu, login_installed(vm) meldet an."""
    def im_gast(titel, skript, muster, timeout):
        # als eine Zeile: vm.run hängt die Abfrage des Exit-Codes an, ein Heredoc endete dann nie
        vm.run(f"echo {base64.b64encode(skript.encode()).decode()} | base64 -d > /tmp/s.sh", 30)
        _, text = vm.run("sudo sh /tmp/s.sh", timeout, SUDO)
        if not re.search(muster, text, re.M):
            raise Fail(f"{titel}:\n{text[-2000:]}")
        log(f"Prüfung ✓ {titel}")
        return text

    def neustart(label):
        # über run(): nach langen Schritten fragt sudo erneut nach dem Passwort
        vm.run("sudo sh -c '(sleep 2; systemctl reboot) >/dev/null 2>&1 &'", 60, SUDO)
        if not vm.wait_exit(180):
            raise Fail("Neustart: Das System fährt nicht herunter")
        vm.stop()
        return start(label)

    im_gast("Kernel-Update: drei Startversuche eingetragen", KERNEL_NEU, r"^neu-ok$", 600)
    vm = neustart("neuer-kernel")
    login_installed(vm)
    im_gast("Kernel-Update: neuer Kernel gestartet und bewährt",
            "systemctl is-system-running --wait; systemctl is-active syp-boot-ok systemd-bless-boot; ls /efi/EFI/Linux; "
            "bootctl status 2>/dev/null | grep 'Current Entry'; "
            "test -e /efi/EFI/Linux/symfonos-$(uname -r).efi && echo bewaehrt-ok", r"^bewaehrt-ok$", 300)
    im_gast("Kernel-Update: nicht startender Kernel eingesetzt", KERNEL_KAPUTT, r"^kaputt-ok$", 600)
    vm = neustart("kaputt-1")
    for i in (1, 2, 3):
        if not vm.wait_exit(180):
            raise Fail(f"Startversuch {i} des defekten Kernels endete nicht mit einem Neustart")
        vm.stop()
        log(f"Startversuch {i} des defekten Kernels gescheitert (gewollt)")
        vm = start(f"kaputt-{i + 1}" if i < 3 else "rueckfall")
    login_installed(vm)
    im_gast("Kernel-Update: automatischer Rückfall auf die Reserve",
            "bootctl status 2>/dev/null | grep 'Current Entry'; ls /efi/EFI/Linux; "
            "test -e /efi/EFI/Linux/symfonos-$(uname -r)+0-3.efi && echo rueckfall-ok",
            r"(?s)Current Entry: symfonos-0\.1-reserve-symfonos\.efi.*^rueckfall-ok$", 120)
    return vm


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("iso")
    ap.add_argument("--firmware", choices=["bios", "uefi"], required=True)
    ap.add_argument("--boot", choices=["grub", "systemd-boot"], required=True)
    ap.add_argument("--encrypt", action="store_true")
    ap.add_argument("--tpm", action="store_true", help="TPM 2.0 (swtpm), Installation mit --tpm, Start ohne Passphrase")
    ap.add_argument("--out", default="vm-test")
    ap.add_argument("--memory", default="4096")
    ap.add_argument("--grub-wait", type=float, default=20, help="Sekunden bis zum GRUB-Menü (KVM)")
    ap.add_argument("--strict", action="store_true", help="Live- und installiertes System müssen »running« sein")
    ap.add_argument("--variant", choices=["base", "desktop"], default="base",
                    help="welche Funktionsprüfungen im installierten System laufen")
    ap.add_argument("--no-checks", action="store_true", help="keine Funktionsprüfungen (nur Start und Anmeldung)")
    ap.add_argument("--kernel-update", action="store_true",
                    help="danach: neuer Kernel startet, defekter fällt auf die Reserve zurück (systemd-boot)")
    ap.add_argument("--update", metavar="URL", help="ISO ist ein alter Stand: nach der Installation auf dieses Paket-Repo "
                    "aktualisieren und neu starten, erst danach die Funktionsprüfungen (systemd-boot)")
    a = ap.parse_args()
    if a.update and (a.boot != "systemd-boot" or a.tpm or a.kernel_update):
        ap.error("--update braucht --boot systemd-boot, ohne --tpm und --kernel-update")
    if a.boot == "systemd-boot" and a.firmware != "uefi":
        ap.error("systemd-boot braucht --firmware uefi")
    if a.kernel_update and (a.boot != "systemd-boot" or a.tpm):
        ap.error("--kernel-update braucht --boot systemd-boot, ohne --tpm")
    if a.tpm and not (a.encrypt and a.firmware == "uefi"):
        ap.error("--tpm braucht --encrypt und --firmware uefi")
    out = os.path.realpath(a.out)
    os.makedirs(out, exist_ok=True)
    kvm = os.access("/dev/kvm", os.W_OK)
    scale = 1 if kvm else 6       # ohne KVM (TCG) läuft alles etwa sechsmal langsamer
    name = f"{a.firmware}-{a.boot}{'-luks' if a.encrypt else ''}{'-tpm' if a.tpm else ''}"
    log(f"VM-Test {name} ({'kvm' if kvm else 'tcg'})")

    disk = os.path.join(out, f"{name}-disk.qcow2")
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", disk, "20G"], check=True)
    base = ["-machine", f"q35,accel={'kvm' if kvm else 'tcg'}",
            "-cpu", "host" if kvm else "max,avx=off,avx2=off",      # emuliertes AVX stürzt ab (QEMU, vpmaskmov)
            "-m", a.memory, "-smp", "2", "-vga", "std",
            "-drive", f"file={disk},format=qcow2,if=none,id=hd0", "-device", "virtio-blk-pci,drive=hd0,bootindex=2",
            "-netdev", "user,id=n0", "-device", "virtio-net-pci,netdev=n0"]
    if a.variant == "desktop":
        # Soundkarte (Intel HDA) ohne Ausgabe auf dem Runner: PipeWire und SELinux im Audiobetrieb prüfen
        base += ["-audiodev", "none,id=snd0", "-device", "ich9-intel-hda", "-device", "hda-output,audiodev=snd0"]
    if a.firmware == "uefi":
        code = next((p for p in OVMF_CODE if os.path.exists(p)), None)
        vars_src = next((p for p in OVMF_VARS if os.path.exists(p)), None)
        if not code or not vars_src:
            raise SystemExit("OVMF nicht gefunden (Paket ovmf)")
        vars_ = os.path.join(out, f"{name}-OVMF_VARS.fd")
        shutil.copyfile(vars_src, vars_)      # bleibt für den Neustart erhalten (Starteinträge im NVRAM)
        base += ["-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={code}",
                 "-drive", f"if=pflash,format=raw,unit=1,file={vars_}"]

    tpm = None
    tpm_state = os.path.join(out, f"{name}-tpm")
    tpm_sock = os.path.join(out, f"{name}-tpm.sock")

    def start_tpm():
        """swtpm für einen VM-Start; der Zustand (und damit die LUKS-Bindung) bleibt im Verzeichnis erhalten."""
        nonlocal tpm
        os.makedirs(tpm_state, exist_ok=True)
        if os.path.exists(tpm_sock):
            os.unlink(tpm_sock)
        tpm = subprocess.Popen(["swtpm", "socket", "--tpm2", "--tpmstate", f"dir={tpm_state}",
                                "--ctrl", f"type=unixio,path={tpm_sock}"],
                               stdout=open(os.path.join(out, f"{name}-swtpm.log"), "a"), stderr=subprocess.STDOUT)
        for _ in range(100):
            if os.path.exists(tpm_sock):
                break
            time.sleep(0.1)
        return ["-chardev", f"socket,id=chrtpm,path={tpm_sock}", "-tpmdev", "emulator,id=tpm0,chardev=chrtpm",
                "-device", "tpm-tis,tpmdev=tpm0"]

    def stop_tpm():
        if tpm and tpm.poll() is None:
            tpm.terminate()
            tpm.wait(10)

    def passphrase(vm):
        # systemd: »Please enter passphrase for disk …: (press TAB for no echo)« – nach dem Doppelpunkt folgt
        # noch ein Hinweis, die Zeile endet also nicht mit »:«
        vm.expect([rb"(?i)passphrase for[^\n]*:"], 600)
        vm.shot("initramfs-passphrase")
        time.sleep(1)
        vm.send(LUKS_PW + "\n")
        log("Passphrase im Initramfs eingegeben")

    def start_installed(label):
        nonlocal vm
        vm = VM(out, f"{name}-{label}", base + extra, scale)      # nonlocal: sonst bliebe die VM bei einem Fehler stehen
        return vm

    def login_installed(vm):
        if a.encrypt:
            passphrase(vm)
        login(vm, "tester", USER_PW, 600)

    ok = False
    vm = None
    extra = []
    try:
        # --- 1. Live-System über die Firmware ---
        iso = ["-drive", f"file={os.path.realpath(a.iso)},format=raw,if=none,media=cdrom,readonly=on,id=cd0",
               "-device", "ide-cd,drive=cd0,bootindex=1"]
        vm = VM(out, f"{name}-live", base + iso + (start_tpm() if a.tpm else []), scale)
        # Der Live-Benutzer meldet sich nur an tty1 selbst an (leeres Passwort, seriell abgewiesen): für den Test
        # eine Root-Shell auf der seriellen Konsole statt des Anmeldeprompts – wie der angemeldete Mensch an tty1
        grub_add_console(vm, a.grub_wait, linux_line(os.path.realpath(a.iso)),
                         " systemd.debug_shell=ttyS0 systemd.mask=serial-getty@ttyS0.service")
        log("Live-System startet (GRUB vom Medium → Kernel → Initramfs)")
        vm.expect([rb"[$#] *$"], 600)
        time.sleep(2)
        vm.send("\nexport TERM=dumb PS1='V''MT> '; stty -echo cols 200\n")
        vm.expect([rb"VMT> "], 30)
        # Die Debug-Shell läuft unter SELinux als initrc_t; ein Mensch ist nach der Anmeldung unconfined_t.
        # Deshalb nur ein Test-Passwort setzen und an ttyS1 richtig anmelden (agetty → login → PAM).
        rc, outp = vm.run(f"echo 'live:{USER_PW}' | chpasswd && systemctl start serial-getty@ttyS1.service", 60)
        if rc:
            raise Fail(f"Anmeldung an ttyS1 nicht einrichtbar:\n{outp}")
        vm.use(1)
        login(vm, "live", USER_PW, 120)
        _, ctx = vm.run("id -Z", 30)
        log(f"Live-System: angemeldet als live ({ctx.strip().splitlines()[0] if ctx.strip() else '?'})")
        vm.shot("live-angemeldet")
        _, fw = vm.run("test -d /sys/firmware/efi && echo FW=uefi || echo FW=bios", 30)
        want = f"FW={a.firmware}"
        if want not in fw:
            got = "uefi" if "FW=uefi" in fw else "bios"
            raise Fail(f"Live-System meldet FW={got}, erwartet {want}")
        system_state(vm, "Live-System", a.strict)

        # --- 2. Installation im laufenden Live-System ---
        log(f"symfonos-install --boot {a.boot}{' (verschlüsselt)' if a.encrypt else ''}")
        opts = f"--disk /dev/vda --boot {a.boot} --user tester --hostname symfonos-test --yes"
        opts += "" if a.encrypt else " --no-encrypt"
        opts += " --tpm" if a.tpm else ""
        # cryptsetup (je nach Sprache »Enter passphrase …:« bzw. »Geben Sie die Passphrase … ein:«) endet mit »:«;
        # systemd-cryptenroll: »Please enter current passphrase for disk …: (press TAB for no echo)«
        answers = {rb"(?i)passphrase[^\n]*: *$": LUKS_PW + "\n",
                   rb"(?i)current passphrase[^\n]*:": LUKS_PW + "\n"} if a.encrypt else None
        rc, outp = vm.run(f"sudo env SYMFONOS_PASSWORD={USER_PW} symfonos-install {opts} 2>&1 | tail -n 40; "
                          "test ${PIPESTATUS[0]} = 0", 1800, answers)
        if rc:
            raise Fail(f"symfonos-install fehlgeschlagen:\n{outp[-3000:]}")
        if a.boot == "grub":
            # Testvorbereitung: serielle Konsole im installierten GRUB eintragen (der Test liest dort mit)
            dev = "/dev/mapper/vmtest" if a.encrypt else "/dev/vda3"
            rc, outp = vm.run(("sudo cryptsetup open /dev/vda3 vmtest; " if a.encrypt else "") +
                              f"sudo mount -o subvol=@ {dev} /mnt && "
                              "sudo sed -i -E 's@^([[:space:]]*linux[[:space:]].*)$@\\1 console=ttyS0,115200@' "
                              "/mnt/boot/grub/grub.cfg && sudo grep -c console=ttyS0 /mnt/boot/grub/grub.cfg; "
                              "r=$?; sudo umount /mnt; " + ("sudo cryptsetup close vmtest; " if a.encrypt else "") +
                              "test $r = 0", 120,
                              {rb"(?i)passphrase[^\n]*: *$": LUKS_PW + "\n"} if a.encrypt else None)
            if rc:
                raise Fail(f"grub.cfg ließ sich nicht anpassen:\n{outp[-2000:]}")
        if a.firmware == "uefi":
            _, entries = vm.run("sudo efibootmgr 2>&1 | head -n 20", 30)
            log("UEFI-Starteinträge:\n" + entries.strip())
        vm.send("sudo poweroff\n")
        if not vm.wait_exit(180):
            raise Fail("Live-System fährt nicht herunter")
        vm.stop()
        stop_tpm()

        # --- 3. Start von der Platte ---
        if a.boot == "systemd-boot":
            # »,,« steht in QEMU-Optionen für ein Komma im Wert
            extra = ["-smbios", "type=11,value=io.systemd.stub.kernel-cmdline-extra=console=ttyS0,,115200"]
        vm = VM(out, f"{name}-installiert", base + extra + (start_tpm() if a.tpm else []), scale)
        log("Installiertes System startet über die Firmware")
        if a.tpm:
            # Das TPM entsperrt die Wurzel; eine Passphrase-Abfrage hieße, die Bindung greift nicht
            before = vm.pos
            i, _ = vm.expect([rb"login: *$", rb"(?i)passphrase for[^\n]*:"], 600)
            vm.pos = before
            if i == 1:
                raise Fail("Initramfs fragt nach der Passphrase, obwohl das TPM die Platte entsperren sollte")
            log("Wurzel ohne Passphrase über das TPM entsperrt")
        elif a.encrypt:
            if a.boot == "grub":
                # GRUB entsperrt die Wurzel selbst (Bildschirm, nicht seriell), danach fragt das Initramfs erneut
                vm.expect_screen(r"(?i)passphrase", 120, "grub-passphrase")
                vm.type(LUKS_PW)
                vm.key("ret")
                log("Passphrase in GRUB eingegeben")
            passphrase(vm)
        login(vm, "tester", USER_PW, 600)
        vm.shot("installiert-angemeldet")
        _, info = vm.run("cat /proc/cmdline; findmnt -no SOURCE,FSTYPE,OPTIONS /; "
                         "test -d /sys/firmware/efi && bootctl status 2>/dev/null | sed -n '/Current Boot Loader/,/^$/p'", 60)
        log("Installiertes System:\n" + info.strip())
        if a.encrypt and "/dev/mapper/" not in info:
            raise Fail("Wurzel liegt nicht auf einem entsperrten LUKS-Gerät")
        system_state(vm, "Installiertes System", a.strict)
        if a.update:
            vm = update_altstand(vm, a.update, start_installed, login_installed, a.strict)
        if not a.no_checks:
            bad = functional_checks(vm, a.variant)
            if bad:
                raise Fail(f"Funktionsprüfungen fehlgeschlagen: {', '.join(bad)}")
        if a.kernel_update:
            vm = kernel_update(vm, start_installed, login_installed)
        ok = True
        log(f"VM-Test {name} bestanden")
    except Fail as e:
        print(f"::error title=VM-Test {name}::{str(e)[-3500:]}".replace("\n", "%0A"), flush=True)
        if vm:
            text = vm.screen_text("fehler")
            if text and text.strip():
                log("Bildschirm beim Fehler (Texterkennung):\n" + text.strip())
    finally:
        if vm:
            vm.stop()
        stop_tpm()
        if os.path.exists(disk):
            os.unlink(disk)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
