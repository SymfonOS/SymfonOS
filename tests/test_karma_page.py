"""tools/karma-page.py: Stand aus den testing-Issues lesen und die Übersicht für GitHub Pages schreiben."""
import datetime as dt
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("karma_page", ROOT / "tools/karma-page.py")
kp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kp)
tk_spec = importlib.util.spec_from_file_location("testing_karma", ROOT / "tools/testing-karma.py")
tk = importlib.util.module_from_spec(tk_spec)
tk_spec.loader.exec_module(tk)


def test_parse_body_roundtrip():
    # der Text, den testing-karma.py ins Issue schreibt, muss sich zurücklesen lassen
    b = tk.body("openssl 3.5.4-1", {"name": "openssl", "need": 2, "security": True, "days": 1.5, "karma": 2})
    p = kp.parse_body(b)
    assert p["need"] == 2 and p["days"] == 1.5 and p["security"] and p["state"] == "wartet"


def test_verdict():
    base = {"days": 3, "need": 7, "security": False}
    assert kp.verdict({**base, "karma": 3})[0] == "good"
    assert kp.verdict({**base, "karma": -2})[0] == "bad"
    assert kp.verdict({**base, "karma": 0}) == ("wait", "noch 4 Tage")
    assert kp.verdict({**base, "karma": 0, "days": 8})[1] == "bereit für stable"


def test_render_escapes_and_lists(tmp_path):
    ups = kp.demo() + [{"name": "<x>", "version": "1-1", "issue": 9, "url": "https://example.invalid/9",
                        "karma": 0, "days": None, "need": None, "security": False, "state": ""}]
    page = kp.render(ups, "SymfonOS/SymfonOS", dt.datetime(2026, 11, 30, tzinfo=dt.timezone.utc))
    assert "&lt;x&gt;" in page and "<x>" not in page
    assert page.count("<tr data-name=") == len(ups) and "Sicherheit" in page and "30.11.2026" in page
    assert kp.main(["--demo", str(tmp_path)]) == 0 and (tmp_path / "updates.json").exists()


def test_render_empty():
    page = kp.render([], "o/r", dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
    assert "Zurzeit wartet kein Update" in page


def test_feed_is_valid_atom(tmp_path):
    import xml.etree.ElementTree as ET
    ups = kp.demo() + [{"name": "a&b", "version": "1-1", "issue": 9, "url": "https://example.invalid/9?x=1&y=2",
                        "karma": 0, "days": None, "need": None, "security": False, "state": "",
                        "created": "2026-11-30T10:00:00Z"}]
    root = ET.fromstring(kp.feed(ups, "o/r", dt.datetime(2026, 11, 30, tzinfo=dt.timezone.utc)))
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entries = root.findall("a:entry", ns)
    assert len(entries) == len(ups)
    assert entries[0].find("a:title", ns).text == "a&b 1-1"   # neuestes zuerst
    assert any("Sicherheitsupdate" in x.find("a:title", ns).text for x in entries)
    assert kp.main(["--demo", str(tmp_path)]) == 0 and (tmp_path / "feed.xml").exists()
