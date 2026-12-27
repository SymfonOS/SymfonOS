"""Tests für den Paketmanager syp (C)."""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import json
import tarfile
from pathlib import Path

import pytest

from helpers import ROOT, SYP, keygen, make_pkg, publish, run, setup_root, syp


@pytest.mark.parametrize("a,b,r", [
    ("1.0", "1.0", 0), ("1.0", "1.1", -1), ("1.10", "1.9", 1), ("1.0a", "1.0", -1),
    ("1.0", "1.0.1", -1), ("1:1.0", "2.0", 1), ("1.0-2", "1.0-10", -1), ("1.0-1", "1.0", 0),
    ("2.0rc1", "2.0", -1), ("1.0.0", "1.0", 1), ("1.a", "1.1", -1), ("1.01", "1.1", 0),
])
def test_vercmp(a, b, r):
    assert int(syp("vercmp", a, b).stdout) == r


@pytest.fixture
def env(tmp_path):
    key, pub = keygen(tmp_path)
    repo_dir = tmp_path / "repo"
    root = setup_root(tmp_path, repo_dir, pub)

    def pub_and_sync(*pkgs):
        publish(repo_dir, key, *pkgs)
        syp("-r", root, "sync")

    def S(*args, **kw):
        return syp("-r", root, "-y", *args, **kw)

    def plan(*args):
        return json.loads(syp("-r", root, "-n", *args, "--json").stdout)

    def pk(name, ver, files=None, **info):
        return make_pkg(tmp_path, name, ver, files, key, **info)

    return tmp_path, key, root, pub_and_sync, S, plan, pk


def names(plan):
    return {p["name"]: p["version"] for p in plan["install"]}


def test_solver_basic_and_provides(env):
    tmp, key, root, publish_, S, plan, pk = env
    publish_(pk("app", "1-1", depends=["libx>=2", "sh"]), pk("libx", "1-1"), pk("libx", "2-1"),
             pk("bash", "5-1", provides=["sh"]))
    assert names(plan("install", "app")) == {"app": "1-1", "libx": "2-1", "bash": "5-1"}
    S("install", "app")
    info = {p["name"]: p["reason"] for p in json.loads(syp("-r", root, "list", "--json").stdout)}
    assert info == {"app": "explicit", "libx": "dep", "bash": "dep"}


def test_solver_backtracks_over_conflict(env):
    tmp, key, root, publish_, S, plan, pk = env
    base = pk("base", "1-1")
    S("install", base)
    publish_(pk("app", "1-1", depends=["tool"]), pk("tool-a", "2-1", provides=["tool"], conflicts=["base"]),
             pk("tool-b", "1-1", provides=["tool"]))
    assert names(plan("install", "app")) == {"app": "1-1", "tool-b": "1-1"}


def test_solver_alternatives_and_missing(env):
    tmp, key, root, publish_, S, plan, pk = env
    publish_(pk("app", "1-1", depends=["x | y"]), pk("y", "1-1"), pk("bad", "1-1", depends=["nope"]))
    assert names(plan("install", "app")) == {"app": "1-1", "y": "1-1"}
    r = syp("-r", root, "-n", "install", "bad", check=False)
    assert r.returncode == 1 and "Nichts stellt »nope« bereit (benötigt von bad)" in r.stderr


def test_solver_upgrade_and_broken_revdeps(env):
    tmp, key, root, publish_, S, plan, pk = env
    publish_(pk("lib", "1-1"), pk("app", "1-1", depends=["lib<2"]))
    S("install", "app")
    publish_(pk("lib", "2-1"), pk("app", "2-1", depends=["lib>=2"]))
    S("sync")
    assert names(plan("upgrade", "--no-sync")) == {"lib": "2-1", "app": "2-1"}


def test_remove_cascade_and_orphans(env):
    tmp, key, root, publish_, S, plan, pk = env
    publish_(pk("lib", "1"), pk("app", "1", depends=["lib"]), pk("old", "1"), pk("tool", "1", depends=["old"]))
    S("install", "app", "tool")
    r = syp("-r", root, "-y", "remove", "lib", check=False)
    assert r.returncode == 1 and "app benötigt »lib«" in r.stderr
    assert plan("remove", "lib", "--cascade")["remove"] == ["app", "lib"]
    S("remove", "tool")
    assert plan("autoremove")["remove"] == ["old"]


def test_basissystem_ist_geschuetzt(env):
    """Rollback der allerersten Transaktion (= der Installation) oder remove --cascade darf das System nicht leeren."""
    tmp, key, root, publish_, S, plan, pk = env
    alt = pk("symfonos-base", "1-1", depends=["bash", "mta"])
    publish_(alt, pk("bash", "1-1", {"usr/bin/bash": "b"}), pk("mail-a", "1-1", provides=["mta"]),
             pk("extra", "1-1", depends=["bash"]))
    S("install", "symfonos-base")
    S("install", "extra")

    def gesperrt(*a):
        for n in ([], ["-n"]):                          # auch die Vorschau zeigt es schon
            r = syp("-r", root, "-y", *n, *a, check=False)
            assert r.returncode == 1 and "Basissystem" in r.stderr and "Zu entfernen" not in r.stdout, (a, r)
        assert (root / "usr/bin/bash").exists()

    gesperrt("rollback", "1")
    gesperrt("remove", "symfonos-base")
    gesperrt("remove", "bash", "--cascade")
    gesperrt("remove", "mail-a", "--cascade")
    S("rollback")                                       # extra: gehört nicht zum Basissystem
    assert "extra" not in syp("-r", root, "list").stdout
    gesperrt("rollback", "1")
    # Ein gleichwertiger Ersatz darf ein Paket des Basissystems ablösen
    publish_(alt, pk("mail-b", "1-1", provides=["mta"], conflicts=["mail-a"], replaces=["mail-a"]))
    S("upgrade")
    liste = syp("-r", root, "list").stdout
    assert "mail-b" in liste and "mail-a" not in liste
    S("rollback")
    assert "mail-a" in syp("-r", root, "list").stdout


def test_package_signature_and_tamper(tmp_path):
    key, pub = keygen(tmp_path)
    p = make_pkg(tmp_path, "hello", "1.0-1", key=key)
    with tarfile.open(p) as tf:
        assert tf.getnames() == [".SYPINFO.json", ".FILES.json", "data.tar.zst", ".SIGNATURE.json"]
        members = {m.name: tf.extractfile(m).read() for m in tf.getmembers()}
    info = json.loads(members[".SYPINFO.json"])
    info["summary"] = "manipuliert"
    members[".SYPINFO.json"] = json.dumps(info).encode()
    bad = tmp_path / "bad.syp"
    with tarfile.open(bad, "w") as tf:
        for n in (".SYPINFO.json", ".FILES.json", "data.tar.zst", ".SIGNATURE.json"):
            ti = tarfile.TarInfo(n)
            ti.size = len(members[n])
            tf.addfile(ti, io.BytesIO(members[n]))
    root = setup_root(tmp_path, tmp_path / "repo", pub)
    syp("-r", root, "-y", "install", p)
    r = syp("-r", root, "-y", "install", bad, check=False)
    assert r.returncode == 1 and "Signatur ungültig" in r.stderr
    r = syp("-r", root, "-y", "install", make_pkg(tmp_path, "unsig", "1"), check=False)
    assert "nicht signiert" in r.stderr


def test_invalid_name(tmp_path):
    with pytest.raises(AssertionError, match="Ungültiger Paketname"):
        make_pkg(tmp_path, "Bad Name", "1")


