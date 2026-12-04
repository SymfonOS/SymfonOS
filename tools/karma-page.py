#!/usr/bin/env python3
"""Weboberfläche für die Karma-Abstimmung (wie Bodhi bei Fedora): eine statische Seite für GitHub Pages.

Liest die offenen testing-Issues (tools/testing-karma.py legt sie an), zählt die Stimmen wie promote.py
und schreibt eine Übersicht aller Updates in testing: Paket, Version, Tage in testing, nötige Wartezeit,
Karma, Stand. Abgestimmt wird über die Knöpfe 👍/👎 – sie führen zum Issue, die Anmeldung übernimmt GitHub
(je Konto eine Stimme, Bots zählen nicht). Ohne Server, ohne eigene Konten.

    tools/karma-page.py OUTDIR                 # OUTDIR/index.html und OUTDIR/updates.json schreiben
    tools/karma-page.py --demo OUTDIR          # mit Beispieldaten, ohne GitHub (zum Ansehen)

Dazu OUTDIR/feed.xml: ein Atom-Feed der Updates in testing, damit Tester neue Updates im Feedreader sehen.

Braucht gh (GH_TOKEN) und GITHUB_REPOSITORY, außer mit --demo.
"""
from __future__ import annotations

import datetime as dt
import html
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

STABLE_KARMA, UNSTABLE_KARMA = 3, -2   # wie tools/promote.py


