#!/usr/bin/env python3
"""Welche Bibliotheken (SONAME) ein Paket mitbringt und welche es braucht, gelesen aus den ELF-Dateien im Paket.

    tools/soname.py PAKET.syp …     Ausgabe als JSON: {Datei: {"hat": […], "braucht": […]}}

tools/promote.py prüft damit, dass eine Übernahme nach stable dort keinem Programm eine Bibliothek wegnimmt: Eine
neue Bibliothek mit geändertem SONAME passt als Paketname weiter, das alte Programm startet aber nicht mehr.
Ein Paket ist nicht vertrauenswürdig zu lesen: Es wird nichts entpackt oder ausgeführt, nur im Speicher gelesen.
"""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tarfile
import tempfile


def dynamic(b: bytes) -> tuple[list[str], list[str]] | None:
    """(NEEDED, SONAME) einer 64-Bit-ELF-Datei; None, wenn sie nicht dynamisch gelinkt ist."""
    if b[:6] != b"\x7fELF\x02\x01":
        return None
    try:
        phoff, = struct.unpack_from("<Q", b, 32)
        size, n = struct.unpack_from("<HH", b, 54)
        ph = [struct.unpack_from("<IIQQQQQQ", b, phoff + size * i) for i in range(n)]
        dyn = next((p for p in ph if p[0] == 2), None)
        if dyn is None:
            return None
        tags = [struct.unpack_from("<QQ", b, dyn[2] + 16 * i) for i in range(dyn[5] // 16)]
        addr = next(v for t, v in tags if t == 5)                     # DT_STRTAB (Adresse → Lage in der Datei)
        strtab = next(p[2] + addr - p[3] for p in ph if p[0] == 1 and p[3] <= addr < p[3] + p[5])

        def text(off: int) -> str:
            return b[strtab + off:b.index(b"\0", strtab + off)].decode()
        return [text(v) for t, v in tags if t == 1], [text(v) for t, v in tags if t == 14]
    except (StopIteration, struct.error, ValueError):
        return None


def scan(path: str | os.PathLike) -> dict[str, list[str]]:
    """{"hat": SONAMEs und Dateinamen der Bibliotheken, "braucht": NEEDED aller ELF-Dateien}"""
    has: set[str] = set()
    need: set[str] = set()
    with tarfile.open(path) as outer, tempfile.TemporaryFile() as raw:
        data = outer.extractfile("data.tar.zst")
        while chunk := data.read(1 << 20):
            raw.write(chunk)
        raw.seek(0)
        p = subprocess.Popen(["zstd", "-dcq"], stdin=raw, stdout=subprocess.PIPE)
        with tarfile.open(fileobj=p.stdout, mode="r|") as inner:
            for m in inner:
                base = os.path.basename(m.name)
                lib = ".so" in base
                if lib and not m.isdir():
                    has.add(base)                   # auch Verweise (libfoo.so.2 → libfoo.so.2.1)
                if not m.isfile() or "/firmware/" in m.name or not (lib or m.mode & 0o111):
                    continue
                f = inner.extractfile(m)
                head = f.read(6)
                if head != b"\x7fELF\x02\x01":
                    continue
                d = dynamic(head + f.read())
                if d:
                    need.update(os.path.basename(n) for n in d[0])
                    if lib:
                        has.update(d[1])
        while p.stdout.read(1 << 20):
            pass
        if p.wait():
            raise RuntimeError(f"{path}: data.tar.zst nicht lesbar")
    return {"hat": sorted(has), "braucht": sorted(need - has)}


if __name__ == "__main__":
    print(json.dumps({f: scan(f) for f in sys.argv[1:]}, indent=1, sort_keys=True))
