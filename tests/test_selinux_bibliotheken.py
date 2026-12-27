"""restorecon muss sich nach einem Update seiner eigenen Bibliotheken noch starten lassen.

syp vor 1.0.0-35 setzt SELinux-Kontexte erst am Ende der Transaktion mit restorecon. Kommt dabei eine Bibliothek neu,
die restorecon selbst lädt, darf es sie unter enforcing nicht lesen, und das ganze System bleibt falsch gekennzeichnet.
"""
import subprocess
import tomllib
from pathlib import Path

import pytest

REZEPTE = Path(__file__).parent.parent / "distro" / "recipes"
# Bibliothek und die Fassung, mit der syp 1.0.0-33 ausgeliefert wurde: Erst eine neuere braucht das Skript
BIBLIOTHEKEN = {
    "audit": ("/usr/lib/libaudit.so.1.", "4.1.1-2"),
    "pcre2": ("/usr/lib/libpcre2-8.so.0.", "10.45-1"),
    "libselinux": ("/usr/lib/libselinux.so.1", "3.8.1-1"),
    "libsepol": ("/usr/lib/libsepol.so.2", "3.8.1-2"),
    "glibc": ("/usr/lib/libc.so.6", "2.42-2"),
}


@pytest.mark.parametrize("paket", BIBLIOTHEKEN)
def test_bibliothek_kennzeichnet_sich_selbst(paket):
    datei, alt = BIBLIOTHEKEN[paket]
    rezept = tomllib.loads((REZEPTE / paket / "SYPBUILD.toml").read_text())
    if rezept["package"]["version"] == alt:
        return
    skript = rezept.get("scripts", {}).get("post_upgrade", "")
    assert f"system_u:object_r:lib_t:s0 {datei}" in skript, f"{paket}: post_upgrade muss {datei}* kennzeichnen"
    subprocess.run(["sh", "-n", "-c", skript], check=True)


def skript(paket):
    rezept = tomllib.loads((REZEPTE / paket / "SYPBUILD.toml").read_text())
    text = rezept["scripts"]["post_upgrade"]
    subprocess.run(["sh", "-n", "-c", text], check=True)
    return rezept["package"]["version"], text


def test_regeln_sind_fuer_semodule_lesbar():
    """Aus demselben Grund durfte semodule die neuen Regeln nicht lesen, sie kamen nie im System an (27.12.2026)."""
    _, text = skript("symfonos-selinux")
    kennzeichnen = text.find("system_u:object_r:usr_t:s0 /usr/share/selinux/refpolicy/symfonos.pp")
    assert 0 <= kennzeichnen < text.index("semodule -s"), "symfonos.pp vor semodule kennzeichnen"


def test_refpolicy_update_kennzeichnet_ihre_kontexte():
    """selinux-refpolicy bringt auch file_contexts mit: Ohne Kennzeichnung liest restorecon sie am Ende nicht, und das
    ganze System bleibt falsch gekennzeichnet (in der VM am 27.12.2026: polkit und D-Bus verweigert)."""
    version, text = skript("selinux-refpolicy")
    if version == "2.20250213-4":   # Fassung, mit der syp 1.0.0-33 ausgeliefert wurde
        return
    for ziel in ("/usr/share/selinux/refpolicy", "/etc/selinux/refpolicy"):
        treffer = text.find(f"{ziel}")
        assert "setfattr" in text and 0 <= treffer < text.index("semodule -s"), f"{ziel} vor semodule kennzeichnen"
