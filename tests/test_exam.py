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
    # Benutzername vor »@«: das Ziel ist die Adresse dahinter
    assert not ok("https://moodle.example.org:x@evil.com/") and not ok("https://moodle.example.org:1@evil.com/")
    assert not ok("https://evil.com/?a.moodle.example.org/") and ok("http://moodle.example.org:8080/")
    assert not ok("https://evilmoodle.example.org/") and not ok("https://moodleXexample.org/")


def test_session_uses_cog_and_sdl():
    text = EXAM.read_text()
    assert "cog --platform=wl --content-filter=" in text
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


def sitzung(tmp_path, *start, vconsole="KEYMAP=de-latin1\n", treiber="i915"):
    """write_session mit umgelenkten Pfaden; gibt session.sh und die Kiosk-Sitzung zurück."""
    text = EXAM.read_text()
    kopf = text[:text.index('case "${1:-}" in\n  start)')]
    for alt, neu in (("STATE=/var/lib/symfonos-exam-state", f"STATE={tmp_path}/state"),
                     ("SDDM_CONF=/etc/sddm.conf.d/90-symfonos-exam.conf", f"SDDM_CONF={tmp_path}/sddm.conf"),
                     ("EXAM_HOME=/var/lib/symfonos-exam\n", f"EXAM_HOME={tmp_path}/home\n"),
                     ("SEB_BIN=/usr/bin/safe-exam-browser", f"SEB_BIN={tmp_path}/bin/seb"),
                     ("f=/etc/vconsole.conf", f"f={tmp_path}/vconsole.conf"),
                     ("/usr/share/wayland-sessions/", f"{tmp_path}/")):
        assert alt in kopf, alt
        kopf = kopf.replace(alt, neu)
    (tmp_path / "state").mkdir()
    (tmp_path / "home").mkdir()
    (tmp_path / "bin").mkdir()
    (tmp_path / "vconsole.conf").write_text(vconsole)
    for name in ("cog", "seb"):                        # schreibt seine Argumente auf und beendet die Prüfung
        f = tmp_path / "bin" / name
        f.write_text(f'#!/bin/bash\nprintf "%s\\n" "$@" > {tmp_path}/args\nrm -f {tmp_path}/state/active\n')
        f.chmod(0o755)
    (tmp_path / "state/active").touch()
    skript = kopf + '\ninstall() { :; }\nbrowser_kind() { echo cog; }\nparse "$@"\nwrite_session\n'
    karte = tmp_path / "drm/card1/device"
    karte.mkdir(parents=True)
    (karte / "driver").symlink_to(f"/sys/bus/pci/drivers/{treiber}")
    subprocess.run(["bash", "-c", skript, "exam", *start], check=True, cwd=tmp_path,
                   env={"PATH": "/usr/bin:/bin", "DRM_SYS": str(tmp_path / "drm")})
    return tmp_path / "state/session.sh", (tmp_path / "symfonos-exam.desktop").read_text()


@pytest.mark.parametrize("art", ["--url", "--seb"])
def test_adresse_loest_keine_befehle_aus(tmp_path, art):
    """Ein präparierter Link (z. B. sebs://…$(…)) darf in der Sitzung nur ein Argument sein."""
    boese = ("https" if art == "--url" else "sebs") + "://pruefung.example/$(touch getroffen)`touch getroffen`\";touch getroffen;\"&a=1"
    skript, _ = sitzung(tmp_path, art, boese)
    env = {"PATH": f"{tmp_path}/bin:/usr/bin:/bin"}
    subprocess.run(["bash", str(skript)], check=True, cwd=tmp_path, env=env, timeout=20)
    assert not list(tmp_path.rglob("getroffen"))
    assert (tmp_path / "args").read_text().splitlines()[-1] == boese


@pytest.mark.parametrize("vconsole, layout", [
    ("KEYMAP=de-latin1\nXKBLAYOUT=de\n", "de"), ("KEYMAP=de-latin1\n", "de"), ('KEYMAP="fr"\n', "fr"),
    ("KEYMAP=us\nXKBLAYOUT=ch\n", "ch"), ("XKBLAYOUT=de; rm -rf\n", "de"), ("", "de")])
def test_kiosk_tastatur(tmp_path, vconsole, layout):
    _, sitzung_ = sitzung(tmp_path, "--url", "https://pruefung.example/", vconsole=vconsole)
    assert f"Exec=env XKB_DEFAULT_LAYOUT={layout}  cage -d -- " in sitzung_


def test_kiosk_ohne_grafikkarte(tmp_path):
    """Ohne echte Grafikkarte (z. B. bochs-drm in einer VM) zeichnen cage und WebKit ohne OpenGL."""
    (tmp_path / "vm").mkdir()
    _, vm = sitzung(tmp_path / "vm", "--url", "https://pruefung.example/", treiber="bochs-drm")
    assert " WLR_RENDERER=pixman WEBKIT_SKIA_ENABLE_CPU_RENDERING=1 cage -d -- " in vm
    (tmp_path / "pc").mkdir()
    _, pc = sitzung(tmp_path / "pc", "--url", "https://pruefung.example/", treiber="amdgpu")
    assert "pixman" not in pc and "WEBKIT" not in pc
