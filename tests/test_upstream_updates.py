"""tools/upstream-updates.py: Versionsvergleich gegen Release-Tags, ohne Netz (lokale Git-Repos)."""
import importlib.util
import os
import pathlib
import subprocess
import sys
import tomllib

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools/upstream-updates.py"
spec = importlib.util.spec_from_file_location("upstream_updates", TOOL)
uu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uu)


@pytest.mark.parametrize("version,tags,reihe,tag,erwartet", [
    # numerisch, nicht alphabetisch
    ("3.5.2-2", ["openssl-3.5.10", "openssl-3.5.9", "openssl-3.6.1"], 2, "openssl-{v}", ("3.5.10", "3.6.1")),
    ("257.8-1", ["v257.13", "v258", "v257.9"], 1, "v{v}", ("257.13", "258")),
    # Unterstriche in Tags
    ("8.15.0-2", ["curl-8_24_0", "curl-8_15_0"], 1, "curl-{v}", ("8.24.0", "8.24.0")),
    ("10.0p1-1", ["V_10_6_P2", "V_9_9_P2"], 1, "V_{v}", ("10.6.P2", "10.6.P2")),
    # Vorabversionen zählen nicht
    ("3.13.7-3", ["v3.13.8rc1", "v3.13.8-beta2", "v3.14.0a1"], 2, "v{v}", (None, None)),
    ("1.2.3-1", ["v1.2.4-rc1", "1.2.4-alpha", "v1.2.3"], None, None, (None, None)),
    # Standard: alle Stellen bis auf die letzte
    ("1.2.3-1", ["v1.2.4", "v1.3.0"], None, None, ("1.2.4", "1.3.0")),
    # Datums-Tags gehören zu einer anderen Zählung
    ("1.2.3-1", ["20250101"], None, None, (None, None)),
    # fremde Tags im selben Repo
    ("2.50.0-2", ["wpewebkit-2.50.6", "webkitgtk-2.50.9"], 2, "wpewebkit-{v}", ("2.50.6", "2.50.6")),
    # Microcode: Version ist ein Datum, mit reihe = 0 zählt jede neuere als Korrektur; der Standard nennt sie nur
    ("20260812-1", ["microcode-20261110", "microcode-20260812"], 0, "microcode-{v}", ("20261110", "20261110")),
    ("20260812-1", ["20261224"], None, "{v}", (None, "20261224")),
    # aktuell
    ("6.18.71-1", ["v6.18.71", "v6.18.70"], 2, "v{v}", (None, None)),
])
def test_vergleich(version, tags, reihe, tag, erwartet):
    assert uu.vergleich(version, tags, reihe, tag) == erwartet


def lauf(tmp_path, tags, conf="", version="1.2.3-1", repo=None):
    git = tmp_path / "projekt"
    if repo is None:
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.org",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.org")
        subprocess.run(["git", "init", "-q", str(git)], check=True)
        subprocess.run(["git", "-C", str(git), "commit", "-q", "--allow-empty", "-m", "x"], check=True, env=env)
        for t in tags:
            subprocess.run(["git", "-C", str(git), "-c", "tag.gpgSign=false", "tag", t], check=True, env=env)
    r = tmp_path / "recipes/demo"
    r.mkdir(parents=True)
    (r / "SYPBUILD.toml").write_text(f'[package]\nname = "demo"\nversion = "{version}"\n'
                                     '[[source]]\nurl = "https://example.org/demo.tar.gz"\n')
    c = tmp_path / "upstream.toml"
    c.write_text(f'[demo]\nkritisch = true\nrepo = "{repo or git}"\n{conf}')
    return subprocess.run([sys.executable, str(TOOL), "--gate"], capture_output=True, text=True, timeout=60,
                          env=dict(os.environ, UPSTREAM_RECIPES=str(tmp_path / "recipes"), UPSTREAM_CONF=str(c)))


def test_gate_schlaegt_bei_fehlender_korrektur_an(tmp_path):
    p = lauf(tmp_path, ["v1.2.3", "v1.2.9"])
    assert p.returncode == 1 and "| demo | 1.2.3-1 | 1.2.9 |" in p.stdout, p.stdout + p.stderr


def test_gate_laesst_neue_reihe_durch(tmp_path):
    p = lauf(tmp_path, ["v1.2.3", "v2.0.0"])
    assert p.returncode == 0 and "2.0.0" in p.stdout, p.stdout + p.stderr


def test_gate_meldet_reihe_ohne_pflege(tmp_path):
    p = lauf(tmp_path, ["v1.2.3"], 'ende = "2020-01-01"\n')
    assert p.returncode == 1 and "ohne Pflege" in p.stdout, p.stdout + p.stderr


def test_nicht_pruefbar_ist_nicht_in_ordnung(tmp_path):
    p = lauf(tmp_path, [], repo=str(tmp_path / "gibtesnicht"))
    assert p.returncode == 2 and "1 nicht prüfbar" in p.stdout, p.stdout + p.stderr


def test_eintraege_passen_zu_den_rezepten():
    conf = tomllib.loads((ROOT / "distro/upstream.toml").read_text())
    for name, e in conf.items():
        datei = ROOT / "distro/recipes" / name / "SYPBUILD.toml"
        assert datei.exists(), f"{name}: kein Rezept"
        assert set(e) <= {"kritisch", "repo", "tag", "reihe", "ende"}, name
        assert e.get("repo") or uu.quelle(tomllib.loads(datei.read_text())), f"{name}: Git-Repo unbekannt"
        assert e.get("tag", "{v}").count("{v}") == 1, name
