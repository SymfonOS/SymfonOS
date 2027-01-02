"""Anmeldung am Bildschirm im VM-Test (tools/vm-test.py): »bestanden« nur, wenn der Desktop wirklich zu sehen ist."""
import importlib.util
import json
import sys

from helpers import ROOT

sys.path.insert(0, str(ROOT / "tools"))
import needle  # noqa: E402

spec = importlib.util.spec_from_file_location("vmtest", ROOT / "tools/vm-test.py")
vmtest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vmtest)


def bild(mit_desktop):
    """PPM 1280×800, schwarz oder mit Dock und Symbolleiste aus der Referenz »desktop«"""
    rgb = bytearray(1280 * 800 * 3)
    if mit_desktop:
        for i, a in enumerate(json.loads((ROOT / "distro/needles/desktop.json").read_text())["areas"]):
            ref = needle.read(ROOT / f"distro/needles/desktop-{i}.png")
            for y in range(ref.h):
                z = ((a["y"] + y) * 1280 + a["x"]) * 3
                rgb[z:z + ref.w * 3] = ref.rgb[y * ref.w * 3:(y + 1) * ref.w * 3]
    return b"P6\n1280 800\n255\n" + bytes(rgb)


def maschine(tmp_path, bilder):
    vm = object.__new__(vmtest.VM)
    vm.out, vm.name, vm.scale, vm.ports = str(tmp_path), "t", 1, []
    folge = iter(bilder)
    vm.monitor = lambda cmd: open(cmd.split(" ", 1)[1], "wb").write(next(folge, bilder[-1]))
    return vm


def test_desktop_muss_zu_sehen_sein(tmp_path, monkeypatch):
    uhr = [0.0]
    monkeypatch.setattr(vmtest.time, "time", lambda: uhr[0])
    monkeypatch.setattr(vmtest.time, "sleep", lambda s: uhr.__setitem__(0, uhr[0] + s))
    # erst halb geschrieben, dann schwarz, dann fertig
    assert maschine(tmp_path, [bild(True)[:5000], bild(False), bild(True)]).expect_needle("desktop", 60) == ""
    fehler = maschine(tmp_path, [bild(False)]).expect_needle("desktop", 6)
    assert "Dock" in fehler and "NICHT gefunden" in fehler
    assert not list(tmp_path.glob("*.ppm"))
