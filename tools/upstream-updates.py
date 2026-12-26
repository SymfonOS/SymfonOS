#!/usr/bin/env python3
"""Veraltete Pakete finden: Version im Rezept gegen die Release-Tags des Projekts.

    tools/upstream-updates.py [PAKET ...]      # Übersicht; ohne Pakete: alle, deren Git-Repo bekannt ist
    tools/upstream-updates.py --gate           # Rückgabe 1, wenn einem Paket aus distro/upstream.toml mit
                                               # kritisch = true eine Korrekturversion der eigenen Reihe fehlt

»Reihe« ist, was die Update-Regeln (docs/QUALITAET.md) auch zwischen zwei Releases erlauben: gleiche Version bis
auf die letzte Stelle (257.8 → 257.13, 3.5.2 → 3.5.10). `reihe = N` in distro/upstream.toml setzt die Zahl der
Stellen, die gleich bleiben müssen (curl: 1, also 8.15.0 → 8.24.0). Eine ganz neue Reihe wird nur genannt.

Das Repo ergibt sich aus der Quelladresse (GitHub, GitLab) oder steht in distro/upstream.toml. Gefragt wird mit
`git ls-remote`: kein Konto, kein Rate-Limit. Die Tags sind nur ein Hinweis auf eine neue Version; für die Echtheit
der Quelle sorgen wie bisher Prüfsumme und Signatur (tools/source-sigs.py).

`ende = "JJJJ-MM-TT"` in distro/upstream.toml: Ab diesem Tag pflegt das Projekt die Reihe nicht mehr; dann schlägt
--gate an, auch wenn es in der Reihe nichts Neueres gibt.
`reihe = 0`: jede neuere Version ist eine Korrektur (Microcode, dessen Version nur ein Datum ist).
Rückgabe: 0 = in Ordnung, 1 = Korrekturen fehlen (nur --gate), 2 = nur Netzfehler.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECIPES = Path(os.environ.get("UPSTREAM_RECIPES", ROOT / "distro/recipes"))
CONF = Path(os.environ.get("UPSTREAM_CONF", ROOT / "distro/upstream.toml"))
REPO = re.compile(r"^(https://github\.com/[^/]+/[^/]+)/(?:archive|releases)/|^(https://gitlab[^/]*/.+?)/-/")
# Vorabversionen und Fremdes: 3.6.0-alpha1, v2.41-rc2, 1.0b3
VORAB = re.compile(r"(alpha|beta|rc|pre|dev|snapshot|test|draft|nightly|start|branch|[0-9][ab][0-9])", re.I)


def zahlen(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version))


def ohne_rel(version: str) -> str:
    return version.rsplit("-", 1)[0]


def tag_muster(version: str, tag: str | None) -> re.Pattern:
    """Muster für Tags dieses Projekts. tag: Vorlage mit {v} (openssl-{v}); sonst v1.2.3, 1.2.3 oder NAME-1.2.3."""
    zahl = r"(?P<v>\d+(?:[._]\d+)*(?:[pP_]+\d+)?)"
    if tag:
        vor, nach = tag.split("{v}")
        return re.compile("^" + re.escape(vor) + zahl + re.escape(nach) + "$")
    return re.compile(r"^(?:[A-Za-z][A-Za-z0-9+]*[-_])*[vV]?" + zahl + "$")


def tags(repo: str) -> list[str]:
    r = subprocess.run(["git", "ls-remote", "--tags", "--refs", repo], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    if r.returncode:
        raise OSError((r.stderr.strip().splitlines() or ["git ls-remote gescheitert"])[-1])
    return [z.split("refs/tags/", 1)[1] for z in r.stdout.splitlines() if "refs/tags/" in z]


def vergleich(version: str, namen: list[str], reihe: int | None = None, tag: str | None = None
              ) -> tuple[str | None, str | None]:
    """(neueste Korrektur der Reihe, neueste Version überhaupt), jeweils None, wenn es nichts Neueres gibt."""
    hier = zahlen(ohne_rel(version))
    muster = tag_muster(version, tag)
    fest = len(hier) - 1 if reihe is None else reihe
    kandidaten = []
    for t in namen:
        m = muster.match(t)
        if not m or VORAB.search(t[:m.start("v")] + t[m.end("v"):]):
            continue
        z = zahlen(m["v"])
        # Datums-Tags (20250101) neben 1.2.3 und umgekehrt gehören zu einer anderen Zählung
        if z and hier and (z[0] > 1000) == (hier[0] > 1000):
            kandidaten.append((z, re.sub(r"[_]", ".", m["v"])))
    neuer = [k for k in kandidaten if k[0] > hier]
    in_reihe = [k for k in neuer if (fest > 0 or reihe == 0) and k[0][:fest] == hier[:fest]]
    return (max(in_reihe)[1] if in_reihe else None, max(neuer)[1] if neuer else None)


def quelle(rezept: dict) -> str | None:
    for s in rezept.get("source", []):
        m = REPO.match(s.get("url", ""))
        if m:
            return m[1] or m[2]
    return None


def pruefe(name: str, conf: dict, heute: datetime.date) -> dict:
    with open(RECIPES / name / "SYPBUILD.toml", "rb") as f:
        r = tomllib.load(f)
    e = {"name": name, "version": r["package"]["version"], "kritisch": bool(conf.get("kritisch")),
         "reihe": None, "neu": None, "fehler": None, "ende": None}
    if conf.get("ende") and datetime.date.fromisoformat(conf["ende"]) <= heute:
        e["ende"] = conf["ende"]
    repo = conf.get("repo") or quelle(r)
    if not repo:
        e["fehler"] = "kein Git-Repo bekannt (distro/upstream.toml)"
        return e
    try:
        e["reihe"], e["neu"] = vergleich(e["version"], tags(repo), conf.get("reihe"), conf.get("tag"))
    except (OSError, subprocess.TimeoutExpired) as ex:
        e["fehler"] = f"{repo}: {ex}"
    return e


def main() -> int:
    p = argparse.ArgumentParser(description="Veraltete Pakete finden")
    p.add_argument("--gate", action="store_true", help="Rückgabe 1, wenn kritischen Paketen Korrekturen fehlen")
    p.add_argument("pakete", nargs="*")
    a = p.parse_args()
    conf = tomllib.loads(CONF.read_text()) if CONF.exists() else {}
    fremd = [n for n in [*conf, *a.pakete] if not (RECIPES / n / "SYPBUILD.toml").exists()]
    if fremd:
        print("kein Rezept: " + ", ".join(fremd), file=sys.stderr)
        return 1
    namen = a.pakete
    if not namen:
        namen = sorted(d.parent.name for d in RECIPES.glob("*/SYPBUILD.toml")
                       if d.parent.name in conf or quelle(tomllib.loads(d.read_text())))
    heute = datetime.date.today()
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        erg = list(pool.map(lambda n: pruefe(n, conf.get(n, {}), heute), namen))
    offen = [e for e in erg if e["kritisch"] and (e["reihe"] or e["ende"])]
    print("| Paket | hier | Korrektur der Reihe | neueste Version | |\n|---|---|---|---|---|")
    for e in sorted(erg, key=lambda e: (not e["kritisch"], not (e["reihe"] or e["ende"]), e["name"])):
        if not (e["reihe"] or e["neu"] or e["ende"] or e["fehler"]):
            continue
        hinweis = [h for h in ("**kritisch**" if e["kritisch"] else "",
                               f"Reihe seit {e['ende']} ohne Pflege" if e["ende"] else "", e["fehler"] or "") if h]
        print(f"| {e['name']} | {e['version']} | {e['reihe'] or '–'} | {e['neu'] or '–'} | {', '.join(hinweis)} |")
    fehler = [e for e in erg if e["fehler"]]
    print(f"\n{len(erg)} Pakete geprüft: {sum(bool(e['reihe']) for e in erg)} mit Korrekturen in der eigenen Reihe, "
          f"{len(offen)} davon kritisch oder ohne Pflege, {len(fehler)} nicht prüfbar")
    if a.gate and offen:
        return 1
    # ein kritisches Paket, das sich nicht prüfen lässt, darf nicht als »in Ordnung« durchgehen
    return 2 if any(e["kritisch"] for e in fehler) else 0


if __name__ == "__main__":
    sys.exit(main())
