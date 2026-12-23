"""symfonos-install: Schritte, die sich ohne Platte prüfen lassen."""
import os
import pty
import subprocess
from pathlib import Path

INSTALLER = Path(__file__).resolve().parent.parent / "distro/installer/symfonos-install"


def password_step(tmp_path, fails):
    """Nur der Passwortschritt, mit einem passwd, das die ersten Eingaben ablehnt."""
    t = INSTALLER.read_text()
    step = t[t.index("if [[ -n ${SYMFONOS_PASSWORD:-} ]]"):t.index('echo "Root-Konto bleibt')]
    s = tmp_path / "schritt.sh"
    s.write_text("set -euo pipefail\nn=0 USERNAME=anna MNT=/ziel\n"
                 f"chroot() {{ n=$((n+1)); ((n>{fails})); }}\n{step}echo \"fertig nach $n\"\n")
    return s


def test_rejected_password_is_asked_again(tmp_path):
    # passwd gibt nach drei schwachen Passwörtern auf; die Installation brach dann nach dem Kopieren ohne Bootloader ab
    m, sl = pty.openpty()
    try:
        r = subprocess.run(["bash", password_step(tmp_path, 2)], stdin=sl, capture_output=True, text=True,
                           timeout=20, env={k: v for k, v in os.environ.items() if k != "SYMFONOS_PASSWORD"})
    finally:
        os.close(m)
        os.close(sl)
    assert r.returncode == 0 and "fertig nach 3" in r.stdout


def test_no_endless_loop_without_terminal(tmp_path):
    r = subprocess.run(["bash", password_step(tmp_path, 99)], stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, timeout=20,
                       env={k: v for k, v in os.environ.items() if k != "SYMFONOS_PASSWORD"})
    assert r.returncode == 1 and "Kein Passwort gesetzt" in r.stderr
