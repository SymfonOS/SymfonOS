#!/usr/bin/env python3
"""Ist jede gewünschte Kernel-Einstellung auch wirklich gesetzt?  config-pruefen.py GEWÜNSCHT .config

»make olddefconfig« lässt Einstellungen stillschweigend weg, wenn eine Voraussetzung fehlt. So fehlten bis 6.16.1-6
BPF (IPAddressDeny= wirkungslos), Schlüsselringe und der Ton auf Notebooks, ohne dass es jemand merkte."""
import re
import sys


def lesen(datei: str) -> dict[str, str]:
    werte = {}
    with open(datei, encoding="utf-8") as f:
        for zeile in f:
            if m := re.match(r"(CONFIG_\w+)=(.*)", zeile):
                werte[m[1]] = m[2]
            elif m := re.match(r"# (CONFIG_\w+) is not set", zeile):
                werte[m[1]] = "n"
    return werte


soll, ist = lesen(sys.argv[1]), lesen(sys.argv[2])
fehlt = [f"{k}: gewünscht {v}, gesetzt {ist.get(k, 'n')}" for k, v in soll.items() if ist.get(k, "n") != v]
print("\n".join(fehlt) or f"alle {len(soll)} Kernel-Einstellungen gesetzt")
sys.exit(1 if fehlt else 0)