def test_end_to_end(env):
    tmp, key, root, publish_, S, plan, pk = env
    publish_(pk("libcolor", "1.0-1", {"usr/lib/libcolor.so.1": "v1"}, provides=["so:libcolor.so.1"]),
             pk("paint", "1.0-1", {"usr/bin/paint": "paint1", "etc/paint.conf": "a=1\n"},
                depends=["so:libcolor.so.1"], backup=["etc/paint.conf"], categories=["Graphics"]))
    S("install", "paint")
    assert (root / "usr/bin/paint").read_text() == "paint1"
    assert syp("-r", root, "owns", root / "usr/bin/paint").stdout == "/usr/bin/paint gehört zu paint\n"
    search = json.loads(syp("-r", root, "search", "paint", "--json").stdout)
    assert search[0]["installed"] == "1.0-1" and search[0]["categories"] == ["Graphics"]

    (root / "etc/paint.conf").write_text("a=2\n")      # Nutzer ändert Konfig
    publish_(pk("paint", "2.0-1", {"usr/bin/paint": "paint2", "etc/paint.conf": "a=1\nb=1\n"},
                depends=["so:libcolor.so.1"], backup=["etc/paint.conf"]))
    S("upgrade")
    assert (root / "usr/bin/paint").read_text() == "paint2"
    assert (root / "etc/paint.conf").read_text() == "a=2\n"
    assert (root / "etc/paint.conf.sypnew").exists()
    S("verify")
    assert "upgrade" in S("history").stdout
    assert len(json.loads(syp("-r", root, "history", "--json").stdout)) == 2

    S("rollback")                                       # Zustand vor dem Upgrade
    assert (root / "usr/bin/paint").read_text() == "paint1"

    assert syp("-r", root, "-y", "remove", "libcolor", check=False).returncode == 1
    S("remove", "paint")
    assert not (root / "usr/bin/paint").exists()
    assert (root / "etc/paint.conf.sypsave").exists()
    S("autoremove")
    assert not (root / "usr/lib/libcolor.so.1").exists()
    assert "Keine Probleme" in syp("-r", root, "doctor", check=False).stdout


def test_file_conflict_and_overwrite(env):
    tmp, key, root, publish_, S, plan, pk = env
    publish_(pk("a", "1-1", {"usr/bin/x": "a"}), pk("b", "1-1", {"usr/bin/x": "b"}),
             pk("c", "1-1", {"usr/bin/y": "c"}))
    S("install", "a")
    r = syp("-r", root, "-y", "install", "b", check=False)
    assert r.returncode == 1 and "existiert bereits in a" in r.stderr
    assert (root / "usr/bin/x").read_text() == "a"
    (root / "usr/bin/y").write_text("unverwaltet")
    assert syp("-r", root, "-y", "install", "c", check=False).returncode == 1
    S("install", "c", "--overwrite", "/usr/bin/y")
    assert (root / "usr/bin/y").read_text() == "c"


def test_unsigned_index_rejected(tmp_path):
    key, pub = keygen(tmp_path)
    other, _ = keygen(tmp_path, "other")
    repo_dir = tmp_path / "repo"
    root = setup_root(tmp_path, repo_dir, pub)
    publish(repo_dir, other, make_pkg(tmp_path, "a", "1-1", key=key))
    r = syp("-r", root, "sync", check=False)
    assert r.returncode == 1 and "Unbekannter Signaturschlüssel" in r.stderr


def test_install_exclude_skips_docs_and_foreign_locales(tmp_path):
    # [install] exclude/include (wie tsflags=nodocs): Live-Medien lassen Doku und fremde Übersetzungen weg
    key, pub = keygen(tmp_path)
    repo = tmp_path / "repo"
    root = setup_root(tmp_path, repo, pub)
    with open(root / "etc/syp/syp.toml", "a") as f:
        f.write('[install]\nexclude = ["/usr/share/doc/*", "/usr/share/locale/*"]\n'
                'include = ["/usr/share/locale/de/*"]\n')
    files = {"usr/bin/app": "x", "usr/share/doc/app/README": "doku",
             "usr/share/locale/de/LC_MESSAGES/app.mo": "de", "usr/share/locale/fr/LC_MESSAGES/app.mo": "fr"}
    publish(repo, key, make_pkg(tmp_path, "app", "1-1", files, key=key))
    syp("-r", root, "sync")
    syp("-r", root, "-y", "install", "app")
    assert (root / "usr/bin/app").exists() and (root / "usr/share/locale/de/LC_MESSAGES/app.mo").exists()
    assert not (root / "usr/share/doc/app/README").exists()
    assert not (root / "usr/share/locale/fr/LC_MESSAGES/app.mo").exists()
    assert "intakt" in syp("-r", root, "verify").stdout
    # Die Dateien bleiben dem Paket zugeordnet; ein Update und das Entfernen funktionieren
    publish(repo, key, make_pkg(tmp_path, "app", "2-1", files, key=key))
    syp("-r", root, "sync")
    syp("-r", root, "-y", "upgrade")
    syp("-r", root, "-y", "remove", "app")
    assert not (root / "usr/bin/app").exists()


def test_upgrade_from_lib64_through_symlink_keeps_new_file(tmp_path):
    # Altes Paket lag in /usr/lib64, die Wurzel hat jetzt lib64 -> lib: das Update darf beim Entfernen der
    # alten Pfade nicht die gerade installierte Datei in /usr/lib löschen
    key, pub = keygen(tmp_path)
    repo = tmp_path / "repo"
    root = setup_root(tmp_path, repo, pub)
    publish(repo, key, make_pkg(tmp_path, "nettle", "1-1", {"usr/lib64/libnettle.so.8": "alt"}, key=key))
    syp("-r", root, "sync")
    syp("-r", root, "-y", "install", "nettle")
    lib64 = root / "usr/lib64"
    (root / "usr/lib").mkdir(parents=True, exist_ok=True)
    for f in lib64.iterdir():
        f.rename(root / "usr/lib" / f.name)
    lib64.rmdir()
    lib64.symlink_to("lib")
    publish(repo, key, make_pkg(tmp_path, "nettle", "2-1", {"usr/lib/libnettle.so.8": "neu"}, key=key))
    syp("-r", root, "sync")
    syp("-r", root, "-y", "upgrade")
    assert (root / "usr/lib/libnettle.so.8").read_text() == "neu"


def test_build_recipe(tmp_path):
    (tmp_path / "hello.sh").write_text("#!/bin/sh\necho Hallo\n")
    (tmp_path / "SYPBUILD.toml").write_text('''
[package]
name = "hello"
version = "1.0-1"
arch = "any"
license = "MIT"
makedepends = ["gcc"]
[[source]]
path = "hello.sh"
[build]
check = 'test -x hello.sh || chmod +x hello.sh'
package = \'\'\'
install -Dm755 hello.sh "$DESTDIR/usr/bin/hello"
echo "$PKGNAME $PKGVER $PKGREL" > "$DESTDIR/usr/bin/.meta"
\'\'\'
[scripts]
post_install = "echo installiert"
''')
    syp("build", tmp_path / "SYPBUILD.toml", "-o", tmp_path / "o")
    p = tmp_path / "o/hello-1.0-1-any.syp"
    with tarfile.open(p) as tf:
        files = json.loads(tf.extractfile(".FILES.json").read())
        info = json.loads(tf.extractfile(".SYPINFO.json").read())
    assert [f["path"] for f in files] == ["usr", "usr/bin", "usr/bin/.meta", "usr/bin/hello"]
    assert files[-1]["mode"] == 0o755
    assert "makedepends" not in info and info["scripts"]["post_install"] == "echo installiert"


def test_build_makes_ar_archives_deterministic(tmp_path):
    # wie ein nicht deterministisches ar: Symboltabelle mit Bauzeit, Glieder mit Zeit, uid/gid und Modus 100644
    def hdr(name, date, uid, mode, size):
        return f"{name:<16}{date:<12}{uid:<6}{uid:<6}{mode:<8}{size:<10}`\n".encode()
    arch = (b"!<arch>\n" + hdr("/", 1794987313, 0, 0, 4) + b"\0\0\0\0"
            + hdr("a.o/", 1700000000, 1000, 100644, 3) + b"abc\n" + hdr("b.o/", 1700000001, 1000, 100600, 2) + b"de")
    (tmp_path / "libx.a").write_bytes(arch)
    (tmp_path / "SYPBUILD.toml").write_text('''
[package]
name = "arx"
version = "1-1"
arch = "any"
[[source]]
path = "libx.a"
[build]
package = 'install -Dm644 libx.a "$DESTDIR/usr/lib/libx.a"'
''')
    syp("build", tmp_path / "SYPBUILD.toml", "-o", tmp_path / "o")
    with tarfile.open(tmp_path / "o/arx-1-1-any.syp") as tf:
        raw = subprocess.run(["zstd", "-dcq"], input=tf.extractfile("data.tar.zst").read(),
                             capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(raw)) as tf:
        got = tf.extractfile("usr/lib/libx.a").read()
    want = (b"!<arch>\n" + hdr("/", 0, 0, 0, 4) + b"\0\0\0\0"
            + hdr("a.o/", 0, 0, 644, 3) + b"abc\n" + hdr("b.o/", 0, 0, 644, 2) + b"de")
    assert got == want


