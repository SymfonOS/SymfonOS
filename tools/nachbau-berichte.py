#!/usr/bin/env python3
"""Nachbau-Berichte von Dritten auswerten (Issues mit dem Label »nachbau«, erzeugt von tools/nachbau.sh).

    tools/nachbau-berichte.py pruefen DATEI     # Bericht prüfen: Zusammenfassung (Markdown) und Label ausgeben
    tools/nachbau-berichte.py site OUTDIR      # OUTDIR/nachbau.html und OUTDIR/nachbau.json aus allen Berichten

Ein Bericht zählt je Paketversion als Bestätigung, wenn er »gleich« meldet; jede Abweichung wird hervorgehoben.
Bestätigungen werden je GitHub-Konto gezählt (ein Konto, das zehnmal nachbaut, ist ein unabhängiger Nachbauer).
Braucht für »site« gh (GH_TOKEN) und GITHUB_REPOSITORY.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
from pathlib import Path

LINE = re.compile(r"^- (?P<name>[A-Za-z0-9@._+-]+) (?P<version>\S+): (?P<status>gleich|\*\*ABWEICHEND\*\*|.+)$")


def parse(text: str) -> dict:
    """Bericht -> {"date", "machine", "results": [(name, version, status)]}; status: gleich|abweichend|fehler."""
    date = machine = ""
    results = []
    for line in text.splitlines():
        line = line.strip()
        if m := re.match(r"^#{2,4} Nachbau (\d{4}-\d{2}-\d{2})", line):
            date = m.group(1)
        elif line.startswith("Rechner:"):
            machine = line.split(":", 1)[1].strip()
        elif m := LINE.match(line):
            s = m.group("status")
            status = "gleich" if s == "gleich" else "abweichend" if "ABWEICHEND" in s else "fehler"
            results.append((m.group("name"), m.group("version"), status))
    return {"date": date, "machine": machine, "results": results}


def summary(report: dict) -> tuple[str, str]:
    """(Markdown-Kommentar, Label) für einen Bericht."""
    res = report["results"]
    if not report["date"] or not res:
        return ("Dieser Bericht ließ sich nicht auswerten: erwartet wird die Ausgabe von `tools/nachbau.sh` "
                "(»### Nachbau JJJJ-MM-TT« und Zeilen »- NAME VERSION: gleich«).", "nachbau-unlesbar")
    n = {k: sum(1 for r in res if r[2] == k) for k in ("gleich", "abweichend", "fehler")}
    lines = [f"**Nachbau vom {report['date']}:** {n['gleich']} gleich, {n['abweichend']} abweichend, "
             f"{n['fehler']} nicht gebaut."]
    bad = [f"`{a} {b}`" for a, b, s in res if s == "abweichend"]
    if bad:
        lines.append("Abweichend: " + ", ".join(bad) + " – bitte das Protokoll bzw. den Vergleich anhängen.")
    label = "nachbau-abweichung" if bad else "nachbau-gleich" if n["gleich"] else "nachbau-unvollstaendig"
    return "\n\n".join(lines), label


def aggregate(reports: list[dict]) -> dict:
    """[{author, url, report}] -> {"NAME VERSION": {"gleich": {autoren}, "abweichend": [urls]}}"""
    agg: dict = {}
    for r in reports:
        for name, ver, status in r["report"]["results"]:
            e = agg.setdefault(f"{name} {ver}", {"gleich": set(), "abweichend": []})
            if status == "gleich":
                e["gleich"].add(r["author"])
            elif status == "abweichend":
                e["abweichend"].append(r["url"])
    return agg


def collect(repo: str) -> list[dict]:
    out, page = [], 1
    while True:
        js = subprocess.run(["gh", "api", f"repos/{repo}/issues?labels=nachbau&state=all&per_page=100&page={page}"],
                            capture_output=True, text=True, check=True).stdout
        items = json.loads(js)
        for i in items:
            out.append({"author": i["user"]["login"], "url": i["html_url"], "report": parse(i.get("body") or "")})
        if len(items) < 100:
            return out
        page += 1


def render(agg: dict, nreports: int, now: dt.datetime) -> str:
    e = html.escape
    rows = []
    for key in sorted(agg, key=lambda k: (not agg[k]["abweichend"], k)):
        v = agg[key]
        cls = "bad" if v["abweichend"] else "good"
        links = " ".join(f'<a href="{e(u)}">Bericht</a>' for u in v["abweichend"][:3])
        rows.append(f'<tr><td class="mono">{e(key)}</td><td class="num {cls}">{len(v["gleich"])}</td>'
                    f'<td class="{cls}">{"abweichend " + links if v["abweichend"] else "bestätigt"}</td></tr>')
    body = "\n".join(rows) or '<tr><td colspan="3">Noch keine Nachbau-Berichte.</td></tr>'
    return f"""<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>symfonOS Nachbauten</title>
<style>:root{{--bg:#fbfbfd;--fg:#1c1c22;--mut:#666a73;--line:#e3e4ea;--good:#1f8a4c;--bad:#c0392b}}
@media (prefers-color-scheme:dark){{:root{{--bg:#16161b;--fg:#ececf1;--mut:#a0a3ad;--line:#2c2d35;--good:#4cc283;--bad:#ef6f61}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}}main{{max-width:900px;margin:0 auto;padding:24px 16px}}
p{{color:var(--mut)}}table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line)}}
.num{{text-align:right}}.mono{{font-family:ui-monospace,monospace}}.good{{color:var(--good)}}.bad{{color:var(--bad)}}
.wrap{{overflow-x:auto}}a{{color:inherit}}</style></head><body><main>
<h1>Unabhängige Nachbauten</h1>
<p>Jeder kann veröffentlichte Pakete mit <code>tools/nachbau.sh --einreichen</code> auf dem eigenen Rechner nachbauen
und das Ergebnis als Issue (Label <code>nachbau</code>) einreichen. Gezählt wird je Paketversion die Zahl der
GitHub-Konten, deren Nachbau bitgleich war. {nreports} Berichte, Stand {now:%d.%m.%Y %H:%M} UTC ·
<a href="nachbau.json">nachbau.json</a> · <a href="index.html">Updates in testing</a></p>
<div class="wrap"><table><thead><tr><th>Paket</th><th class="num">Nachbauer</th><th>Stand</th></tr></thead><tbody>
{body}
</tbody></table></div></main></body></html>
"""


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "pruefen":
        text, label = summary(parse(Path(argv[1]).read_text()))
        print(label)
        print(text)
        return 0
    if len(argv) == 2 and argv[0] == "site":
        out = Path(argv[1])
        out.mkdir(parents=True, exist_ok=True)
        reports = collect(os.environ.get("GITHUB_REPOSITORY", "SymfonOS/SymfonOS"))
        agg = aggregate(reports)
        now = dt.datetime.now(dt.timezone.utc)
        (out / "nachbau.html").write_text(render(agg, len(reports), now))
        (out / "nachbau.json").write_text(json.dumps(
            {"generated": now.isoformat(timespec="seconds"), "reports": len(reports),
             "packages": {k: {"bestaetigt_von": sorted(v["gleich"]), "abweichend": v["abweichend"]}
                          for k, v in sorted(agg.items())}}, indent=1, ensure_ascii=False))
        print(f":: Nachbau-Seite: {len(reports)} Berichte, {len(agg)} Paketversionen")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
