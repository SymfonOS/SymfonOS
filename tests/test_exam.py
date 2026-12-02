import json
import shutil
import subprocess
from pathlib import Path

import pytest

EXAM = Path(__file__).resolve().parents[1] / "exam/symfonos-exam"


def render(*args):
    return subprocess.run([str(EXAM), "render", *args], capture_output=True, text=True, check=True).stdout


def test_policy_allowlist():
    out = render("--url", "https://127.0.0.1/quiz", "--allow", "127.0.0.2")
    pol = json.loads(out[out.index("{", out.index("# Firefox")):])["policies"]
    assert pol["WebsiteFilter"]["Block"] == ["<all_urls>"]
    assert "*://127.0.0.1/*" in pol["WebsiteFilter"]["Exceptions"]
    assert pol["DisableDeveloperTools"] is True


def test_nft_ruleset_valid(tmp_path):
    out = render("--allow", "127.0.0.1")
    nft = out[out.index("table inet"):out.index("# Firefox")]
    assert "policy drop" in nft and "127.0.0.1" in nft
    if shutil.which("nft") is None:
        pytest.skip("nft nicht installiert")
    f = tmp_path / "r.nft"
    f.write_text(nft)
    r = subprocess.run(["nft", "-c", "-f", str(f)], capture_output=True, text=True)
    if r.returncode and "Operation not permitted" in r.stderr:
        pytest.skip("keine Rechte für nft -c")
    assert r.returncode == 0, r.stderr


def test_requires_root_for_start():
    r = subprocess.run([str(EXAM), "status"], capture_output=True, text=True)
    assert r.returncode == 0 and "nicht aktiv" in r.stdout


def test_cog_content_filter():
    """Inhaltsfilter für cog: alles gesperrt außer den freigegebenen Domains (mit Subdomains), keine »|«."""
    import re
    out = render("--url", "https://moodle.example.org/quiz", "--allow", "cdn.example.net")
    rules = json.loads(out.split("\n")[1])
    assert rules[0] == {"trigger": {"url-filter": ".*"}, "action": {"type": "block"}}
    allowed = [re.compile(r["trigger"]["url-filter"]) for r in rules[1:]]
    assert all(r["action"]["type"] == "ignore-previous-rules" for r in rules[1:])
    assert all("|" not in r["trigger"]["url-filter"] for r in rules)   # WebKit kennt keine Alternativen
    ok = lambda u: any(a.search(u) for a in allowed)
    assert ok("https://moodle.example.org/quiz") and ok("https://www.moodle.example.org/") and ok("https://cdn.example.net:443/x.js")
    assert ok("data:text/plain,x") and ok("about:blank")
    assert not ok("https://example.org/") and not ok("https://moodle.example.org.evil.com/")
    assert not ok("https://evilmoodle.example.org/") and not ok("https://moodleXexample.org/")


def test_session_uses_cog_and_sdl():
    text = EXAM.read_text()
    assert "cog --platform=wayland --content-filter=" in text
    assert "-display sdl -full-screen" in text and "display gtk" not in text


def test_vm_uefi_with_swtpm():
    text = EXAM.read_text()
    assert "swtpm socket --tpm2" in text and "-device tpm-tis,tpmdev=tpm0" in text
    assert "edk2-x86_64-secure-code.fd" in text and "--bios" in text


def test_seb_start_host_allowed(tmp_path):
    """--seb gibt die Startadresse der Prüfung frei (unverschlüsselte .seb-Datei oder sebs://-Link)."""
    seb = tmp_path / "pruefung.seb"
    seb.write_text('<?xml version="1.0"?>\n<plist version="1.0"><dict>\n<key>startURL</key>\n'
                   '<string>https://moodle.uni.example/mod/quiz/view.php?id=7</string>\n</dict></plist>\n')
    out = render("--seb", str(seb))
    assert "moodle\\\\.uni\\\\.example" in out
    out = render("--seb", "sebs://exam.example.org/pruefung.seb")
    assert "exam\\\\.example\\\\.org" in out
    assert "/usr/bin/safe-exam-browser" in EXAM.read_text()
