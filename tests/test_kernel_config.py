"""Kernel-Einstellungen: Das Rezept bricht ab, wenn der Kernel eine gewünschte Einstellung nicht übernimmt."""
import subprocess
import sys
import tomllib
from pathlib import Path

LINUX = Path(__file__).resolve().parents[1] / "distro/recipes/linux"


def pruefen(tmp_path, soll, ist):
    (tmp_path / "soll").write_text(soll)
    (tmp_path / "ist").write_text(ist)
    r = subprocess.run([sys.executable, LINUX / "config-pruefen.py", tmp_path / "soll", tmp_path / "ist"],
                       capture_output=True, text=True)
    return r.returncode, r.stdout


def test_fehlende_einstellung_bricht_ab(tmp_path):
    soll = "# Kommentar\nCONFIG_A=y\nCONFIG_B=m\n# CONFIG_C is not set\n"
    assert pruefen(tmp_path, soll, "CONFIG_A=y\nCONFIG_B=m\n")[0] == 0
    assert pruefen(tmp_path, soll, "CONFIG_A=y\n")[0] == 1                    # B stillschweigend weg
    assert pruefen(tmp_path, soll, "CONFIG_A=y\nCONFIG_B=y\n")[0] == 1        # anders als gewünscht
    code, text = pruefen(tmp_path, soll, "CONFIG_A=y\nCONFIG_B=m\nCONFIG_C=y\n")
    assert code == 1 and "CONFIG_C: gewünscht n, gesetzt y" in text


def test_rezept_prueft_und_bringt_die_tonfirmware_mit():
    rezept = tomllib.loads((LINUX / "SYPBUILD.toml").read_text())
    bau = rezept["build"]["build"]
    assert bau.index("olddefconfig") < bau.index("config-pruefen.py") < bau.rindex("make")
    # SOF ohne Firmware nimmt Notebooks den Ton, den sie vorher hatten
    config = (LINUX / "symfonos.config").read_text()
    assert "CONFIG_SND_SOC_SOF_INTEL_TOPLEVEL=y" in config and "sof-firmware" in rezept["package"]["depends"]


def test_notebook_treiber():
    config = (LINUX / "symfonos.config").read_text().splitlines()
    for name in ("I2C_HID_ACPI", "USB_VIDEO_CLASS", "TYPEC_UCSI", "USB4", "VMD", "RTW89_8852BE", "ATH11K_PCI", "MT7925E", "IGC"):
        assert f"CONFIG_{name}=m" in config, name