def test_build_takes_categories_from_desktop_files(tmp_path):
    (tmp_path / "SYPBUILD.toml").write_text('''
[package]
name = "malen"
version = "1.0-1"
arch = "any"
license = "MIT"
[build]
package = """
a="$DESTDIR/usr/share/applications"; mkdir -p "$a"
printf '[Desktop Entry]\\nType=Application\\nName=Malen\\nCategories=Qt;KDE;Graphics;RasterGraphics;\\n' > "$a/malen.desktop"
printf '[Desktop Entry]\\nType=Application\\nNoDisplay=true\\nCategories=System;\\n' > "$a/hilfe.desktop"
printf '[Desktop Entry]\\nType=Application\\nCategories=Graphics;Photography;X-KDE-Foo;\\n' > "$a/foto.desktop"
"""
''')
    syp("build", tmp_path / "SYPBUILD.toml", "-o", tmp_path / "o")
    with tarfile.open(tmp_path / "o/malen-1.0-1-any.syp") as tf:
        info = json.loads(tf.extractfile(".SYPINFO.json").read())
    assert sorted(info["categories"]) == ["Graphics", "Photography", "RasterGraphics"]


def test_build_rejects_package_containing_build_dir(tmp_path):
    # Makefile mit $(DESTDIR)$(PREFIX) und PREFIX="$DESTDIR/usr": das Paket enthielte den Bauordner statt /usr
    (tmp_path / "SYPBUILD.toml").write_text('''
[package]
name = "doppelt"
version = "1-1"
arch = "any"
[build]
package = 'mkdir -p "$DESTDIR$DESTDIR/usr/include" && touch "$DESTDIR$DESTDIR/usr/include/x.h"'
''')
    r = syp("build", tmp_path / "SYPBUILD.toml", "-o", tmp_path / "o", check=False)
    assert r.returncode != 0 and "Bauordner" in r.stdout + r.stderr
    assert not (tmp_path / "o/doppelt-1-1-any.syp").exists()


def test_buildall_order_and_resume(tmp_path):
    key, pub = keygen(tmp_path)
    rec = tmp_path / "recipes"
    for name, deps in (("zlib", []), ("libpng", ["zlib"]), ("app", ["libpng", "sh"]), ("bash", [])):
        d = rec / name
        d.mkdir(parents=True)
        extra = 'provides = ["sh"]\n' if name == "bash" else ""
        (d / "SYPBUILD.toml").write_text(
            f'[package]\nname = "{name}"\nversion = "1-1"\nmakedepends = {json.dumps(deps)}\n{extra}'
            f'[build]\npackage = \'mkdir -p "$DESTDIR/usr/share/{name}" && date +%s%N > "$DESTDIR/usr/share/{name}/b"\'\n')
    repo = tmp_path / "repo"
    out = syp("buildall", rec, "--repo", repo, "-k", key, "--name", "core").stdout
    order = [line.split()[2] for line in out.splitlines() if line.startswith("==> [")]
    assert order.index("zlib") < order.index("libpng") < order.index("app") and order.index("bash") < order.index("app")
    out2 = syp("buildall", rec, "--repo", repo, "-k", key, "--name", "core").stdout
    assert "gebaut 0, vorhanden 4" in out2
    root = setup_root(tmp_path, repo, pub)
    syp("-r", root, "sync")
    syp("-r", root, "-y", "install", "app")


def test_buildall_dry_run(tmp_path):
    rec = tmp_path / "r"
    (rec / "x").mkdir(parents=True)
    (rec / "x/SYPBUILD.toml").write_text('[package]\nname = "x"\nversion = "1"\n')
    r = syp("buildall", rec, "--repo", tmp_path / "repo", "-n")
    assert "würde bauen: x 1" in r.stdout


@pytest.mark.skipif(os.geteuid() != 0, reason="chroot/mount brauchen Root")
def test_chroot_build(tmp_path):
    """Bau per chroot: Host steuert, Schritte laufen isoliert in der Wurzel."""
    r = tmp_path / "chr"
    for d in ("usr", "etc/alternatives", "tmp", "var/tmp"):
        (r / d).mkdir(parents=True)
    for link in ("bin", "sbin", "lib", "lib64"):
        (r / link).symlink_to(f"usr/{link}")
    mounts = [("/usr", r / "usr"), ("/etc/alternatives", r / "etc/alternatives")]
    try:
        for src, dst in mounts:
            if subprocess.run(["mount", "--bind", "-o", "ro", src, str(dst)]).returncode:
                pytest.skip("bind-mount nicht möglich")
        rec = tmp_path / "rec"
        rec.mkdir()
        (rec / "hello.c").write_text('#include <stdio.h>\nint main(void){puts("chroot");return 0;}\n')
        (rec / "SYPBUILD.toml").write_text('''
[package]
name = "hello"
version = "1.0-1"
[[source]]
path = "hello.c"
[build]
build = 'cc -o hello hello.c; test ! -e "$RECIPEDIR/../../../../../home/user/symfonos"; test -f "$RECIPEDIR/hello.c"'
check = './hello | grep -q chroot'
package = 'install -Dm755 hello "$DESTDIR/usr/bin/hello"; echo "$SRCDIR $CFLAGS" > "$DESTDIR/usr/bin/.pfad"'
''')
        syp("build", rec / "SYPBUILD.toml", "--chroot", r, "-o", tmp_path / "out")
        # fester Bauordner je Paket: Pfade, die ein Build festhält, sind bei jedem Bau gleich
        with tarfile.open(tmp_path / "out/hello-1.0-1-x86_64.syp") as tf:
            raw = subprocess.run(["zstd", "-dcq"], input=tf.extractfile("data.tar.zst").read(),
                                 capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(raw)) as tf:
            pfad = tf.extractfile("usr/bin/.pfad").read().decode()
        assert pfad.startswith("/var/tmp/syp-build/hello/src ")
        assert "-ffile-prefix-map=/var/tmp/syp-build/hello=/usr/src/hello" in pfad
    finally:
        for _, dst in reversed(mounts):
            subprocess.run(["umount", str(dst)])
    assert not [p for p in (r / "var/tmp/syp-build").iterdir() if not p.name.startswith(".")]
    key, pub = keygen(tmp_path)
    root = setup_root(tmp_path, tmp_path / "repo", pub)
    syp("-r", root, "-y", "install", "--allow-unsigned", tmp_path / "out/hello-1.0-1-x86_64.syp")
    assert subprocess.run([root / "usr/bin/hello"], capture_output=True, text=True).stdout == "chroot\n"


def test_build_options_env_reaches_every_step(tmp_path):
    # [options] env setzt Variablen für alle Bauschritte (z. B. LC_ALL=C.UTF-8 für libxcb, CC=gcc für LLVM)
    (tmp_path / "SYPBUILD.toml").write_text('''
[package]
name = "envtest"
version = "1-1"
arch = "any"
[build]
build = 'test "$FOO" = "bar baz"'
package = 'install -Dm644 /dev/null "$DESTDIR/usr/share/envtest/$FOO2"'
[options]
env = ["FOO=bar baz", "FOO2=ok", "kaputt"]
''')
    syp("build", tmp_path / "SYPBUILD.toml", "-o", tmp_path / "o")
    with tarfile.open(tmp_path / "o/envtest-1-1-any.syp") as tf:
        files = [f["path"] for f in json.loads(tf.extractfile(".FILES.json").read())]
    assert "usr/share/envtest/ok" in files


