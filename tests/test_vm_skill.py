"""VM-Treiber (.claude/skills/vm-test/vm.py) ohne QEMU: Tastaturbelegungen, VM-Namen und PID-Prüfung, und
VM.run() gegen eine nachgebaute serielle Konsole (Unix-Socket, dahinter eine echte bash in einem pty)."""
from __future__ import annotations

import fcntl
import importlib.util
import shutil
import json
import os
import pty
import select
import signal
import socket
import string
import subprocess
import tempfile
import termios
import threading
from pathlib import Path

import pytest
from helpers import ROOT

spec = importlib.util.spec_from_file_location("symfonos_vm", ROOT / ".claude/skills/vm-test/vm.py")
vm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vm)


def machine(path, **state):
    m = vm.VM("test")
    m.dir, m.state = Path(path), Path(path) / "state.json"
    m.state.write_text(json.dumps(state))
    return m


@pytest.mark.parametrize("layout, dead", [("us", ""), ("de", "^`")])
def test_alle_zeichen_tippbar(tmp_path, monkeypatch, layout, dead):
    m, keys = machine(tmp_path, layout=layout), []
    monkeypatch.setattr(m, "chord", keys.append)
    chars = [c for c in string.printable if c not in "\r\x0b\x0c" + dead]
    m.type("".join(chars))
    assert len(keys) == len(chars) == len(set(keys))          # jedes Zeichen hat seine eigene Kombination
    for c in dead + "\x00µ":
        with pytest.raises(SystemExit) as e:
            m.type(c)
        assert e.value.code == 1


def test_y_und_z_vertauscht(tmp_path, monkeypatch):
    for layout, want in (("de", ["z", "y", "shift-z", "shift-y"]), ("us", ["y", "z", "shift-y", "shift-z"])):
        m, keys = machine(tmp_path, layout=layout), []
        monkeypatch.setattr(m, "chord", keys.append)
        m.type("yzYZ")
        assert keys == want


@pytest.mark.parametrize("name", ["", ".", "..", ".x", "../x", "a/b", "a b", "a\n", "ä"])
def test_ungueltiger_name(name):
    with pytest.raises(SystemExit):
        vm.VM(name)


def test_fremde_pid_lebt_nicht(tmp_path):
    assert not machine(tmp_path, pid=os.getpid()).alive()
    assert not machine(tmp_path, pid=2**31 - 1).alive()
    assert not machine(tmp_path).alive()
    with pytest.raises(SystemExit):
        machine(tmp_path).need()


class Serial:
    """ser1.sock wie bei QEMU: eine Shell (Echo an) überlebt die Verbindungen; ohne Gegenüber geht Ausgabe verloren.
    »/run/« wird im Eingabestrom durch das Testverzeichnis ersetzt (ohne root nicht beschreibbar)."""

    def __init__(self, path):
        self.run_dir = os.fsencode(path) + b"/"
        self.master, slave = pty.openpty()
        self.sh = subprocess.Popen(["bash", "--norc", "--noprofile", "--noediting", "-i"],
                                   stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                                   env=dict(os.environ, PS1="# ", PS2="> ", HISTFILE="/dev/null"),
                                   # Strg+C wirkt auch, wenn der Aufrufer der Tests SIGINT ignoriert (Hintergrundlauf)
                                   preexec_fn=lambda: (signal.signal(signal.SIGINT, signal.SIG_DFL),
                                                       fcntl.ioctl(0, termios.TIOCSCTTY, 0)))
        os.close(slave)
        seen = b""
        while b"# " not in seen:                                       # vorher würde Strg+C die Shell beenden
            seen += os.read(self.master, 65536)
        self.swallow = 0                                               # so viele Zeilen gehen verloren
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(os.path.join(path, "ser1.sock"))
        self.server.listen()
        self.stop_r, self.stop_w = os.pipe()
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        conn, pending = None, b""
        while True:
            ready = select.select([self.stop_r, self.master, conn or self.server], [], [])[0]
            if self.stop_r in ready:
                break
            if self.master in ready:
                data = os.read(self.master, 65536)
                if conn:
                    try:
                        conn.sendall(data)
                    except OSError:
                        pass
            if self.server in ready:
                conn, pending = self.server.accept()[0], b""
            elif conn and conn in ready:
                try:
                    data = conn.recv(65536)
                except ConnectionResetError:                           # geschlossen, ohne alles zu lesen: wie ein Ende
                    data = b""
                if not data:
                    conn.close()
                    conn = None
                    continue
                if b"\x03" in data:                                   # Strg+C sofort, wie die echte Leitung
                    os.write(self.master, b"\x03")
                    pending, data = b"", data.rpartition(b"\x03")[2]
                *lines, pending = (pending + data).split(b"\n")       # ganze Zeilen: »/run/« nie zerteilt
                for x in lines:
                    if self.swallow:
                        self.swallow -= 1
                        continue
                    os.write(self.master, x.replace(b"/run/", self.run_dir) + b"\n")
        if conn:
            conn.close()

    def close(self):
        os.write(self.stop_w, b"x")
        self.thread.join(5)
        self.sh.kill()                                                 # nur die eigene Shell
        self.sh.wait(5)
        self.server.close()
        for fd in (self.master, self.stop_r, self.stop_w):
            os.close(fd)


