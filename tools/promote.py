#!/usr/bin/env python3
"""Übernimmt Pakete aus dem Kanal »testing« nach »stable« (vergleichbar mit Fedoras Bodhi).

Ein Paket wird übernommen, wenn
  * es mindestens --min-days Tage in testing liegt (Sicherheitsupdates: --security-days, Standard 0),
  * es nicht gesperrt ist (Datei testing/hold oder --hold: je Zeile »name« oder »name version«, # Kommentar),
  * Tester es nicht abgelehnt haben (Karma ≤ --unstable-karma, Standard -2; Karma wie bei Bodhi: --karma
    nennt je »name version« die Summe der Stimmen, siehe tools/testing-karma.py) – mit Karma ≥ --stable-karma
    (Standard 3) genügt schon --karma-days (Standard 1) statt der vollen Wartezeit,
  * alle Abhängigkeiten in stable plus den ebenfalls übernommenen Paketen erfüllbar sind
    (sonst würde stable brechen; das Paket wartet dann auf seine Abhängigkeiten),
  * es keine Abhängigkeit eines Pakets bricht, das schon in stable liegt,
  * keinem Programm in stable eine Bibliothek fehlt (SONAME aus den ELF-Dateien, tools/soname.py): Der Paketname
    passt bei einer neuen Bibliotheksversion weiter, das alte Programm startet aber nicht mehr, und
  * kein Programm in stable für die neue Fassung erst neu gebaut werden musste: Verlangt die neue Fassung eines Programms
    eine höhere Mindestversion (»opencolorio>=2.5.2«), hat sich die Bibliothek womöglich ohne neuen Namen geändert;
    beide kommen dann nur zusammen, und
  * stable keine gleiche oder neuere Version hat.

Nimmt ein Sicherheitsupdate Paketen in stable eine Bibliothek oder Abhängigkeit weg, kommen deren neu gebaute Fassungen
aus testing ohne Wartezeit mit (sonst wartete die Sicherheitslücke auf sie), ebenso was diese oder das Sicherheitsupdate
selbst in neuerer Fassung voraussetzen. Gesperrte und abgelehnte kommen nicht mit.

Seit wann ein Paket in testing liegt, steht in testing/promotion.json (vom Werkzeug gepflegt).
Der Index von testing wird nur mit gültiger Signatur (--pub) gelesen; stable wird mit -k neu signiert.

  tools/promote.py --testing out/repo/testing --stable out/repo/stable --pub release.pub -k release.key
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import soname

SYP = os.environ.get("SYP_BIN", "syp")
DEP = re.compile(r"^\s*([^<>=\s]+)\s*(>=|<=|=|<|>)?\s*(\S+)?\s*$")


def syp(*args: str) -> str:
    r = subprocess.run([SYP, *map(str, args)], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"promote: syp {' '.join(map(str, args[:2]))}: {r.stderr.strip()}")
    return r.stdout


_vc: dict[tuple[str, str], int] = {}


def vercmp(a: str, b: str) -> int:
    if (a, b) not in _vc:
        _vc[(a, b)] = int(syp("vercmp", a, b).strip())
    return _vc[(a, b)]


def load(repo: Path, pub: str | None) -> list[dict]:
    if not (repo / "index.json.zst").exists():
        return []
    args = ["repo-show", repo] + (["--pub", pub] if pub else [])
    return json.loads(syp(*args)).get("packages", [])


class Universe:
    """Was nach der Übernahme in stable stünde: je Paketname die neueste Version + provides."""

    def __init__(self, entries: list[dict]):
        self.pkgs: dict[str, dict] = {}
        for e in entries:
            self.add(e["info"])

    def add(self, info: dict) -> None:
        cur = self.pkgs.get(info["name"])
        if cur is None or vercmp(info["version"], cur["version"]) > 0:
            self.pkgs[info["name"]] = info

    def satisfies(self, dep: str) -> bool:
        return any(self._one(alt) for alt in dep.split("|"))

    def _one(self, dep: str) -> bool:
        m = DEP.match(dep)
        if not m:
            return False
        name, op, ver = m.groups()
        cands = []
        for p in self.pkgs.values():
            if p["name"] == name:
                cands.append(p["version"])
            for prov in p.get("provides", []):
                pm = DEP.match(prov)
                if pm and pm.group(1) == name:
                    cands.append(pm.group(3) or p["version"])
        if not op:
            return bool(cands)
        for v in cands:
            c = vercmp(v, ver)
            if {"=": c == 0, ">=": c >= 0, "<=": c <= 0, ">": c > 0, "<": c < 0}[op]:
                return True
        return False


class Libraries:
    """SONAMEs je Paketdatei; gleiche Dateien (sha256) werden nur einmal gelesen."""

    def __init__(self) -> None:
        self.seen: dict[str, dict] = {}

    def read(self, repo: Path, entries: list[dict]) -> None:
        todo = {e["sha256"]: repo / e["file"] for e in entries if e["sha256"] not in self.seen}
        with ThreadPoolExecutor(os.cpu_count() or 2) as ex:
            self.seen.update(zip(todo, ex.map(soname.scan, todo.values())))

    def has(self, e: dict) -> set[str]:
        return set(self.seen[e["sha256"]]["hat"])

    def missing(self, pkgs: dict[str, dict]) -> set[tuple[str, str]]:
        """(Paket, Bibliothek), die in dieser Zusammenstellung niemand mitbringt"""
        there = set().union(*(self.has(e) for e in pkgs.values())) if pkgs else set()
        return {(n, b) for n, e in pkgs.items() for b in self.seen[e["sha256"]]["braucht"] if b not in there}


def newest_of(entries: list[dict]) -> dict[str, dict]:
    best: dict[str, dict] = {}
    for e in entries:
        n = e["info"]["name"]
        if n not in best or vercmp(e["info"]["version"], best[n]["info"]["version"]) > 0:
            best[n] = e
    return best


def read_hold(path: Path) -> set[tuple[str, str | None]]:
    held = set()
    if path.exists():
        for line in path.read_text().splitlines():
            parts = line.split("#", 1)[0].split()
            if parts:
                held.add((parts[0], parts[1] if len(parts) > 1 else None))
    return held


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--testing", type=Path, required=True)
    ap.add_argument("--stable", type=Path, required=True)
    ap.add_argument("--pub", help="öffentlicher Schlüssel für den testing-Index (Pflicht außer mit --insecure)")
    ap.add_argument("--insecure", action="store_true", help="testing-Index ohne Signaturprüfung lesen (nur Tests)")
    ap.add_argument("-k", "--key", help="Signaturschlüssel für den stable-Index")
    ap.add_argument("--hold", type=Path, help="Sperrliste (Standard: TESTING/hold)")
    ap.add_argument("--name", default="symfonos")
    ap.add_argument("--arch", default="x86_64")
    ap.add_argument("--min-days", type=float, default=7)
    ap.add_argument("--security-days", type=float, default=0)
    ap.add_argument("--karma", type=Path, help="JSON {\"name version\": Karma} (tools/testing-karma.py)")
    ap.add_argument("--stable-karma", type=int, default=3)
    ap.add_argument("--unstable-karma", type=int, default=-2)
    ap.add_argument("--karma-days", type=float, default=1)
    ap.add_argument("--report", type=Path, help="Stand je Paket in testing als JSON schreiben")
    ap.add_argument("--now", type=float, default=None, help=argparse.SUPPRESS)
    ap.add_argument("-n", "--dry-run", action="store_true")
    a = ap.parse_args()
    if not a.pub and not a.insecure:
        ap.error("--pub fehlt (oder --insecure)")
    now = a.now if a.now is not None else time.time()

    testing = load(a.testing, a.pub)
    stable = load(a.stable, None)
    state_file = a.testing / "promotion.json"
    seen = json.loads(state_file.read_text()) if state_file.exists() else {}
    for e in testing:
        seen.setdefault(e["file"], now)
    seen = {f: t for f, t in seen.items() if any(e["file"] == f for e in testing)}
    testing = [e for e in testing if (a.testing / e["file"]).exists()]     # wie publish-repo.sh
    if not a.dry_run:
        state_file.write_text(json.dumps(seen, indent=1, sort_keys=True) + "\n")

    held = read_hold(a.hold or a.testing / "hold")
    karma = json.loads(a.karma.read_text()) if a.karma and a.karma.exists() else {}
    report: dict[str, dict] = {}
    have = {e["info"]["name"]: e["info"]["version"] for e in stable}
    reasons: dict[str, str] = {}
    cands = []
    for e in testing:
        i = e["info"]
        tag = f"{i['name']} {i['version']}"
        days = (now - seen[e["file"]]) / 86400
        need = a.security_days if i.get("security") else a.min_days
        if i["name"] in have and vercmp(i["version"], have[i["name"]]) <= 0:
            continue
        k = int(karma.get(tag, 0))
        if k >= a.stable_karma:
            need = min(need, a.karma_days)
        report[tag] = {"name": i["name"], "version": i["version"], "days": round(days, 2), "need": need,
                       "karma": k, "security": bool(i.get("security"))}
        if (i["name"], None) in held or (i["name"], i["version"]) in held:
            reasons[tag] = "gesperrt (hold)"
        elif k <= a.unstable_karma:
            reasons[tag] = f"von Testern abgelehnt (Karma {k})"
        elif days < need:
            reasons[tag] = f"erst {days:.1f} von {need:g} Tagen in testing"
        else:
            cands.append(e)
    cands = list(newest_of(cands).values())      # je Name nur die neueste Version
    # Bibliotheken: was in stable schon vorher fehlte, zählt nicht; bei neuen Paketen auch nicht, was weder stable noch
    # testing mitbringt (private oder nachgeladene Bibliotheken – das fertige System prüft tools/check-libs.py)
    libs = Libraries()
    libs.read(a.stable, stable)
    libs.read(a.testing, testing)
    in_stable = newest_of(stable)
    in_testing = newest_of(testing)
    pre_missing = libs.missing(in_stable)
    nowhere = {b for _, b in libs.missing(in_testing)} - {b for e in in_stable.values() for b in libs.has(e)}
    pulled: dict[str, str] = {}                  # mitgenommen: Name → Sicherheitsupdate, das es braucht
    dropped: set[int] = set()

    def pull(name: str, culprit: dict) -> bool:
        """Neue Fassung von name mitnehmen: Ein Sicherheitsupdate bräche die alte in stable oder setzt die neue voraus"""
        c = culprit["info"]
        e = in_testing.get(name)
        if not (c.get("security") or c["name"] in pulled) or e is None or id(e) in dropped:
            return False
        i = e["info"]
        tag = f"{i['name']} {i['version']}"
        if ((name in have and vercmp(i["version"], have[name]) <= 0) or any(x["info"]["name"] == name for x in cands) or
                reasons.get(tag, "").startswith(("gesperrt", "von Testern"))):
            return False
        cands.append(e)
        pulled[name] = pulled.get(c["name"], c["name"])
        reasons.pop(tag, None)
        return True

    def bound_to(e: dict, uni: Universe) -> list[tuple[str, str]]:
        """Pakete in stable, deren neue Fassung in testing diese Version von e als Mindestversion nennt: (Name, Abhängigkeit)"""
        name, ver = e["info"]["name"], e["info"]["version"]
        if name not in have:
            return []
        out = []
        for n, new in in_testing.items():
            cur = uni.pkgs.get(n)
            if n == name or n not in have or cur is None or vercmp(cur["version"], new["info"]["version"]) >= 0:
                continue
            for d in new["info"].get("depends", []):
                m = DEP.match(d)
                if (m and m.group(1) == name and m.group(2) in (">=", ">", "=") and d not in cur.get("depends", []) and
                        vercmp(have[name], m.group(3)) < 0 <= vercmp(ver, m.group(3))):
                    out.append((n, d))
        return out
    # Fixpunkt: Kandidaten zurückstellen, deren Abhängigkeiten unerfüllbar wären – oder die Abhängigkeiten
    # von Paketen brechen würden, die schon in stable liegen (z. B. »lib<2« bei lib 2 in testing).
    # Was in stable schon vorher unerfüllbar war, zählt nicht (sonst blockierte es jede Übernahme).
    base = Universe(stable)
    pre_broken = {(n, d) for n, i in base.pkgs.items() for d in i.get("depends", []) if not base.satisfies(d)}
    while True:
        uni = Universe(stable)
        for e in cands:
            uni.add(e["info"])
        broken = [(e, d) for e in cands for d in e["info"].get("depends", []) if not uni.satisfies(d)]
        cand_names = {e["info"]["name"] for e in cands}
        new_pull = False
        for e, d in broken:              # was ein Sicherheitsupdate in neuerer Fassung voraussetzt, kommt mit
            names = [m.group(1) for alt in d.split("|") if (m := DEP.match(alt))]
            if any(n in in_testing and Universe([in_testing[n]]).satisfies(d) and pull(n, e) for n in names):
                new_pull = True
        for e in list(cands):            # Neubau nötig, obwohl die Bibliothek ihren Namen behielt
            for n, d in bound_to(e, uni):
                # ohne Wartezeit nur ein reiner Neubau (gleiche Version, höhere Revision)
                same = in_testing[n]["info"]["version"].rpartition("-")[0] == have[n].rpartition("-")[0]
                if same and pull(n, e):
                    new_pull = True
                elif n not in {x["info"]["name"] for x in cands}:
                    broken.append((e, f"bricht {n} {have[n]}: Neubau verlangt {d}"))
        for n, i in uni.pkgs.items():
            if n in cand_names:
                continue
            for d in i.get("depends", []):
                if (n, d) in pre_broken or uni.satisfies(d):
                    continue
                names = {DEP.match(alt).group(1) for alt in d.split("|") if DEP.match(alt)}
                for e in cands:  # Schuld sind die Kandidaten, die den Namen ersetzen oder bereitstellen
                    prov = {m.group(1) for p in e["info"].get("provides", []) if (m := DEP.match(p))}
                    if e["info"]["name"] in names or prov & names:
                        if pull(n, e):
                            new_pull = True
                            break
                        broken.append((e, f"bricht {n} {i['version']}: {d}"))
        if new_pull:
            continue
        for n, b in sorted(libs.missing({**in_stable, **{e["info"]["name"]: e for e in cands}}) - pre_missing):
            if n in cand_names:
                if b in nowhere:
                    continue
                e = next(e for e in cands if e["info"]["name"] == n)
                if any(pull(x, e) for x, t in in_testing.items() if b in libs.has(t)):
                    new_pull = True
                    continue
                broken += [(e, f"Bibliothek »{b}« fehlt in stable") for e in cands if e["info"]["name"] == n]
                continue
            for e in list(cands):        # Schuld ist, wessen bisherige Fassung die Bibliothek mitbrachte
                if e["info"]["name"] in in_stable and b in libs.has(in_stable[e["info"]["name"]]) - libs.has(e):
                    if pull(n, e):
                        new_pull = True
                        break
                    broken.append((e, f"bricht {n} {have[n]}: {b}"))
        if new_pull:
            continue
        if not broken:
            break
        drop = {id(e) for e, _ in broken}
        first: dict[str, str] = {}
        for e, d in broken:
            why = d if d.startswith(("bricht ", "Bibliothek ")) else f"Abhängigkeit »{d}« in stable nicht erfüllbar"
            first.setdefault(f"{e['info']['name']} {e['info']['version']}", why)
        reasons.update(first)
        dropped |= drop
        cands = [e for e in cands if id(e) not in drop]
        # Fällt das Sicherheitsupdate weg, warten auch die nur seinetwegen mitgenommenen Pakete wieder
        left = {e["info"]["name"] for e in cands}
        for n, why in [(n, w) for n, w in pulled.items() if w not in left or n not in left]:
            del pulled[n]
            for e in [e for e in cands if e["info"]["name"] == n]:
                cands.remove(e)
                reasons[f"{n} {e['info']['version']}"] = f"kommt mit {why}, das selbst noch wartet"

    order = sorted(cands, key=lambda e: e["info"]["name"])
    # Wartende ältere Versionen, zu denen testing schon eine neuere hat, sind überholt: kein eigenes Issue,
    # keine eigene Zeile (die neueste Version vertritt sie; liegt eine ältere lange genug, kommt sie trotzdem).
    newest: dict[str, str] = {}
    for r in report.values():
        if r["name"] not in newest or vercmp(r["version"], newest[r["name"]]) > 0:
            newest[r["name"]] = r["version"]
    superseded = {t for t in reasons if t in report and report[t]["version"] != newest[report[t]["name"]]}
    for e in order:
        n = e["info"]["name"]
        why = "  [Sicherheit]" if e["info"].get("security") else f"  [mit {pulled[n]}]" if n in pulled else ""
        print(f"  → stable: {n} {e['info']['version']}{why}")
    for tag, why in sorted(reasons.items()):
        if tag in superseded:
            continue
        print(f"  ⏸ {tag}: {why}")
    if order and not a.dry_run:
        files = [a.testing / e["file"] for e in order]
        args = ["repo-add", a.stable, *files, "--name", a.name, "--arch", a.arch] + (["-k", a.key] if a.key else [])
        syp(*args)
    if a.report:
        for e in order:
            report[f"{e['info']['name']} {e['info']['version']}"]["status"] = "stable"
        for tag, why in reasons.items():
            if tag in report and tag not in superseded:
                report[tag].update(status="wartet", reason=why)
        for r in report.values():
            r.setdefault("status", "ersetzt")      # neuere Version derselben Pakets kommt nach stable
        a.report.write_text(json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    print(f":: {len(order)} übernommen, {len(reasons) - len(superseded)} zurückgestellt"
          + (f", {len(superseded)} ältere Versionen überholt" if superseded else "")
          + (" (Trockenlauf)" if a.dry_run else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