def test_desktop_recipe_generator_is_in_sync():
    # Die erzeugten Rezepte der Desktop-Stufe dürfen nicht vom Generator abweichen (Änderungen dort vornehmen)
    import sys
    r = subprocess.run([sys.executable, str(ROOT / "tools/desktop-recipes.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_build_style_make_and_source_dir(tmp_path):
    proj = tmp_path / "src/tool-2.0"
    proj.mkdir(parents=True)
    (proj / "tool.c").write_text('int main(void){return 0;}\n')
    (proj / "Makefile").write_text(
        "all:\n\tcc $(CFLAGS) -o tool tool.c\ninstall:\n\tinstall -Dm755 tool $(DESTDIR)$(PREFIX)/bin/tool\n")
    rec = tmp_path / "rec"
    rec.mkdir()
    with tarfile.open(rec / "tool-2.0.tar.gz", "w:gz") as tf:
        tf.add(proj, arcname="tool-2.0")
    (rec / "SYPBUILD.toml").write_text('''
[package]
name = "tool"
version = "2.0-1"
[[source]]
path = "tool-2.0.tar.gz"
[build]
style = "make"
pre_configure = 'echo "S=$S" > /dev/null; test -f tool.c'
post_install = 'install -Dm644 /dev/null "$DESTDIR/usr/share/doc/tool/OK"'
''')
    # lokale Archive werden kopiert, nicht entpackt -> Quelle per URL simulieren
    syp("build", rec / "SYPBUILD.toml", "-o", tmp_path / "o", check=False)
    (rec / "SYPBUILD.toml").write_text((rec / "SYPBUILD.toml").read_text().replace(
        'path = "tool-2.0.tar.gz"', f'url = "file://{rec}/tool-2.0.tar.gz"\nsha256 = "TODO"'))
    syp("build", rec / "SYPBUILD.toml", "-o", tmp_path / "o", "--update-sums")
    assert 'sha256 = "' in (rec / "SYPBUILD.toml").read_text() and "TODO" not in (rec / "SYPBUILD.toml").read_text()
    with tarfile.open(tmp_path / "o/tool-2.0-1-x86_64.syp") as tf:
        files = [f["path"] for f in json.loads(tf.extractfile(".FILES.json").read())]
    assert "usr/bin/tool" in files and "usr/share/doc/tool/OK" in files


def test_index_freeze_rollback_and_mixup_protection(tmp_path):
    import shutil
    import time
    key, pub = keygen(tmp_path)
    repo = tmp_path / "repo"
    root = setup_root(tmp_path, repo, pub)
    publish(repo, key, make_pkg(tmp_path, "a", "1-1", key=key))
    syp("-r", root, "sync")
    old = tmp_path / "old"
    shutil.copytree(repo, old)
    time.sleep(1.1)
    publish(repo, key, make_pkg(tmp_path, "a", "2-1", key=key))
    syp("-r", root, "sync")
    # Spiegel liefert wieder den alten (gültig signierten) Index aus -> Rollback-Angriff
    for f in ("index.json.zst", "index.json.zst.sig"):
        shutil.copy(old / f, repo / f)
    r = syp("-r", root, "sync", check=False)
    assert r.returncode == 1 and "Rollback-Angriff" in r.stderr
    # Erst-Index vom Installationsmedium (Marke .seed): einmal darf das Online-Repo älter sein, danach nicht mehr
    sync = root / "var/lib/syp/sync"
    seed = next(sync.glob("*.index.json.zst")).with_name(next(sync.glob("*.index.json.zst")).name + ".seed")
    seed.touch()
    syp("-r", root, "sync")
    assert not seed.exists()
    time.sleep(1.1)
    publish(repo, key, make_pkg(tmp_path, "a", "3-1", key=key))
    syp("-r", root, "sync")
    for f in ("index.json.zst", "index.json.zst.sig"):
        shutil.copy(old / f, repo / f)
    r = syp("-r", root, "sync", check=False)
    assert r.returncode == 1 and "Rollback-Angriff" in r.stderr
    # abgelaufener Index -> Freeze-Angriff
    env = dict(os.environ, SYP_INDEX_VALID_DAYS="-1")
    time.sleep(1.1)
    syp("repo-add", repo, "--name", "core", "-k", key, env=env)
    r = syp("-r", root, "sync", check=False)
    assert r.returncode == 1 and "abgelaufen" in r.stderr
    # Index eines anderen Repos
    syp("repo-add", repo, "--name", "extra", "-k", key)
    r = syp("-r", root, "sync", check=False)
    assert r.returncode == 1 and "Verwechslungsangriff" in r.stderr
    syp("repo-add", repo, "--name", "core", "-k", key)
    syp("-r", root, "sync")


def test_hardening_check(tmp_path):
    rec = tmp_path / "rec"
    rec.mkdir()
    (rec / "x.c").write_text("int main(void){char b[64]; return b[0];}\n")
    def recipe(flags, extra=""):
        (rec / "SYPBUILD.toml").write_text(f'''
[package]
name = "x"
version = "1-1"
[[source]]
path = "x.c"
[build]
build = 'cc {flags} -o x x.c'
package = 'install -Dm755 x "$DESTDIR/usr/bin/x"'
{extra}
''')
    recipe("$CFLAGS $LDFLAGS -fPIE -pie")
    out = syp("build", rec / "SYPBUILD.toml", "-o", tmp_path / "ok").stdout
    assert "ohne PIE 0" in out and "ausf. Stack 0" in out
    with tarfile.open(tmp_path / "ok/x-1-1-x86_64.syp") as tf:
        h = json.loads(tf.extractfile(".SYPINFO.json").read())["origin"]["hardening"]
    assert h["elf"] == 1 and h["no_pie"] == 0 and h["no_bind_now"] == 0
    recipe("-no-pie -Wl,-z,execstack -Wl,-z,norelro")
    r = syp("build", rec / "SYPBUILD.toml", "-o", tmp_path / "bad", check=False)
    assert r.returncode == 1 and "Härtungsprüfung fehlgeschlagen" in r.stderr
    assert "kein PIE" in r.stdout and "ausführbarer Stack" in r.stdout
    recipe("-no-pie", '[options]\nhardening = "warn"\nhardening_reason = "Test"')
    syp("build", rec / "SYPBUILD.toml", "-o", tmp_path / "warn")
    # Dateiendung ist keine Ausnahme: ein unsicheres Programm als »x.o« fällt genauso durch
    (rec / "SYPBUILD.toml").write_text((rec / "SYPBUILD.toml").read_text()
                                       .replace('-o x x.c', '-no-pie -Wl,-z,execstack -o x x.c')
                                       .replace('/usr/bin/x"', '/usr/lib/x/x.o"')
                                       .replace('[options]\nhardening = "warn"\nhardening_reason = "Test"', ''))
    r = syp("build", rec / "SYPBUILD.toml", "-o", tmp_path / "suffix", check=False)
    assert r.returncode == 1 and "/usr/lib/x/x.o" in r.stdout


def test_hardening_file_modes(tmp_path):
    rec = tmp_path / "rec"
    rec.mkdir()
    def recipe(pkg):
        (rec / "SYPBUILD.toml").write_text(
            '[package]\nname = "m"\nversion = "1-1"\narch = "any"\n[build]\n'
            "package = '''\n" + pkg + "\n'''\n")
    recipe('install -d -m1777 "$DESTDIR/var/tmp"\ninstall -Dm4755 /dev/null "$DESTDIR/usr/bin/helper"')
    out = syp("build", rec / "SYPBUILD.toml", "-o", tmp_path / "ok").stdout
    assert "Privilegiert: /usr/bin/helper (setuid)" in out              # Übersicht, kein Fehler
    with tarfile.open(tmp_path / "ok/m-1-1-any.syp") as tf:
        h = json.loads(tf.extractfile(".SYPINFO.json").read())["origin"]["hardening"]
    assert h["setuid"] == ["/usr/bin/helper (setuid)"] and h["world_writable"] == 0
    if os.geteuid() == 0:  # chown beim Installieren darf das setuid-Bit nicht löschen (sudo, su, unix_chkpwd)
        root = tmp_path / "root"
        syp("-r", root, "-y", "install", "--allow-unsigned", tmp_path / "ok/m-1-1-any.syp")
        assert (root / "usr/bin/helper").stat().st_mode & 0o7777 == 0o4755
    recipe('install -Dm666 /dev/null "$DESTDIR/etc/offen.conf"\ninstall -d -m777 "$DESTDIR/var/spool/x"')
    r = syp("build", rec / "SYPBUILD.toml", "-o", tmp_path / "bad", check=False)
    assert r.returncode == 1 and "Härtungsprüfung fehlgeschlagen (2 kritische" in r.stderr
    assert "/etc/offen.conf: für alle beschreibbar (Modus 0666)" in r.stdout


def test_security_audit_and_upgrade(env):
    tmp, key, root, publish_, S, plan, pk = env
    publish_(pk("openssl", "3.5.1-1"), pk("curl", "8.14.0-1"), pk("libfoo", "1-1"))
    S("install", "openssl", "curl", "libfoo")
    publish_(pk("openssl", "3.5.2-1", security=["CVE-2025-9230", "CVE-2025-9231"]),
             pk("curl", "8.15.0-1"), pk("libfoo", "2-1", security=[f"CVE-2025-{k:04}" for k in range(1, 1601)]))
    S("sync")
    r = syp("-r", root, "audit", check=False)
    assert r.returncode == 1 and "openssl 3.5.1-1 -> 3.5.2-1: CVE-2025-9230 CVE-2025-9231" in r.stdout
    audit = json.loads(syp("-r", root, "audit", "--json", check=False).stdout)
    assert {a["name"] for a in audit} == {"openssl", "libfoo"}
    # Browser-Engines: Text gekürzt, JSON vollständig
    assert "CVE-2025-0010 … und 1590 weitere (alle: syp audit --json)" in r.stdout and "CVE-2025-0011" not in r.stdout
    assert [len(a["advisories"]) for a in audit if a["name"] == "libfoo"] == [1600]
    assert names(plan("upgrade", "--security", "--no-sync")) == {"openssl": "3.5.2-1", "libfoo": "2-1"}
    S("upgrade", "--security", "--no-sync")
    assert "Keine bekannten Sicherheitslücken" in syp("-r", root, "audit").stdout
    assert json.loads(syp("-r", root, "info", "curl", "--json").stdout)["version"] == "8.14.0-1"


def test_fetch_retry_and_sums_keep_layout(tmp_path):
    import http.server
    import threading
    hits = {"flaky": 0, "missing": 0}
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass
        def do_GET(self):
            name = self.path.strip("/").split(".")[0]
            hits[name] = hits.get(name, 0) + 1
            if name == "flaky" and hits[name] == 1:
                self.send_error(503)
            elif name == "missing":
                self.send_error(404)
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"quelle\n")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    rec = tmp_path / "SYPBUILD.toml"
    text = ('[package]\nname = "f"\nversion = "1-1"\n\n[[source]]\nurl = "%s/flaky.txt"\nsha256 = "TODO"\n'
            'extract = false\n\n[build]\n'
            "package = '''\n  true \\\n    --eingerueckt\n'''\n" % base)   # eingerückte Zeilen (früher: free() auf verschobenen Zeiger)
    rec.write_text(text)
    env = dict(os.environ, SYP_SRCCACHE=str(tmp_path / "cache"), SYP_FETCH_RETRIES="3",
               NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    r = syp("sums", rec, env=env)
    assert hits["flaky"] == 2 and "Versuch 1/3" in r.stderr
    import hashlib
    assert rec.read_text() == text.replace("TODO", hashlib.sha256(b"quelle\n").hexdigest())  # Leerzeilen bleiben
    rec.write_text(text.replace("flaky", "missing"))
    r = syp("sums", rec, env=env, check=False)
    assert r.returncode != 0 and hits["missing"] == 1                # 404: kein sinnloser Neuversuch
    srv.shutdown()


def test_fetch_stdout_is_only_paths(tmp_path):
    """Bootstrap liest die Pfade aus stdout von "syp fetch" – Fortschritt darf dort nicht landen."""
    src = tmp_path / "quelle.txt"
    src.write_text("inhalt\n")
    import hashlib
    rec = tmp_path / "SYPBUILD.toml"
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    rec.write_text('[package]\nname = "f"\nversion = "1-1"\n\n[[source]]\n'
                   f'url = "file://{src}"\nsha256 = "{digest}"\n')
    r = syp("fetch", rec, "-o", tmp_path / "out")
    assert r.stdout.splitlines() == [str(tmp_path / "out/quelle.txt")]
    assert "Lade" in r.stderr


def test_distro_recipe_graph_has_no_cycles(tmp_path):
    r = syp("buildall", ROOT / "distro/recipes", "--repo", tmp_path / "repo", "-n")
    assert "Abhängigkeitszyklen" not in r.stdout + r.stderr


@pytest.mark.skipif(os.geteuid() != 0, reason="chroot/mount brauchen Root")
def test_buildall_root_installs_without_syp_in_path(tmp_path):
    """buildall --root spielt Gebautes in die Bauumgebung ein und ruft dafür sich selbst auf (kein PATH nötig)."""
    r = tmp_path / "chr"
    for d in ("usr", "etc/alternatives", "tmp", "var/tmp"):
        (r / d).mkdir(parents=True)
    for link in ("bin", "sbin", "lib", "lib64"):
        (r / link).symlink_to(f"usr/{link}")
    recs = tmp_path / "recipes"
    for name, dep in (("a", None), ("b", "a")):
        (recs / name).mkdir(parents=True)
        (recs / name / "SYPBUILD.toml").write_text(
            f'[package]\nname = "{name}"\nversion = "1-1"\narch = "any"\n'
            + (f'depends = ["{dep}"]\n' if dep else "")
            + f"[build]\npackage = 'install -Dm644 /dev/null \"$DESTDIR/etc/{name}.txt\"'\n")
    key, _ = keygen(tmp_path)
    mounts = [("/usr", r / "usr"), ("/etc/alternatives", r / "etc/alternatives")]
    try:
        for src, dst in mounts:
            if subprocess.run(["mount", "--bind", "-o", "ro", src, str(dst)]).returncode:
                pytest.skip("bind-mount nicht möglich")
        out = run(SYP, "buildall", recs, "--repo", tmp_path / "repo", "--root", r, "-k", key, "--name", "t",
                  env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)})
    finally:
        for _, dst in reversed(mounts):
            subprocess.run(["umount", "-l", str(dst)])
    assert "gebaut 2" in out.stdout
    assert (r / "etc/a.txt").exists() and (r / "etc/b.txt").exists()
    # Fortsetzen: gebaut, aber nicht (mehr) installiert -> wird nachinstalliert statt nur übersprungen
    run(SYP, "-r", r, "-y", "remove", "b")
    out = run(SYP, "buildall", recs, "--repo", tmp_path / "repo", "--root", r, "-k", key, "--name", "t",
              env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)})
    assert "vorhanden 2" in out.stdout and (r / "etc/b.txt").exists()