def _karma_tool():
    spec = importlib.util.spec_from_file_location("testing_karma", Path(__file__).with_name("testing-karma.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def parse_body(body: str) -> dict:
    """Stand aus dem Issue-Text von testing-karma.py: Tage in testing, Wartezeit, Sicherheitsupdate, Zustand."""
    out: dict = {"days": None, "need": None, "security": "(Sicherheitsupdate)" in body, "state": ""}
    m = re.search(r"Wartezeit von ([\d.]+) Tagen", body)
    if m:
        out["need"] = float(m.group(1))
    m = re.search(r"\*\*Stand:\*\* ([\d.]+) Tage in testing, Karma [+-]?\d+ – (.*)", body)
    if m:
        out["days"], out["state"] = float(m.group(1)), m.group(2).strip()
    return out


def collect() -> list[dict]:
    tk = _karma_tool()
    updates = []
    for tag, issue in tk.open_issues().items():
        name, _, version = tag.partition(" ")
        info = parse_body(issue.get("body") or "")
        updates.append({"name": name, "version": version, "issue": issue["number"], "url": issue["html_url"],
                        "karma": tk.karma_of(issue["number"]), "created": issue.get("created_at"), **info})
    return updates


def verdict(u: dict) -> tuple[str, str]:
    """(CSS-Klasse, Text) für die Spalte »Aussicht«."""
    k = u["karma"]
    if k <= UNSTABLE_KARMA:
        return "bad", "abgelehnt – bleibt in testing"
    if k >= STABLE_KARMA:
        return "good", "bestätigt – nach einem Tag in stable"
    need, days = u.get("need"), u.get("days")
    if need is not None and days is not None:
        rest = max(need - days, 0)
        return "wait", ("bereit für stable" if rest == 0 else f"noch {rest:g} Tag{'e' if rest != 1 else ''}")
    return "wait", "wartet"


def render(updates: list[dict], repo: str, now: dt.datetime) -> str:
    e = html.escape
    rows = []
    for u in sorted(updates, key=lambda u: (not u.get("security"), u["name"])):
        cls, text = verdict(u)
        vote = f'{e(u["url"])}'
        days = "–" if u.get("days") is None else f'{u["days"]:g}'
        need = "–" if u.get("need") is None else f'{u["need"]:g}'
        sec = ' <span class="tag sec">Sicherheit</span>' if u.get("security") else ""
        rows.append(f"""<tr data-name="{e(u['name'])}" data-state="{cls}">
<td><a href="{vote}">{e(u['name'])}</a>{sec}</td><td class="mono">{e(u['version'])}</td>
<td class="num">{days} / {need}</td><td class="num karma {cls}">{u['karma']:+d}</td><td>{e(text)}</td>
<td class="vote"><a class="btn" href="{vote}" title="funktioniert – am Issue mit 👍 abstimmen">👍</a>
<a class="btn" href="{vote}" title="kaputt – am Issue mit 👎 abstimmen und beschreiben">👎</a></td></tr>""")
    body = "\n".join(rows) or '<tr><td colspan="6" class="empty">Zurzeit wartet kein Update in testing.</td></tr>'
    stamp = now.strftime("%d.%m.%Y %H:%M UTC")
    return f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>symfonOS Updates</title>
<link rel="alternate" type="application/atom+xml" title="symfonOS Updates in testing" href="feed.xml">
<style>
:root{{--bg:#fbfbfd;--fg:#1c1c22;--mut:#666a73;--line:#e3e4ea;--acc:#7c5cff;--good:#1f8a4c;--bad:#c0392b;--wait:#8a6d1f}}
@media (prefers-color-scheme:dark){{:root{{--bg:#16161b;--fg:#ececf1;--mut:#a0a3ad;--line:#2c2d35;--acc:#a08cff;
--good:#4cc283;--bad:#ef6f61;--wait:#d9b44a}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}}
main{{max-width:1000px;margin:0 auto;padding:24px 16px}}
h1{{margin:0 0 4px;font-size:1.6em}} p{{color:var(--mut);margin:4px 0 16px}}
a{{color:var(--acc)}} input{{width:100%;max-width:320px;padding:8px;border:1px solid var(--line);border-radius:6px;
background:transparent;color:var(--fg);margin-bottom:12px}}
.wrap{{overflow-x:auto}} table{{border-collapse:collapse;width:100%}}
th,td{{text-align:left;padding:8px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{color:var(--mut);font-weight:600;font-size:.9em}} .num{{text-align:right;white-space:nowrap}}
.mono{{font-family:ui-monospace,monospace;font-size:.9em}} .karma{{font-weight:700}}
.good{{color:var(--good)}} .bad{{color:var(--bad)}} .wait{{color:var(--wait)}}
.tag{{font-size:.75em;padding:1px 6px;border-radius:10px;margin-left:6px}} .sec{{background:var(--bad);color:#fff}}
.btn{{text-decoration:none;padding:2px 6px;border:1px solid var(--line);border-radius:6px}} .vote{{white-space:nowrap}}
.empty{{color:var(--mut);text-align:center;padding:24px}} footer{{color:var(--mut);font-size:.85em;margin-top:16px}}
</style></head><body><main>
<h1>symfonOS Updates in testing</h1>
<p>Pakete in <em>testing</em> warten in der Regel 7 Tage (Sicherheitsupdates kürzer) auf <em>stable</em>. Ab Karma +{STABLE_KARMA} genügt ein Tag, ab
{UNSTABLE_KARMA} bleibt ein Paket in testing. Abstimmen: Update installieren (<code>testing</code> in
<code>/etc/syp/syp.toml</code> aktivieren, <code>sudo syp upgrade</code>), ausprobieren, dann 👍 oder 👎 – die
Anmeldung läuft über GitHub, je Konto zählt eine Stimme.</p>
<input id="q" type="search" placeholder="Paket suchen …" aria-label="Paket suchen">
<div class="wrap"><table><thead><tr><th>Paket</th><th>Version</th><th class="num">Tage / nötig</th>
<th class="num">Karma</th><th>Aussicht</th><th>Abstimmen</th></tr></thead><tbody>
{body}
</tbody></table></div>
<footer>{len(updates)} Updates · Stand {stamp} · <a href="https://github.com/{e(repo)}/issues?q=is%3Aissue+is%3Aopen+label%3Atesting">alle testing-Issues</a> ·
<a href="updates.json">updates.json</a> · <a href="feed.xml">Feed</a> · <a href="nachbau.html">Unabhängige Nachbauten</a></footer>
</main><script>
document.getElementById('q').addEventListener('input',function(){{var q=this.value.toLowerCase();
document.querySelectorAll('tbody tr[data-name]').forEach(function(r){{
r.style.display=r.dataset.name.toLowerCase().indexOf(q)<0?'none':'';}});}});
</script></body></html>
"""


def feed(updates: list[dict], repo: str, now: dt.datetime) -> str:
    """Atom-Feed: ein Eintrag je Update in testing (neueste zuerst), Link zum Abstimmen im Issue."""
    e = html.escape
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    entries = []
    for u in sorted(updates, key=lambda u: u.get("created") or "", reverse=True):
        _, text = verdict(u)
        title = f"{u['name']} {u['version']}" + (" (Sicherheitsupdate)" if u.get("security") else "")
        entries.append(f"""<entry><title>{e(title)}</title><id>{e(u['url'])}</id>
<link href="{e(u['url'])}"/><updated>{e(u.get('created') or stamp)}</updated>
<summary>Karma {u['karma']:+d} – {e(text)}</summary></entry>""")
    return f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>symfonOS Updates in testing</title><author><name>symfonOS</name></author>
<id>https://github.com/{e(repo)}/issues?q=label%3Atesting</id><updated>{stamp}</updated>
<link href="https://github.com/{e(repo)}/issues?q=is%3Aissue+is%3Aopen+label%3Atesting"/>
{chr(10).join(entries)}
</feed>
"""


def demo() -> list[dict]:
    return [
        {"name": "glibc", "version": "2.42-2", "issue": 1, "url": "https://example.invalid/1", "karma": 1,
         "days": 6, "need": 7, "security": False, "state": "wartet"},
        {"name": "openssl", "version": "3.5.4-1", "issue": 2, "url": "https://example.invalid/2", "karma": 3,
         "days": 1, "need": 2, "security": True, "state": "wartet"},
        {"name": "kwin", "version": "6.5.3-1", "issue": 3, "url": "https://example.invalid/3", "karma": -2,
         "days": 3, "need": 7, "security": False, "state": "von Testern abgelehnt (Karma -2)"},
    ]


def main(argv: list[str]) -> int:
    args = [a for a in argv if a != "--demo"]
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    out = Path(args[0])
    out.mkdir(parents=True, exist_ok=True)
    updates = demo() if "--demo" in argv else collect()
    repo = os.environ.get("GITHUB_REPOSITORY", "SymfonOS/SymfonOS")
    now = dt.datetime.now(dt.timezone.utc)
    (out / "index.html").write_text(render(updates, repo, now))
    (out / "feed.xml").write_text(feed(updates, repo, now))
    (out / "updates.json").write_text(json.dumps({"generated": now.isoformat(timespec="seconds"),
                                                  "updates": updates}, indent=1, ensure_ascii=False))
    print(f":: Karma-Seite: {len(updates)} Updates in testing")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
