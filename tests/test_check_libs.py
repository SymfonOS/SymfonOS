"""tools/check-libs.py: Programme, deren Bibliothek fehlt oder umbenannt wurde, dürfen nicht veröffentlicht werden."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


def pruefen(wurzel):
    return subprocess.run([sys.executable, "-I", ROOT / "tools/check-libs.py", wurzel], capture_output=True, text=True)


@pytest.mark.skipif(not shutil.which("cc") or not shutil.which("readelf"), reason="braucht cc und readelf")
def test_umbenannte_bibliothek(tmp_path):
    lib, prog = tmp_path / "usr/lib", tmp_path / "usr/bin"
    lib.mkdir(parents=True)
    prog.mkdir()
    (tmp_path / "a.c").write_text("int a(void){return 0;}\n")
    (tmp_path / "p.c").write_text("int a(void); int main(void){return a();}\n")
    subprocess.run(["cc", "-shared", "-fPIC", "-nostdlib", "-Wl,-soname,liba.so.1.5.0", "-o", lib / "liba.so.1.5.0",
                    tmp_path / "a.c"], check=True)
    subprocess.run(["cc", "-nostdlib", "-Wl,-e,main", "-o", prog / "p", tmp_path / "p.c", lib / "liba.so.1.5.0"], check=True)
    r = pruefen(tmp_path)
    assert r.returncode == 0, r.stdout
    (lib / "liba.so.1.5.0").rename(lib / "liba.so.1.7")
    r = pruefen(tmp_path)
    assert r.returncode == 1 and "liba.so.1.5.0 fehlt für usr/bin/p" in r.stdout


def test_image_bau_bricht_ab():
    t = (ROOT / "distro/bootstrap/50-image.sh").read_text()
    block = t.split("tools/check-libs.py", 1)[1].split("\nfi\n", 1)[0]
    assert "exit 1" in block