def test_build_extracts_non_ascii_names_in_c_locale(tmp_path):
    """gcc-Quellen enthalten UTF-8-Dateinamen; der Bootstrap läuft mit LC_ALL=POSIX."""
    import hashlib
    import io
    tar = tmp_path / "q-1.tar.gz"
    with tarfile.open(tar, "w:gz", format=tarfile.PAX_FORMAT) as tf:
        for name in ("q-1/doc/Grüße.txt", "q-1/a.txt"):
            ti = tarfile.TarInfo(name)
            ti.size = 2
            tf.addfile(ti, io.BytesIO(b"x\n"))
    digest = hashlib.sha256(tar.read_bytes()).hexdigest()
    (tmp_path / "SYPBUILD.toml").write_text(
        f'[package]\nname = "q"\nversion = "1-1"\narch = "any"\n[[source]]\nurl = "file://{tar}"\nsha256 = "{digest}"\n'
        "[build]\npackage = 'test -f \"$S/doc/Grüße.txt\"; install -Dm644 \"$S/a.txt\" \"$DESTDIR/usr/share/q/a.txt\"'\n")
    run(SYP, "build", tmp_path / "SYPBUILD.toml", "-o", tmp_path / "out",
        env=dict(os.environ, LC_ALL="C", LANG="C", HOME=str(tmp_path)))


