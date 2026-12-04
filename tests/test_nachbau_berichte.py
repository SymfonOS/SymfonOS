"""tools/nachbau-berichte.py: Nachbau-Berichte von Dritten lesen, bewerten und zusammenfassen."""
import datetime as dt
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("nachbau_berichte", ROOT / "tools/nachbau-berichte.py")
nb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nb)

BERICHT = """### Nachbau 2026-12-04
Rechner: Linux 6.17 x86_64; syp 1.0.0; Index 0123456789abcdef

- bc 1.08.2-1: gleich
- zstd 1.5.7-2: **ABWEICHEND**
```
usr/bin/zstd: sha256 weicht ab
```
- nano 8.6-1: Bau fehlgeschlagen (Protokoll /x/nano.log)

Ergebnis: 1 gleich, 1 abweichend, 1 nicht gebaut
"""


def test_parse_bericht_aus_nachbau_sh():
    r = nb.parse(BERICHT)
    assert r["date"] == "2026-12-04" and r["machine"].startswith("Linux")
    assert r["results"] == [("bc", "1.08.2-1", "gleich"), ("zstd", "1.5.7-2", "abweichend"),
                            ("nano", "8.6-1", "fehler")]


def test_summary_label():
    text, label = nb.summary(nb.parse(BERICHT))
    assert label == "nachbau-abweichung" and "`zstd 1.5.7-2`" in text and "1 gleich" in text
    assert nb.summary(nb.parse(BERICHT.replace("**ABWEICHEND**", "gleich")))[1] == "nachbau-gleich"
    assert nb.summary(nb.parse("irgendein Text"))[1] == "nachbau-unlesbar"


def test_aggregate_zaehlt_konten_einmal():
    r = nb.parse(BERICHT)
    reports = [{"author": "a", "url": "u1", "report": r}, {"author": "a", "url": "u2", "report": r},
               {"author": "b", "url": "u3", "report": nb.parse(BERICHT.replace("**ABWEICHEND**", "gleich"))}]
    agg = nb.aggregate(reports)
    assert agg["bc 1.08.2-1"]["gleich"] == {"a", "b"}
    assert agg["zstd 1.5.7-2"]["gleich"] == {"b"} and agg["zstd 1.5.7-2"]["abweichend"] == ["u1", "u2"]
    page = nb.render(agg, 3, dt.datetime(2026, 12, 4, tzinfo=dt.timezone.utc))
    assert "zstd 1.5.7-2" in page and "abweichend" in page and "<script" not in page


def test_render_escapes():
    agg = {"<x> 1-1": {"gleich": {"a"}, "abweichend": ['"><script>']}}
    page = nb.render(agg, 1, dt.datetime(2026, 12, 4, tzinfo=dt.timezone.utc))
    assert "<script>" not in page and "&lt;x&gt;" in page
