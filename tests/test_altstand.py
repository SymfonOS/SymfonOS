"""Alter Stand für den Update-Test: tools/altstand.sh (Release aufheben) und die passenden Einträge in vm-tests.yml."""
import json
import os
import re
import subprocess
import time

import pytest
from helpers import ROOT

GH = r'''#!/usr/bin/env python3
import json, os, sys
f = os.environ["STAND"]; r = json.load(open(f)); a = sys.argv[1:]
def ende(): json.dump(r, open(f, "w")); sys.exit(0)
if a[0] == "api" and "-X" in a: ende()
if a[0] == "api":
    tag = a[1].rsplit("/", 1)[1]
    print(r[tag][1]) if tag in r else sys.exit(1)
elif a[1] == "view": sys.exit(a[2] not in r)
elif a[1] == "delete": del r[a[2]]; ende()
elif a[1] == "edit": r[a[a.index("--tag") + 1]] = r.pop(a[2]); ende()
'''


def tage(n):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - n * 86400))


@pytest.mark.parametrize("vorher, nachher", [
    ({"neu": ["B", tage(0)]}, {"alt": "B"}),                                     # noch kein alter Stand
    ({"neu": ["B", tage(0)], "alt": ["A", tage(59)]}, {"neu": "B", "alt": "A"}),  # noch frisch genug
    ({"neu": ["B", tage(0)], "alt": ["A", tage(61)]}, {"alt": "B"}),             # abgelaufen: ersetzen
    ({"alt": ["A", tage(61)]}, {"alt": "A"}),                                    # ohne Nachfolger nicht löschen
    ({}, {}),
])
def test_altstand_aufheben(tmp_path, vorher, nachher):
    (tmp_path / "gh").write_text(GH)
    (tmp_path / "gh").chmod(0o755)
    stand = tmp_path / "stand.json"
    stand.write_text(json.dumps(vorher))
    subprocess.run([ROOT / "tools/altstand.sh", "neu", "alt", "Titel"], check=True, timeout=30,
                   env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", STAND=str(stand), GITHUB_REPOSITORY="a/b"))
    assert {t: v[0] for t, v in json.loads(stand.read_text()).items()} == nachher


def test_jeder_alte_stand_wird_aufgehoben_und_geprueft():
    bau = (ROOT / ".github/workflows/bootstrap.yml").read_text()
    jobs = re.findall(r"- \{ name: [\w-]+, iso: ([\w-]+), .*encrypt: \"(.*)\" \}", (ROOT / ".github/workflows/vm-tests.yml").read_text())
    assert len(jobs) == 8
    staende = {iso for iso, _ in jobs if iso.startswith("altstand")}
    assert staende == {"altstand", "altstand-desktop"}
    for s in staende:
        assert f"-nightly {s} " in bau
        assert all("--update" in opts for iso, opts in jobs if iso == s)