def test_stale_cache_file_is_refetched(tmp_path):
    """Gleichnamige Datei mit falscher Summe im Quell-Cache wird verworfen und neu geladen."""
    import hashlib
    src = tmp_path / "quelle.txt"
    src.write_text("richtig\n")
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "quelle.txt").write_text("veraltet\n")
    rec = tmp_path / "SYPBUILD.toml"
    rec.write_text('[package]\nname = "f"\nversion = "1-1"\n\n[[source]]\n'
                   f'url = "file://{src}"\nsha256 = "{hashlib.sha256(src.read_bytes()).hexdigest()}"\n')
    r = run(SYP, "fetch", rec, "-o", cache)
    assert "lade quelle.txt neu" in r.stderr and (cache / "quelle.txt").read_text() == "richtig\n"


def test_lookaside_before_upstream(tmp_path):
    """SYP_LOOKASIDE: Quelle kommt als <sha256> aus dem Lookaside-Cache, auch wenn der Projektserver weg ist;
    eine falsche Datei dort wird übergangen."""
    import hashlib
    import os
    data = b"quelltext\n"
    sum_ = hashlib.sha256(data).hexdigest()
    bad, good = tmp_path / "kaputt", tmp_path / "lookaside"
    bad.mkdir()
    good.mkdir()
    (bad / sum_).write_bytes(b"untergeschoben\n")
    (good / sum_).write_bytes(data)
    rec = tmp_path / "SYPBUILD.toml"
    rec.write_text('[package]\nname = "f"\nversion = "1-1"\n\n[[source]]\n'
                   f'url = "file://{tmp_path}/weg/quelle-1.0.tar"\nsha256 = "{sum_}"\n')
    env = dict(os.environ, SYP_LOOKASIDE=f"file://{bad} file://{good}/")
    r = run(SYP, "fetch", rec, "-o", tmp_path / "cache", env=env)
    assert (tmp_path / "cache/quelle-1.0.tar").read_bytes() == data
    assert f"Lookaside file://{good}/{sum_}" in r.stderr
    # ohne Lookaside scheitert es am fehlenden Projektserver
    r = run(SYP, "fetch", rec, "-o", tmp_path / "cache2", check=False)
    assert r.returncode != 0


def test_buildall_rebuilds_packages_signed_with_old_key(tmp_path):
    recs = tmp_path / "recipes"
    (recs / "a").mkdir(parents=True)
    (recs / "a/SYPBUILD.toml").write_text(
        '[package]\nname = "a"\nversion = "1-1"\narch = "any"\n'
        "[build]\npackage = 'install -Dm644 /dev/null \"$DESTDIR/usr/share/a/x\"'\n")
    old_key, _ = keygen(tmp_path, "alt")
    new_key, new_pub = keygen(tmp_path, "neu")
    repo = tmp_path / "repo"
    assert "gebaut 1" in syp("buildall", recs, "--repo", repo, "-k", old_key, "--name", "t").stdout
    out = syp("buildall", recs, "--repo", repo, "-k", new_key, "--name", "t").stdout
    assert "mit fremdem Schlüssel" in out and "gebaut 1" in out
    idx = json.loads(syp("repo-show", repo, "--pub", new_pub).stdout)
    assert [e["info"]["name"] for e in idx["packages"]] == ["a"]
    # Dritter Lauf mit demselben Schlüssel: nichts zu tun
    assert "vorhanden 1" in syp("buildall", recs, "--repo", repo, "-k", new_key, "--name", "t").stdout


def test_source_dir_with_extra_files(tmp_path):
    """$S ist das entpackte Verzeichnis, auch wenn daneben weitere Quelldateien liegen."""
    import hashlib
    import io
    tar = tmp_path / "p-1.tar.gz"
    with tarfile.open(tar, "w:gz") as tf:
        ti = tarfile.TarInfo("p-1/config")
        ti.size = 3
        ti.mode = 0o755
        tf.addfile(ti, io.BytesIO(b"ok\n"))
    (tmp_path / "extra.cnf").write_text("x\n")
    (tmp_path / "SYPBUILD.toml").write_text(
        f'[package]\nname = "p"\nversion = "1-1"\narch = "any"\n[[source]]\nurl = "file://{tar}"\n'
        f'sha256 = "{hashlib.sha256(tar.read_bytes()).hexdigest()}"\n[[source]]\npath = "extra.cnf"\n'
        "[build]\npackage = 'test -f \"$S/config\"; install -Dm644 \"$SRCDIR/extra.cnf\" \"$DESTDIR/etc/p.cnf\"'\n")
    syp("build", tmp_path / "SYPBUILD.toml", "-o", tmp_path / "out", env=dict(os.environ, HOME=str(tmp_path)))


def test_build_merges_legacy_dirs_into_usr(tmp_path):
    """/lib, /bin, /sbin aus dem Paketinhalt landen unter /usr; /var/run fällt weg (usr-merge)."""
    rec = tmp_path / "SYPBUILD.toml"
    rec.write_text('[package]\nname = "u"\nversion = "1-1"\narch = "any"\n[build]\n'
                   "package = '''\ninstall -Dm644 /dev/null \"$DESTDIR/lib/tmpfiles.d/u.conf\"\n"
                   "install -Dm755 /dev/null \"$DESTDIR/sbin/u-helper\"\n"
                   "install -d \"$DESTDIR/var/run/u\" \"$DESTDIR/usr/lib\"\n'''\n")
    out = syp("build", rec, "-o", tmp_path / "out", env=dict(os.environ, HOME=str(tmp_path))).stdout
    assert "usr-merge" in out
    with tarfile.open(tmp_path / "out/u-1-1-any.syp") as tf:
        files = json.loads(tf.extractfile(".FILES.json").read())
    paths = {f["path"] for f in (files if isinstance(files, list) else files["files"])}
    assert "usr/lib/tmpfiles.d/u.conf" in paths and "usr/sbin/u-helper" in paths
    assert not any(p == "lib" or p.startswith(("lib/", "sbin/", "var/run")) for p in paths)


def test_buildall_rebuilds_legacy_layout_but_not_filesystem(tmp_path):
    recs = tmp_path / "recipes"
    for name, pkg in (("fs", 'install -d "$DESTDIR/usr/lib" "$DESTDIR/run"; ln -s usr/lib "$DESTDIR/lib"; '
                             'install -d "$DESTDIR/var"; ln -s ../run "$DESTDIR/var/run"'),
                      ("alt", 'install -Dm644 /dev/null "$DESTDIR/usr/share/alt/x"')):
        (recs / name).mkdir(parents=True)
        (recs / name / "SYPBUILD.toml").write_text(
            f'[package]\nname = "{name}"\nversion = "1-1"\narch = "any"\n[build]\npackage = \'{pkg}\'\n')
    key, _ = keygen(tmp_path)
    repo = tmp_path / "repo"
    syp("buildall", recs, "--repo", repo, "-k", key, "--name", "t")
    # "alt" nachträglich durch ein Paket im alten Layout ersetzen (wie vor dem usr-merge gebaut)
    tree = tmp_path / "tree"
    (tree / "lib/alt").mkdir(parents=True)
    (tree / "lib/alt/x").write_text("x")
    info = tmp_path / "info.json"
    info.write_text(json.dumps({"name": "alt", "version": "1-1", "arch": "any", "summary": "s"}))
    target = next((repo / "pool/a").glob("alt-*.syp"))
    target.unlink()
    syp("pack", tree, info, "-o", target.parent, "-k", key)
    out = syp("buildall", recs, "--repo", repo, "-k", key, "--name", "t").stdout
    assert "alt-1-1-any.syp: Dateien außerhalb von /usr" in out and "gebaut 1" in out and "vorhanden 1" in out