@pytest.fixture
def gast(monkeypatch):
    with tempfile.TemporaryDirectory(prefix="vm-") as d:               # kurz: Unix-Sockets fassen nur ~108 Zeichen
        serial = Serial(d)
        m = machine(d)
        monkeypatch.setattr(m, "need", lambda: None)
        m.serial = serial
        try:
            yield m
        finally:
            serial.close()


def test_run_ausgabe_und_exit_code(gast):
    assert gast.run("echo hallo", 5) == (0, "hallo\n")                 # erster Befehl: Echo noch an
    assert gast.run("echo nein >&2; exit 7", 5) == (7, "nein\n")
    assert gast.run("printf 'eins\\nzwei\\n\\ndrei\\n'\nfalse", 5) == (1, "eins\nzwei\n\ndrei\n")
    assert gast.run("echo 'Grüße: äöüß € – »x«'", 5) == (0, "Grüße: äöüß € – »x«\n")
    assert gast.run("printf ohne-ende", 5) == (0, "ohne-ende")
    assert gast.run("true", 5) == (0, "")
    assert not list(gast.dir.glob("vm-*"))                             # Übertragungsdatei wieder weg


def test_run_versucht_es_bald_wieder(gast):
    gast.serial.swallow = 1                                            # die Shell verschluckt die erste Zeile
    assert gast.run("echo da", 5) == (0, "da\n")


def test_verbindung_mit_ungelesenem_text_geschlossen(gast):
    with socket.socket(socket.AF_UNIX) as s:                           # die Gegenseite sieht dann »Connection reset«
        s.connect(str(gast.dir / "ser1.sock"))
        s.sendall(b"echo ungelesen\n")
        select.select([s], [], [], 5)
    assert gast.run("echo danach", 5) == (0, "danach\n")


def test_run_langer_befehl(gast):
    text = "".join(f"{i:05d};" for i in range(1500))                   # 9000 Zeichen in einer Zeile
    assert gast.run(f"printf %s '{text}'", 5) == (0, text)


def test_run_zeitueberschreitung(gast, capsys):
    with pytest.raises(vm.Guest) as e:
        gast.run("echo vorher; sleep 30", 0.8)
    assert e.value.code == 124 and "Zeitüberschreitung" in str(e.value)
    assert "vorher" in capsys.readouterr().out
    assert gast.run("echo wieder da", 5) == (0, "wieder da\n")


def test_run_liest_nicht_die_eigenen_zeilen(gast):
    # ein Befehl, der von stdin liest, darf die folgenden Zeilen des Skripts nicht verschlucken
    assert gast.run("cat\necho zwei", 5) == (0, "zwei\n")


@pytest.mark.skipif(not (shutil.which("convert") and shutil.which("compare")), reason="ImageMagick fehlt")
def test_differs_cursor_und_fenster(tmp_path):
    def bild(name, *zeichnen):
        subprocess.run(["convert", "-size", "1280x800", "xc:#335588", *zeichnen, str(tmp_path / name)], check=True)
        return (tmp_path / name).read_bytes()

    leer = bild("leer.png")
    cursor = bild("cursor.png", "-fill", "white", "-draw", "rectangle 268,211 276,228")
    fenster = bild("fenster.png", "-fill", "black", "-draw", "rectangle 184,137 1095,688")
    assert not vm.differs(leer, leer) and not vm.differs(leer, cursor, 0.001)
    assert vm.differs(leer, fenster) and vm.differs(leer, fenster, 0.001)
