"""tools/konsole.sh: Anmeldezeile auf der seriellen Konsole finden, auch wenn Journalzeilen dazwischenstehen."""
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent
MUSTER = "symfonos-test login:"
# Wortlaut aus dem Bootstrap-Lauf 51322436945 (Desktop-Installationstest, 23.12.2026)
ZERTEILT = (
    b"Kernel 6.16.1-symfonos on an x86_64 (ttyS0)\r\n\r\n"
    b'symfonos-test[    6.989203] sddm-helper-start-wayland[733]: \x1b[0;1;38:5:185m"pci id for fd 21"\x1b[0m\r\n'
    b'[    6.991634] sddm-helper-start-wayland[733]: \x1b[0;1;38:5:185m"kmsro: driver missing\\n"\x1b[0m\r\n'
    b" login: [    7.002412] sddm-helper-start-wayland[733]: weiter\r\n")


def hat(tmp_path, inhalt, muster=MUSTER):
    log = tmp_path / "serial.log"
    if inhalt is not None:
        log.write_bytes(inhalt)
    return subprocess.run(["bash", "-euo", "pipefail", "-c", '. "$1"; konsole_hat "$2" "$3"', "_",
                           str(ROOT / "tools/konsole.sh"), str(log), muster], timeout=30).returncode == 0


def test_anmeldung_gefunden(tmp_path):
    assert hat(tmp_path, b"\r\nsymfonos-test login: ")
    assert hat(tmp_path, ZERTEILT)
    # langes Log nach dem Treffer: kein SIGPIPE-Fehler durch pipefail
    assert hat(tmp_path, ZERTEILT + b"x" * 100 + b"\n" + b"zeile\n" * 300000)


def test_ohne_anmeldung_kein_treffer(tmp_path):
    """Name und Aufforderung allein, eine andere Aufforderung oder ein fehlendes Log zählen nicht."""
    assert not hat(tmp_path, None)
    assert not hat(tmp_path, b"")
    assert not hat(tmp_path, ZERTEILT.split(b" login:")[0])
    assert not hat(tmp_path, b"[    1.483881] systemd[1]: Hostname set to <symfonos-test>.\r\nlocalhost login: ")
    assert not hat(tmp_path, b"[    3.0] systemd-resolved[415]: Using system hostname 'symfonos-test'.\r\n login: ")


def test_installationstest_nutzt_die_suche():
    text = (ROOT / "tools/install-test.sh").read_text()
    assert 'konsole_hat "$serial" "$p"' in text and 'want=("symfonos-test login:")' in text