@pytest.mark.skipif(os.geteuid() != 0, reason="Skripte laufen in --root nur über chroot (root)")
def test_post_scripts_run_after_whole_transaction(tmp_path):
    # Beim Aufbau einer neuen Wurzel braucht ein post_install oft Programme aus Paketen, die nach ihm an der Reihe
    # sind (docbook-xml → tail aus coreutils); post-Skripte laufen deshalb erst nach dem Entpacken aller Pakete
    key, pub = keygen(tmp_path)
    repo = tmp_path / "repo"
    root = setup_root(tmp_path, repo, pub)
    sh = Path(os.path.realpath("/bin/sh"))
    for f in [sh] + [Path(x) for x in subprocess.run(["ldd", sh], capture_output=True, text=True).stdout.split()
                     if x.startswith("/")]:
        dst = root / str(f).lstrip("/")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(Path(os.path.realpath(f)).read_bytes())
        dst.chmod(0o755)
    if not (root / "bin/sh").exists():
        (root / "bin").mkdir(exist_ok=True)
        (root / "bin/sh").symlink_to(sh)
    a = make_pkg(tmp_path, "a", "1-1", key=key, scripts={"post_install": "[ -f /usr/share/b/VERSION ] && : > /a-ok"})
    publish(repo, key, a, make_pkg(tmp_path, "b", "1-1", key=key))
    syp("-r", root, "sync")
    out = syp("-r", root, "-y", "install", "a", "b").stdout
    assert (root / "a-ok").exists(), out



def test_build_fails_when_source_entry_cannot_be_written(tmp_path):
    # »x« zuerst als Datei, dann »x/y«: der zweite Eintrag lässt sich nicht anlegen. Früher wurde das still
    # übergangen und mit einer unvollständigen Quelle weitergebaut.
    import hashlib
    import io
    rec = tmp_path / "rec"
    rec.mkdir()
    with tarfile.open(rec / "bad-1.0.tar", "w") as tf:
        for name, data in (("bad-1.0/x", b"Datei"), ("bad-1.0/x/y", b"darunter")):
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    digest = hashlib.sha256((rec / "bad-1.0.tar").read_bytes()).hexdigest()
    (rec / "SYPBUILD.toml").write_text(f'''
[package]
name = "bad"
version = "1.0-1"
arch = "any"
[[source]]
url = "file://{rec}/bad-1.0.tar"
sha256 = "{digest}"
[build]
package = 'install -Dm644 x "$DESTDIR/usr/share/bad/x"'
''')
    r = syp("build", rec / "SYPBUILD.toml", "-o", tmp_path / "o", check=False)
    assert r.returncode != 0, r.stdout
    assert "x/y" in r.stderr


def test_build_steps_without_network(tmp_path):
    """Bauschritte laufen in einem eigenen Netz-Namensraum (nur lo); [options] network = true erlaubt Netz."""
    if subprocess.run(["unshare", "-n", "true"], capture_output=True).returncode and \
            subprocess.run(["unshare", "-rn", "true"], capture_output=True).returncode:
        pytest.skip("keine Netz-Namensräume in dieser Umgebung")
    step = ("package = 'mkdir -p \"$DESTDIR/usr/share/n\"; "
            "tail -n +3 /proc/net/dev | cut -d: -f1 | tr -d \" \" | sort > \"$DESTDIR/usr/share/n/if\"'\n")

    def build(name, opts="", env=None):
        d = tmp_path / name
        d.mkdir()
        (d / "SYPBUILD.toml").write_text(f'[package]\nname = "{name}"\nversion = "1-1"\narch = "any"\n'
                                         f"{opts}[build]\n{step}")
        out = syp("build", d / "SYPBUILD.toml", "-o", d / "o", env=env).stdout
        import zstandard
        with tarfile.open(d / f"o/{name}-1-1-any.syp") as tf:
            data = zstandard.ZstdDecompressor().decompressobj().decompress(tf.extractfile("data.tar.zst").read())
        with tarfile.open(fileobj=io.BytesIO(data)) as tf:
            return out, tf.extractfile("usr/share/n/if").read().decode().split()

    out, ifs = build("a")
    assert "ohne Netzzugriff" in out and ifs == ["lo"]
    out, ifs = build("b", "[options]\nnetwork = true\n")
    assert "ohne Netzzugriff" not in out and len(ifs) > 1
    out, ifs = build("c", env=dict(os.environ, SYP_BUILD_NET="strict"))
    assert ifs == ["lo"]


def test_buildall_rebuilds_older_build_rev_and_keeps_old_on_failure(tmp_path):
    # Pakete aus einer älteren Bauumgebung (origin.build_rev kleiner als die aktuelle) baut buildall neu;
    # scheitert der Neubau, bleibt das bisherige Paket gültig und Abhängige bauen weiter
    recs = tmp_path / "recipes"
    for name, deps in (("a", ""), ("b", 'depends = ["a"]\n')):
        (recs / name).mkdir(parents=True)
        (recs / name / "SYPBUILD.toml").write_text(
            f'[package]\nname = "{name}"\nversion = "1-1"\narch = "any"\n{deps}'
            f'[build]\npackage = \'install -Dm644 /dev/null "$DESTDIR/usr/share/{name}/x"\'\n')
    key, _ = keygen(tmp_path)
    repo = tmp_path / "repo"
    syp("buildall", recs, "--repo", repo, "-k", key, "--name", "t")

    def rev(name):
        with tarfile.open(next((repo / "pool" / name).glob(f"{name}-*.syp"))) as tf:
            return json.loads(tf.extractfile(".SYPINFO.json").read())["origin"].get("build_rev", 1)

    def make_old(name):
        tree = tmp_path / f"tree-{name}"
        (tree / f"usr/share/{name}").mkdir(parents=True, exist_ok=True)
        (tree / f"usr/share/{name}/alt").write_text("alt")
        info = tmp_path / f"info-{name}.json"
        info.write_text(json.dumps({"name": name, "version": "1-1", "arch": "any", "summary": "s",
                                    "origin": {"format": "native", "recipe": name}}))
        target = next((repo / "pool" / name).glob(f"{name}-*.syp"))
        target.unlink()
        syp("pack", tree, info, "-o", target.parent, "-k", key)
        return target

    assert rev("a") > 1 and rev("b") > 1
    make_old("a")
    out = syp("buildall", recs, "--repo", repo, "-k", key, "--name", "t").stdout
    assert "a-1-1-any.syp: Bau-Revision 1 <" in out and "gebaut 1, vorhanden 1" in out
    assert rev("a") > 1

    # Neubau scheitert: altes Paket bleibt, b ist nicht blockiert, kein Fehler-Exit
    target = make_old("a")
    old = target.read_bytes()
    (recs / "a/SYPBUILD.toml").write_text('[package]\nname = "a"\nversion = "1-1"\narch = "any"\n'
                                          "[build]\npackage = 'exit 1'\n")
    make_old("b")
    out = syp("buildall", recs, "--repo", repo, "-k", key, "--name", "t", "--keep-going").stdout
    assert "Neubau fehlgeschlagen 1 (alte Pakete behalten)" in out and "gebaut 1" in out
    assert target.read_bytes() == old and not list((repo / "pool/a").glob("*.alt"))
    assert rev("b") > 1

    # Neubau ohne Dateien (z. B. pip »already installed«): gilt als gescheitert, altes Paket bleibt
    (recs / "a/SYPBUILD.toml").write_text('[package]\nname = "a"\nversion = "1-1"\narch = "any"\n'
                                          "[build]\npackage = 'true'\n")
    out = syp("buildall", recs, "--repo", repo, "-k", key, "--name", "t", "--keep-going").stdout
    assert "Neubau enthält keine Dateien" in out and target.read_bytes() == old

    # Abgebrochener Neubau (nur noch .alt vorhanden): wird zurückgelegt und nicht als fehlend behandelt
    target.rename(str(target) + ".alt")
    out = syp("buildall", recs, "--repo", repo, "-k", key, "--name", "t", "-n").stdout
    assert target.exists() and "würde bauen: a" in out


