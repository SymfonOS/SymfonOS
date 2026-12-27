"""Bibliotheken, deren ABI sich ändert, ohne dass sich der SONAME ändert, brauchen gleich alte Nutzer.

OpenColorIO 2.5.2 fügte virtuelle Funktionen mitten in eine Klasse ein. Das gegen 2.5.0 gebaute Blender rief danach
die falsche Funktion auf und stürzte beim Start ab; tools/check-libs.py sieht so etwas nicht.
"""
import re
import tomllib
from pathlib import Path

import pytest

REZEPTE = Path(__file__).parent.parent / "distro" / "recipes"


def paket(name):
    return tomllib.loads((REZEPTE / name / "SYPBUILD.toml").read_text())["package"]


@pytest.mark.parametrize("bibliothek", ["opencolorio"])
def test_nutzer_verlangen_die_aktuelle_fassung(bibliothek):
    version = paket(bibliothek)["version"].rsplit("-", 1)[0]
    nutzer = {}
    for datei in REZEPTE.glob("*/SYPBUILD.toml"):
        p = tomllib.loads(datei.read_text())["package"]
        for d in p.get("depends", []):
            if re.split(r"[<>=]", d)[0] == bibliothek:
                nutzer[p["name"]] = d
    assert nutzer, f"niemand nutzt {bibliothek}?"
    falsch = {n: d for n, d in nutzer.items() if d != f"{bibliothek}>={version}"}
    assert not falsch, f"neu bauen (Revision erhöhen) und auf {bibliothek}>={version} heben: {falsch}"