@pytest.mark.skipif(not shutil.which("cc"), reason="kein C-Compiler")
def test_build_adds_depends_for_linked_libraries(tmp_path):
    # Ein Programm, das gegen eine Bibliothek aus der Bauumgebung gelinkt ist, bekommt deren Paket als
    # Abhängigkeit, auch wenn das Rezept es nicht nennt (configure schaltet Funktionen automatisch ein)
    key, pub = keygen(tmp_path)
    tree = tmp_path / "tree"
    (tree / "usr/lib").mkdir(parents=True)
    (tmp_path / "foo.c").write_text("int foo(void) { return 0; }\n")
    run("cc", "-shared", "-fPIC", "-Wl,-soname,libfoo.so.1", "-o", tree / "usr/lib/libfoo.so.1", tmp_path / "foo.c")
    info = tmp_path / "info.json"
    info.write_text(json.dumps({"name": "libfoo", "version": "1-1", "arch": "x86_64", "summary": "s"}))
    syp("pack", tree, info, "-o", tmp_path / "pk", "-k", key)
    # Bibliothek außerhalb von usr/lib, nur über so:-Provides auffindbar (wie libjack aus pipewire)
    tree2 = tmp_path / "tree2"
    (tree2 / "usr/lib/pw").mkdir(parents=True)
    run("cc", "-shared", "-fPIC", "-Wl,-soname,libbar.so.1", "-o", tree2 / "usr/lib/pw/libbar.so.1", tmp_path / "foo.c")
    info2 = tmp_path / "info2.json"
    info2.write_text(json.dumps({"name": "pw", "version": "1-1", "arch": "x86_64", "summary": "s",
                                 "provides": ["so:libbar.so.1"]}))
    syp("pack", tree2, info2, "-o", tmp_path / "pk", "-k", key)
    root = setup_root(tmp_path, tmp_path / "repo", pub)
    syp("-r", root, "-y", "install", next((tmp_path / "pk").glob("libfoo-*.syp")),
        next((tmp_path / "pk").glob("pw-*.syp")))

    rec = tmp_path / "rec"
    rec.mkdir()
    (rec / "SYPBUILD.toml").write_text(
        '[package]\nname = "prog"\nversion = "1-1"\ndepends = ["glibc"]\n'
        '[options]\nhardening = "off"\nhardening_reason = "Test"\n[build]\npackage = \'\'\'\n'
        'printf "int foo(void);\\nint main(void) { return foo(); }\\n" > m.c\n'
        'install -d "$DESTDIR/usr/bin"\n'
        f'cc m.c -o "$DESTDIR/usr/bin/prog" -L{root}/usr/lib -l:libfoo.so.1 -Wl,--no-as-needed '
        f'-L{root}/usr/lib/pw -l:libbar.so.1\n\'\'\'\n')
    out = syp("build", rec / "SYPBUILD.toml", "-o", tmp_path / "out", env=dict(os.environ, SYP_DEPS_ROOT=str(root))).stdout
    assert "Abhängigkeiten aus gelinkten Bibliotheken: pw libfoo" in out
    assert "keinem installierten Paket zugeordnet: libc.so.6" in out  # glibc ist im Test-Root nicht installiert
    with tarfile.open(next((tmp_path / "out").glob("prog-*.syp"))) as tf:
        deps = json.loads(tf.extractfile(".SYPINFO.json").read())["depends"]
    assert deps == ["glibc", "pw", "libfoo"]
    # abschaltbar
    (rec / "SYPBUILD.toml").write_text((rec / "SYPBUILD.toml").read_text().replace(
        "[options]\n", "[options]\nautodeps = false\n"))
    out = syp("build", rec / "SYPBUILD.toml", "-o", tmp_path / "out2", env=dict(os.environ, SYP_DEPS_ROOT=str(root))).stdout
    assert "gelinkten" not in out


@pytest.mark.skipif(not shutil.which("cc"), reason="kein C-Compiler")
def test_build_maps_random_workdir(tmp_path):
    # Der Bauordner hat einen zufälligen Namen; __FILE__ (und Debug-Infos) dürfen ihn nicht enthalten,
    # sonst unterscheiden sich zwei Bauten desselben Rezepts
    rec = tmp_path / "SYPBUILD.toml"
    rec.write_text(
        '[package]\nname = "fp"\nversion = "1-1"\n[options]\nstrip = false\nhardening = "off"\n'
        'hardening_reason = "Test"\n[build]\npackage = \'\'\'\n'
        'cd "$SRCDIR"; printf "const char *f = __FILE__;\\n" > f.c\n'
        'cc $CFLAGS -c "$SRCDIR/f.c" -o f.o\n'
        'install -Dm644 f.o "$DESTDIR/usr/lib/fp/f.o"\n\'\'\'\n')
    outs = []
    for n in (1, 2):
        syp("build", rec, "-o", tmp_path / f"o{n}")
        with tarfile.open(next((tmp_path / f"o{n}").glob("fp-*.syp"))) as tf:
            outs.append({f["path"]: f.get("sha256") for f in json.loads(tf.extractfile(".FILES.json").read())})
    assert outs[0]["usr/lib/fp/f.o"] == outs[1]["usr/lib/fp/f.o"]


def _root_setup(tmp_path):
    key, pub = keygen(tmp_path)
    rkey, rpub = keygen(tmp_path, "root")
    repo_dir = tmp_path / "repo"
    root = setup_root(tmp_path, repo_dir, pub)
    publish(repo_dir, key, make_pkg(tmp_path, "a", "1-1", key=key))
    return key, pub, rkey, rpub, root


def test_root_key_absent_keeps_old_behaviour(tmp_path):
    *_, root = _root_setup(tmp_path)
    syp("-r", root, "sync")


def test_root_key_certified_signing_key_accepted(tmp_path):
    key, pub, rkey, rpub, root = _root_setup(tmp_path)
    (root / "etc/syp/keys/root").mkdir()
    (root / "etc/syp/keys/root/root.pub").write_text(rpub.read_text())
    syp("certify", rkey, root / "etc/syp/keys/test.pub", "--expires", "2099-12-31")
    assert "syp-key-cert v1" in (root / "etc/syp/keys/test.pub.cert").read_text()
    syp("-r", root, "sync")
    syp("-r", root, "-y", "install", "a")


def test_root_key_rejects_uncertified_expired_and_foreign(tmp_path):
    key, pub, rkey, rpub, root = _root_setup(tmp_path)
    keys = root / "etc/syp/keys"
    (keys / "root").mkdir()
    (keys / "root/root.pub").write_text(rpub.read_text())
    # ohne Zertifikat
    r = syp("-r", root, "sync", check=False)
    assert r.returncode == 1 and "nicht vom Root-Schlüssel bestätigt" in r.stderr
    assert "Unbekannter Signaturschlüssel" in r.stderr
    # abgelaufen
    syp("certify", rkey, keys / "test.pub", "--expires", "2020-01-01")
    r = syp("-r", root, "sync", check=False)
    assert r.returncode == 1 and "Unbekannter Signaturschlüssel" in r.stderr
    # von fremdem Root bestätigt
    fkey, _ = keygen(tmp_path, "fremd")
    syp("certify", fkey, keys / "test.pub", "--expires", "2099-12-31")
    r = syp("-r", root, "sync", check=False)
    assert r.returncode == 1 and "Unbekannter Signaturschlüssel" in r.stderr
    # manipuliertes Zertifikat (Ablaufdatum geändert)
    syp("certify", rkey, keys / "test.pub", "--expires", "2021-01-01")
    c = keys / "test.pub.cert"
    c.write_text(c.read_text().replace("2021-01-01", "2099-12-31"))
    r = syp("-r", root, "sync", check=False)
    assert r.returncode == 1 and "Unbekannter Signaturschlüssel" in r.stderr


def test_certify_requires_valid_expiry(tmp_path):
    rkey, _ = keygen(tmp_path, "root")
    _, pub = keygen(tmp_path)
    assert syp("certify", rkey, pub, check=False).returncode != 0
    assert syp("certify", rkey, pub, "--expires", "morgen", check=False).returncode != 0
