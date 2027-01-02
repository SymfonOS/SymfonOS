#!/usr/bin/env python3
"""Rezepte der Desktop-Stufe (Grafik, Wayland, Audio, Qt 6, KDE Frameworks, Plasma, Apps) erzeugen.

Vorlage sind die Bauanleitungen von BLFS 12.4 (systemd), passend zur LFS-12.4-Basis. Die Paketfamilien
(Xorg-Bibliotheken, Qt-Module, KDE Frameworks, Plasma) haben je eine gemeinsame Bauvorschrift; so bleibt
ein Versionssprung eine Änderung an einer Stelle:

    tools/desktop-recipes.py            # Rezepte unter distro/recipes/ schreiben bzw. aktualisieren
    tools/desktop-recipes.py --check    # nur prüfen, ob die Rezepte zum Generator passen (CI)

Erzeugte Rezepte tragen die Kopfzeile GENERATED; von Hand gepflegte Rezepte werden nie überschrieben.
Prüfsummen bleiben beim Neuschreiben erhalten (neue Quellen bekommen "TODO", die CI trägt sie ein).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECIPES = ROOT / "distro" / "recipes"
GENERATED = "# GENERATED von tools/desktop-recipes.py – Änderungen dort vornehmen"

QT = "6.9.2"
KF = "6.17.0"
PLASMA = "6.4.4"
GEAR = "25.08.0"
LLVM = "20.1.8"
KHRONOS = "1.4.370"

PKGS: list[dict] = []


def pkg(name, version, sources, summary, license, depends=(), makedepends=(), style=None, flags="",
        pre="", post="", build=None, package=None, provides=(), backup=(), dir=None, rel=1, options=None,
        scripts=None, arch=None, url=None, mf="", check=None, security=()):
    if isinstance(sources, (str, dict)):
        sources = [sources]
    PKGS.append(dict(name=name, version=f"{version}-{rel}", sources=list(sources), summary=summary,
                     license=license, depends=list(depends), makedepends=list(makedepends), style=style,
                     flags=flags, pre=pre, post=post, build=build, package=package, provides=list(provides),
                     backup=list(backup), dir=dir, options=options or {}, scripts=scripts or {}, arch=arch,
                     url=url, mf=mf, check=check, security=list(security)))


def nox(url):
    """Quelle, die nicht entpackt wird (Patch, Zusatzdatei)."""
    return {"url": url, "extract": False}


BLFS_PATCH = "https://www.linuxfromscratch.org/patches/blfs/12.4/"

# Gemeinsame CMake-Schalter für KDE-Software (ECM legt die Qt-Pfade selbst fest)
KDE_FLAGS = "-DKDE_INSTALL_LIBEXECDIR=lib -DBUILD_QCH=OFF -DBUILD_PYTHON_BINDINGS=OFF -Wno-dev"

# ---------------------------------------------------------------------------------------------------
# Werkzeuge und Basisbibliotheken
# ---------------------------------------------------------------------------------------------------
pkg("nasm", "2.16.03", "https://www.nasm.us/pub/nasm/releasebuilds/2.16.03/nasm-2.16.03.tar.xz",
    "Netwide Assembler", "BSD-2-Clause", ["glibc"], style="autotools")
pkg("icu", "77.1", {"url": "https://github.com/unicode-org/icu/releases/download/release-77-1/icu4c-77_1-src.tgz",
                    "filename": "icu4c-77_1-src.tgz"},
    "Unicode-Bibliothek (ICU)", "Unicode-3.0", ["glibc", "gcc"], dir="icu",
    build='cd "$S/source"\n./configure --prefix=/usr\nmake',
    package='cd "$S/source"\nmake DESTDIR="$DESTDIR" install',
    provides=["so:libicuuc.so.77", "so:libicui18n.so.77", "so:libicudata.so.77"])
pkg("libxml2", "2.15.4", "https://download.gnome.org/sources/libxml2/2.15/libxml2-2.15.4.tar.xz",
    "XML-Bibliothek", "MIT", ["glibc", "zlib", "xz", "icu", "readline"], style="autotools",
    flags="--with-history --with-icu --with-schematron --without-python",
    # 2.15 statt 2.14: Korrekturen erscheinen nur noch dort (gleiche ABI). Python-Bindung: von nichts benutzt, bräuchte Doxygen
    post='sed \'/libs=/s/xml2.*/xml2"/\' -i "$DESTDIR/usr/bin/xml2-config"', provides=["so:libxml2.so.16"])
pkg("libxslt", "1.1.45", "https://download.gnome.org/sources/libxslt/1.1/libxslt-1.1.45.tar.xz",
    "XSLT-Bibliothek", "MIT", ["libxml2", "libgcrypt"], style="autotools", flags="--without-python")
pkg("docbook-xml", "4.5", "https://archive.docbook.org/xml/4.5/docbook-xml-4.5.zip", "DocBook-XML-DTD 4.5",
    "MIT", ["libxml2"], arch="any",
    package=r'''cd "$SRCDIR"
d="$DESTDIR/usr/share/xml/docbook/xml-dtd-4.5"
install -d "$d" "$DESTDIR/etc/xml"
cp -af --no-preserve=ownership docbook.cat *.dtd ent/ *.mod "$d"
''', scripts={"post_install": "/usr/lib/syp/xmlcatalog-docbook", "post_upgrade": "/usr/lib/syp/xmlcatalog-docbook"},
    build=r'''cd "$SRCDIR"
install -Dm755 /dev/stdin "$SRCDIR/xmlcatalog-docbook" <<'EOF'
#!/bin/sh
# Trägt DocBook-XML 4.5 und die XSL-Stylesheets in die XML-Kataloge ein (idempotent)
set -e
C=/etc/xml/catalog D=/etc/xml/docbook
[ -e $D ] || xmlcatalog --noout --create $D
[ -e $C ] || xmlcatalog --noout --create $C
X=/usr/share/xml/docbook/xml-dtd-4.5
add() { xmlcatalog --noout --add "$1" "$2" "$3" "$4"; }
add public "-//OASIS//DTD DocBook XML V4.5//EN" "http://www.oasis-open.org/docbook/xml/4.5/docbookx.dtd" $D
add public "-//OASIS//DTD DocBook XML CALS Table Model V4.5//EN" "file://$X/calstblx.dtd" $D
add public "-//OASIS//DTD XML Exchange Table Model 19990315//EN" "file://$X/soextblx.dtd" $D
add public "-//OASIS//ELEMENTS DocBook XML Information Pool V4.5//EN" "file://$X/dbpoolx.mod" $D
add public "-//OASIS//ELEMENTS DocBook XML Document Hierarchy V4.5//EN" "file://$X/dbhierx.mod" $D
add public "-//OASIS//ELEMENTS DocBook XML HTML Tables V4.5//EN" "file://$X/htmltblx.mod" $D
add public "-//OASIS//ENTITIES DocBook XML Notations V4.5//EN" "file://$X/dbnotnx.mod" $D
add public "-//OASIS//ENTITIES DocBook XML Character Entities V4.5//EN" "file://$X/dbcentx.mod" $D
add public "-//OASIS//ENTITIES DocBook XML Additional General Entities V4.5//EN" "file://$X/dbgenent.mod" $D
add rewriteSystem "http://www.oasis-open.org/docbook/xml/4.5" "file://$X" $D
add rewriteURI "http://www.oasis-open.org/docbook/xml/4.5" "file://$X" $D
add delegatePublic "-//OASIS//ENTITIES DocBook XML" "file://$D" $C
add delegatePublic "-//OASIS//DTD DocBook XML" "file://$D" $C
add delegateSystem "http://www.oasis-open.org/docbook/" "file://$D" $C
add delegateURI "http://www.oasis-open.org/docbook/" "file://$D" $C
S=$(ls -d /usr/share/xml/docbook/xsl-stylesheets-nons-* 2>/dev/null | tail -1)
if [ -n "$S" ]; then
  for u in http://cdn.docbook.org/release/xsl-nons/current http://docbook.sourceforge.net/release/xsl/current; do
    add rewriteSystem "$u" "$S" $C; add rewriteURI "$u" "$S" $C
  done
fi
EOF
''', post=None)
# Skript zum Katalog-Eintrag gehört ins Paket
PKGS[-1]["package"] += 'install -Dm755 "$SRCDIR/xmlcatalog-docbook" "$DESTDIR/usr/lib/syp/xmlcatalog-docbook"\n'
pkg("docbook-xsl-nons", "1.79.2",
    ["https://github.com/docbook/xslt10-stylesheets/releases/download/release/1.79.2/docbook-xsl-nons-1.79.2.tar.bz2",
     nox(BLFS_PATCH + "docbook-xsl-nons-1.79.2-stack_fix-1.patch")],
    "DocBook-XSL-Stylesheets", "MIT", ["libxml2", "docbook-xml"], arch="any",
    pre='patch -Np1 -i ../docbook-xsl-nons-1.79.2-stack_fix-1.patch',
    build=":",
    package=r'''cd "$S"
d="$DESTDIR/usr/share/xml/docbook/xsl-stylesheets-nons-1.79.2"
install -d "$d"
cp -R VERSION assembly common eclipse epub epub3 extensions fo highlighting html htmlhelp images javahelp lib \
  manpages params profiling roundtrip slides template tests tools webhelp website xhtml xhtml-1_1 xhtml5 "$d"
ln -s VERSION "$d/VERSION.xsl"
''', scripts={"post_install": "/usr/lib/syp/xmlcatalog-docbook", "post_upgrade": "/usr/lib/syp/xmlcatalog-docbook"})
pkg("perl-uri", "5.32", "https://www.cpan.org/authors/id/O/OA/OALDERS/URI-5.32.tar.gz",
    "Perl-Modul URI", "Artistic-1.0-Perl OR GPL-1.0-or-later", ["perl"], style="perl", arch="any", rel=2)
pkg("python-mako", "1.3.10", "https://files.pythonhosted.org/packages/source/M/Mako/mako-1.3.10.tar.gz",
    "Mako-Templates (für Mesa)", "MIT", ["python", "python-markupsafe"], ["python-setuptools", "python-wheel"],
    style="python", arch="any")
pkg("libyaml", "0.2.7", "https://github.com/yaml/libyaml/releases/download/0.2.7/yaml-0.2.7.tar.gz",
    "YAML-Parser", "MIT", ["glibc"], style="autotools",
    security=["CVE-2026-44842"])
pkg("python-pyyaml", "6.0.2", "https://files.pythonhosted.org/packages/source/P/PyYAML/pyyaml-6.0.2.tar.gz",
    "YAML für Python", "MIT", ["python", "libyaml"], ["python-setuptools", "python-wheel", "python-cython"],
    style="python")
pkg("python-cython", "3.1.8", "https://github.com/cython/cython/releases/download/3.1.8/cython-3.1.8.tar.gz",
    "C-Erweiterungen für Python", "Apache-2.0", ["python"], ["python-setuptools", "python-wheel"],
    style="python")
pkg("python-ply", "3.11", "https://files.pythonhosted.org/packages/source/p/ply/ply-3.11.tar.gz",
    "Lex/Yacc für Python (Intel-Vulkan-Treiber)", "BSD-3-Clause", ["python"],
    ["python-setuptools", "python-wheel"], style="python", arch="any")
pkg("python-pyparsing", "3.2.3", "https://files.pythonhosted.org/packages/source/p/pyparsing/pyparsing-3.2.3.tar.gz",
    "Parser-Bibliothek für Python (GVariant-Schema-Compiler von Flatpak)", "MIT",
    ["python"], ["python-flit-core"], style="python", arch="any")
pkg("python-docutils", "0.21.2", "https://files.pythonhosted.org/packages/source/d/docutils/docutils-0.21.2.tar.gz",
    "Dokumentationswerkzeuge (Handbuchseiten)", "BSD-2-Clause AND GPL-3.0-or-later AND Python-2.0",
    ["python"], ["python-flit-core"], style="python", arch="any")
pkg("libgpg-error", "1.55", "https://www.gnupg.org/ftp/gcrypt/libgpg-error/libgpg-error-1.55.tar.bz2",
    "Fehlercodes der GnuPG-Bibliotheken", "LGPL-2.1-or-later", ["glibc"], style="autotools",
    provides=["so:libgpg-error.so.0"])
pkg("libgcrypt", "1.11.2", "https://www.gnupg.org/ftp/gcrypt/libgcrypt/libgcrypt-1.11.2.tar.bz2",
    "Kryptographie-Bibliothek (GnuPG)", "LGPL-2.1-or-later", ["libgpg-error"], style="autotools",
    provides=["so:libgcrypt.so.20"])
pkg("lmdb", "0.9.33", {"url": "https://git.openldap.org/openldap/openldap/-/archive/LMDB_0.9.33.tar.bz2",
                       "filename": "openldap-LMDB_0.9.33.tar.bz2"},
    "Lightning Memory-Mapped Database", "OLDAP-2.8", ["glibc"],
    build='cd "$S/libraries/liblmdb"\nmake CC=gcc XCFLAGS="$CFLAGS" LDFLAGS="$LDFLAGS"\nsed -i "s| liblmdb.a||" Makefile',
    package='cd "$S/libraries/liblmdb"\nmake prefix=/usr DESTDIR="$DESTDIR" install')
pkg("libqrencode", "4.1.1", {"url": "https://github.com/fukuchi/libqrencode/archive/v4.1.1/libqrencode-4.1.1.tar.gz"},
    "QR-Code-Bibliothek", "LGPL-2.1-or-later", ["glibc", "libpng"], ["autoconf", "automake", "libtool"],
    style="autotools", pre="sh autogen.sh")
pkg("libical", "3.0.20", "https://github.com/libical/libical/releases/download/v3.0.20/libical-3.0.20.tar.gz",
    "iCalendar-Bibliothek", "LGPL-2.1-only OR MPL-2.0", ["glibc", "icu", "glib2", "libxml2"], ["cmake"],
    style="cmake", flags="-DSHARED_ONLY=yes -DICAL_BUILD_DOCS=false -DGOBJECT_INTROSPECTION=false "
                         "-DICAL_GLIB_VAPI=false -DLIBICAL_BUILD_TESTING=false", mf="-j1")
pkg("boost", "1.89.0", "https://github.com/boostorg/boost/releases/download/boost-1.89.0/boost-1.89.0-b2-nodocs.tar.xz",
    "C++-Bibliotheken (Boost)", "BSL-1.0", ["glibc", "gcc", "bzip2", "zlib", "xz", "zstd", "icu"], ["which", "python"],
    build='cd "$S"\n./bootstrap.sh --prefix=/usr --with-python=python3\n'
          './b2 stage -j"$NPROC" threading=multi link=shared variant=release debug-symbols=off',
    package='cd "$S"\n./b2 install --prefix="$DESTDIR/usr" threading=multi link=shared variant=release debug-symbols=off')
pkg("duktape", "2.7.0", "https://duktape.org/duktape-2.7.0.tar.xz", "Eingebettete JavaScript-Engine (polkit)",
    "MIT", ["glibc"],
    build='cd "$S"\nsed -i "s/-Os/-O2/" Makefile.sharedlibrary\nmake -f Makefile.sharedlibrary INSTALL_PREFIX=/usr',
    # Das Makefile wertet DESTDIR selbst aus (aus der Umgebung); INSTALL_PREFIX bleibt /usr
    package='cd "$S"\nmake -f Makefile.sharedlibrary INSTALL_PREFIX=/usr DESTDIR="$DESTDIR" install\n'
            'test -f "$DESTDIR/usr/include/duktape.h"', rel=2)
pkg("libunistring", "1.3", "https://ftp.gnu.org/gnu/libunistring/libunistring-1.3.tar.xz",
    "Unicode-Zeichenketten (GNU)", "LGPL-3.0-or-later OR GPL-2.0-or-later", ["glibc"], style="autotools")
pkg("libtasn1", "4.20.0", "https://ftp.gnu.org/gnu/libtasn1/libtasn1-4.20.0.tar.gz", "ASN.1-Bibliothek",
    "LGPL-2.1-or-later", ["glibc"], style="autotools")
pkg("nettle", "3.10.2", "https://ftp.gnu.org/gnu/nettle/nettle-3.10.2.tar.gz", "Kryptographie-Bibliothek (Nettle)",
    "LGPL-3.0-or-later OR GPL-2.0-or-later", ["glibc", "gmp"], style="autotools")
pkg("gnutls", "3.8.10", "https://www.gnupg.org/ftp/gcrypt/gnutls/v3.8/gnutls-3.8.10.tar.xz", "TLS-Bibliothek (GnuTLS)",
    "LGPL-2.1-or-later", ["nettle", "libtasn1", "libunistring", "gmp", "zlib", "zstd", "brotli"],
    # Systemprioritätsdatei = Back-end der Krypto-Richtlinie (update-crypto-policies, Paket crypto-policies)
    style="autotools", flags="--with-system-priority-file=/etc/crypto-policies/back-ends/gnutls.config "
                             "--with-default-trust-store-file=/etc/ssl/certs/ca-certificates.crt "
                             "--with-included-unistring=no --without-p11-kit --disable-guile --disable-doc", rel=2)
pkg("brotli", "1.1.1", {"url": "https://github.com/google/brotli/archive/v1.1.1/brotli-1.1.1.tar.gz"},
    "Brotli-Kompression", "MIT", ["glibc"], ["cmake"], style="cmake",
    security=["CVE-2026-111497"])
pkg("libnl", "3.11.0", "https://github.com/thom311/libnl/releases/download/libnl3_11_0/libnl-3.11.0.tar.gz",
    "Netlink-Bibliotheken", "LGPL-2.1-only", ["glibc"], style="autotools")
pkg("libpcap", "1.10.5", "https://www.tcpdump.org/release/libpcap-1.10.5.tar.gz", "Paketmitschnitt-Bibliothek",
    "BSD-3-Clause", ["glibc", "libnl", "dbus"], style="autotools",
    post='rm -f "$DESTDIR/usr/lib/libpcap.a"')
pkg("lm-sensors", "3.6.2", {"url": "https://github.com/hramrach/lm-sensors/archive/V3-6-2/lm-sensors-3-6-2.tar.gz"},
    "Hardware-Sensoren", "GPL-2.0-or-later AND LGPL-2.1-or-later", ["glibc", "perl"], ["which", "bison", "flex"],
    build='cd "$S"\nmake PREFIX=/usr BUILD_STATIC_LIB=0 MANDIR=/usr/share/man SBINDIR=/usr/bin CFLAGS="$CFLAGS" LDFLAGS="$LDFLAGS"',
    package='cd "$S"\nmake PREFIX=/usr BUILD_STATIC_LIB=0 MANDIR=/usr/share/man SBINDIR=/usr/bin DESTDIR="$DESTDIR" install')
pkg("fuse3", "3.17.4", "https://github.com/libfuse/libfuse/releases/download/fuse-3.17.4/fuse-3.17.4.tar.gz",
    "Dateisysteme im Benutzerraum (FUSE 3)", "GPL-2.0-only AND LGPL-2.1-only", ["glibc"], ["meson"],
    style="meson", pre="sed -i '/^udev/,$ s/^/#/' util/meson.build", flags="-Dexamples=false",
    post='chmod u+s "$DESTDIR/usr/bin/fusermount3"', options={"hardening_reason": "fusermount3 ist setuid (wie bei Fedora)"})
pkg("libseccomp", "2.6.0", "https://github.com/seccomp/libseccomp/releases/download/v2.6.0/libseccomp-2.6.0.tar.gz",
    "Seccomp-Filterbibliothek", "LGPL-2.1-only", ["glibc"], ["gperf"], style="autotools")
# 0.13.0 statt 0.13.1: nur dieser Tag trägt die Signatur des festgeschriebenen Schlüssels (source-keys.toml)
pkg("bubblewrap", "0.13.0", {"url": "https://github.com/containers/bubblewrap/archive/v0.13.0/bubblewrap-0.13.0.tar.gz"},
    "Sandbox-Werkzeug (Portale, Flatpak)", "LGPL-2.1-or-later", ["glibc", "libcap", "libselinux"], ["meson"],
    style="meson", flags="-Dman=disabled -Dselinux=enabled", security=["CVE-2026-41163", "CVE-2026-87766"])
pkg("hwdata", "0.414", {"url": "https://github.com/vcrhonek/hwdata/archive/v0.414/hwdata-0.414.tar.gz"},
    "Hardware-Kennungen (PCI, USB, Monitore)", "GPL-2.0-or-later", arch="any",
    build='cd "$S"\n./configure --prefix=/usr --disable-blacklist',
    package='cd "$S"\nmake DESTDIR="$DESTDIR" install')
pkg("iso-codes", "4.18.0", {"url": "https://deb.debian.org/debian/pool/main/i/iso-codes/iso-codes_4.18.0.orig.tar.xz"},
    "ISO-Länder-, Sprach- und Währungscodes", "LGPL-2.1-or-later", ["python"], ["meson", "gettext"], arch="any",
    # Der Debian-Tarball bringt je nach Version Meson oder Autotools mit
    build='cd "$S"\nif [ -f meson.build ]; then meson setup _build --prefix=/usr && ninja -C _build\n'
          'else ./configure --prefix=/usr && make; fi',
    package='cd "$S"\nif [ -f meson.build ]; then DESTDIR="$DESTDIR" ninja -C _build install\n'
            'else make DESTDIR="$DESTDIR" install; fi')
pkg("libsigsegv", "2.15", "https://ftp.gnu.org/gnu/libsigsegv/libsigsegv-2.15.tar.gz", "Seitenfehler-Behandlung",
    "GPL-2.0-or-later", ["glibc"], style="autotools", flags="--enable-shared")
pkg("libqalculate", "5.7.0", "https://github.com/Qalculate/libqalculate/releases/download/v5.7.0/libqalculate-5.7.0.tar.gz",
    "Rechenbibliothek (KRunner-Rechner)", "GPL-2.0-or-later", ["curl", "icu", "libxml2", "mpfr", "gmp", "readline"],
    ["intltool", "perl-xml-parser"], style="autotools")

# ---------------------------------------------------------------------------------------------------
# Bilder, Schriften, Text
# ---------------------------------------------------------------------------------------------------
pkg("libpng", "1.6.59", ["https://downloads.sourceforge.net/libpng/libpng-1.6.59.tar.xz",
                         nox("https://downloads.sourceforge.net/sourceforge/libpng-apng/libpng-1.6.59-apng.patch.gz")],
    "PNG-Bibliothek (mit APNG)", "libpng-2.0", ["zlib"], style="autotools",
    pre="gzip -cd ../libpng-1.6.59-apng.patch.gz | patch -p1", provides=["so:libpng16.so.16"])
pkg("opencv", "4.12.0", {"url": "https://github.com/opencv/opencv/archive/4.12.0/opencv-4.12.0.tar.gz",
                          "filename": "opencv-4.12.0.tar.gz"},
    "Bildverarbeitung (OpenCV, nur core und imgproc)", "Apache-2.0", ["zlib", "gcc"], ["cmake"], style="cmake",
    # keine Downloads beim Konfigurieren (IPP, ADE …), keine Codecs, Oberflächen oder Bindungen
    flags="-DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_LIBDIR=lib -DBUILD_LIST=core,imgproc -DBUILD_TESTS=OFF "
          "-DBUILD_PERF_TESTS=OFF -DBUILD_EXAMPLES=OFF -DBUILD_DOCS=OFF -DBUILD_opencv_apps=OFF -DBUILD_JAVA=OFF "
          "-DBUILD_opencv_python3=OFF -DBUILD_ZLIB=OFF -DWITH_IPP=OFF -DWITH_ITT=OFF -DWITH_OPENCL=OFF -DWITH_CUDA=OFF "
          "-DWITH_GTK=OFF -DWITH_QT=OFF -DWITH_FFMPEG=OFF -DWITH_GSTREAMER=OFF -DWITH_V4L=OFF -DWITH_1394=OFF "
          "-DWITH_PROTOBUF=OFF -DWITH_ADE=OFF -DWITH_EIGEN=OFF -DWITH_LAPACK=OFF -DWITH_OPENEXR=OFF -DWITH_JPEG=OFF "
          "-DWITH_PNG=OFF -DWITH_TIFF=OFF -DWITH_WEBP=OFF -DWITH_OPENJPEG=OFF -DWITH_JASPER=OFF -DWITH_AVIF=OFF "
          "-DWITH_VA=OFF -DWITH_VA_INTEL=OFF -DWITH_OPENVX=OFF -DWITH_FLATBUFFERS=OFF -DWITH_TBB=OFF "
          "-DOPENCV_GENERATE_PKGCONFIG=ON -DENABLE_PRECOMPILED_HEADERS=OFF -DOPENCV_ENABLE_NONFREE=OFF",
    post='test -f "$DESTDIR/usr/lib/libopencv_imgproc.so"')
# Poppler: PDF-Darstellung (Okular), Qt-6- und C++-Anbindung; ohne GLib/Cairo, ohne Signaturprüfung (NSS/GPGME)
pkg("poppler-data", "0.4.12", "https://poppler.freedesktop.org/poppler-data-0.4.12.tar.gz",
    "Zeichensatz-Tabellen für Poppler (CJK, kyrillisch)", "BSD-3-Clause AND GPL-2.0-only", [], arch="any",
    build=":", package='cd "$S"\nmake prefix=/usr DESTDIR="$DESTDIR" install')
pkg("poppler", "25.08.0", "https://poppler.freedesktop.org/poppler-25.08.0.tar.xz", "PDF-Bibliothek (Poppler)",
    "GPL-2.0-or-later", ["fontconfig", "freetype", "libjpeg-turbo", "libpng", "libtiff", "openjpeg", "lcms2", "curl",
                         "zlib", "qt6-base", "poppler-data", "cairo"], ["cmake", "ninja", "pkgconf"], style="cmake",
    flags="-DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_LIBDIR=lib -DENABLE_QT5=OFF -DENABLE_QT6=ON -DENABLE_GLIB=OFF "
          "-DENABLE_GOBJECT_INTROSPECTION=OFF -DENABLE_BOOST=OFF -DENABLE_NSS3=OFF -DENABLE_GPGME=OFF "
          "-DENABLE_LIBCURL=ON -DENABLE_LCMS=ON -DENABLE_LIBOPENJPEG=openjpeg2 -DENABLE_DCTDECODER=libjpeg "
          "-DENABLE_UNSTABLE_API_ABI_HEADERS=ON -DBUILD_GTK_TESTS=OFF -DBUILD_QT5_TESTS=OFF -DBUILD_QT6_TESTS=OFF "
          "-DBUILD_CPP_TESTS=OFF -DBUILD_MANUAL_TESTS=OFF -DENABLE_UTILS=ON", rel=2)  # cairo: pdftocairo
pkg("libjpeg-turbo", "3.0.1", "https://downloads.sourceforge.net/libjpeg-turbo/libjpeg-turbo-3.0.1.tar.gz",
    "JPEG-Bibliothek", "IJG AND BSD-3-Clause AND Zlib", ["glibc"], ["cmake", "nasm"], style="cmake",
    flags="-DENABLE_STATIC=FALSE -DCMAKE_INSTALL_DEFAULT_LIBDIR=lib -DCMAKE_INSTALL_LIBDIR=/usr/lib -DCMAKE_SKIP_INSTALL_RPATH=ON",
    # libjpeg-turbo legt relative LIBDIR unter das Quellverzeichnis (src/lib) – deshalb absolut
    post='ls "$DESTDIR"/usr/lib*/pkgconfig/libjpeg.pc "$DESTDIR/usr/include/jpeglib.h"', rel=2,
    provides=["libjpeg", "so:libjpeg.so.62", "so:libturbojpeg.so.0"])  # ohne WITH_JPEG8 heißt sie .so.62
pkg("libtiff", "4.7.0", "https://download.osgeo.org/libtiff/tiff-4.7.0.tar.gz", "TIFF-Bibliothek", "libtiff",
    ["zlib", "xz", "zstd", "libjpeg-turbo", "libwebp"], ["cmake"], style="cmake",
    flags="-Dtiff-docs=OFF -Dtiff-tests=OFF -Dtiff-contrib=OFF", provides=["so:libtiff.so.6"])
pkg("libwebp", "1.6.0", "https://storage.googleapis.com/downloads.webmproject.org/releases/webp/libwebp-1.6.0.tar.gz",
    "WebP-Bibliothek", "BSD-3-Clause", ["libpng", "libjpeg-turbo"], style="autotools",
    flags="--enable-libwebpmux --enable-libwebpdemux --enable-libwebpdecoder --enable-libwebpextras --enable-swap-16bit-csp")
pkg("giflib", "5.2.2", ["https://sourceforge.net/projects/giflib/files/giflib-5.2.2.tar.gz",
                        nox(BLFS_PATCH + "giflib-5.2.2-upstream_fixes-1.patch"),
                        nox(BLFS_PATCH + "giflib-5.2.2-security_fixes-1.patch")],
    "GIF-Bibliothek", "MIT", ["glibc"],
    pre="patch -Np1 -i ../giflib-5.2.2-upstream_fixes-1.patch\npatch -Np1 -i ../giflib-5.2.2-security_fixes-1.patch\n"
        "cp pic/gifgrid.gif doc/giflib-logo.gif",
    build='cd "$S"\nmake CFLAGS="$CFLAGS -std=gnu99 -fPIC" LDFLAGS="$LDFLAGS" libgif.so gifbuild gifclrmp giffix giftext giftool',
    package='cd "$S"\nmake PREFIX=/usr DESTDIR="$DESTDIR" install-bin install-include install-lib\nrm -f "$DESTDIR/usr/lib/libgif.a"')
pkg("lcms2", "2.17", "https://github.com/mm2/Little-CMS/releases/download/lcms2.17/lcms2-2.17.tar.gz",
    "Farbmanagement (Little CMS)", "MIT", ["libjpeg-turbo", "libtiff"], style="autotools")
pkg("openjpeg", "2.5.4", {"url": "https://github.com/uclouvain/openjpeg/archive/v2.5.4/openjpeg-2.5.4.tar.gz"},
    "JPEG-2000-Bibliothek", "BSD-2-Clause", ["libpng", "libtiff", "lcms2"], ["cmake"], style="cmake",
    flags="-DBUILD_STATIC_LIBS=OFF")
pkg("graphite2", "1.3.15", "https://github.com/silnrsi/graphite/releases/download/1.3.15/graphite2-1.3.15.tgz",
    "Schriftsatz für komplexe Schriften", "LGPL-2.1-or-later OR MPL-2.0 OR GPL-2.0-or-later", ["gcc"], ["cmake"],
    style="cmake",
    pre="sed -i '/cmptest/d' tests/CMakeLists.txt\nsed -i '/cmake_policy(SET CMP0012 NEW)/d' CMakeLists.txt\n"
        "sed -i 's/PythonInterp/Python3/' CMakeLists.txt\n"
        "find . -name CMakeLists.txt | xargs sed -i 's/VERSION 2.8.0 FATAL_ERROR/VERSION 4.0.0/'\n"
        "sed -i '/Font.h/i #include <cstdint>' tests/featuremap/featuremaptest.cpp")
pkg("glib2", "2.84.4", ["https://download.gnome.org/sources/glib/2.84/glib-2.84.4.tar.xz",
                        nox(BLFS_PATCH + "glib-skip_warnings-1.patch")],
    "GLib-Kernbibliothek", "LGPL-2.1-or-later", ["glibc", "libffi", "pcre2", "zlib", "util-linux", "libselinux", "libelf"],
    ["meson", "python-packaging", "python-docutils", "libxslt"], style="meson",
    pre="patch -Np1 -i ../glib-skip_warnings-1.patch",
    flags="-Dintrospection=disabled -Dglib_debug=disabled -Dman-pages=disabled -Dsysprof=disabled -Dselinux=enabled -Dtests=false",
    provides=["glib", "so:libglib-2.0.so.0", "so:libgio-2.0.so.0", "so:libgobject-2.0.so.0"], rel=2)
pkg("shared-mime-info", "2.4", {"url": "https://gitlab.freedesktop.org/xdg/shared-mime-info/-/archive/2.4/shared-mime-info-2.4.tar.gz"},
    "MIME-Datenbank", "GPL-2.0-or-later", ["glib2", "libxml2"], ["meson", "gettext"], style="meson",
    flags="-Dupdate-mimedb=false -Dbuild-tests=false -Dbuild-translations=true")
pkg("desktop-file-utils", "0.28", "https://www.freedesktop.org/software/desktop-file-utils/releases/desktop-file-utils-0.28.tar.xz",
    "Werkzeuge für .desktop-Dateien", "GPL-2.0-or-later", ["glib2"], ["meson"], style="meson")
# FreeType (Basis) bleibt ohne HarfBuzz, sonst entstünde ein Abhängigkeitszyklus
pkg("harfbuzz", "11.4.5", "https://github.com/harfbuzz/harfbuzz/releases/download/11.4.5/harfbuzz-11.4.5.tar.xz",
    "Text-Shaping", "MIT", ["glib2", "graphite2", "icu", "freetype"], ["meson"], style="meson",
    flags="-Dgraphite2=enabled -Dicu=enabled -Dfreetype=enabled -Dglib=enabled -Dgobject=enabled "
          "-Dintrospection=disabled -Dtests=disabled -Ddocs=disabled -Dcairo=disabled",
    # HarfBuzz baut C++ ohne Ausnahmen und linkt ohne libstdc++: -fexceptions und die libstdc++-Assertions
    # der Standardschalter erzeugten unaufgelöste Symbole (__gxx_personality_v0)
    options={"cflags": "-O2 -pipe -march=x86-64 -mtune=generic -fno-plt -fstack-protector-strong "
                       "-fstack-clash-protection -fcf-protection -D_FORTIFY_SOURCE=3"},
    provides=["so:libharfbuzz.so.0"])
pkg("fontconfig", "2.17.1", "https://gitlab.freedesktop.org/api/v4/projects/890/packages/generic/fontconfig/2.17.1/fontconfig-2.17.1.tar.xz",
    "Schriftkonfiguration", "HPND AND MIT", ["freetype", "expat", "util-linux"], ["gperf", "python"],
    style="autotools", flags="--disable-docs", backup=["etc/fonts/fonts.conf"], provides=["so:libfontconfig.so.1"])
pkg("fribidi", "1.0.18", "https://github.com/fribidi/fribidi/releases/download/v1.0.18/fribidi-1.0.18.tar.xz",
    "Bidirektionaler Text", "LGPL-2.1-or-later", ["glibc"], ["meson"], style="meson", flags="-Ddocs=false -Dtests=false")
pkg("pixman", "0.46.4", "https://www.cairographics.org/releases/pixman-0.46.4.tar.gz", "Pixel-Manipulation",
    "MIT", ["glibc"], ["meson"], style="meson", flags="-Dtests=disabled -Ddemos=disabled")
pkg("cairo", "1.18.4", "https://www.cairographics.org/releases/cairo-1.18.4.tar.xz", "2D-Grafikbibliothek",
    "LGPL-2.1-only OR MPL-1.1", ["libpng", "pixman", "fontconfig", "freetype", "glib2", "libx11", "libxext",
                                  "libxrender", "libxcb", "lzo", "zlib"], ["meson"], style="meson",
    flags="-Dtests=disabled -Dxlib-xcb=enabled", provides=["so:libcairo.so.2"])
pkg("pango", "1.56.4", "https://download.gnome.org/sources/pango/1.56/pango-1.56.4.tar.xz", "Textlayout",
    "LGPL-2.1-or-later", ["fontconfig", "freetype", "harfbuzz", "fribidi", "glib2", "cairo", "libxft"], ["meson"],
    style="meson", flags="-Dintrospection=disabled -Dbuild-testsuite=false -Dbuild-examples=false")
pkg("libsecret", "0.21.7", "https://download.gnome.org/sources/libsecret/0.21/libsecret-0.21.7.tar.xz",
    "Secret-Service-Bibliothek (KWallet)", "LGPL-2.1-or-later", ["glib2", "libgcrypt"], ["meson"], style="meson",
    flags="-Dgtk_doc=false -Dmanpage=false -Dvapi=false -Dintrospection=false -Dcrypto=libgcrypt "
          "-Dbash_completion=disabled")
pkg("gdk-pixbuf", "2.42.12", "https://download.gnome.org/sources/gdk-pixbuf/2.42/gdk-pixbuf-2.42.12.tar.xz",
    "Bildlade-Bibliothek (GdkPixbuf)", "LGPL-2.1-or-later", ["glib2", "libpng", "libjpeg-turbo", "libtiff", "shared-mime-info"],
    ["meson", "python-docutils"], style="meson",
    flags="-Dothers=enabled -Dintrospection=disabled -Dman=false -Dtests=false -Dinstalled_tests=false",
    scripts={"post_install": "gdk-pixbuf-query-loaders --update-cache", "post_upgrade": "gdk-pixbuf-query-loaders --update-cache"})
pkg("json-glib", "1.10.6", "https://download.gnome.org/sources/json-glib/1.10/json-glib-1.10.6.tar.xz",
    "JSON für GLib", "LGPL-2.1-or-later", ["glib2"], ["meson"], style="meson",
    flags="-Dintrospection=disabled -Dtests=false -Ddocumentation=disabled -Dman=false")
pkg("libgudev", "238", "https://download.gnome.org/sources/libgudev/238/libgudev-238.tar.xz", "GObject-Anbindung für udev",
    "LGPL-2.1-or-later", ["glib2", "systemd"], ["meson"], style="meson",
    flags="-Dintrospection=disabled -Dvapi=disabled -Dtests=disabled")
pkg("exiv2", "0.28.9", {"url": "https://github.com/Exiv2/exiv2/archive/v0.28.9/exiv2-0.28.9.tar.gz"},
    "Bild-Metadaten (Exif, IPTC, XMP)", "GPL-2.0-or-later", ["expat", "zlib", "brotli", "curl", "inih"], ["cmake"],
    style="cmake", flags="-DEXIV2_ENABLE_VIDEO=yes -DEXIV2_ENABLE_WEBREADY=yes -DEXIV2_ENABLE_CURL=yes "
                         "-DEXIV2_BUILD_SAMPLES=no -DEXIV2_BUILD_UNIT_TESTS=no -DCMAKE_SKIP_INSTALL_RPATH=ON",
    security=["CVE-2026-25884", "CVE-2026-27596", "CVE-2026-27631", "CVE-2026-49275", "CVE-2026-68546",
              "CVE-2026-68547"])
pkg("inih", "61", {"url": "https://github.com/benhoyt/inih/archive/r61/inih-r61.tar.gz"}, "INI-Parser", "BSD-3-Clause",
    ["glibc"], ["meson"], style="meson")
pkg("utfcpp", "4.0.9", {"url": "https://github.com/nemtrif/utfcpp/archive/v4.0.9/utfcpp-4.0.9.tar.gz"},
    "UTF-8 für C++ (Header)", "BSL-1.0", [], ["cmake"], style="cmake", arch="any")
pkg("taglib", "2.1.1", "https://taglib.org/releases/taglib-2.1.1.tar.gz", "Audio-Metadaten", "LGPL-2.1-only OR MPL-1.1",
    ["zlib", "gcc"], ["cmake", "utfcpp"], style="cmake", flags="-DBUILD_SHARED_LIBS=ON")
pkg("zxing-cpp", "2.3.0", {"url": "https://github.com/zxing-cpp/zxing-cpp/archive/v2.3.0/zxing-cpp-2.3.0.tar.gz"},
    "Strichcode-Bibliothek", "Apache-2.0", ["gcc"], ["cmake"], style="cmake",
    flags="-DZXING_EXAMPLES=OFF -DZXING_BLACKBOX_TESTS=OFF -DZXING_UNIT_TESTS=OFF")
pkg("libraw", "0.21.4", "https://www.libraw.org/data/LibRaw-0.21.4.tar.gz", "RAW-Fotos (Kameras)",
    "LGPL-2.1-only OR CDDL-1.0", ["libjpeg-turbo", "lcms2", "zlib"], style="autotools",
    flags="--enable-jpeg --enable-jasper=no --enable-lcms --disable-examples")

# ---------------------------------------------------------------------------------------------------
# X11-Protokolle und -Bibliotheken (für Xwayland und X11-Programme)
# ---------------------------------------------------------------------------------------------------
XORG = "https://www.x.org/pub/individual/"
pkg("util-macros", "1.20.2", XORG + "util/util-macros-1.20.2.tar.xz", "Xorg-Autotools-Makros", "MIT", [],
    style="autotools", arch="any")
pkg("xorgproto", "2024.1", XORG + "proto/xorgproto-2024.1.tar.xz", "X11-Protokoll-Header", "MIT", [],
    ["meson", "util-macros"], style="meson", arch="any")
pkg("xcb-proto", "1.17.0", XORG + "proto/xcb-proto-1.17.0.tar.xz", "XCB-Protokollbeschreibungen", "MIT",
    ["python"], style="autotools", arch="any", flags="PYTHON=python3")
pkg("libxau", "1.0.12", XORG + "lib/libXau-1.0.12.tar.xz", "X11-Autorisierung", "MIT", ["xorgproto"], style="autotools")
pkg("libxdmcp", "1.1.5", XORG + "lib/libXdmcp-1.1.5.tar.xz", "X Display Manager Control Protocol", "MIT",
    ["xorgproto"], style="autotools")
pkg("libxcb", "1.17.0", XORG + "lib/libxcb-1.17.0.tar.xz", "X-Protokoll-C-Bibliothek (XCB)", "MIT",
    ["libxau", "libxdmcp"], ["xcb-proto", "python"], style="autotools", flags="--without-doxygen",
    options={"env": ["LC_ALL=C.UTF-8"]}, provides=["so:libxcb.so.1"])

# (Name, Version, Abhängigkeiten, Zusatzschalter) – Reihenfolge und Schalter nach BLFS »Xorg Libraries«
X7LIB = [
    ("xtrans", "1.6.0", [], ""),
    ("libX11", "1.8.12", ["libxcb", "xtrans"], ""),
    ("libXext", "1.3.6", ["libx11"], ""),
    ("libICE", "1.1.2", ["xtrans"], ""),
    ("libSM", "1.2.6", ["libice", "util-linux"], ""),
    ("libXScrnSaver", "1.2.4", ["libxext"], ""),
    ("libXt", "1.3.1", ["libsm", "libx11"], "--with-appdefaultdir=/etc/X11/app-defaults"),
    ("libXmu", "1.2.1", ["libxt", "libxext"], ""),
    ("libXpm", "3.5.17", ["libxt", "libxext"], "--disable-open-zfile"),
    ("libXaw", "1.0.16", ["libxmu", "libxpm"], ""),
    ("libXfixes", "6.0.1", ["libx11"], ""),
    ("libXcomposite", "0.4.6", ["libxfixes"], ""),
    ("libXrender", "0.9.12", ["libx11"], ""),
    ("libXcursor", "1.2.3", ["libxrender", "libxfixes"], ""),
    ("libXdamage", "1.1.6", ["libxfixes"], ""),
    ("libfontenc", "1.1.8", ["zlib", "xorgproto"], ""),
    ("libXfont2", "2.0.7", ["freetype", "libfontenc", "xtrans"], "--disable-devel-docs"),
    ("libXft", "2.3.9", ["libxrender", "fontconfig"], ""),
    ("libXi", "1.8.2", ["libxext", "libxfixes"], ""),
    ("libXinerama", "1.1.5", ["libxext"], ""),
    ("libXrandr", "1.5.4", ["libxext", "libxrender"], ""),
    ("libXres", "1.2.2", ["libxext"], ""),
    ("libXtst", "1.2.5", ["libxi"], ""),
    ("libXv", "1.0.13", ["libxext"], ""),
    ("libXxf86vm", "1.1.6", ["libxext"], ""),
    ("libxkbfile", "1.1.3", ["libx11"], ""),
    ("libxshmfence", "1.3.3", ["xorgproto"], ""),
    ("libXpresent", "1.0.1", ["libxfixes", "libxrandr"], ""),
]
for n, v, d, f in X7LIB:
    pkg(n.lower(), v, XORG + f"lib/{n}-{v}.tar.xz", f"X11-Bibliothek {n}", "MIT", d + ["xorgproto"],
        ["util-macros", "pkgconf"], style="autotools", flags=f, arch="any" if n == "xtrans" else None)
pkg("libpciaccess", "0.18.1", XORG + "lib/libpciaccess-0.18.1.tar.xz", "PCI-Zugriff", "MIT", ["zlib", "hwdata"],
    ["meson"], style="meson")
for n, v in [("xcb-util", "0.4.1"), ("xcb-util-image", "0.4.1"), ("xcb-util-keysyms", "0.4.1"),
             ("xcb-util-renderutil", "0.3.10"), ("xcb-util-wm", "0.4.2"), ("xcb-util-cursor", "0.1.5")]:
    d = ["libxcb"] + (["xcb-util"] if n != "xcb-util" else []) + (
        ["xcb-util-image", "xcb-util-renderutil"] if n == "xcb-util-cursor" else [])
    pkg(n, v, f"https://xcb.freedesktop.org/dist/{n}-{v}.tar.xz", f"XCB-Hilfsbibliothek {n}", "MIT", d,
        ["util-macros", "m4"], style="autotools")
pkg("libxcvt", "0.1.3", XORG + "lib/libxcvt-0.1.3.tar.xz", "VESA-CVT-Modi", "MIT", ["glibc"], ["meson"], style="meson")
pkg("xkeyboard-config", "2.45", XORG + "data/xkeyboard-config/xkeyboard-config-2.45.tar.xz", "Tastaturbelegungen (XKB)",
    "MIT", [], ["meson", "libxslt", "python", "gettext"], style="meson", arch="any")
pkg("xbitmaps", "1.1.3", XORG + "data/xbitmaps-1.1.3.tar.xz", "X11-Bitmaps", "MIT", [], ["util-macros"],
    style="autotools", arch="any")
pkg("font-util", "1.4.1", XORG + "font/font-util-1.4.1.tar.xz", "X11-Schrift-Werkzeuge", "MIT", [],
    ["util-macros"], style="autotools")
pkg("encodings", "1.1.0", XORG + "font/encodings-1.1.0.tar.xz", "X11-Zeichenkodierungen", "MIT", [],
    ["font-util", "mkfontscale"], style="autotools", arch="any")
for n, v, d in [("mkfontscale", "1.2.3", ["libfontenc", "freetype"]), ("xkbcomp", "1.4.7", ["libxkbfile", "libx11"]),
                ("xauth", "1.1.4", ["libxau", "libxext", "libxmu"]), ("xrdb", "1.2.2", ["libxmu"]),
                ("xprop", "1.2.8", ["libx11"]), ("xset", "1.2.5", ["libxmu"]), ("setxkbmap", "1.3.4", ["libxkbfile"]),
                ("xrandr", "1.5.3", ["libxrandr"]), ("xinput", "1.6.4", ["libxi", "libxrandr", "libxinerama"]),
                ("xdpyinfo", "1.4.0", ["libxext", "libxtst", "libxi"]), ("xmessage", "1.0.7", ["libxaw"])]:
    pkg(n, v, XORG + f"app/{n}-{v}.tar.xz", f"X11-Programm {n}", "MIT", d, ["util-macros"], style="autotools")

# ---------------------------------------------------------------------------------------------------
# Wayland, Grafiktreiber (Mesa mit LLVM), Eingabegeräte
# ---------------------------------------------------------------------------------------------------
pkg("wayland", "1.24.0", "https://gitlab.freedesktop.org/wayland/wayland/-/releases/1.24.0/downloads/wayland-1.24.0.tar.xz",
    "Wayland-Bibliotheken", "MIT", ["libffi", "expat", "libxml2"], ["meson"], style="meson",
    flags="-Ddocumentation=false -Dtests=false", provides=["so:libwayland-client.so.0", "so:libwayland-server.so.0"])
pkg("wayland-protocols", "1.45", "https://gitlab.freedesktop.org/wayland/wayland-protocols/-/releases/1.45/downloads/wayland-protocols-1.45.tar.xz",
    "Wayland-Protokollerweiterungen", "MIT", [], ["meson", "wayland"], style="meson", flags="-Dtests=false", arch="any")
pkg("libdrm", "2.4.125", "https://dri.freedesktop.org/libdrm/libdrm-2.4.125.tar.xz", "Direct-Rendering-Bibliothek",
    "MIT", ["libpciaccess", "systemd"], ["meson"], style="meson",
    flags="-Dudev=true -Dvalgrind=disabled -Dtests=false -Dman-pages=disabled", provides=["so:libdrm.so.2"])
pkg("libxkbcommon", "1.11.0", {"url": "https://github.com/lfs-book/libxkbcommon/archive/v1.11.0/libxkbcommon-1.11.0.tar.gz"},
    "Tastaturbelegungen (Bibliothek)", "MIT", ["xkeyboard-config", "libxcb", "wayland", "libxml2"],
    ["meson", "wayland-protocols", "bison"], style="meson", flags="-Denable-docs=false",
    provides=["so:libxkbcommon.so.0"])
pkg("llvm", LLVM, [f"https://github.com/llvm/llvm-project/releases/download/llvmorg-{LLVM}/llvm-{LLVM}.src.tar.xz",
                  f"https://github.com/llvm/llvm-project/releases/download/llvmorg-{LLVM}/cmake-{LLVM}.src.tar.xz",
                  f"https://github.com/llvm/llvm-project/releases/download/llvmorg-{LLVM}/third-party-{LLVM}.src.tar.xz",
                  f"https://github.com/llvm/llvm-project/releases/download/llvmorg-{LLVM}/clang-{LLVM}.src.tar.xz"],
    "LLVM-Compiler-Infrastruktur und Clang", "Apache-2.0 WITH LLVM-exception",
    ["glibc", "gcc", "libffi", "zlib", "zstd", "libxml2", "ncurses"], ["cmake", "ninja", "python"],
    dir=f"llvm-{LLVM}.src", style="cmake",
    pre=f'''mv ../cmake-{LLVM}.src ../cmake
mv ../third-party-{LLVM}.src ../third-party
mv ../clang-{LLVM}.src tools/clang
grep -rl '#!.*python' | xargs sed -i '1s/python$/python3/'
sed 's/utility/tool/' -i utils/FileCheck/CMakeLists.txt''', options={"env": ["CC=gcc", "CXX=g++"]},
    flags="-DCMAKE_SKIP_INSTALL_RPATH=ON -DLLVM_ENABLE_FFI=ON -DLLVM_BUILD_LLVM_DYLIB=ON -DLLVM_LINK_LLVM_DYLIB=ON "
          "-DLLVM_ENABLE_RTTI=ON -DLLVM_TARGETS_TO_BUILD='host;AMDGPU' -DLLVM_BINUTILS_INCDIR=/usr/include "
          "-DLLVM_INCLUDE_BENCHMARKS=OFF -DLLVM_INCLUDE_TESTS=OFF -DLLVM_INCLUDE_EXAMPLES=OFF "
          "-DLLVM_ENABLE_ZSTD=ON -DLLVM_PARALLEL_LINK_JOBS=2 -DCLANG_DEFAULT_PIE_ON_LINUX=ON "
          "-DCLANG_CONFIG_FILE_SYSTEM_DIR=/etc/clang -DLLVM_INSTALL_UTILS=ON -Wno-dev",
    provides=[f"so:libLLVM.so.{LLVM.split('.')[0]}.1", "clang"])
pkg("spirv-headers", f"{KHRONOS}.0",
    {"url": f"https://github.com/KhronosGroup/SPIRV-Headers/archive/vulkan-sdk-{KHRONOS}.0/SPIRV-Headers-vulkan-sdk-{KHRONOS}.0.tar.gz"},
    "SPIR-V-Header", "MIT", [], ["cmake"], style="cmake", arch="any")
pkg("spirv-tools", f"{KHRONOS}.0",
    {"url": f"https://github.com/KhronosGroup/SPIRV-Tools/archive/vulkan-sdk-{KHRONOS}.0/SPIRV-Tools-vulkan-sdk-{KHRONOS}.0.tar.gz"},
    "SPIR-V-Werkzeuge", "Apache-2.0", ["gcc"], ["cmake", "spirv-headers", "python"], style="cmake",
    flags="-DSPIRV_WERROR=OFF -DBUILD_SHARED_LIBS=ON -DSPIRV_TOOLS_BUILD_STATIC=OFF -DSPIRV-Headers_SOURCE_DIR=/usr "
          "-DSPIRV_SKIP_TESTS=ON")
pkg("spirv-llvm-translator", "20.1.20",
    {"url": "https://github.com/KhronosGroup/SPIRV-LLVM-Translator/archive/v20.1.20/SPIRV-LLVM-Translator-20.1.20.tar.gz"},
    "LLVM-IR ↔ SPIR-V", "Apache-2.0 WITH LLVM-exception", ["llvm", "spirv-tools"], ["cmake", "spirv-headers"],
    style="cmake", flags="-DBUILD_SHARED_LIBS=ON -DCMAKE_SKIP_INSTALL_RPATH=ON "
                         "-DLLVM_EXTERNAL_SPIRV_HEADERS_SOURCE_DIR=/usr -DLLVM_INCLUDE_TESTS=OFF")
pkg("libclc", LLVM, f"https://github.com/llvm/llvm-project/releases/download/llvmorg-{LLVM}/libclc-{LLVM}.src.tar.xz",
    "OpenCL-C-Bibliothek (für Intel-Treiber in Mesa)", "Apache-2.0 WITH LLVM-exception", [],
    ["llvm", "spirv-llvm-translator", "cmake", "python"], style="cmake", arch="any",
    flags="-DLIBCLC_TARGETS_TO_BUILD='spirv-mesa3d-;spirv64-mesa3d-'")
pkg("glslang", "15.4.0", {"url": "https://github.com/KhronosGroup/glslang/archive/15.4.0/glslang-15.4.0.tar.gz"},
    "GLSL/HLSL-Compiler", "BSD-3-Clause", ["spirv-tools"], ["cmake", "python"], style="cmake",
    flags="-DALLOW_EXTERNAL_SPIRV_TOOLS=ON -DBUILD_SHARED_LIBS=ON -DGLSLANG_TESTS=OFF -DENABLE_OPT=ON")
pkg("vulkan-headers", KHRONOS, {"url": f"https://github.com/KhronosGroup/Vulkan-Headers/archive/v{KHRONOS}/Vulkan-Headers-{KHRONOS}.tar.gz"},
    "Vulkan-Header", "Apache-2.0", [], ["cmake"], style="cmake", arch="any")
pkg("vulkan-loader", KHRONOS, {"url": f"https://github.com/KhronosGroup/Vulkan-Loader/archive/v{KHRONOS}/Vulkan-Loader-{KHRONOS}.tar.gz"},
    "Vulkan-Lader", "Apache-2.0", ["libx11", "libxrandr", "wayland"], ["cmake", "vulkan-headers", "python"],
    style="cmake", flags="-DCMAKE_SKIP_INSTALL_RPATH=ON", provides=["so:libvulkan.so.1"])
pkg("libva", "2.22.0", {"url": "https://github.com/intel/libva/archive/2.22.0/libva-2.22.0.tar.gz"},
    "Video-Beschleunigung (VA-API)", "MIT", ["libdrm", "libx11", "libxext", "libxfixes", "wayland"], ["meson"],
    style="meson", flags="-Dwith_glx=no -Denable_docs=false")
pkg("mesa", "25.1.8", "https://mesa.freedesktop.org/archive/mesa-25.1.8.tar.xz",
    "OpenGL-, Vulkan- und Videotreiber (Mesa)", "MIT AND BSD-3-Clause AND SGI-B-2.0",
    ["libdrm", "wayland", "libx11", "libxext", "libxfixes", "libxshmfence", "libxxf86vm", "libxrandr", "libxcb",
     "expat", "zlib", "zstd", "libelf", "llvm", "libclc", "spirv-llvm-translator", "spirv-tools", "libva",
     "lm-sensors", "vulkan-loader"],
    ["meson", "python-mako", "python-pyyaml", "python-ply", "glslang", "wayland-protocols", "bison", "flex",
     "libxrender", "xorgproto"],
    style="meson",
    flags="-Dplatforms=x11,wayland "
          "-Dgallium-drivers=radeonsi,r600,r300,nouveau,iris,crocus,i915,virgl,llvmpipe,softpipe,svga,zink "
          "-Dvulkan-drivers=amd,intel,intel_hasvk,swrast,virtio -Dvulkan-layers=device-select,overlay "
          "-Dvideo-codecs=all -Dgallium-va=enabled -Dglvnd=disabled -Dvalgrind=disabled -Dlibunwind=disabled "
          "-Dlmsensors=enabled -Dbuild-tests=false -Dosmesa=false",
    provides=["opengl", "so:libGL.so.1", "so:libEGL.so.1", "so:libgbm.so.1", "so:libGLESv2.so.2"])
pkg("libepoxy", "1.5.10", "https://download.gnome.org/sources/libepoxy/1.5/libepoxy-1.5.10.tar.xz",
    "OpenGL-Funktionszeiger", "MIT", ["mesa"], ["meson"], style="meson", flags="-Ddocs=false -Dtests=false")
pkg("mtdev", "1.1.7", "https://bitmath.org/code/mtdev/mtdev-1.1.7.tar.bz2", "Multitouch-Protokoll", "MIT",
    ["glibc"], style="autotools")
pkg("libevdev", "1.13.4", "https://www.freedesktop.org/software/libevdev/libevdev-1.13.4.tar.xz",
    "evdev-Geräte", "MIT", ["glibc"], ["meson", "python"], style="meson",
    flags="-Ddocumentation=disabled -Dtests=disabled")
pkg("libwacom", "2.16.1", "https://github.com/linuxwacom/libwacom/releases/download/libwacom-2.16.1/libwacom-2.16.1.tar.xz",
    "Grafiktablett-Beschreibungen (Wacom, Huion, XP-Pen …)", "HPND", ["libevdev", "libgudev", "glib2", "libxml2"],
    ["meson"], style="meson", flags="-Dtests=disabled")
pkg("libinput", "1.29.0", {"url": "https://gitlab.freedesktop.org/libinput/libinput/-/archive/1.29.0/libinput-1.29.0.tar.gz"},
    "Eingabegeräte (Maus, Touchpad, Tablett)", "MIT", ["libevdev", "mtdev", "systemd", "libwacom"], ["meson"],
    style="meson", flags="-Ddebug-gui=false -Dtests=false -Dlibwacom=true -Dudev-dir=/usr/lib/udev -Ddocumentation=false",
    provides=["so:libinput.so.10"])
pkg("libdisplay-info", "0.3.0", "https://gitlab.freedesktop.org/emersion/libdisplay-info/-/releases/0.3.0/downloads/libdisplay-info-0.3.0.tar.xz",
    "EDID/DisplayID-Auswertung", "MIT", ["glibc"], ["meson", "hwdata"], style="meson", rel=2)
pkg("xorg-server", "21.1.18", [XORG + "xserver/xorg-server-21.1.18.tar.xz",
                               nox(BLFS_PATCH + "xorg-server-21.1.18-tearfree_backport-1.patch")],
    "X.Org-Server (für X11-Eingabetreiber; die Sitzung läuft unter Wayland)", "MIT",
    ["libxcvt", "pixman", "libxfont2", "xkeyboard-config", "xkbcomp", "libepoxy", "mesa", "libdrm", "libxshmfence",
     "systemd", "libpciaccess", "libxau", "libxdmcp", "libxkbfile", "libxcb", "xcb-util", "xcb-util-image",
     "xcb-util-keysyms", "xcb-util-renderutil", "xcb-util-wm", "nettle"],
    ["meson", "font-util", "xorgproto", "xtrans", "xbitmaps", "libxext", "libxrender", "libx11"], style="meson",
    pre="patch -Np1 -i ../xorg-server-21.1.18-tearfree_backport-1.patch",
    flags="-Dglamor=true -Dxkb_output_dir=/var/lib/xkb -Dsecure-rpc=false -Dsystemd_logind=true -Dsuid_wrapper=false "
          "-Dxephyr=false -Dxvfb=false -Dxnest=false -Ddocs=false -Ddevel-docs=false",
    post='install -d "$DESTDIR/etc/X11/xorg.conf.d"', rel=2)
pkg("xf86-input-libinput", "1.5.0", XORG + "driver/xf86-input-libinput-1.5.0.tar.xz", "X11-Eingabetreiber (libinput)",
    "MIT", ["libinput", "xorg-server"], ["util-macros"], style="autotools")
pkg("xf86-input-evdev", "2.11.0", XORG + "driver/xf86-input-evdev-2.11.0.tar.xz", "X11-Eingabetreiber (evdev)",
    "MIT", ["libevdev", "mtdev", "xorg-server"], ["util-macros"], style="autotools")
pkg("xwayland", "24.1.8", XORG + "xserver/xwayland-24.1.8.tar.xz", "X11-Programme unter Wayland", "MIT",
    ["libxcvt", "pixman", "libxfont2", "libepoxy", "mesa", "wayland", "libdrm", "libxshmfence", "xkbcomp",
     "libxau", "libxdmcp", "libxcb", "openssl", "nettle"],
    ["meson", "wayland-protocols", "font-util", "xorgproto", "xtrans", "libxkbfile"], style="meson",
    pre="sed -i '/install_man/,$d' meson.build",
    flags="-Dxkb_output_dir=/var/lib/xkb -Dsecure-rpc=false -Dxvfb=false -Ddocs=false -Ddevel-docs=false "
          "-Dlibdecor=false",
    # protocol.txt und Xserver.1 liefert auch xorg-server
    post='rm -f "$DESTDIR/usr/lib/xorg/protocol.txt" "$DESTDIR/usr/share/man/man1/Xserver.1"', rel=3)


# ---------------------------------------------------------------------------------------------------
# Audio und Video (PipeWire, ALSA, Codecs, FFmpeg)
# ---------------------------------------------------------------------------------------------------
pkg("alsa-lib", "1.2.14", ["https://www.alsa-project.org/files/pub/lib/alsa-lib-1.2.14.tar.bz2",
                           nox("https://www.alsa-project.org/files/pub/lib/alsa-ucm-conf-1.2.14.tar.bz2")],
    "ALSA-Bibliothek", "LGPL-2.1-or-later", ["glibc"], style="autotools", dir="alsa-lib-1.2.14",
    post='install -d "$DESTDIR/usr/share/alsa"\n'
         'tar -C "$DESTDIR/usr/share/alsa" --strip-components=1 -xf ../alsa-ucm-conf-1.2.14.tar.bz2',
    provides=["so:libasound.so.2"])
pkg("alsa-utils", "1.2.14", "https://www.alsa-project.org/files/pub/utils/alsa-utils-1.2.14.tar.bz2",
    "ALSA-Werkzeuge (alsamixer, aplay …)", "GPL-2.0-or-later", ["alsa-lib", "ncurses", "libsamplerate"],
    style="autotools", flags="--disable-alsaconf --disable-bat --disable-xmlto --with-curses=ncursesw "
                             "--with-systemdsystemunitdir=/usr/lib/systemd/system")
pkg("libogg", "1.3.6", "https://downloads.xiph.org/releases/ogg/libogg-1.3.6.tar.xz", "Ogg-Container", "BSD-3-Clause",
    ["glibc"], style="autotools")
pkg("libvorbis", "1.3.7", "https://downloads.xiph.org/releases/vorbis/libvorbis-1.3.7.tar.xz", "Vorbis-Audio",
    "BSD-3-Clause", ["libogg"], style="autotools")
pkg("flac", "1.5.0", "https://github.com/xiph/flac/releases/download/1.5.0/flac-1.5.0.tar.xz", "FLAC-Audio",
    "BSD-3-Clause AND GPL-2.0-or-later", ["libogg"], style="autotools",
    flags="--disable-thorough-tests --disable-doxygen-docs")
pkg("opus", "1.5.2", "https://downloads.xiph.org/releases/opus/opus-1.5.2.tar.gz", "Opus-Audio", "BSD-3-Clause",
    ["glibc"], style="autotools", flags="--disable-doc")
pkg("lame", "3.100", "https://downloads.sourceforge.net/lame/lame-3.100.tar.gz", "MP3-Encoder", "LGPL-2.0-or-later",
    ["ncurses"], ["nasm"], style="autotools",
    pre="sed -i -e 's/^\\(\\s*hardcode_libdir_flag_spec\\s*=\\).*/\\1/' configure",
    flags="--enable-mp3rtp --enable-nasm")
pkg("mpg123", "1.33.2", "https://downloads.sourceforge.net/mpg123/mpg123-1.33.2.tar.bz2", "MP3-Decoder",
    "LGPL-2.1-only", ["alsa-lib"], style="autotools", flags="--with-default-audio=alsa", rel=2)  # rel 2: libjack-Plugin -> pipewire (so:-Provides)
pkg("libsamplerate", "0.2.2", "https://github.com/libsndfile/libsamplerate/releases/download/0.2.2/libsamplerate-0.2.2.tar.xz",
    "Abtastratenwandlung", "BSD-2-Clause", ["glibc"], style="autotools")
pkg("libsndfile", "1.2.2", "https://github.com/libsndfile/libsndfile/releases/download/1.2.2/libsndfile-1.2.2.tar.xz",
    "Audiodateien lesen und schreiben", "LGPL-2.1-or-later", ["flac", "opus", "libvorbis", "lame", "mpg123", "alsa-lib"],
    style="autotools", pre="sed '/typedef enum/,/bool ;/d' -i src/ALAC/alac_encoder.c src/ALAC/alac_decoder.c")
pkg("speexdsp", "1.2.1", "https://downloads.xiph.org/releases/speex/speexdsp-1.2.1.tar.gz", "Sprachsignal-Verarbeitung",
    "BSD-3-Clause", ["glibc"], style="autotools")
pkg("sbc", "2.1", "https://www.kernel.org/pub/linux/bluetooth/sbc-2.1.tar.xz", "Bluetooth-Audio-Codec (SBC)",
    "GPL-2.0-or-later AND LGPL-2.1-or-later", ["glibc"], style="autotools", flags="--disable-tester")
LUA_PC = r'''V=5.4
R=5.4.8
prefix=/usr
INSTALL_BIN=${prefix}/bin
INSTALL_INC=${prefix}/include
INSTALL_LIB=${prefix}/lib
INSTALL_MAN=${prefix}/share/man/man1
INSTALL_LMOD=${prefix}/share/lua/${V}
INSTALL_CMOD=${prefix}/lib/lua/${V}
exec_prefix=${prefix}
libdir=${exec_prefix}/lib
includedir=${prefix}/include

Name: Lua
Description: An Extensible Extension Language
Version: ${R}
Requires:
Libs: -L${libdir} -llua -lm -ldl
Cflags: -I${includedir}'''
pkg("lua", "5.4.8", ["https://www.lua.org/ftp/lua-5.4.8.tar.gz", nox(BLFS_PATCH + "lua-5.4.8-shared_library-1.patch")],
    "Lua-Skriptsprache", "MIT", ["readline"], dir="lua-5.4.8",
    pre="patch -Np1 -i ../lua-5.4.8-shared_library-1.patch",
    build='cd "$S"\nmake linux MYCFLAGS="$CFLAGS" MYLDFLAGS="$LDFLAGS"',
    package='cd "$S"\nmake INSTALL_TOP="$DESTDIR/usr" INSTALL_DATA="cp -d" INSTALL_MAN="$DESTDIR/usr/share/man/man1" '
            'TO_LIB="liblua.so liblua.so.5.4 liblua.so.5.4.8" install\n'
            "install -Dm644 /dev/stdin \"$DESTDIR/usr/lib/pkgconfig/lua.pc\" <<'LUAPC'\n" + LUA_PC + "\nLUAPC\n"
            'ln -s lua.pc "$DESTDIR/usr/lib/pkgconfig/lua5.4.pc"')
# GStreamer nur als Bibliothek (xdg-desktop-portal prüft Töne mit gstreamer-pbutils); keine optionalen Plugins
# Bluetooth: BlueZ-Daemon und libbluetooth (bluez.pc für PipeWire); ohne Mesh, MIDI und Handbuchseiten
pkg("bluez", "5.83", "https://www.kernel.org/pub/linux/bluetooth/bluez-5.83.tar.xz", "Bluetooth (BlueZ)",
    "GPL-2.0-or-later AND LGPL-2.1-or-later", ["glib2", "dbus", "systemd", "libical", "readline"], style="autotools",
    flags="--disable-manpages --enable-library", provides=["so:libbluetooth.so.3"])
GST = "1.26.5"
pkg("gstreamer", GST, f"https://gstreamer.freedesktop.org/src/gstreamer/gstreamer-{GST}.tar.xz",
    "Multimedia-Framework (GStreamer)", "LGPL-2.1-or-later", ["glib2"], ["meson", "flex", "bison"], style="meson",
    flags="-Dauto_features=disabled -Dgst_debug=false -Dtests=disabled -Dexamples=disabled -Ddoc=disabled "
          "-Dintrospection=disabled -Dtools=enabled")
pkg("gst-plugins-base", GST, f"https://gstreamer.freedesktop.org/src/gst-plugins-base/gst-plugins-base-{GST}.tar.xz",
    "GStreamer-Grundbibliotheken (pbutils, audio, video)", "LGPL-2.1-or-later", ["gstreamer", "glib2", "zlib"],
    ["meson"], style="meson",
    flags="-Dauto_features=disabled -Dtests=disabled -Dexamples=disabled -Ddoc=disabled -Dintrospection=disabled "
          "-Dtools=enabled")
pkg("pipewire", "1.4.7", {"url": "https://gitlab.freedesktop.org/pipewire/pipewire/-/archive/1.4.7/pipewire-1.4.7.tar.bz2"},
    "Audio- und Videoserver (PipeWire, mit Pulse- und JACK-Ersatz)", "MIT",
    ["alsa-lib", "dbus", "systemd", "libsndfile", "opus", "sbc", "libcanberra", "readline", "ncurses", "libusb",
     "openssl", "libselinux", "bluez"], ["meson", "python-docutils"], style="meson",
    flags="'-Dsession-managers=[]' -Dtests=disabled -Dexamples=disabled -Ddocs=disabled -Dman=disabled "
          # Bluetooth-Audio mit SBC und Opus; AAC, aptX, LDAC und LC3 bräuchten weitere Bibliotheken
          "-Dbluez5=enabled -Dbluez5-codec-opus=enabled -Dbluez5-codec-aac=disabled -Dbluez5-codec-aptx=disabled "
          "-Dbluez5-codec-ldac=disabled -Dbluez5-codec-lc3=disabled -Dbluez5-codec-lc3plus=disabled "
          "-Dbluez5-backend-ofono=disabled -Dbluez5-backend-hsphfpd=disabled -Dbluez5-backend-native-mm=disabled "
          "-Dgstreamer=disabled -Dlibcamera=disabled -Droc=disabled -Dlv2=disabled "
          "-Dlibffado=disabled -Djack=disabled -Dpipewire-jack=enabled -Djack-devel=true "
          "-Dpipewire-alsa=enabled -Dlibpulse=disabled -Davahi=disabled -Dx11=disabled -Dx11-xfixes=disabled "
          "-Dsdl2=disabled -Dvulkan=disabled -Dselinux=enabled -Decho-cancel-webrtc=disabled",
    post=r'''# PipeWire ersetzt PulseAudio und JACK (wie bei Fedora): ALSA-Standardgerät und Benutzerdienste
install -d "$DESTDIR/etc/alsa/conf.d" "$DESTDIR/usr/lib/systemd/user-preset"
ln -s /usr/share/alsa/alsa.conf.d/50-pipewire.conf "$DESTDIR/etc/alsa/conf.d/50-pipewire.conf"
ln -s /usr/share/alsa/alsa.conf.d/99-pipewire-default.conf "$DESTDIR/etc/alsa/conf.d/99-pipewire-default.conf"
printf 'enable pipewire.socket\nenable pipewire-pulse.socket\nenable wireplumber.service\n' \
  > "$DESTDIR/usr/lib/systemd/user-preset/50-pipewire.preset"
# libjack liegt in einem eigenen Ordner (wie bei Arch pipewire-jack): für den Lader sichtbar machen,
# sonst starten gegen JACK gelinkte Programme und Plugins nicht (mpg123 output_jack.so)
install -Dm644 /dev/stdin "$DESTDIR/etc/ld.so.conf.d/pipewire-jack.conf" <<'EOF'
/usr/lib/pipewire-0.3/jack
EOF''',
    provides=["pulseaudio-server", "jack", "so:libpipewire-0.3.so.0", "so:libjack.so.0"], rel=3)
# Echtzeit-Priorität für PipeWire, KWin und Audio-Programme (Ardour) über D-Bus, ohne CAP_SYS_NICE
pkg("rtkit", "0.13", "https://github.com/heftig/rtkit/archive/v0.13/rtkit-0.13.tar.gz",
    "RealtimeKit (Echtzeit-Priorität für Audio)", "GPL-3.0-or-later", ["dbus", "libcap", "systemd", "polkit"],
    ["meson"], style="meson", dir="rtkit-0.13", flags="-Dinstalled_tests=false -Dlibsystemd=enabled", rel=2,
    # xxd (aus vim) wandelt nur das Introspektions-XML in C-Bytes um; od und sed genügen dafür
    pre=r'''cat > xxd.sh <<'XXD'
#!/bin/sh
od -An -v -tx1 | tr -s ' ' '\n' | sed '/^$/d; s/^/0x/' | paste -sd, -
XXD
chmod +x xxd.sh
sed -i "s/find_program('xxd')/find_program('xxd.sh')/" meson.build''',
    post='''install -Dm644 /dev/stdin "$DESTDIR/usr/lib/sysusers.d/rtkit.conf" <<'SYS'
u rtkit - "RealtimeKit" /proc
SYS''')
# WLAN-Regulierungsdatenbank (cfg80211 lädt regulatory.db aus der Firmware)
pkg("wireless-regdb", "2025.07.10",
    "https://www.kernel.org/pub/software/network/wireless-regdb/wireless-regdb-2025.07.10.tar.xz",
    "WLAN-Regulierungsdatenbank (erlaubte Kanäle und Sendeleistung)", "ISC", [], arch="any", build=":",
    package='cd "$SRCDIR/wireless-regdb-2025.07.10"\n'
            'install -Dm644 -t "$DESTDIR/usr/lib/firmware" regulatory.db regulatory.db.p7s')
pkg("wireplumber", "0.5.10", {"url": "https://gitlab.freedesktop.org/pipewire/wireplumber/-/archive/0.5.10/wireplumber-0.5.10.tar.bz2"},
    "Sitzungsverwaltung für PipeWire", "MIT", ["pipewire", "glib2", "systemd", "lua"], ["meson"], style="meson",
    flags="-Dsystem-lua=true -Dintrospection=disabled -Ddoc=disabled -Dtests=false")
pkg("pulseaudio", "17.0", "https://www.freedesktop.org/software/pulseaudio/releases/pulseaudio-17.0.tar.xz",
    "PulseAudio-Clientbibliothek (der Server ist PipeWire)", "LGPL-2.1-or-later",
    ["libsndfile", "dbus", "glib2", "systemd"], ["meson"], style="meson",
    flags="-Ddaemon=false -Ddoxygen=false -Dman=false -Dtests=false -Ddatabase=simple -Dbluez5=disabled "
          "-Dgtk=disabled -Dx11=disabled",
    provides=["libpulse", "so:libpulse.so.0"])
pkg("sound-theme-freedesktop", "0.8", "https://people.freedesktop.org/~mccann/dist/sound-theme-freedesktop-0.8.tar.bz2",
    "Systemklänge (freedesktop)", "GPL-2.0-or-later", [], ["intltool", "perl-xml-parser"], style="autotools", arch="any")
pkg("libcanberra", "0.30", ["https://0pointer.de/lennart/projects/libcanberra/libcanberra-0.30.tar.xz",
                            nox(BLFS_PATCH + "libcanberra-0.30-wayland-1.patch")],
    "Ereignisklänge", "LGPL-2.1-or-later", ["libvorbis", "alsa-lib", "sound-theme-freedesktop", "systemd", "libtool"],
    style="autotools", dir="libcanberra-0.30", pre="patch -Np1 -i ../libcanberra-0.30-wayland-1.patch",
    flags="--disable-oss --disable-gtk --disable-gtk3 --disable-pulse --disable-gstreamer --disable-lynx",
    rel=2)  # libtool: libcanberra lädt seine Treiber mit libltdl
pkg("libvpx", "1.15.2", {"url": "https://github.com/webmproject/libvpx/archive/v1.15.2/libvpx-1.15.2.tar.gz"},
    "VP8/VP9-Video", "BSD-3-Clause", ["glibc"], ["nasm", "which", "perl"],
    pre="find -type f | xargs touch\nsed -i 's/cp -p/cp/' build/make/Makefile",
    build='cd "$S"\nmkdir -p libvpx-build && cd libvpx-build\n../configure --prefix=/usr --enable-shared --disable-static '
          '--disable-examples --disable-unit-tests --disable-docs\nmake',
    package='cd "$S/libvpx-build"\nmake DESTDIR="$DESTDIR" install')
pkg("x264", "20250815", "https://anduin.linuxfromscratch.org/BLFS/x264/x264-20250815.tar.xz", "H.264-Encoder",
    "GPL-2.0-or-later", ["glibc"], ["nasm"],
    build='cd "$S"\n./configure --prefix=/usr --enable-shared --disable-cli --enable-pic\nmake',
    package='cd "$S"\nmake DESTDIR="$DESTDIR" install')
pkg("x265", "4.1", "https://bitbucket.org/multicoreware/x265_git/downloads/x265_4.1.tar.gz", "H.265-Encoder",
    "GPL-2.0-or-later", ["gcc"], ["cmake", "nasm", "ninja"],
    pre="sed -r '/cmake_policy.*(0025|0054)/d' -i source/CMakeLists.txt",
    build='cmake -S "$S/source" -B "$S/bld" -G Ninja -DCMAKE_INSTALL_PREFIX=/usr -DGIT_ARCHETYPE=1 '
          '-DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DENABLE_CLI=OFF -Wno-dev\nninja -C "$S/bld"',
    package='DESTDIR="$DESTDIR" ninja -C "$S/bld" install\nrm -f "$DESTDIR/usr/lib/libx265.a"')
pkg("libaom", "3.12.1", "https://storage.googleapis.com/aom-releases/libaom-3.12.1.tar.gz", "AV1-Video (Referenz)",
    "BSD-2-Clause", ["gcc"], ["cmake", "nasm", "perl", "ninja"],
    build='cmake -S "$S" -B "$S/aom-build" -G Ninja -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=Release '
          '-DBUILD_SHARED_LIBS=1 -DENABLE_DOCS=no -DENABLE_TESTS=0 -DENABLE_EXAMPLES=0\nninja -C "$S/aom-build"',
    package='DESTDIR="$DESTDIR" ninja -C "$S/aom-build" install\nrm -f "$DESTDIR/usr/lib/libaom.a"')
pkg("dav1d", "1.5.1", "https://downloads.videolan.org/pub/videolan/dav1d/1.5.1/dav1d-1.5.1.tar.xz",
    "AV1-Decoder (schnell)", "BSD-2-Clause", ["glibc"], ["meson", "nasm"], style="meson",
    flags="-Denable_tests=false -Denable_tools=false")
pkg("libass", "0.17.5", "https://github.com/libass/libass/releases/download/0.17.5/libass-0.17.5.tar.xz",
    "Untertitel-Darstellung", "ISC", ["freetype", "fribidi", "fontconfig", "harfbuzz"], ["nasm"], style="autotools")
pkg("ffmpeg", "7.1.6", ["https://ffmpeg.org/releases/ffmpeg-7.1.6.tar.xz",
                        nox(BLFS_PATCH + "ffmpeg-7.1.1-chromium_method-1.patch")],
    "Audio- und Video-Werkzeugkasten (FFmpeg)", "GPL-3.0-or-later",
    ["libaom", "dav1d", "libass", "freetype", "lame", "libvpx", "opus", "libvorbis", "x264", "x265", "alsa-lib",
     "libva", "libdrm", "libwebp", "openssl", "zlib", "bzip2", "xz", "pulseaudio", "libxcb",
     "vulkan-loader", "openjpeg", "speexdsp", "libxv", "sdl2"],
    ["nasm", "vulkan-headers", "glslang"], dir="ffmpeg-7.1.6",
    pre="patch -Np1 -i ../ffmpeg-7.1.1-chromium_method-1.patch",
    build=r'''cd "$S"
./configure --prefix=/usr --enable-gpl --enable-version3 --disable-static --enable-shared --disable-debug \
  --enable-libaom --enable-libdav1d --enable-libass --enable-libfreetype --enable-libmp3lame --enable-libopus \
  --enable-libvorbis --enable-libvpx --enable-libx264 --enable-libx265 --enable-libwebp --enable-libopenjpeg \
  --enable-openssl --enable-vaapi --enable-libdrm --enable-vulkan --enable-libpulse --enable-libxcb --enable-sdl2 \
  --disable-doc --ignore-tests=enhanced-flv-av1
make''',
    package='cd "$S"\nmake DESTDIR="$DESTDIR" install',
    provides=["so:libavcodec.so.61", "so:libavformat.so.61", "so:libavutil.so.59", "so:libswscale.so.8"])
# Videoplayer mpv (libmpv für Haruna). libplacebo braucht fast_float (Header) und den GL-Lader-Generator glad 2,
# die im Git-Archiv als Submodule fehlen; beide werden als eigene Quellen nach 3rdparty/ verlinkt.
pkg("libplacebo", "7.351.0",
    [{"url": "https://github.com/haasn/libplacebo/archive/v7.351.0/libplacebo-7.351.0.tar.gz"},
     {"url": "https://github.com/fastfloat/fast_float/archive/v8.0.2/fast_float-8.0.2.tar.gz"},
     {"url": "https://github.com/Dav1dde/glad/archive/v2.0.8/glad-2.0.8.tar.gz"}],
    "GPU-Bildverarbeitung für Videos (Renderer von mpv)", "LGPL-2.1-or-later",
    ["glibc", "gcc", "vulkan-loader", "lcms2", "glslang", "spirv-tools"],
    ["meson", "python", "python-jinja", "vulkan-headers", "glslang"], style="meson", dir="libplacebo-7.351.0",
    pre='rm -rf 3rdparty/fast_float 3rdparty/glad\n'
        'ln -s "$SRCDIR/fast_float-8.0.2" 3rdparty/fast_float\nln -s "$SRCDIR/glad-2.0.8" 3rdparty/glad\n'
        # Python 3.13: ElementTree() verlangt ein Element (Upstream-Korrektur nach 7.351)
        "sed -i 's/VkXML(ET.parse(xmlfile))/VkXML(ET.parse(xmlfile).getroot())/' src/vulkan/utils_gen.py",
    flags="-Dvulkan=enabled -Dopengl=enabled -Dvulkan-registry=/usr/share/vulkan/registry/vk.xml "
          "-Dlcms=enabled -Ddemos=false -Dtests=false -Dlibdovi=disabled -Dd3d11=disabled", rel=2)
# LuaJIT (Lua 5.1) für die Skripte von mpv (u. a. ytdl_hook). Kein Release-Tarball: Stand des Zweigs v2.1,
# die Version endet auf den Commit-Zeitstempel (wie .relver im Archiv).
LUAJIT_COMMIT = "ea9eb7edb5eac4a9d175d74523db34fac0fa5180"
pkg("luajit", "2.1.1793383622",
    {"url": f"https://github.com/LuaJIT/LuaJIT/archive/{LUAJIT_COMMIT}/LuaJIT-{LUAJIT_COMMIT}.tar.gz"},
    "Just-in-time-Compiler für Lua 5.1", "MIT", ["glibc", "gcc"], dir=f"LuaJIT-{LUAJIT_COMMIT}",
    build='cd "$S"\nmake amalg PREFIX=/usr',
    package='cd "$S"\nmake install PREFIX=/usr DESTDIR="$DESTDIR"',
    provides=["so:libluajit-5.1.so.2"])
# yt-dlp: reines Python, ohne Bau-Backend (hatchling) direkt nach site-packages installiert
pkg("yt-dlp", "2026.10.26", "https://files.pythonhosted.org/packages/source/y/yt-dlp/yt_dlp-2026.10.26.tar.gz",
    "Videos von Webseiten laden (für mpv und Haruna)", "Unlicense", ["python"], ["python"], arch="any",
    dir="yt_dlp-2026.10.26", build='cd "$S"\npython3 -m compileall -q yt_dlp',
    package='''cd "$S"
site=$(python3 -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
install -d "$DESTDIR$site"
cp -r yt_dlp "$DESTDIR$site/"
printf '#!/usr/bin/python3\nimport sys\nfrom yt_dlp import main\nsys.exit(main())\n' > yt-dlp.sh
install -Dm755 yt-dlp.sh "$DESTDIR/usr/bin/yt-dlp"
if [ -f yt-dlp.1 ]; then install -Dm644 yt-dlp.1 "$DESTDIR/usr/share/man/man1/yt-dlp.1"; fi''')
pkg("mpv", "0.40.0", {"url": "https://github.com/mpv-player/mpv/archive/v0.40.0/mpv-0.40.0.tar.gz"},
    "Videoplayer (mpv und libmpv)", "GPL-2.0-or-later",
    ["ffmpeg", "libass", "libplacebo", "zlib", "alsa-lib", "pipewire", "pulseaudio", "libarchive", "lcms2", "libva",
     "libdrm", "mesa", "wayland", "libxkbcommon", "vulkan-loader", "libx11", "libxext", "libxpresent",
     "libxrandr", "libxscrnsaver", "libxinerama", "libxv", "libdisplay-info", "libjpeg-turbo", "luajit",
     "yt-dlp", "hicolor-icon-theme"],
    ["meson", "python", "python-docutils", "wayland-protocols", "vulkan-headers"], style="meson",
    flags="-Dlibmpv=true -Dcplayer=true -Dlua=luajit -Djavascript=disabled -Dmanpage-build=enabled "
          "-Dbuild-date=false -Dgl=enabled -Degl=enabled -Dwayland=enabled -Dvulkan=enabled -Dpipewire=enabled "
          "-Dalsa=enabled -Dvaapi=enabled -Dlibarchive=enabled -Dlcms2=enabled -Djack=disabled",
    # JACK nicht: libjack (PipeWire) liegt außerhalb des Linkerpfads, Ton läuft über PipeWire direkt
    provides=["so:libmpv.so.2"], rel=3)

# Videoschnitt (Kdenlive): MLT als Medien-Framework, frei0r-Effekte, OpenTimelineIO für den Austausch von Zeitleisten
pkg("frei0r-plugins", "2.3.3", {"url": "https://github.com/dyne/frei0r/archive/v2.3.3/frei0r-2.3.3.tar.gz"},
    "Video-Effekte (frei0r)", "GPL-2.0-or-later", ["glibc", "gcc", "cairo"], ["cmake", "ninja"], style="cmake",
    dir="frei0r-2.3.3", flags="-DWITHOUT_OPENCV=ON -DWITHOUT_GAVL=ON -DCMAKE_INSTALL_LIBDIR=lib")
pkg("imath", "3.1.12", {"url": "https://github.com/AcademySoftwareFoundation/Imath/archive/v3.1.12/Imath-3.1.12.tar.gz"},
    "Mathematik-Bibliothek für Grafik (Vektoren, Matrizen, half)", "BSD-3-Clause", ["glibc", "gcc"],
    ["cmake", "ninja"], style="cmake", dir="Imath-3.1.12",
    flags="-DBUILD_TESTING=OFF -DPYTHON=OFF -DCMAKE_INSTALL_LIBDIR=lib")
# OpenTimelineIO: rapidjson ist ein Submodul (Stand von OTIO 0.17.0); pybind11 wird ohne Python-Anbindung nicht
# gebraucht, das Verzeichnis darf aber nicht leer sein.
RAPIDJSON_COMMIT = "06d58b9e848c650114556a23294d0b6440078c61"
pkg("opentimelineio", "0.17.0",
    [{"url": "https://github.com/AcademySoftwareFoundation/OpenTimelineIO/archive/v0.17.0/OpenTimelineIO-0.17.0.tar.gz"},
     {"url": f"https://github.com/Tencent/rapidjson/archive/{RAPIDJSON_COMMIT}/rapidjson-{RAPIDJSON_COMMIT}.tar.gz"}],
    "Austauschformat für Schnitt-Zeitleisten (C++-Bibliothek)", "Apache-2.0", ["glibc", "gcc", "imath"],
    ["cmake", "ninja"], style="cmake", dir="OpenTimelineIO-0.17.0",
    pre=f'rm -rf src/deps/rapidjson src/deps/pybind11\n'
        f'ln -s "$SRCDIR/rapidjson-{RAPIDJSON_COMMIT}" src/deps/rapidjson\n'
        'mkdir -p src/deps/pybind11 && touch src/deps/pybind11/.leer',
    flags="-DOTIO_FIND_IMATH=ON -DOTIO_AUTOMATIC_SUBMODULES=OFF -DOTIO_PYTHON_INSTALL=OFF "
          "-DOTIO_INSTALL_PYTHON_MODULES=OFF -DOTIO_INSTALL_COMMANDLINE_TOOLS=OFF -DOTIO_SHARED_LIBS=ON "
          "-DOTIO_DEPENDENCIES_INSTALL=OFF -DBUILD_TESTING=OFF")
# MLT bindet Glaxnimate als Git-Submodul ein (für Lottie-Animationen in Kdenlive); das Release-Archiv enthält es nicht
MLT_GLAX = "65f7406393e0b3868654fd71b3a335a86ffd2c47"
pkg("mlt", "7.32.0", [{"url": "https://github.com/mltframework/mlt/archive/v7.32.0/mlt-7.32.0.tar.gz"},
                      f"https://github.com/KDE/glaxnimate/archive/{MLT_GLAX}/glaxnimate-{MLT_GLAX}.tar.gz"],
    "Multimedia-Framework für Videoschnitt (MLT, melt)", "LGPL-2.1-or-later AND GPL-3.0-or-later",
    ["ffmpeg", "libxml2", "libsamplerate", "libvorbis", "frei0r-plugins", "fontconfig", "qt6-base", "qt6-svg",
     "qt6-5compat", "libx11", "sdl2", "libarchive", "zlib"],
    ["cmake", "ninja", "pkgconf"], style="cmake", dir="mlt-7.32.0", rel=3,
    pre=f'rm -rf src/modules/glaxnimate/glaxnimate\nln -s "$SRCDIR/glaxnimate-{MLT_GLAX}" src/modules/glaxnimate/glaxnimate',
    flags="-DCMAKE_INSTALL_LIBDIR=lib -DGPL=ON -DGPL3=ON -DCLANG_FORMAT=OFF -DBUILD_TESTING=OFF "
          "-DMOD_QT=OFF -DMOD_QT6=ON -DMOD_GLAXNIMATE_QT6=ON -DMOD_DECKLINK=OFF -DMOD_GDK=OFF -DMOD_JACKRACK=OFF "
          "-DMOD_MOVIT=OFF -DMOD_OPENCV=OFF -DMOD_RTAUDIO=OFF -DMOD_RUBBERBAND=OFF -DMOD_SDL1=OFF -DMOD_SDL2=ON "
          "-DMOD_SOX=OFF -DMOD_SPATIALAUDIO=OFF -DMOD_VIDSTAB=OFF -DMOD_XINE=OFF -DMOD_NDI=OFF "
          "-DMOD_FREI0R=ON -DMOD_RESAMPLE=ON -DMOD_VORBIS=ON -DMOD_PLUS=ON -DMOD_PLUSGPL=ON -DMOD_XML=ON "
          "-DMOD_AVFORMAT=ON -DMOD_KDENLIVE=ON -DMOD_NORMALIZE=ON -DMOD_OLDFILM=ON -DSWIG_PYTHON=OFF")

# ---------------------------------------------------------------------------------------------------
# Systemdienste für den Desktop
# ---------------------------------------------------------------------------------------------------
def busregeln(*pfade: str) -> dict:
    """Update-Skript für Pakete mit Regeln für den Systembus. dbus liest sie beim Austausch sofort neu; syp vor
    1.0.0-35 kennzeichnet sie aber erst am Ende (SELinux), der Dienst bekäme bis zum Neustart seinen Namen nicht."""
    return {"post_upgrade": "if [ -e /sys/fs/selinux/enforce ] && [ -S /run/dbus/system_bus_socket ]; then\n"
                            f"  restorecon -RF {' '.join(pfade)} || true\n"
                            "  busctl --system call org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus "
                            "ReloadConfig || true\nfi"}


pkg("polkit", "128", {"url": "https://github.com/polkit-org/polkit/archive/128/polkit-128.tar.gz"},
    "Berechtigungsdienst (polkit)", "LGPL-2.0-or-later", ["duktape", "glib2", "systemd", "linux-pam", "expat"],
    ["meson", "libxslt", "docbook-xsl-nons", "gettext"], style="meson",
    flags="-Dman=false -Dsession_tracking=logind -Dtests=false -Dintrospection=false "
          "-Dpolkitd_user=polkitd -Dpolkitd_uid=27 -Dexamples=false -Dgtk_doc=false -Dpam_include=system-auth",
    post='install -Dm644 /dev/stdin "$DESTDIR/usr/lib/sysusers.d/polkit.conf" <<\'SYS\'\n'
         'u polkitd 27 "PolicyKit Daemon Owner" /etc/polkit-1 /usr/bin/nologin\nSYS',
    provides=["so:libpolkit-gobject-1.so.0"],
    scripts=busregeln("/usr/lib/polkit-1", "/usr/share/polkit-1", "/usr/lib/libpolkit-*.so.0*",
                      "/usr/share/dbus-1/system.d", "/usr/share/dbus-1/system-services", "/usr/lib/systemd/system/polkit*"),
    security=["CVE-2026-4897", "CVE-2026-85498"])
pkg("upower", "1.90.9", {"url": "https://gitlab.freedesktop.org/upower/upower/-/archive/v1.90.9/upower-v1.90.9.tar.bz2"},
    "Energieverwaltung (Akku, Netzteil)", "GPL-2.0-or-later", ["libgudev", "libusb", "glib2", "systemd", "polkit"],
    ["meson", "gettext"], style="meson", flags="-Dgtk-doc=false -Dman=false -Dintrospection=disabled -Didevice=disabled")
pkg("accountsservice", "23.13.9", "https://www.freedesktop.org/software/accountsservice/accountsservice-23.13.9.tar.xz",
    "Benutzerkonten über D-Bus (Anmeldebild, Benutzer-KCM)", "GPL-3.0-or-later", ["polkit", "glib2", "systemd", "shadow"],
    ["meson", "gettext"], style="meson",
    # tests/ bindet das Hilfsprojekt mocklibc ein, das mit GCC 15 nicht kompiliert
    pre="sed -i \"/subdir('tests')/d\" meson.build",
    flags="-Dadmin_group=wheel -Dintrospection=false -Dvapi=false -Ddocbook=false -Dgtk_doc=false")
# NetworkManager veröffentlicht seine Tarballs als GitLab-Release-Dateien.
# NetworkManager für das Desktop-Netz (WLAN über iwd, DNS über systemd-resolved); das Basissystem bleibt bei
# systemd-networkd. Mit DSL (PPPoE über pppd) und Mobilfunk (ModemManager); ohne OVS, Cloud-Setup und nmtui (newt).
pkg("libndp", "1.9", "http://libndp.org/files/libndp-1.9.tar.gz", "IPv6-Neighbor-Discovery (NetworkManager)",
    "LGPL-2.1-or-later", ["glibc"], style="autotools")
# DSL (PPPoE) und Mobilfunk: pppd für NetworkManager; ModemManager spricht moderne LTE/5G-Modems über MBIM und QMI
pkg("ppp", "2.5.2", "https://download.samba.org/pub/ppp/ppp-2.5.2.tar.gz", "Point-to-Point-Protokoll (pppd; DSL, Modems)",
    "BSD-3-Clause AND GPL-2.0-or-later", ["openssl", "libpcap", "linux-pam", "systemd"], style="autotools",
    flags="--with-runtime-dir=/run/ppp --with-logfile-dir=/var/log/ppp --with-system-ca-path=/etc/ssl/certs "
          # GCC 15 übersetzt als C23; pppdump nutzt noch K&R-Prototypen
          "--enable-systemd --enable-multilink --enable-cbcp CFLAGS=\"$CFLAGS -std=gnu17\"", rel=2)
pkg("mobile-broadband-provider-info", "20240407",
    "https://download.gnome.org/sources/mobile-broadband-provider-info/20240407/mobile-broadband-provider-info-20240407.tar.xz",
    "Zugangsdaten der Mobilfunkanbieter (APN)", "CC-PDDC", [], ["meson", "libxslt"], style="meson", arch="any")
pkg("libmbim", "1.32.0", {"url": "https://gitlab.freedesktop.org/mobile-broadband/libmbim/-/archive/1.32.0/libmbim-1.32.0.tar.gz"},
    "MBIM-Protokoll (Mobilfunkmodems)", "LGPL-2.1-or-later AND GPL-2.0-or-later", ["glib2"], ["meson", "python"],
    style="meson", flags="-Dintrospection=false -Dgtk_doc=false -Dman=false -Dbash_completion=false")
pkg("libqrtr-glib", "1.2.2", {"url": "https://gitlab.freedesktop.org/mobile-broadband/libqrtr-glib/-/archive/1.2.2/libqrtr-glib-1.2.2.tar.gz"},
    "QRTR-Bus (Qualcomm-Modems)", "LGPL-2.1-or-later", ["glib2"], ["meson"], style="meson",
    flags="-Dintrospection=false -Dgtk_doc=false")
pkg("libqmi", "1.36.0", {"url": "https://gitlab.freedesktop.org/mobile-broadband/libqmi/-/archive/1.36.0/libqmi-1.36.0.tar.gz"},
    "QMI-Protokoll (Qualcomm-Modems)", "LGPL-2.1-or-later AND GPL-2.0-or-later", ["glib2", "libgudev", "libmbim",
                                                                                 "libqrtr-glib"],
    ["meson", "python"], style="meson",
    flags="-Dmbim_qmux=true -Dqrtr=true -Dudev=true -Dintrospection=false -Dgtk_doc=false -Dman=false "
          "-Dbash_completion=false")
# L2TP/IPsec-VPN: NetworkManager-l2tp steuert xl2tpd und strongSwan über ipsec.conf (stroke/starter); NSS für
# Zertifikate. Die Oberfläche liefert plasma-nm.
pkg("nspr", "4.37", "https://archive.mozilla.org/pub/nspr/releases/v4.37/src/nspr-4.37.tar.gz",
    "Netscape Portable Runtime (NSS)", "MPL-2.0", ["glibc"],
    build='''cd "$S/nspr"
sed -i '/^RELEASE/s|^|#|' pr/src/misc/Makefile.in
sed -i 's|$(LIBRARY) ||' config/rules.mk
# Bauzeit (date bzw. config/now mit time()) steht sonst in libnspr4/libplc4/libplds4: SOURCE_DATE_EPOCH nehmen
sde=${SOURCE_DATE_EPOCH:-0}
sed -i -e "s|^SH_DATE = .*|SH_DATE = $(date -u -d "@$sde" '+%Y-%m-%d %T')|" -e "s|^SH_NOW = .*|SH_NOW = ${sde}000000|" \\
  pr/src/Makefile.in lib/ds/Makefile.in lib/libc/src/Makefile.in
./configure --prefix=/usr --with-mozilla --with-pthreads --enable-64bit
make''',
    package='cd "$S/nspr"\nmake DESTDIR="$DESTDIR" install\nrm -f "$DESTDIR"/usr/lib/lib*.a "$DESTDIR/usr/bin/compile-et.pl" "$DESTDIR/usr/bin/prerr.properties"', rel=2)
pkg("nss", "3.115", "https://archive.mozilla.org/pub/security/nss/releases/NSS_3_115_RTM/src/nss-3.115.tar.gz",
    "Network Security Services (Mozilla-Kryptobibliothek)", "MPL-2.0", ["nspr", "sqlite", "zlib"],
    # eigenes Make-System ohne Installationsziel (wie BLFS); parallel nicht zuverlässig
    build='''cd "$S/nss"
make -j1 BUILD_OPT=1 NSPR_INCLUDE_DIR=/usr/include/nspr USE_SYSTEM_ZLIB=1 ZLIB_LIBS=-lz NSS_ENABLE_WERROR=0 \\
  USE_64=1 NSS_USE_SYSTEM_SQLITE=1 NSS_DISABLE_GTESTS=1''',
    package='''cd "$S/dist"
install -d "$DESTDIR/usr/lib/pkgconfig" "$DESTDIR/usr/include/nss" "$DESTDIR/usr/bin"
install -m755 Linux*/lib/*.so "$DESTDIR/usr/lib/"
install -m644 Linux*/lib/*.chk "$DESTDIR/usr/lib/"
cp -RL public/nss/* private/nss/* "$DESTDIR/usr/include/nss/"
install -m755 Linux*/bin/certutil Linux*/bin/pk12util "$DESTDIR/usr/bin/"
v=$(sed -n 's/^#define NSS_VERSION "\\([^"]*\\)".*/\\1/p' public/nss/nss.h | cut -d' ' -f1)
nv=$(pkg-config --modversion nspr)
cat > "$DESTDIR/usr/lib/pkgconfig/nss.pc" <<PC
prefix=/usr
exec_prefix=/usr
libdir=/usr/lib
includedir=/usr/include/nss

Name: NSS
Description: Network Security Services
Version: $v
Requires: nspr >= $nv
Libs: -L/usr/lib -lnss3 -lnssutil3 -lsmime3 -lssl3
Cflags: -I/usr/include/nss
PC''', makedepends=["perl", "pkgconf"])
pkg("xl2tpd", "1.3.18", {"url": "https://github.com/xelerance/xl2tpd/archive/v1.3.18/xl2tpd-1.3.18.tar.gz",
                         "filename": "xl2tpd-1.3.18.tar.gz"},
    "L2TP-Dienst", "GPL-2.0-or-later", ["libpcap"],
    # GCC 15 übersetzt als C23 (leere Prototypen); das Makefile hängt mit CFLAGS+= an die Umgebung an
    build='cd "$S"\nCFLAGS="$CFLAGS -std=gnu17" make PREFIX=/usr',
    package='cd "$S"\nmake PREFIX=/usr SBINDIR="$DESTDIR/usr/sbin" BINDIR="$DESTDIR/usr/bin" MANDIR="$DESTDIR/usr/share/man" install',
    rel=2)
pkg("strongswan", "6.0.2", "https://download.strongswan.org/strongswan-6.0.2.tar.bz2", "IPsec (strongSwan)",
    "GPL-2.0-or-later", ["openssl", "gmp", "systemd", "curl"], style="autotools",
    flags="--sysconfdir=/etc --enable-stroke --enable-openssl --enable-systemd --enable-swanctl --enable-curl "
          "--enable-eap-mschapv2 --enable-eap-identity --enable-xauth-generic --disable-static "
          "--with-systemdsystemunitdir=/usr/lib/systemd/system",
    # NetworkManager startet für IPsec-Verbindungen eigene Daemons (charon-nm, ipsec über nm-l2tp); die beiden
    # Systemdienste liefen sonst nach »systemctl preset-all« gleichzeitig und stritten um Port 500 und den vici-Socket
    post="""install -Dm644 /dev/stdin "$DESTDIR/usr/lib/systemd/system-preset/80-strongswan.preset" <<'PRE'
disable strongswan.service
disable strongswan-starter.service
PRE""",
    backup=["etc/ipsec.conf", "etc/ipsec.secrets", "etc/strongswan.conf"], rel=2)
pkg("networkmanager-l2tp", "1.20.26",
    "https://github.com/nm-l2tp/NetworkManager-l2tp/releases/download/1.20.26/NetworkManager-l2tp-1.20.26.tar.xz",
    "L2TP- und L2TP/IPsec-Verbindungen in NetworkManager", "GPL-2.0-or-later",
    ["networkmanager", "ppp", "openssl", "nss", "glib2", "xl2tpd", "strongswan"], ["gettext"], style="autotools",
    flags="--disable-static --without-gnome --sysconfdir=/etc",
    scripts=busregeln("/usr/share/dbus-1/system.d"),
    security=["CVE-2026-75131", "CVE-2026-75883"])
pkg("networkmanager", "1.54.0", "https://gitlab.freedesktop.org/NetworkManager/NetworkManager/-/releases/1.54.0/downloads/NetworkManager-1.54.0.tar.xz",
    "Netzwerkverwaltung (NetworkManager)", "GPL-2.0-or-later AND LGPL-2.1-or-later",
    ["glib2", "dbus", "systemd", "util-linux", "libndp", "curl", "gnutls", "polkit", "libselinux", "readline", "iwd",
     "nftables", "ppp", "modemmanager", "mobile-broadband-provider-info"], ["meson", "python", "libxslt"], style="meson",  # xsltproc: Pflicht in meson.build
    flags="-Dsession_tracking=systemd -Dsession_tracking_consolekit=false -Dsuspend_resume=systemd -Dpolkit=true "
          "-Dselinux=true -Dlibaudit=no -Dwext=false -Dwifi=true -Diwd=true -Dconfig_wifi_backend_default=iwd "
          "-Dppp=true -Dmodem_manager=true -Dovs=false -Dnmtui=false -Dnm_cloud_setup=false -Dbluez5_dun=false "
          "-Debpf=false -Dnbft=false -Difupdown=false -Dteamdctl=false -Dfirewalld_zone=false -Dlibpsl=false "
          "-Dconfig_dns_rc_manager_default=symlink -Dconfig_plugins_default=keyfile -Ddhcpcd=no "
          "-Dintrospection=false -Dvapi=false -Ddocs=false -Dtests=no -Dqt=false -Dcrypto=gnutls "
          "-Dreadline=libreadline -Dsystemdsystemunitdir=/usr/lib/systemd/system -Dsystem_ca_path=/etc/ssl/certs "
          "-Dkernel_firmware_dir=/usr/lib/firmware -Dnft=/usr/bin/nft -Dmodprobe=/usr/bin/modprobe",
    post='''install -Dm644 /dev/stdin "$DESTDIR/usr/lib/NetworkManager/conf.d/50-symfonos.conf" <<'CONF'
# symfonOS: WLAN über iwd, Namensauflösung über systemd-resolved
[device]
wifi.backend=iwd
[main]
dns=systemd-resolved
CONF''',
    provides=["NetworkManager", "so:libnm.so.0"], rel=2)  # rel 2: DSL (PPPoE) und Mobilfunk
# OpenVPN für NetworkManager (Oberfläche bringt plasma-nm mit); WireGuard kann NetworkManager selbst
pkg("libcap-ng", "0.8.5", "https://people.redhat.com/sgrubb/libcap-ng/libcap-ng-0.8.5.tar.gz",
    "POSIX-Capabilities (OpenVPN)", "LGPL-2.1-or-later", ["glibc"], style="autotools",
    flags="--disable-static --without-python3")
# ab 2.6.15 verträgt sich die mitgelieferte DCO-Schnittstelle mit den Kernel-Headern ab 6.16 (ovpn)
pkg("openvpn", "2.6.24", "https://github.com/OpenVPN/openvpn/releases/download/v2.6.24/openvpn-2.6.24.tar.gz",
    "VPN (OpenVPN)", "GPL-2.0-only WITH openvpn-openssl-exception", ["openssl", "lzo", "lz4", "libcap-ng", "libnl",
                                                                    "systemd", "linux-pam"],
    ["python-docutils"], style="autotools",
    flags="--enable-systemd --enable-x509-alt-username --disable-plugin-auth-pam --with-crypto-library=openssl")
pkg("networkmanager-openvpn", "1.12.0",
    "https://download.gnome.org/sources/NetworkManager-openvpn/1.12/NetworkManager-openvpn-1.12.0.tar.xz",
    "OpenVPN-Verbindungen in NetworkManager", "GPL-2.0-or-later", ["networkmanager", "openvpn", "glib2"],
    ["gettext", "libxml2"], style="autotools", flags="--disable-static --without-gnome --without-gtk4",
    post='''install -Dm644 /dev/stdin "$DESTDIR/usr/lib/sysusers.d/nm-openvpn.conf" <<'SYS'
u nm-openvpn - "NetworkManager OpenVPN" /var/lib/openvpn
SYS''')
# ModemManager veröffentlicht keine Tarballs mehr, nur das Archiv des Git-Tags
pkg("modemmanager", "1.24.2", {"url": "https://gitlab.freedesktop.org/mobile-broadband/ModemManager/-/archive/1.24.2/ModemManager-1.24.2.tar.gz"},
    "Mobilfunkmodems (ModemManager; für plasma-nm)", "GPL-2.0-or-later AND LGPL-2.1-or-later",
    ["glib2", "libgudev", "dbus", "systemd", "polkit", "libmbim", "libqmi", "libqrtr-glib"], ["meson"], style="meson",
    flags="-Dmbim=true -Dqmi=true -Dqrtr=true -Dintrospection=false -Dvapi=false -Dman=false "
          "-Dbash_completion=false -Dtests=false -Dexamples=false -Dpolkit=permissive "
          "-Dsystemdsystemunitdir=/usr/lib/systemd/system -Dudevdir=/usr/lib/udev "
          "-Ddbus_policy_dir=/usr/share/dbus-1/system.d", rel=2)  # rel 2: MBIM/QMI-Modems
# Flatpak mit Flathub (Discover): Programme wie Webbrowser kommen vorgebaut und in einer Sandbox (bubblewrap).
# GnuPG/GPGME prüfen die Signaturen der Flathub-Metadaten; ostree speichert die Programme.
GNUPG = "https://www.gnupg.org/ftp/gcrypt/"
pkg("npth", "1.8", GNUPG + "npth/npth-1.8.tar.bz2", "Threads für GnuPG (nPth)", "LGPL-2.1-or-later", ["glibc"],
    style="autotools")
pkg("libksba", "1.6.7", GNUPG + "libksba/libksba-1.6.7.tar.bz2", "X.509/CMS für GnuPG", "LGPL-3.0-or-later OR GPL-2.0-or-later",
    ["libgpg-error"], style="autotools")
pkg("libassuan", "3.0.2", GNUPG + "libassuan/libassuan-3.0.2.tar.bz2", "IPC-Bibliothek für GnuPG", "LGPL-2.1-or-later",
    ["libgpg-error"], style="autotools")
pkg("gnupg", "2.4.8", GNUPG + "gnupg/gnupg-2.4.8.tar.bz2", "GNU Privacy Guard", "GPL-3.0-or-later",
    ["libgpg-error", "libgcrypt", "libassuan", "libksba", "npth", "zlib", "bzip2", "readline", "sqlite", "gnutls"],
    style="autotools", flags="--disable-ldap --disable-doc")
pkg("gpgme", "1.24.3", GNUPG + "gpgme/gpgme-1.24.3.tar.bz2", "GnuPG Made Easy (Signaturprüfung für ostree/Flatpak)",
    "LGPL-2.1-or-later", ["gnupg", "libassuan", "libgpg-error"], style="autotools",
    flags="--disable-static --enable-languages=cpp --disable-gpg-test --disable-gpgsm-test --disable-gpgconf-test "
          "--disable-g13-test")
pkg("ostree", "2025.7", "https://github.com/ostreedev/ostree/releases/download/v2025.7/libostree-2025.7.tar.xz",
    "Versionierte Dateisystembäume (Speicher für Flatpak)", "LGPL-2.0-or-later",
    ["glib2", "xz", "zlib", "e2fsprogs", "curl", "gpgme", "libarchive", "libselinux", "openssl", "util-linux",
     "systemd", "fuse3"], ["bison", "libxslt"], style="autotools",
    flags="--with-curl --without-soup --without-soup3 --with-gpgme --with-openssl --with-libarchive --with-selinux "
          "--without-avahi --without-composefs --without-dracut --with-libsystemd --disable-man --disable-gtk-doc "
          "--with-systemdsystemunitdir=/usr/lib/systemd/system")
pkg("libfyaml", "0.9.6", "https://github.com/pantoniou/libfyaml/releases/download/v0.9.6/libfyaml-0.9.6.tar.gz",
    "YAML-Bibliothek (AppStream)", "MIT", ["glibc"], style="autotools", flags="--disable-static")
pkg("libxmlb", "0.3.30", "https://github.com/hughsie/libxmlb/releases/download/0.3.30/libxmlb-0.3.30.tar.xz",
    "Binäre XML-Zwischenspeicher (AppStream)", "LGPL-2.1-or-later", ["glib2", "xz", "zstd"], ["meson"], style="meson",
    flags="-Dgtkdoc=false -Dintrospection=false -Dtests=false -Dstemmer=false -Dlzma=enabled -Dzstd=enabled")
pkg("appstream", "1.1.0", "https://www.freedesktop.org/software/appstream/releases/AppStream-1.1.0.tar.xz",
    "Programmkatalog-Metadaten (AppStream, mit Qt-Anbindung)", "LGPL-2.1-or-later",
    ["glib2", "curl", "libxml2", "libfyaml", "libxmlb", "zstd", "systemd", "qt6-base"], ["meson", "gperf", "gettext"],
    style="meson",
    flags="-Dstemming=false -Dsystemd=true -Dvapi=false -Dqt=true -Dqt-versions=6 -Dcompose=false -Dgir=false "
          "-Dsvg-support=false -Dzstd-support=true -Ddocs=false -Dapidocs=false -Dinstall-docs=false",
    # itstool (samt Python-libxml2) nur für die Übersetzung der Metainfo von appstreamcli: unübersetzt kopieren
    pre=r'''python3 - <<'PY'
import re
p = "data/meson.build"
s = open(p).read()
s, n = re.subn(r"metainfo_i18n = i18n\.itstool_join\(.*?\n\)\n",
               "metainfo_i18n = custom_target('metainfo-copy', input: metainfo_with_relinfo, "
               "output: 'org.freedesktop.appstream.cli.metainfo.xml', command: ['cp', '@INPUT@', '@OUTPUT@'], "
               "install: true, install_dir: metainfo_dir)\n", s, flags=re.S)
assert n == 1, "itstool_join nicht gefunden"
open(p, "w").write(s)
PY''', rel=2)
pkg("xdg-dbus-proxy", "0.1.9", "https://github.com/flatpak/xdg-dbus-proxy/releases/download/0.1.9/xdg-dbus-proxy-0.1.9.tar.xz",
    "D-Bus-Filter für Sandboxen (Flatpak)", "LGPL-2.1-or-later", ["glib2"], ["meson"], style="meson",
    flags="-Dman=disabled -Dtests=false",
    security=["CVE-2026-34080", "CVE-2026-93676", "CVE-2026-94422"])
pkg("flatpak", "1.16.6", ["https://github.com/flatpak/flatpak/releases/download/1.16.6/flatpak-1.16.6.tar.xz",
                          nox("https://dl.flathub.org/repo/flathub.flatpakrepo")],
    "Programme in Sandboxen (Flatpak), mit Flathub als Quelle", "LGPL-2.1-or-later",
    ["glib2", "libarchive", "curl", "libxml2", "zstd", "systemd", "polkit", "fuse3", "libxau", "ostree", "json-glib",
     "appstream", "gdk-pixbuf", "libseccomp", "gpgme", "libcap", "bubblewrap", "xdg-dbus-proxy", "wayland",
     "libselinux"],
    ["meson", "python", "python-pyparsing", "wayland-protocols", "libxslt"], style="meson",
    flags="-Dsystem_bubblewrap=/usr/bin/bwrap -Dsystem_dbus_proxy=/usr/bin/xdg-dbus-proxy -Dhttp_backend=curl "
          "-Dgir=disabled -Dgtkdoc=disabled -Ddocbook_docs=disabled -Dman=disabled -Dtests=false "
          "-Dinstalled_tests=false -Dmalcontent=disabled -Ddconf=disabled -Dselinux_module=disabled "
          "-Dsystem_helper=enabled -Dwayland_security_context=enabled -Dsystemd=enabled",
    # Flathub systemweit vorbelegen: flatpak legt die Quelle beim ersten Aufruf aus remotes.d an
    post='install -Dm644 "$SRCDIR/flathub.flatpakrepo" "$DESTDIR/etc/flatpak/remotes.d/flathub.flatpakrepo"')
# UDisks2: Laufwerke und USB-Sticks in Dolphin/Plasma anzeigen und als Benutzer einhängen (Solid spricht es über
# D-Bus an). libblockdev nur mit den Modulen, die udisks verlangt; ohne LVM, Btrfs, Multipath, Escrow und Werkzeuge.
pkg("keyutils", "1.6.3", "https://git.kernel.org/pub/scm/linux/kernel/git/dhowells/keyutils.git/snapshot/keyutils-1.6.3.tar.gz",
    "Kernel-Schlüsselring (libkeyutils)", "GPL-2.0-or-later AND LGPL-2.1-or-later", ["glibc"],
    # Das Makefile schreibt das Baudatum in libkeyutils (keyutils_build_string): SOURCE_DATE_EPOCH nehmen
    build='cd "$S"\n'
          'sed -i \'s|date -u +%F|date -u -d "@$${SOURCE_DATE_EPOCH:-1700000000}" +%F|\' Makefile\n'
          'grep -q SOURCE_DATE_EPOCH Makefile\nmake',
    package='cd "$S"\nmake NO_ARLIB=1 LIBDIR=/usr/lib USRLIBDIR=/usr/lib BINDIR=/usr/bin SBINDIR=/usr/bin '
            'DESTDIR="$DESTDIR" install', backup=["etc/request-key.conf"], rel=2)
pkg("libbytesize", "2.12", "https://github.com/storaged-project/libbytesize/releases/download/2.12/libbytesize-2.12.tar.gz",
    "Größenangaben in Bytes (libblockdev)", "LGPL-2.1-or-later", ["pcre2", "gmp", "mpfr"], ["python", "gettext"],
    style="autotools", flags="--without-python3 --without-gtk-doc --without-tools")
pkg("libnvme", "1.17.1", {"url": "https://github.com/linux-nvme/libnvme/archive/v1.17.1/libnvme-1.17.1.tar.gz",
                        "filename": "libnvme-1.17.1.tar.gz"},
    "NVMe-Verwaltung (libblockdev)", "LGPL-2.1-or-later", ["json-c", "openssl", "keyutils"], ["meson"], style="meson",
    flags="-Dpython=disabled -Dtests=false -Dexamples=false -Ddocs=false -Dlibdbus=disabled -Dliburing=disabled")
pkg("libatasmart", "0.19", "http://0pointer.de/public/libatasmart-0.19.tar.xz", "S.M.A.R.T. von ATA-Laufwerken",
    "LGPL-2.1-or-later", ["systemd"], style="autotools", flags="--disable-static")
pkg("libblockdev", "3.3.1", "https://github.com/storaged-project/libblockdev/releases/download/3.3.1/libblockdev-3.3.1.tar.gz",
    "Blockgeräte-Bibliothek (udisks)", "LGPL-2.1-or-later",
    ["glib2", "systemd", "kmod", "cryptsetup", "keyutils", "util-linux", "e2fsprogs", "libbytesize", "libnvme"],
    ["python"], style="autotools",
    flags="--sysconfdir=/etc --without-python3 --without-gtk-doc --disable-introspection --without-escrow "
          "--without-btrfs --without-dm --without-lvm --without-lvm_dbus --without-mpath --without-nvdimm "
          "--without-smart --without-smartmontools --without-tools --without-s390",
    backup=["etc/libblockdev/3/conf.d/00-default.cfg"])
pkg("udisks2", "2.10.1", "https://github.com/storaged-project/udisks/releases/download/udisks-2.10.1/udisks-2.10.1.tar.bz2",
    "Laufwerksverwaltung (UDisks2)", "GPL-2.0-or-later AND LGPL-2.0-or-later",
    ["glib2", "polkit", "libgudev", "systemd", "libblockdev", "libatasmart", "util-linux", "acl", "dosfstools",
     "e2fsprogs"], ["gettext", "libxslt"], style="autotools",
    flags="--sysconfdir=/etc --localstatedir=/var --disable-static --disable-man --disable-gtk-doc "
          "--disable-introspection --with-systemdsystemunitdir=/usr/lib/systemd/system --with-udevdir=/usr/lib/udev",
    backup=["etc/udisks2/udisks2.conf"], rel=2)
# Drucken: CUPS mit driverlosem Drucken (IPP Everywhere, AirPrint), Druckersuche über Avahi (mDNS/DNS-SD),
# Filter aus cups-filters/libcupsfilters (PDF über qpdf, Rasterung über Ghostscript)
pkg("libdaemon", "0.14", "http://0pointer.de/lennart/projects/libdaemon/libdaemon-0.14.tar.gz",
    "Hilfsbibliothek für Dienste (Avahi)", "LGPL-2.1-or-later", ["glibc"], style="autotools",
    flags="--disable-static --disable-lynx --disable-examples")
# --disable-stack-protector: sonst linkt configure libssp dazu, dessen __vsnprintf_chk unter glibc endlos läuft –
# avahi-daemon hing beim ersten Logeintrag (Stack-Schutz kommt ohnehin über die CFLAGS und glibc)
pkg("avahi", "0.8", "https://github.com/avahi/avahi/releases/download/v0.8/avahi-0.8.tar.gz",
    "mDNS/DNS-SD (Drucker und Dienste im lokalen Netz finden)", "LGPL-2.1-or-later",
    ["glib2", "dbus", "expat", "libdaemon", "systemd"], ["gettext", "intltool", "perl-xml-parser"], style="autotools",
    flags="--sysconfdir=/etc --localstatedir=/var --runstatedir=/run --disable-static --disable-libevent "
          "--disable-mono --disable-monodoc --disable-python --disable-qt3 --disable-qt4 --disable-qt5 --disable-gtk "
          "--disable-gtk3 --disable-core-docs --disable-manpages --disable-xmltoman --disable-dbm --disable-gdbm "
          "--disable-autoipd --disable-tests --enable-compat-libdns_sd --with-distro=none --disable-stack-protector "
          "--with-systemdsystemunitdir=/usr/lib/systemd/system",
    post='''install -Dm644 /dev/stdin "$DESTDIR/usr/lib/sysusers.d/avahi.conf" <<'SYS'
u avahi - "Avahi mDNS/DNS-SD" /run/avahi-daemon
SYS''', backup=["etc/avahi/avahi-daemon.conf"], rel=2)
# Namen wie drucker.local über Avahi auflösen (nsswitch: mdns_minimal vor resolve; ohne das Modul übersprungen)
pkg("nss-mdns", "0.15.1", "https://github.com/lathiat/nss-mdns/releases/download/v0.15.1/nss-mdns-0.15.1.tar.gz",
    "mDNS-Namensauflösung (.local) über Avahi", "LGPL-2.1-or-later", ["glibc", "avahi"], style="autotools",
    flags="--disable-tests")
pkg("cups", "2.4.21", "https://github.com/OpenPrinting/cups/releases/download/v2.4.21/cups-2.4.21-source.tar.gz",
    "Drucksystem (CUPS)", "Apache-2.0", ["gnutls", "dbus", "avahi", "linux-pam", "libusb", "systemd", "zlib", "acl"],
    style="autotools", dir="cups-2.4.21",
    # Verwaltung von Druckern für Mitglieder von wheel (wie sudo), ohne root-Passwort
    flags="--libdir=/usr/lib --with-rundir=/run/cups --with-system-groups='lpadmin wheel' --with-cups-user=lp "
          "--with-cups-group=lp --with-tls=gnutls --with-dnssd=avahi --enable-libusb --with-systemd=/usr/lib/systemd/system "
          "--with-docdir=/usr/share/cups/doc --disable-static",
    package='''cd "$S"
make BUILDROOT="$DESTDIR" install
rm -rf "$DESTDIR/etc/rc.d" "$DESTDIR/etc/init.d" "$DESTDIR/run"
install -Dm644 /dev/stdin "$DESTDIR/usr/lib/sysusers.d/cups.conf" <<'SYS'
g lp - -
u lp - "Drucksystem" /var/spool/cups
g lpadmin - -
SYS''',
    backup=["etc/cups/cupsd.conf", "etc/cups/cups-files.conf", "etc/cups/snmp.conf", "etc/pam.d/cups"],
    provides=["so:libcups.so.2", "so:libcupsimage.so.2"])
pkg("qpdf", "12.2.0", "https://github.com/qpdf/qpdf/releases/download/v12.2.0/qpdf-12.2.0.tar.gz",
    "PDF-Umwandlung (qpdf; Druckfilter)", "Apache-2.0", ["zlib", "libjpeg-turbo", "gnutls"], ["cmake"], style="cmake",
    flags="-DCMAKE_BUILD_TYPE=Release -DBUILD_STATIC_LIBS=OFF -DCMAKE_INSTALL_LIBDIR=lib -DBUILD_DOC=OFF")
pkg("ghostscript", "10.05.1", "https://github.com/ArtifexSoftware/ghostpdl-downloads/releases/download/gs10051/ghostscript-10.05.1.tar.xz",
    "PostScript- und PDF-Interpreter (Rasterung für Drucker)", "AGPL-3.0-or-later",
    ["fontconfig", "freetype", "libjpeg-turbo", "libpng", "libtiff", "zlib", "cups", "dejavu-fonts"],
    # mitgelieferte Kopien durch die Systembibliotheken ersetzen (wie BLFS); lcms2mt und jbig2dec bleiben gebündelt
    build='''cd "$S"
rm -rf freetype jpeg libpng zlib tiff
# GCC 15 übersetzt standardmäßig als C23; stdpre.h definiert bool noch selbst
export CFLAGS="$CFLAGS -std=gnu17"
./configure --prefix=/usr --disable-compile-inits --with-system-libtiff --without-x --disable-gtk --without-tesseract \\
  --without-libpaper --without-ijs
make
make so''',
    package='''cd "$S"
make DESTDIR="$DESTDIR" install
make DESTDIR="$DESTDIR" soinstall
install -d "$DESTDIR/usr/include/ghostscript"
install -m644 base/*.h "$DESTDIR/usr/include/ghostscript"
ln -sfn ghostscript "$DESTDIR/usr/include/ps"''', rel=2)
pkg("libcupsfilters", "2.1.2", "https://github.com/OpenPrinting/libcupsfilters/releases/download/2.1.2/libcupsfilters-2.1.2.tar.xz",
    "Druckfilter-Bibliothek (OpenPrinting)", "Apache-2.0",
    ["cups", "qpdf", "fontconfig", "freetype", "lcms2", "libjpeg-turbo", "libpng", "libtiff", "dbus", "ghostscript"],
    style="autotools", rel=2,
    flags="--disable-static --disable-poppler --disable-mutool --disable-exif --enable-dbus --with-gs-path=/usr/bin/gs "
          "--with-ippfind-path=/usr/bin/ippfind --with-test-font-path=/usr/share/fonts/dejavu/DejaVuSans.ttf")
pkg("libppd", "2.1.1", "https://github.com/OpenPrinting/libppd/releases/download/2.1.1/libppd-2.1.1.tar.xz",
    "PPD-Bibliothek (OpenPrinting)", "Apache-2.0", ["libcupsfilters", "cups", "zlib", "ghostscript"],
    style="autotools",
    flags="--disable-static --disable-pdftops --with-pdftops=gs --disable-pdftocairo --disable-acroread "
          "--disable-mutool --with-gs-path=/usr/bin/gs --with-ippfind-path=/usr/bin/ippfind --disable-ppdc-utils",
    rel=2)  # ppdc, ppdhtml, ppdi, ppdmerge, ppdpo liefert schon CUPS 2.4
pkg("cups-filters", "2.0.1", "https://github.com/OpenPrinting/cups-filters/releases/download/2.0.1/cups-filters-2.0.1.tar.xz",
    "Druckfilter für CUPS (PDF, Raster, driverlos)", "Apache-2.0", ["libcupsfilters", "libppd", "cups", "ghostscript"],
    style="autotools",
    flags="--disable-static --disable-poppler --disable-mutool --with-gs-path=/usr/bin/gs "
          "--with-ippfind-path=/usr/bin/ippfind --disable-foomatic")
pkg("xdg-user-dirs", "0.18", "https://user-dirs.freedesktop.org/releases/xdg-user-dirs-0.18.tar.gz",
    "Standardordner (Dokumente, Bilder, Musik …)", "GPL-2.0-or-later", ["glibc"], style="autotools",
    flags="--disable-documentation", backup=["etc/xdg/user-dirs.conf", "etc/xdg/user-dirs.defaults"])
pkg("hicolor-icon-theme", "0.18", "https://icon-theme.freedesktop.org/releases/hicolor-icon-theme-0.18.tar.xz",
    "Grundgerüst für Symbolthemen", "GPL-2.0-only", [], ["meson"], style="meson", arch="any")
pkg("xdg-desktop-portal", "1.22.1", "https://github.com/flatpak/xdg-desktop-portal/releases/download/1.22.1/xdg-desktop-portal-1.22.1.tar.xz",
    "Portale für Desktop-Programme (Dateidialog, Bildschirmfreigabe)", "LGPL-2.1-or-later",
    ["fuse3", "gdk-pixbuf", "json-glib", "pipewire", "dbus", "glib2", "bubblewrap", "systemd", "gst-plugins-base"],
    ["meson", "python-docutils"], style="meson",
    flags="-Dtests=disabled -Ddocumentation=disabled -Dman-pages=disabled -Dflatpak-interfaces=disabled "
          "-Dgeoclue=disabled -Dsystemd=enabled -Dsandboxed-image-validation=enabled -Dsandboxed-sound-validation=disabled",
    security=["CVE-2026-40354", "CVE-2026-55888", "CVE-2026-55889"])

# ---------------------------------------------------------------------------------------------------
# Qt 6 (Module einzeln, in /usr mit der Verzeichnisaufteilung von Fedora/Arch)
# ---------------------------------------------------------------------------------------------------
QT_URL = f"https://download.qt.io/archive/qt/{QT.rsplit('.', 1)[0]}/{QT}/submodules/"
QT_LINKS = ('cd "$DESTDIR"\ninstall -d usr/bin\n'
            '[ -f "$S/_build/user_facing_tool_links.txt" ] && while read -r l; do [ -z "$l" ] || ln -sf $l; done '
            '< "$S/_build/user_facing_tool_links.txt"\ntrue')
QTBASE_FLAGS = ("-DINSTALL_BINDIR=lib/qt6/bin -DINSTALL_PUBLICBINDIR=usr/bin -DINSTALL_LIBEXECDIR=lib/qt6 "
                "-DINSTALL_DOCDIR=share/doc/qt6 -DINSTALL_ARCHDATADIR=lib/qt6 -DINSTALL_DATADIR=share/qt6 "
                "-DINSTALL_INCLUDEDIR=include/qt6 -DINSTALL_MKSPECSDIR=lib/qt6/mkspecs "
                "-DINSTALL_EXAMPLESDIR=share/doc/qt6/examples -DINSTALL_SYSCONFDIR=/etc/xdg "
                "-DFEATURE_journald=ON -DFEATURE_openssl_linked=ON -DFEATURE_system_sqlite=ON "
                "-DFEATURE_system_xcb_xinput=ON -DFEATURE_no_direct_extern_access=ON -DFEATURE_dbus_linked=ON "
                "-DFEATURE_cups=ON -DFEATURE_libproxy=OFF -DFEATURE_vulkan=ON -DFEATURE_xcb=ON "
                "-DFEATURE_system_harfbuzz=ON -DFEATURE_system_freetype=ON -DFEATURE_system_pcre2=ON "
                "-DFEATURE_system_zlib=ON -DFEATURE_system_png=ON -DFEATURE_system_jpeg=ON -DFEATURE_icu=ON "
                "-DQT_BUILD_TESTS=OFF -DQT_BUILD_EXAMPLES=OFF")


def qt(mod, deps, summary, flags="", mk=(), provides=(), rel=1):
    pkg(f"qt6-{mod.removeprefix('qt')}", QT, f"{QT_URL}{mod}-everywhere-src-{QT}.tar.xz", summary,
        "LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only", deps, ["cmake", "ninja", "pkgconf"] + list(mk),
        style="cmake", flags=("-DQT_BUILD_TESTS=OFF -DQT_BUILD_EXAMPLES=OFF -DQT_GENERATE_SBOM=OFF " + flags).strip(),
        post=QT_LINKS,
        provides=provides, rel=rel)


qt("qtbase", ["glibc", "gcc", "zlib", "zstd", "pcre2", "icu", "glib2", "dbus", "openssl", "sqlite", "systemd",
              "harfbuzz", "freetype", "fontconfig", "libpng", "libjpeg-turbo", "brotli", "double-conversion",
              "md4c", "libb2", "mesa", "libdrm", "libinput", "mtdev", "libxkbcommon", "libx11", "libxcb",
              "xcb-util-wm", "xcb-util-image", "xcb-util-keysyms", "xcb-util-renderutil", "xcb-util-cursor",
              "libxi", "libxrender", "libxext", "libxkbcommon", "vulkan-loader", "cups"],
   "Qt 6 Basis (Core, Gui, Widgets, Network, DBus, Sql …)", QTBASE_FLAGS, mk=["vulkan-headers", "perl", "python"],
   provides=["qt6-base", "so:libQt6Core.so.6", "so:libQt6Gui.so.6", "so:libQt6Widgets.so.6"], rel=2)
PKGS[-1]["flags"] = QTBASE_FLAGS  # qtbase legt die Verzeichnisse fest, die anderen Module erben sie
qt("qtshadertools", ["qt6-base"], "Qt 6 Shader-Werkzeuge")
qt("qtsvg", ["qt6-base"], "Qt 6 SVG")
qt("qtimageformats", ["qt6-base", "libwebp", "libtiff"], "Qt 6 Bildformate (WebP, TIFF …)")
qt("qtdeclarative", ["qt6-base", "qt6-svg"], "Qt 6 QML und Qt Quick", mk=["qt6-shadertools", "python"])
qt("qtwayland", ["qt6-base", "qt6-declarative", "wayland", "libxkbcommon"], "Qt 6 Wayland", mk=["wayland-protocols"])
qt("qt5compat", ["qt6-base", "qt6-declarative", "icu"], "Qt 6 Qt5-Kompatibilitätsmodule", mk=["qt6-shadertools"])
qt("qttools", ["qt6-base", "qt6-declarative"], "Qt 6 Werkzeuge (Designer, Linguist, qdbus)",
   "-DFEATURE_clang=OFF -DFEATURE_clangcpp=OFF -DFEATURE_assistant=OFF")
qt("qttranslations", ["qt6-base"], "Qt 6 Übersetzungen", mk=["qt6-tools"])
qt("qtpositioning", ["qt6-base", "qt6-declarative"], "Qt 6 Ortung")
qt("qtlocation", ["qt6-base", "qt6-declarative", "qt6-positioning"], "Qt 6 Karten (Location)", mk=["qt6-shadertools"])
qt("qtsensors", ["qt6-base", "qt6-declarative"], "Qt 6 Sensoren (Bildschirmdrehung)")
qt("qtwebsockets", ["qt6-base", "qt6-declarative"], "Qt 6 WebSockets")
qt("qtwebchannel", ["qt6-base", "qt6-declarative", "qt6-websockets"], "Qt 6 WebChannel")
qt("qtmultimedia", ["qt6-base", "qt6-declarative", "qt6-shadertools", "ffmpeg", "pulseaudio", "alsa-lib", "libva"],
   "Qt 6 Multimedia (FFmpeg-Backend)", "-DFEATURE_gstreamer=OFF -DFEATURE_ffmpeg=ON -DFEATURE_pulseaudio=ON")
qt("qtspeech", ["qt6-base", "qt6-declarative", "qt6-multimedia"], "Qt 6 Sprachausgabe",
   "-DFEATURE_flite=OFF -DFEATURE_speechd=OFF")
qt("qtquicktimeline", ["qt6-base", "qt6-declarative"], "Qt 6 Quick Timeline")
qt("qtnetworkauth", ["qt6-base"], "Qt 6 OAuth")
pkg("double-conversion", "3.3.1", {"url": "https://github.com/google/double-conversion/archive/v3.3.1/double-conversion-3.3.1.tar.gz"},
    "Gleitkomma-Konvertierung", "BSD-3-Clause", ["gcc"], ["cmake"], style="cmake", flags="-DBUILD_SHARED_LIBS=ON")
pkg("md4c", "0.5.3", {"url": "https://github.com/mity/md4c/archive/release-0.5.3/md4c-0.5.3.tar.gz"},
    "Markdown-Parser", "MIT", ["glibc"], ["cmake"], style="cmake")
pkg("libb2", "0.98.1", "https://github.com/BLAKE2/libb2/releases/download/v0.98.1/libb2-0.98.1.tar.gz",
    "BLAKE2-Hash", "CC0-1.0", ["glibc"], style="autotools", flags="--enable-native=no --enable-openmp=no")

# ---------------------------------------------------------------------------------------------------
# KDE Frameworks 6
# ---------------------------------------------------------------------------------------------------
KF_URL = f"https://download.kde.org/stable/frameworks/{KF.rsplit('.', 1)[0]}/"
KDE_MK = ["extra-cmake-modules", "qt6-tools", "cmake", "ninja", "pkgconf", "gettext"]

pkg("extra-cmake-modules", KF, [KF_URL + f"extra-cmake-modules-{KF}.tar.xz",
                                nox(BLFS_PATCH + f"extra-cmake-modules-{KF}-upstream_fix-1.patch")],
    "Zusätzliche CMake-Module (KDE)", "BSD-3-Clause", ["cmake"], ["qt6-base", "qt6-tools"], arch="any",
    dir=f"extra-cmake-modules-{KF}", style="cmake",
    pre=f"patch -Np1 -i ../extra-cmake-modules-{KF}-upstream_fix-1.patch\n"
        "sed -i '/\"lib64\"/s/64//' kde-modules/KDEInstallDirsCommon.cmake\n"
        "sed -e '/PACKAGE_INIT/i set(SAVE_PACKAGE_PREFIX_DIR \"${PACKAGE_PREFIX_DIR}\")' "
        "-e '/^include/a set(PACKAGE_PREFIX_DIR \"${SAVE_PACKAGE_PREFIX_DIR}\")' -i ECMConfig.cmake.in",
    flags="-DBUILD_WITH_QT6=ON -DBUILD_HTML_DOCS=OFF -DBUILD_MAN_DOCS=OFF -DBUILD_QTHELP_DOCS=OFF")


def kde(name, version, base, deps, summary, flags="", mk=(), license="LGPL-2.1-or-later", **kw):
    pkg(name, version, f"{base}{name}-{version}.tar.xz", summary, license, list(deps), KDE_MK + list(mk),
        style="cmake", flags=(KDE_FLAGS + " " + flags).strip(), **kw)


def kf(name, deps, summary, flags="", mk=(), **kw):
    kde(name, KF, KF_URL, ["qt6-base"] + list(deps), summary, flags, mk, **kw)


QB, QD, QW, QS = "qt6-base", "qt6-declarative", "qt6-wayland", "qt6-svg"
kf("breeze-icons", [QS], "Breeze-Symbole", "-DBINARY_ICONS_RESOURCE=OFF", mk=["python"], arch="any")
kf("attica", [], "Open Collaboration Services (KNewStuff)")
kf("karchive", ["zlib", "bzip2", "xz", "zstd", "openssl"], "Archive lesen und schreiben")
kf("kcodecs", [], "Text-Kodierungen", mk=["gperf"])
kf("kconfig", [QD], "Konfigurationssystem")
kf("kcoreaddons", [QD], "Kernfunktionen (KCoreAddons)")
kf("kdbusaddons", [], "D-Bus-Hilfen")
kf("kdnssd", [], "Netzwerkdienste finden (DNS-SD)")
kf("kguiaddons", [QW, "wayland"], "GUI-Hilfen", mk=["plasma-wayland-protocols", "wayland-protocols"])
kf("ki18n", [QD, "iso-codes"], "Übersetzungen (gettext)", mk=["python"])
kf("kidletime", [QW, "wayland", "libxcb", "libxext", "libxscrnsaver"], "Leerlauferkennung",
   mk=["plasma-wayland-protocols", "wayland-protocols"], rel=2)
kf("kimageformats", ["karchive", "libraw", "libavif", "libjxl"], "Zusätzliche Bildformate (PSD, XCF, RAW, EXR …)",
   "-DKIMAGEFORMATS_HEIF=OFF", rel=2)
kf("kitemmodels", [QD], "Datenmodelle")
kf("kitemviews", [], "Listen- und Baumansichten")
kf("kplotting", [], "Diagramme")
kf("kwidgetsaddons", [], "Zusätzliche Bedienelemente")
kf("kwindowsystem", [QD, QW, "libx11", "libxfixes", "xcb-util-keysyms"], "Fensterverwaltung",
   mk=["plasma-wayland-protocols", "wayland-protocols"])
kf("solid", [QD, "systemd", "upower", "util-linux"], "Hardware-Erkennung", mk=["flex", "bison"])
kf("networkmanager-qt", ["networkmanager"], "Qt-Anbindung an NetworkManager")
kf("bluez-qt", [QD], "Qt-Anbindung an BlueZ")
kf("modemmanager-qt", ["modemmanager"], "Qt-Anbindung an ModemManager")
kf("sonnet", [QD, "hunspell"], "Rechtschreibprüfung")
kf("threadweaver", [], "Nebenläufigkeit")
kf("kauth", ["kcoreaddons", "kwindowsystem", "polkit-qt6"], "Rechteverwaltung (polkit)")
kf("kcompletion", ["kconfig", "kwidgetsaddons", "kcodecs"], "Autovervollständigung")
kf("kcrash", ["kcoreaddons", "kwindowsystem"], "Absturzbehandlung")
kf("kdoctools", ["karchive", "ki18n", "libxslt", "libxml2", "docbook-xml", "docbook-xsl-nons"], "DocBook-Handbücher",
   mk=["perl-uri"], rel=2)
kf("kpty", ["kcoreaddons", "ki18n"], "Pseudo-Terminals")
kf("kunitconversion", ["ki18n", "kconfig"], "Einheitenumrechnung")
kf("kcolorscheme", ["kconfig", "kguiaddons", "ki18n"], "Farbschemata")
kf("kconfigwidgets", ["kcodecs", "kconfig", "kcolorscheme", "kcoreaddons", "kguiaddons", "ki18n", "kwidgetsaddons"],
   "Einstellungs-Bedienelemente")
kf("kservice", ["kconfig", "kcoreaddons", "ki18n", "kdbusaddons"], "Dienste und Programme finden", mk=["kdoctools", "flex", "bison"])
kf("kglobalaccel", ["kconfig", "kcoreaddons", "kdbusaddons", "kwindowsystem"], "Globale Tastenkürzel")
kf("kpackage", ["karchive", "kcoreaddons", "ki18n"], "Pakete für Plasma-Erweiterungen", mk=["kdoctools"])
kf("kdesu", ["kcoreaddons", "ki18n", "kpty", "kconfig"], "Programme mit anderen Rechten starten")
kf("kiconthemes", ["karchive", "kcolorscheme", "kconfigwidgets", "ki18n", "kwidgetsaddons", "breeze-icons", QS, QD],
   "Symbolthemen")
kf("knotifications", ["kconfig", "libcanberra", QD], "Benachrichtigungen")
kf("kjobwidgets", ["kcoreaddons", "kwidgetsaddons", "knotifications"], "Fortschrittsanzeigen")
kf("ktextwidgets", ["kcompletion", "kconfig", "kconfigwidgets", "ki18n", "kwidgetsaddons", "sonnet", "kcolorscheme",
                    "qt6-speech"],
   "Textbearbeitung", rel=2)
kf("kxmlgui", ["kconfig", "kconfigwidgets", "kcoreaddons", "kglobalaccel", "kguiaddons", "ki18n", "kiconthemes",
               "kitemviews", "kwidgetsaddons"], "Menüs und Werkzeugleisten")
kf("kbookmarks", ["kconfig", "kconfigwidgets", "kcoreaddons", "kwidgetsaddons", "kxmlgui"], "Lesezeichen")
kf("kwallet", ["kconfig", "kcoreaddons", "kdbusaddons", "ki18n", "knotifications", "kwidgetsaddons", "kwindowsystem",
               "kcolorscheme", "kcrash", "libgcrypt", "libsecret", "qca"], "Passwortspeicher (KWallet)", mk=["kdoctools"])
kf("kded", ["kconfig", "kcoreaddons", "kcrash", "kdbusaddons", "kservice"], "KDE-Hintergrunddienst", mk=["kdoctools"])
kf("kio", ["karchive", "kauth", "kbookmarks", "kcompletion", "kconfig", "kcoreaddons", "kcrash", "kdbusaddons",
           "kguiaddons", "ki18n", "kiconthemes", "kitemviews", "kjobwidgets", "knotifications", "kservice",
           "ktextwidgets", "kwidgetsaddons", "kwindowsystem", "solid", "kded", "kwallet", "libxml2", "libxslt",
           "acl", "util-linux", "kdoctools"], "Netzwerk- und Dateizugriff (KIO)", mk=["kdoctools"], rel=3)
kf("kdeclarative", ["kconfig", "kglobalaccel", "kguiaddons", "ki18n", "kwidgetsaddons", QD], "QML-Erweiterungen", rel=2)
kf("kcmutils", ["kconfigwidgets", "kcoreaddons", "kguiaddons", "ki18n", "kio", "kitemviews", "kxmlgui", "kdeclarative"],
   "Einstellungsmodule (KCM)")
kf("kirigami", [QD, QS, "qt6-shadertools"], "Kirigami-Bedienelemente")
kf("syndication", ["kcodecs"], "RSS/Atom")
kf("knewstuff", ["attica", "karchive", "kconfig", "kcoreaddons", "ki18n", "kpackage", "kwidgetsaddons", "kirigami",
                 "syndication", "kio"], "Erweiterungen herunterladen (KNewStuff)")
kf("frameworkintegration", ["kcolorscheme", "kconfig", "kiconthemes", "knewstuff", "knotifications", "kwidgetsaddons"],
   "Integration der Frameworks in den Desktop")
kf("kparts", ["kio", "kxmlgui", "kconfig", "kcoreaddons", "ki18n", "kiconthemes", "kjobwidgets", "kservice",
              "ktextwidgets", "kwidgetsaddons"], "Eingebettete Komponenten")
kf("syntax-highlighting", [QD], "Syntaxhervorhebung", mk=["perl"])
kf("ktexteditor", ["karchive", "kconfig", "kguiaddons", "ki18n", "kio", "kparts", "sonnet", "syntax-highlighting",
                   "kauth", "kcolorscheme", QD, "editorconfig", "qt6-speech"], "Texteditor-Komponente", rel=2)
kf("kcontacts", ["kcoreaddons", "ki18n", "kconfig", "kcodecs", "iso-codes"], "Kontakte (vCard)")
kf("kpeople", ["kcoreaddons", "kwidgetsaddons", "ki18n", "kitemviews", "kcontacts", QD], "Personen-Metakontakte")
kf("kfilemetadata", ["karchive", "kcoreaddons", "kconfig", "ki18n", "kcodecs", "taglib", "exiv2", "ffmpeg", "attr"],
   "Datei-Metadaten")
kf("baloo", ["kfilemetadata", "kcoreaddons", "kconfig", "kdbusaddons", "ki18n", "kidletime", "solid", "kcrash", "kio",
             "lmdb", QD], "Dateisuche (Baloo)")
kf("krunner", ["kconfig", "kcoreaddons", "ki18n", "kitemmodels", "kwindowsystem"], "Schnellstart-Suche (KRunner)")
kf("prison", [QD, "qt6-multimedia", "libqrencode", "zxing-cpp"], "Strich- und QR-Codes", rel=2)
kf("qqc2-desktop-style", ["kirigami", "kcolorscheme", "kconfig", "kiconthemes", "sonnet", QD], "Qt-Quick-Stil des Desktops")
kf("kholidays", [QD], "Feiertage")
kf("purpose", ["kconfig", "kcoreaddons", "ki18n", "kio", "kirigami", "knotifications", "kservice", "prison"],
   "Teilen-Funktion")
kf("kcalendarcore", ["libical", QD], "Kalenderdaten (iCalendar)")
kf("kquickcharts", [QD, "qt6-shadertools"], "Diagramme für Qt Quick", rel=2)
kf("knotifyconfig", ["kcompletion", "kconfig", "ki18n", "kio", "knotifications", "libcanberra"],
   "Einstellungen für Benachrichtigungen")
kf("kdav", ["kcoreaddons", "ki18n", "kio"], "WebDAV-Kalender und -Kontakte")
kf("kstatusnotifieritem", ["kwindowsystem"], "Symbole im Systemabschnitt der Kontrollleiste")
kf("ksvg", ["karchive", "kconfig", "kcolorscheme", "kcoreaddons", "kguiaddons", "kirigami", QS], "SVG-Themen")
kf("ktexttemplate", [QD], "Textvorlagen")
kf("kuserfeedback", [QD], "Freiwillige Nutzungsstatistik (standardmäßig aus)", mk=["qt6-tools"])

# Abhängigkeiten außerhalb der Frameworks, die Frameworks und Plasma benötigen
pkg("plasma-wayland-protocols", "1.18.0",
    "https://download.kde.org/stable/plasma-wayland-protocols/plasma-wayland-protocols-1.18.0.tar.xz",
    "Wayland-Protokolle von Plasma", "LGPL-2.1-or-later", [], ["extra-cmake-modules", "cmake"], style="cmake", arch="any")
pkg("polkit-qt6", "0.200.0", "https://download.kde.org/stable/polkit-qt-1/polkit-qt-1-0.200.0.tar.xz",
    "Qt-Anbindung für polkit", "LGPL-2.1-or-later", ["polkit", QB], ["cmake", "ninja"], style="cmake",
    flags="-DQT_MAJOR_VERSION=6 -Wno-dev")
pkg("qca", "2.3.10", "https://download.kde.org/stable/qca/2.3.10/qca-2.3.10.tar.xz", "Qt-Kryptographie (QCA)",
    "LGPL-2.1-or-later", [QB, "qt6-5compat", "openssl", "libgcrypt", "ca-certificates"], ["cmake", "ninja"], style="cmake",
    pre="sed -i 's@cert.pem@certs/ca-bundle.crt@' CMakeLists.txt",
    flags="-DQT6=ON -DBUILD_WITH_QT6=ON -DQCA_INSTALL_IN_QT_PREFIX=ON -DQCA_MAN_INSTALL_DIR:PATH=/usr/share/man "
          "-DBUILD_TESTS=OFF -DQCA_FEATURE_INSTALL_DIR=/usr/lib/qt6/mkspecs/features")
pkg("qcoro", "0.12.0", {"url": "https://github.com/danvratil/qcoro/archive/v0.12.0/qcoro-0.12.0.tar.gz"},
    "C++-Koroutinen für Qt", "MIT", [QB, QD, "qt6-websockets"], ["cmake", "ninja"], style="cmake",
    flags="-DQCORO_BUILD_EXAMPLES=OFF -DBUILD_SHARED_LIBS=ON -DUSE_QT_VERSION=6")
pkg("phonon", "4.12.0", "https://download.kde.org/stable/phonon/4.12.0/phonon-4.12.0.tar.xz", "Multimedia-Schnittstelle (Phonon)",
    "LGPL-2.1-or-later", [QB, "qt6-5compat", "glib2", "pulseaudio"], KDE_MK, style="cmake",
    flags="-DPHONON_BUILD_QT5=OFF -DPHONON_BUILD_QT6=ON -Wno-dev")
pkg("pulseaudio-qt", "1.7.0", "https://download.kde.org/stable/pulseaudio-qt/pulseaudio-qt-1.7.0.tar.xz",
    "Qt-Anbindung für PulseAudio/PipeWire", "LGPL-2.1-or-later", [QB, "pulseaudio"], KDE_MK, style="cmake",
    flags=KDE_FLAGS + " -DCMAKE_SKIP_INSTALL_RPATH=ON")
pkg("kirigami-addons", "1.9.0", "https://download.kde.org/stable/kirigami-addons/kirigami-addons-1.9.0.tar.xz",
    "Zusätzliche Kirigami-Bedienelemente", "LGPL-2.1-or-later",
    ["kirigami", "ki18n", "kconfig", "kcoreaddons", "kglobalaccel", "kguiaddons", QD], KDE_MK, style="cmake",
    flags=KDE_FLAGS)
pkg("hunspell", "1.7.6", "https://github.com/hunspell/hunspell/releases/download/v1.7.6/hunspell-1.7.6.tar.gz",
    "Rechtschreibprüfung (Hunspell)", "MPL-1.1 OR GPL-2.0-or-later OR LGPL-2.1-or-later", ["gcc", "readline", "ncurses"],
    style="autotools", flags="--with-ui --with-readline")
pkg("editorconfig", "0.12.11", {"url": "https://github.com/editorconfig/editorconfig-core-c/archive/v0.12.11/editorconfig-core-c-0.12.11.tar.gz"},
    "EditorConfig-Bibliothek", "BSD-2-Clause", ["pcre2"], ["cmake"], style="cmake", flags="-DBUILD_DOCUMENTATION=OFF",
    security=["CVE-2026-40489"])
pkg("libavif", "1.3.0", {"url": "https://github.com/AOMediaCodec/libavif/archive/v1.3.0/libavif-1.3.0.tar.gz"},
    "AVIF-Bilder", "BSD-2-Clause", ["libaom", "dav1d", "libpng", "libjpeg-turbo"], ["cmake", "ninja"], style="cmake",
    flags="-DAVIF_CODEC_AOM=SYSTEM -DAVIF_CODEC_DAV1D=SYSTEM -DAVIF_BUILD_APPS=OFF -DAVIF_LIBYUV=OFF")
pkg("highway", "1.3.0", {"url": "https://github.com/google/highway/archive/1.3.0/highway-1.3.0.tar.gz"},
    "SIMD-Bibliothek (für JPEG XL)", "Apache-2.0 OR BSD-3-Clause", ["gcc"], ["cmake", "ninja"], style="cmake",
    flags="-DBUILD_SHARED_LIBS=ON -DHWY_ENABLE_TESTS=OFF -DHWY_ENABLE_EXAMPLES=OFF -DHWY_ENABLE_CONTRIB=ON")
pkg("libjxl", "0.13.0", {"url": "https://github.com/libjxl/libjxl/archive/v0.13.0/libjxl-0.13.0.tar.gz"},
    "JPEG-XL-Bilder", "BSD-3-Clause", ["highway", "brotli", "lcms2", "libpng", "libjpeg-turbo", "giflib", "libwebp"],
    ["cmake", "ninja", "python"], style="cmake",
    flags="-DJPEGXL_ENABLE_TOOLS=ON -DJPEGXL_ENABLE_PLUGINS=OFF -DJPEGXL_ENABLE_BENCHMARK=OFF -DJPEGXL_ENABLE_EXAMPLES=OFF "
          "-DJPEGXL_ENABLE_MANPAGES=OFF -DJPEGXL_ENABLE_SJPEG=OFF -DJPEGXL_ENABLE_SKCMS=OFF -DJPEGXL_FORCE_SYSTEM_BROTLI=ON "
          "-DJPEGXL_FORCE_SYSTEM_HWY=ON -DJPEGXL_FORCE_SYSTEM_LCMS2=ON -DJPEGXL_ENABLE_JPEGLI=OFF -DBUILD_TESTING=OFF "
          "-DJPEGXL_ENABLE_OPENEXR=OFF -DJPEGXL_ENABLE_DOXYGEN=OFF",
    security=["CVE-2025-12474", "CVE-2026-1837", "CVE-2026-52584", "CVE-2026-82522"])

# ---------------------------------------------------------------------------------------------------
# Plasma 6
# ---------------------------------------------------------------------------------------------------
PL_URL = f"https://download.kde.org/stable/plasma/{PLASMA}/"


def pl(name, deps, summary, flags="", mk=(), license="GPL-2.0-or-later", **kw):
    kde(name, PLASMA, PL_URL, [QB] + list(deps), summary, flags, mk, license, **kw)


KF_GUI = ["kconfig", "kcoreaddons", "ki18n", "kwidgetsaddons", "kiconthemes", "kxmlgui", "kio", "kdbusaddons",
          "kcrash", "knotifications", "kwindowsystem", "kservice", "kglobalaccel", "kcmutils", "kirigami", QD]
pl("kdecoration", ["ki18n", "kcoreaddons"], "Fensterdekorationen (Bibliothek)")
pl("libkscreen", [QW, "wayland", "libxcb", "kconfig"], "Bildschirmverwaltung (Bibliothek)",
   mk=["plasma-wayland-protocols", "wayland-protocols"])
pl("libksysguard", ["kauth", "kconfig", "kcoreaddons", "ki18n", "kiconthemes", "kio", "kpackage", "kservice",
                    "kwindowsystem", "kglobalaccel", "knewstuff", "libnl", "lm-sensors", "libpcap", "zlib", "libcap",
                    "qt6-websockets"], "Systemüberwachung (Bibliothek)")
pl("breeze", ["kdecoration", "kcolorscheme", "kconfig", "kcoreaddons", "kguiaddons", "ki18n", "kiconthemes",
              "kwindowsystem", "kcmutils", "kirigami", "frameworkintegration"], "Breeze-Stil und -Dekoration",
   "-DBUILD_QT5=OFF -DBUILD_QT6=ON")
pl("layer-shell-qt", [QW, "wayland"], "Wayland-Layer-Shell für Qt", mk=["wayland-protocols"])
pl("plasma-activities", ["kcoreaddons", "kconfig", "kwindowsystem", QD], "Aktivitäten (Bibliothek)", mk=["boost"])
pl("libplasma", ["karchive", "kconfig", "kcoreaddons", "kglobalaccel", "kguiaddons", "ki18n", "kiconthemes", "kio",
                 "kirigami", "knotifications", "kpackage", "ksvg", "kwindowsystem", "plasma-activities", "kcmutils",
                 "kdeclarative", QW, "mesa"], "Plasma-Bibliothek", mk=["plasma-wayland-protocols", "kdoctools"])
pl("kscreenlocker", ["kcrash", "kglobalaccel", "ki18n", "kidletime", "knotifications", "kservice", "kwindowsystem",
                     "kxmlgui", "libplasma", "layer-shell-qt", "linux-pam", "kcmutils", "ksvg", "libxcursor"],
   "Bildschirmsperre", rel=2)
pl("kinfocenter", KF_GUI + ["kdeclarative", "libplasma", "pciutils", "mesa"], "Systeminformationen")
pl("kglobalacceld", ["kglobalaccel", "kconfig", "kcrash", "kdbusaddons", "kwindowsystem", "kio", "kservice",
                     "kjobwidgets", "xcb-util-keysyms", "libxkbcommon"], "Dienst für globale Tastenkürzel")
pl("kwayland", [QW, "wayland"], "Qt-Anbindung für Wayland (Plasma)", mk=["plasma-wayland-protocols", "wayland-protocols"],
   license="LGPL-2.1-or-later")
pl("aurorae", ["kdecoration", "libplasma", "kcmutils", "knewstuff", "ksvg", QD], "Themen-Fensterdekoration")
pl("kwin", KF_GUI + ["kdecoration", "kwayland", "libplasma", "kscreenlocker", "breeze", "kauth", "kcolorscheme",
                     "kconfigwidgets", "kguiaddons", "kidletime", "knewstuff", "kpackage", "ksvg", "plasma-activities",
                     "kglobalacceld", "libdisplay-info", "libinput", "libxkbcommon", "mesa", "libdrm", "lcms2",
                     "libepoxy", "pipewire", "libcanberra", "xwayland", "libxcvt", "hwdata", "qt6-sensors",
                     "qt6-5compat", "qt6-shadertools", "wayland", "libxcb", "xcb-util-keysyms", "xcb-util-wm",
                     "xcb-util-cursor", "libxi", "libx11", "systemd", "libcap", "qt6-tools"],
   "Fenstermanager und Wayland-Compositor (KWin)", mk=["plasma-wayland-protocols", "wayland-protocols", "kdoctools"],
   # KWIN_BUILD_X11 schaltet auch Xwayland ab; plasma-kwin_wayland.service startet kwin_wayland_wrapper --xwayland
   # CAP_SYS_NICE: KWin setzt seinen Render-Thread selbst auf Echtzeit-Priorität (flüssigere Bildausgabe unter Last)
   scripts={k: "setcap cap_sys_nice+ep /usr/bin/kwin_wayland || echo 'kwin: setcap fehlgeschlagen' >&2"
            for k in ("post_install", "post_upgrade")},
   rel=4)
pl("plasma5support", ["kconfig", "kcoreaddons", "ki18n", "kio", "kguiaddons", "kservice", "knotifications", "solid",
                      "kidletime", "libksysguard", "plasma-activities", "kholidays", "libplasma"],
   "Kompatibilität für ältere Plasma-Datenquellen")
pl("plasma-activities-stats", ["plasma-activities", "kconfig"], "Nutzungsstatistik der Aktivitäten (lokal)")
pl("kpipewire", ["pipewire", "ffmpeg", "libva", "libdrm", "mesa", "kcoreaddons", "ki18n", QD, "libepoxy"],
   "PipeWire-Bildschirmaufnahme (Plasma)", mk=["plasma-wayland-protocols", "wayland-protocols"])
pl("plasma-workspace", KF_GUI + ["libplasma", "kscreenlocker", "kwin", "layer-shell-qt", "plasma5support", "kpipewire",
                                 "libkscreen", "libksysguard", "plasma-activities", "plasma-activities-stats",
                                 "krunner", "ktexteditor", "baloo", "kfilemetadata", "kholidays", "prison",
                                 "kuserfeedback", "kpeople", "knewstuff", "kparts", "kstatusnotifieritem",
                                 "kunitconversion", "kidletime", "kdeclarative", "knotifyconfig", "kquickcharts",
                                 "ksvg", "kwallet", "phonon", "qt6-5compat", "qt6-positioning", "qt6-location", "qt6-svg",
                                 "libcanberra", "libxcursor", "libxtst", "libsm", "libice", "libxft", "libxrender",
                                 "xrdb", "xprop", "xset", "iso-codes", "icu", "zlib", "qcoro", "kirigami-addons",
                                 "accountsservice"],
   "Plasma-Arbeitsbereich (Kontrollleiste, Anmeldung, Sitzung)", mk=["plasma-wayland-protocols", "wayland-protocols",
                                                                      "kdoctools"],
   flags="-DINSTALL_SDDM_WAYLAND_SESSION=ON -DGLIBC_LOCALE_GEN=OFF")
pl("kmenuedit", ["kxmlgui", "kio", "ki18n", "kiconthemes", "kglobalaccel", "sonnet", "kdbusaddons"], "Menü-Editor",
   mk=["kdoctools"])
pl("kscreen", ["libkscreen", "kcmutils", "kdeclarative", "ki18n", "kxmlgui", "layer-shell-qt", "libplasma",
               "plasma5support", "qt6-sensors", "ksvg", "kglobalaccel"], "Bildschirmeinstellungen")
pl("kwallet-pam", ["kwallet", "linux-pam", "libgcrypt", "socat"], "KWallet beim Anmelden öffnen")
pl("kwrited", ["kpty", "knotifications", "kdbusaddons", "kcoreaddons", "ki18n"], "Terminal-Nachrichten (wall)")
pl("milou", ["krunner", "libplasma", "kitemmodels", "ki18n", QD], "Suchoberfläche")
pl("plasma-pa", ["pulseaudio-qt", "kcoreaddons", "kdeclarative", "kglobalaccel", "ki18n", "knotifications",
                 "kstatusnotifieritem", "libcanberra", "libplasma", "pulseaudio", "ksvg", "kcmutils", "kdbusaddons"],
   "Lautstärkeregelung", mk=["kdoctools"])
pl("plasma-nm", ["networkmanager-qt", "modemmanager-qt", "kcolorscheme", "kcompletion", "kcoreaddons",
                 "kdbusaddons", "kio", "ki18n", "knotifications", "kservice", "solid", "kwallet", "kwidgetsaddons",
                 "kwindowsystem", "kcmutils", "ksvg", "libplasma", "kirigami", "qca", "qcoro", "prison",
                 "networkmanager"],
   # OpenConnect-Plugin braucht QtWebEngine (nicht gebaut); openconnect gibt es als Befehl, siehe unten
   "Netzwerk-Applet und Einstellungen (WLAN, VPN)", "-DBUILD_OPENCONNECT=OFF")
pl("bluedevil", ["bluez-qt", "bluez", "kcoreaddons", "kdbusaddons", "ki18n", "kjobwidgets", "kcmutils", "kio",
                 "knotifications", "kservice", "ksvg", "kwidgetsaddons", "kwindowsystem", "libplasma", "kirigami",
                 "shared-mime-info"],
   "Bluetooth-Applet und Einstellungen", mk=["kdoctools"])
pl("polkit-kde-agent-1", ["polkit-qt6", "kcoreaddons", "kcrash", "kdbusaddons", "ki18n", "kwidgetsaddons",
                          "kwindowsystem", "kiconthemes", "knotifications", QD], "Passwortabfrage für polkit")
pl("powerdevil", ["plasma-workspace", "kauth", "kcmutils", "kidletime", "knotifyconfig", "solid", "libkscreen", "upower",
                  "plasma-activities", "kirigami", "kglobalaccel", "kcrash", "libplasma"], "Energieverwaltung",
   mk=["kdoctools"])
pl("plasma-desktop", ["plasma-workspace", "kcmutils", "attica", "knewstuff", "kpeople", "libxkbfile",
                      "xkeyboard-config", "libwacom", "libinput", "accountsservice", "kirigami-addons", "kglobalacceld",
                      "plasma-activities-stats", "baloo", "krunner", "kitemmodels", "qqc2-desktop-style", "ksvg",
                      "libcanberra", "kpipewire", "xf86-input-libinput", "xf86-input-evdev", "xorg-server",
                      "libxi", "libxcursor", "libx11", "polkit-kde-agent-1", "breeze", "kmenuedit", "kscreen",
                      "powerdevil", "plasma-pa", "kde-cli-tools", "systemsettings", "kactivitymanagerd",
                      "plasma-integration", "xdg-desktop-portal-kde", "milou", "kinfocenter"],
   "Plasma-Desktop", mk=["kdoctools", "wayland-protocols", "plasma-wayland-protocols", "boost"])
# Die Plasma-Komponenten werden vor plasma-desktop gebaut; plasma-desktop zieht sie als Laufzeitabhängigkeit nach
pl("ksshaskpass", ["kwallet", "kcoreaddons", "ki18n", "kwidgetsaddons"], "SSH-Passwortabfrage über KWallet",
   mk=["kdoctools"])
pl("sddm-kcm", ["kauth", "kcmutils", "kconfig", "kcoreaddons", "ki18n", "kio", "knewstuff", "kxmlgui", "kirigami"],
   "Einstellungsmodul für SDDM")
pl("kactivitymanagerd", ["plasma-activities", "kio", "kglobalaccel", "kxmlgui", "kcrash", "kconfig", "kcoreaddons",
                         "ki18n", "kwindowsystem"], "Aktivitäten-Dienst", mk=["boost"])
pl("plasma-integration", ["breeze", "frameworkintegration", "kio", "kiconthemes", "kxmlgui", "kwayland",
                          "qqc2-desktop-style", "kstatusnotifieritem", QW, "kguiaddons", "kcolorscheme"],
   "Integration von Qt-Programmen in Plasma", "-DBUILD_QT5=OFF -DBUILD_QT6=ON",
   mk=["plasma-wayland-protocols", "wayland-protocols"], license="LGPL-2.1-or-later")
pl("xdg-desktop-portal-kde", ["kwayland", "kio", "kirigami", "kglobalaccel", "knotifications", "kstatusnotifieritem",
                              "kwindowsystem", "libplasma", QW, "libxkbcommon", "xdg-desktop-portal", "kiconthemes",
                              "kcoreaddons", "ki18n", "kservice", "kwidgetsaddons"],
   "Portale für Plasma (Dateidialog, Bildschirmfreigabe)", mk=["plasma-wayland-protocols", "wayland-protocols"],
   license="LGPL-2.0-or-later", rel=2)
pl("print-manager", KF_GUI + ["libplasma", "cups", "kitemmodels", "kconfigwidgets"],
   "Druckerverwaltung (Systemeinstellungen und Infobereich)")
pl("discover", ["kirigami", "kcoreaddons", "kconfig", "kcrash", "kdbusaddons", "ki18n", "karchive", "kxmlgui", "kio",
                "kcmutils", "kidletime", "knotifications", "purpose", "kauth", "kstatusnotifieritem", "kiconthemes",
                "kuserfeedback", "knewstuff", "kirigami-addons", "appstream", "flatpak", "qcoro", QD],
   "Programme suchen und installieren (Flathub, KDE Store)", mk=["kdoctools"])
pl("flatpak-kcm", ["flatpak", "kconfig", "kcoreaddons", "ki18n", "kcmutils", "kitemmodels", "qt6-svg", QD],
   "Berechtigungen von Flatpak-Programmen (Systemeinstellungen)")
pl("kde-cli-tools", ["kcmutils", "kconfig", "kdesu", "ki18n", "kiconthemes", "kio", "kservice", "kwindowsystem",
                     "plasma-activities", "plasma-workspace", "kparts"], "Kommandozeilenwerkzeuge (kde-open …)",
   mk=["kdoctools"])
pl("systemsettings", KF_GUI + ["kitemmodels", "kitemviews", "krunner", "plasma-activities", "plasma-workspace"],
   "Systemeinstellungen", mk=["kdoctools"])
pl("plasma-systemmonitor", ["libksysguard", "kquickcharts", "kirigami-addons", "kitemmodels", "knewstuff",
                            "kdeclarative", "qqc2-desktop-style", "kglobalaccel", "kio", QD], "Systemmonitor")
pl("qqc2-breeze-style", ["kirigami", "kcolorscheme", "kconfig", "kguiaddons", "kiconthemes", "kquickcharts", QD],
   "Breeze-Stil für Qt Quick", license="LGPL-2.1-or-later")
pl("ksystemstats", ["libksysguard", "kcoreaddons", "ki18n", "kio", "solid", "libnl", "lm-sensors", "kdbusaddons",
                    "kcrash"], "Systemstatistik-Dienst")
# Spectacle (Bildschirmfotos und -aufnahmen); OpenCV nur mit core und imgproc für die Anmerkungswerkzeuge
pl("spectacle", KF_GUI + ["kguiaddons", "kstatusnotifieritem", "prison", "layer-shell-qt", "kpipewire", "opencv",
                          "qt6-multimedia", "wayland", "libxcb", "xcb-util", "xcb-util-image", "xcb-util-cursor",
                          "purpose"], "Bildschirmfotos", mk=["plasma-wayland-protocols", "wayland-protocols", "kdoctools"])
pl("kdeplasma-addons", ["plasma-workspace", "libplasma", "kholidays", "knewstuff", "kunitconversion", "krunner",
                        "libqalculate", "kirigami-addons", "purpose", "icu", "qt6-5compat",
                        # Wörterbuch-Miniprogramm nur mit Qt WebEngine; fest, damit jeder Bau gleich ausfällt
                        # (Nachbau 09.12.2026: veröffentlichtes 6.4.4-1 ohne, Nachbau mit dict-Plugin)
                        "qt6-webengine"],
   "Zusätzliche Plasma-Miniprogramme", rel=2)
pl("ocean-sound-theme", [], "Ocean-Systemklänge", arch="any", license="CC-BY-SA-4.0")

pkg("socat", "1.8.0.3", "http://www.dest-unreach.org/socat/download/socat-1.8.0.3.tar.gz", "Datenkanäle (für pam_kwallet)",
    "GPL-2.0-only", ["openssl", "readline"], style="autotools")

# ---------------------------------------------------------------------------------------------------
# Anmeldung (SDDM mit Wayland-Begrüßung über KWin)
# ---------------------------------------------------------------------------------------------------
pkg("sddm", "0.21.0", {"url": "https://github.com/sddm/sddm/archive/v0.21.0/sddm-0.21.0.tar.gz"},
    "Anmeldebildschirm (SDDM)", "GPL-2.0-or-later",
    [QB, QD, "linux-pam", "systemd", "libxcb", "libxau", "upower", "xauth", "xkeyboard-config"],
    ["extra-cmake-modules", "qt6-tools", "cmake", "ninja", "python-docutils"], style="cmake",
    flags="-DRUNTIME_DIR=/run/sddm -DBUILD_MAN_PAGES=OFF -DBUILD_WITH_QT6=ON -DDATA_INSTALL_DIR=/usr/share/sddm "
          "-DDBUS_CONFIG_FILENAME=sddm_org.freedesktop.DisplayManager.conf -DSYSTEMD_TMPFILES_DIR=/usr/lib/tmpfiles.d "
          "-DSYSTEMD_SYSUSERS_DIR=/usr/lib/sysusers.d -DUID_MIN=1000 -DUID_MAX=60513 -DNO_SYSTEMD=OFF "
          "-DCMAKE_INSTALL_SYSCONFDIR=/etc",
    post=r'''# PAM wie bei Fedora (system-auth), nicht die Vorgaben von SDDM (system-login)
install -d "$DESTDIR/etc/pam.d"
cat > "$DESTDIR/etc/pam.d/sddm" <<'PAM'
auth       requisite    pam_nologin.so
auth       include      system-auth
-auth      optional     pam_kwallet5.so
account    required     pam_access.so
account    include      system-auth
password   include      system-auth
session    required     pam_selinux.so close
session    required     pam_loginuid.so
session    include      system-auth
session    required     pam_selinux.so open
-session   optional     pam_kwallet5.so auto_start
PAM
cat > "$DESTDIR/etc/pam.d/sddm-autologin" <<'PAM'
auth       requisite    pam_nologin.so
auth       required     pam_permit.so
account    include      system-auth
password   include      system-auth
session    required     pam_selinux.so close
session    required     pam_loginuid.so
session    include      system-auth
session    required     pam_selinux.so open
PAM
cat > "$DESTDIR/etc/pam.d/sddm-greeter" <<'PAM'
auth       required     pam_env.so
auth       required     pam_permit.so
account    required     pam_permit.so
password   required     pam_deny.so
session    required     pam_unix.so
-session   optional     pam_systemd.so
PAM
[ -f "$DESTDIR/usr/lib/sysusers.d/sddm.conf" ] || install -Dm644 /dev/stdin "$DESTDIR/usr/lib/sysusers.d/sddm.conf" <<'SYS'
u sddm - "SDDM Greeter" /var/lib/sddm /usr/bin/nologin
SYS
[ -f "$DESTDIR/usr/lib/tmpfiles.d/sddm.conf" ] || install -Dm644 /dev/stdin "$DESTDIR/usr/lib/tmpfiles.d/sddm.conf" <<'TMP'
d /var/lib/sddm 0750 sddm sddm -
TMP''', backup=["etc/pam.d/sddm", "etc/pam.d/sddm-autologin", "etc/pam.d/sddm-greeter"])

# ---------------------------------------------------------------------------------------------------
# Programme (KDE Gear)
# ---------------------------------------------------------------------------------------------------
GEAR_URL = f"https://download.kde.org/stable/release-service/{GEAR}/src/"


def gear(name, deps, summary, flags="", mk=(), license="GPL-2.0-or-later", **kw):
    kde(name, GEAR, GEAR_URL, [QB] + list(deps), summary, flags, mk, license, **kw)


gear("konsole", KF_GUI + ["kbookmarks", "kconfigwidgets", "kguiaddons", "knewstuff", "knotifyconfig", "kparts", "kpty",
                          "ktextwidgets", "icu", "qt6-5compat", "qt6-multimedia"], "Terminal", mk=["kdoctools"], rel=2)
gear("dolphin", KF_GUI + ["kbookmarks", "kcompletion", "kfilemetadata", "baloo", "kparts", "knewstuff", "kuserfeedback",
                          "solid", "phonon", "plasma-activities", "ktextwidgets", "kcolorscheme"], "Dateiverwaltung",
     mk=["kdoctools"])
gear("kate", KF_GUI + ["ktexteditor", "kitemmodels", "knewstuff", "kuserfeedback", "plasma-activities", "kparts",
                       "syntax-highlighting", "ktextwidgets"], "Texteditor (Kate und KWrite)", mk=["kdoctools"],
     license="LGPL-2.0-or-later")
gear("ark", KF_GUI + ["libarchive", "kparts", "kpty", "kfilemetadata", "libzip", "xz", "zstd"], "Archivverwaltung",
     mk=["kdoctools"])
gear("kcalc", KF_GUI + ["gmp", "mpfr", "kguiaddons", "knotifications"], "Taschenrechner", mk=["kdoctools"], rel=2)
# Medien über Qt Multimedia (FFmpeg-Backend): Videos mit Dragon Player, Musik mit Elisa (ohne libVLC)
gear("dragon", ["kcoreaddons", "kcrash", "ki18n", "kio", "kwindowsystem", "kirigami", "kconfig", "qt6-multimedia",
                QD, "ffmpeg"], "Videoplayer (Dragon Player)")
gear("elisa", ["kcoreaddons", "kcrash", "ki18n", "kio", "kiconthemes", "kfilemetadata", "baloo", "kxmlgui", "kconfig",
               "kcolorscheme", "kcodecs", "kdbusaddons", "kirigami", "kirigami-addons", "qqc2-desktop-style",
               "qt6-multimedia", "qt6-svg", QD], "Musikplayer (Elisa)", license="LGPL-3.0-or-later")
# Haruna: Videoplayer auf Basis von libmpv (Qt Quick, Kirigami)
pkg("kdsingleapplication", "1.2.1",
    {"url": "https://github.com/KDAB/KDSingleApplication/archive/v1.2.1/KDSingleApplication-1.2.1.tar.gz"},
    "Nur eine Programminstanz (KDAB, Qt 6)", "MIT", [QB], ["cmake", "ninja"], style="cmake",
    flags="-DKDSingleApplication_QT6=ON -DKDSingleApplication_EXAMPLES=OFF -DKDSingleApplication_TESTS=OFF")
pkg("mpvqt", "1.1.1", {"url": "https://github.com/KDE/mpvqt/archive/v1.1.1/mpvqt-1.1.1.tar.gz"},
    "libmpv in Qt Quick", "LGPL-2.1-or-later", [QB, QD, "mpv"], KDE_MK, style="cmake", flags=KDE_FLAGS)
pkg("haruna", "1.7.1", {"url": "https://github.com/KDE/haruna/archive/v1.7.1/haruna-1.7.1.tar.gz"},
    "Videoplayer (Haruna, libmpv)", "GPL-3.0-or-later",
    [QB, QD, "qt6-5compat", "mpvqt", "ffmpeg", "breeze", "kcolorscheme", "kconfig", "kcoreaddons", "kfilemetadata",
     "ki18n", "kiconthemes", "kio", "kirigami", "kwindowsystem", "kcrash", "kdsingleapplication",
     "qqc2-desktop-style", "hicolor-icon-theme"], KDE_MK, style="cmake", flags=KDE_FLAGS, rel=2)
# Für Krita 6 (Qt 6) vorbereitet – Krita selbst fehlt noch, siehe docs/DESKTOP.md: Header-Bibliotheken für Datenmodell (immer/zug/lager), SIMD (xsimd), Eigen, dazu
# QuaZip (Ressourcenpakete), libunibreak (Textwerkzeug) und SDL2 (Tonausgabe der Animation über MLT)
pkg("eigen", "3.4.1", "https://gitlab.com/libeigen/eigen/-/archive/3.4.1/eigen-3.4.1.tar.bz2",
    "Lineare Algebra (C++-Header)", "MPL-2.0", [], ["cmake", "ninja"], style="cmake", arch="any",
    flags="-DBUILD_TESTING=OFF -DEIGEN_BUILD_DOC=OFF -DEIGEN_BUILD_PKGCONFIG=ON")
# Blender 5.2 braucht die Eigen-5-API (jacobiSvd<Options>()); nur als Bauabhängigkeit neben Eigen 3.4 abgelegt
pkg("eigen5", "5.0.1", "https://gitlab.com/libeigen/eigen/-/archive/5.0.1/eigen-5.0.1.tar.bz2",
    "Lineare Algebra (C++-Header, Eigen 5 für Blender)", "MPL-2.0", [], ["cmake", "ninja"], style="cmake",
    arch="any", dir="eigen-5.0.1",
    flags="-DCMAKE_INSTALL_PREFIX=/usr/lib/eigen5 -DBUILD_TESTING=OFF -DEIGEN_BUILD_DOC=OFF "
          "-DEIGEN_BUILD_PKGCONFIG=OFF -DEIGEN_BUILD_BLAS=OFF -DEIGEN_BUILD_LAPACK=OFF")
pkg("xsimd", "13.2.0", {"url": "https://github.com/xtensor-stack/xsimd/archive/13.2.0/xsimd-13.2.0.tar.gz"},
    "SIMD-Befehle (C++-Header)", "BSD-3-Clause", [], ["cmake", "ninja"], style="cmake", arch="any",
    dir="xsimd-13.2.0", flags="-DBUILD_TESTS=OFF")
pkg("immer", "0.8.1", {"url": "https://github.com/arximboldi/immer/archive/v0.8.1/immer-0.8.1.tar.gz"},
    "Unveränderliche Datenstrukturen (C++-Header)", "BSL-1.0", [], ["cmake", "ninja"], style="cmake", arch="any",
    dir="immer-0.8.1",
    flags="-Dimmer_BUILD_TESTS=OFF -Dimmer_BUILD_EXAMPLES=OFF -Dimmer_BUILD_DOCS=OFF -Dimmer_BUILD_EXTRAS=OFF")
pkg("zug", "0.1.2", {"url": "https://github.com/arximboldi/zug/archive/v0.1.2/zug-0.1.2.tar.gz"},
    "Transducer (C++-Header)", "BSL-1.0", [], ["cmake", "ninja"], style="cmake", arch="any", dir="zug-0.1.2",
    flags="-Dzug_BUILD_TESTS=OFF -Dzug_BUILD_EXAMPLES=OFF -Dzug_BUILD_DOCS=OFF")
pkg("lager", "0.1.3", {"url": "https://github.com/arximboldi/lager/archive/v0.1.3/lager-0.1.3.tar.gz"},
    "Unidirektionaler Datenfluss (C++-Header)", "MIT", ["immer", "zug"], ["cmake", "ninja", "boost"],
    style="cmake", arch="any", dir="lager-0.1.3",
    flags="-Dlager_BUILD_TESTS=OFF -Dlager_BUILD_FAILURE_TESTS=OFF -Dlager_BUILD_EXAMPLES=OFF "
          "-Dlager_BUILD_DEBUGGER_EXAMPLES=OFF -Dlager_BUILD_DOCS=OFF")
pkg("quazip", "1.5", {"url": "https://github.com/stachenov/quazip/archive/v1.5/quazip-1.5.tar.gz"},
    "ZIP-Archive mit Qt (QuaZip)", "LGPL-2.1-or-later", [QB, "qt6-5compat", "zlib", "bzip2"], ["cmake", "ninja"],
    style="cmake", dir="quazip-1.5", flags="-DQUAZIP_QT_MAJOR_VERSION=6 -DCMAKE_INSTALL_LIBDIR=lib")
pkg("libunibreak", "6.1",
    "https://github.com/adah1972/libunibreak/releases/download/libunibreak_6_1/libunibreak-6.1.tar.gz",
    "Zeilen- und Wortumbruch nach Unicode", "Zlib", ["glibc"], style="autotools", flags="--disable-static")
pkg("sdl2", "2.32.10", "https://github.com/libsdl-org/SDL/releases/download/release-2.32.10/SDL2-2.32.10.tar.gz",
    "Simple DirectMedia Layer 2", "Zlib",
    ["glibc", "libx11", "libxext", "libxcursor", "libxi", "libxrandr", "libxkbcommon", "wayland", "mesa",
     "libdrm", "pipewire", "alsa-lib", "dbus"],
    ["cmake", "ninja", "wayland-protocols"], style="cmake", dir="SDL2-2.32.10",
    flags="-DSDL_STATIC=OFF -DSDL_TEST_LIBRARY=OFF -DSDL_TESTS=OFF -DSDL_RPATH=OFF -DCMAKE_INSTALL_LIBDIR=lib",
    provides=["so:libSDL2-2.0.so.0"])
# GSL: Krita 6.0.4.1 kompiliert ohne GSL nicht (KisBezierUtils.cpp nutzt gsl_vector außerhalb von HAVE_GSL)
pkg("gsl", "2.8", "https://ftp.gnu.org/gnu/gsl/gsl-2.8.tar.gz", "GNU Scientific Library", "GPL-3.0-or-later",
    ["glibc"], style="autotools", flags="--disable-static")
pkg("libmypaint", "1.6.1", "https://github.com/mypaint/libmypaint/releases/download/v1.6.1/libmypaint-1.6.1.tar.xz",
    "MyPaint-Pinsel-Engine (für Krita)", "ISC", ["json-c", "glib2"], ["pkgconf", "intltool", "gettext"],
    style="autotools", flags="--disable-static --disable-introspection")
# Krita 6 als Vorschau: das Projekt gibt den Qt-6-Bau noch nicht als stabil frei (ALLOW_UNSTABLE=QT6); Qt ohne
# die Krita-eigenen Patches, Python-Skripte fehlen (kein PyQt6/SIP). Hinweis im Handbuch (docs/DESKTOP.md)
pkg("krita", "6.0.4.1", {"url": "https://github.com/KDE/krita/archive/v6.0.4.1/krita-6.0.4.1.tar.gz"},
    "Malprogramm (Krita 6, Vorschau auf Qt 6)", "GPL-3.0-or-later",
    [QB, QD, "qt6-svg", "qt6-5compat", "qt6-wayland", "kconfig", "kwidgetsaddons", "kcompletion", "kcoreaddons",
     "kguiaddons", "ki18n", "kitemviews", "kcolorscheme", "kcrash", "boost", "eigen", "xsimd", "immer", "zug",
     "lager", "quazip", "libunibreak", "sdl2", "mlt", "libmypaint", "opencolorio>=2.5.2", "fftw", "gsl", "ffmpeg", "exiv2", "lcms2", "libpng", "zlib", "libtiff",
     "python", "python-pyqt6", "python-pyqt6-sip",
     "libjpeg-turbo", "giflib", "libwebp", "libjxl", "openjpeg", "imath", "poppler", "freetype", "harfbuzz",
     "fontconfig", "fribidi", "libx11", "libxi", "hicolor-icon-theme"],
    KDE_MK + ["python-sip", "python-pyqt-builder"], style="cmake", dir="krita-6.0.4.1", rel=4,
    # ohne Farbmanagement-API wird der Protokoll-Header nicht erzeugt, die Datei bindet ihn aber unbedingt ein
    pre="sed -i '/qwayland-color-management-v1.h/d' plugins/platforms/wayland/KritaPlatformPluginWayland.cpp",
    flags=KDE_FLAGS + " -DBUILD_WITH_QT6=ON -DALLOW_UNSTABLE=QT6 -DBUILD_TESTING=OFF -DENABLE_UPDATERS=OFF "
          "-DFOUNDATION_BUILD=OFF -DKRITA_QT_HAS_ENTER_LEAVE_PATCH=OFF "
          "-DKRITA_QT_HAS_UNBALANCED_KEY_PRESS_RELEASE_PATCH=OFF -DKRITA_QT_HAS_UPDATE_COMPRESSION_PATCH=OFF "
          "-DKRITA_USE_SURFACE_COLOR_MANAGEMENT_API=OFF")
# Audio (Ardour 9): C++-Anbindungen in der alten ABI (glibmm 2.4, libsigc++ 2, cairomm 1.0), LV2-Plugin-Stapel,
# FFTW, Rubber Band, Vamp, aubio und liblo. Ardour bringt sein GTK-2-Toolkit (YTK) selbst mit.
DROBILLA = "https://download.drobilla.net/"
DOCS_OFF = "-Ddocs=disabled -Dtests=disabled"
pkg("libsigc++2", "2.12.1", "https://download.gnome.org/sources/libsigc++/2.12/libsigc++-2.12.1.tar.xz",
    "Signale und Slots für C++ (ABI 2.0)", "LGPL-3.0-or-later", ["gcc"], ["meson"], style="meson",
    dir="libsigc++-2.12.1",
    flags="-Dbuild-examples=false -Dbuild-documentation=false -Dbuild-tests=false -Dbenchmark=false")
pkg("glibmm2.4", "2.66.8", "https://download.gnome.org/sources/glibmm/2.66/glibmm-2.66.8.tar.xz",
    "C++-Anbindung an GLib (ABI 2.4)", "LGPL-2.1-or-later", ["glib2", "libsigc++2"], ["meson", "perl"],
    style="meson", dir="glibmm-2.66.8", flags="-Dbuild-examples=false -Dbuild-documentation=false")
pkg("cairomm1.0", "1.14.5", "https://www.cairographics.org/releases/cairomm-1.14.5.tar.xz",
    "C++-Anbindung an Cairo (ABI 1.0)", "LGPL-2.0-or-later", ["cairo", "libsigc++2"], ["meson"], style="meson",
    dir="cairomm-1.14.5", flags="-Dbuild-examples=false -Dbuild-tests=false -Dbuild-documentation=false")
pkg("pangomm1.4", "2.46.4", "https://download.gnome.org/sources/pangomm/2.46/pangomm-2.46.4.tar.xz",
    "C++-Anbindung an Pango (ABI 1.4)", "LGPL-2.1-or-later", ["pango", "glibmm2.4", "cairomm1.0"], ["meson"],
    style="meson", dir="pangomm-2.46.4", flags="-Dbuild-documentation=false")
pkg("fftw", "3.3.10", "https://www.fftw.org/fftw-3.3.10.tar.gz",
    "Schnelle Fourier-Transformation (einfache und doppelte Genauigkeit)", "GPL-2.0-or-later", ["glibc"],
    build=r"""cd "$S"
for p in single double; do
  mkdir -p "b-$p"
  ( cd "b-$p"
    extra="--enable-sse2 --enable-avx"
    [ "$p" = single ] && extra="--enable-float $extra"
    ../configure --prefix=/usr --enable-shared --disable-static --enable-threads $extra
    make )
done""",
    # die von autotools installierte CMake-Konfiguration verweist auf eine fehlende Datei (FFTW3LibraryDepends.cmake)
    # und bricht damit CMake-Projekte ab (Krita); pkg-config bleibt
    package='cd "$S"\nfor p in single double; do make -C "b-$p" DESTDIR="$DESTDIR" install; done\n'
            'rm -rf "$DESTDIR/usr/lib/cmake/fftw3"', rel=2,
    provides=["so:libfftw3.so.3", "so:libfftw3f.so.3"])
pkg("liblo", "0.32", "https://downloads.sourceforge.net/liblo/liblo-0.32.tar.gz",
    "Open Sound Control (OSC)", "LGPL-2.1-or-later", ["glibc"], style="autotools",
    flags="--disable-static --disable-tests --disable-examples")
pkg("vamp-plugin-sdk", "2.10.0",
    {"url": "https://github.com/vamp-plugins/vamp-plugin-sdk/archive/vamp-plugin-sdk-v2.10/vamp-plugin-sdk-2.10.0.tar.gz"},
    "Vamp-Schnittstelle für Audio-Analyse-Plugins", "BSD-3-Clause", ["gcc", "libsndfile"], style="autotools",
    # »make install« baut die Beispielprogramme auch mit --disable-programs, dann aber ohne libsndfile
    dir="vamp-plugin-sdk-vamp-plugin-sdk-v2.10", rel=2)
pkg("rubberband", "4.0.0", "https://breakfastquay.com/files/releases/rubberband-4.0.0.tar.bz2",
    "Zeitdehnung und Tonhöhenverschiebung", "GPL-2.0-or-later", ["gcc", "fftw", "libsamplerate"], ["meson"],
    style="meson", flags="-Dfft=fftw -Dresampler=libsamplerate -Djni=disabled -Dladspa=disabled -Dvamp=disabled "
                         "-Dcmdline=disabled -Dtests=disabled")
# aubio 0.4.9: das mitgelieferte waf läuft nicht mit Python 3.13; die Bibliothek ist reines C und wird direkt gebaut
pkg("aubio", "0.4.9", {"url": "https://github.com/aubio/aubio/archive/0.4.9/aubio-0.4.9.tar.gz"},
    "Audio-Analyse (Einsätze, Tempo, Tonhöhe)", "GPL-3.0-or-later",
    ["glibc", "fftw", "libsndfile", "libsamplerate"], ["pkgconf"], dir="aubio-0.4.9",
    build=r"""cd "$S"
D="-DHAVE_STDLIB_H=1 -DHAVE_STDIO_H=1 -DHAVE_MATH_H=1 -DHAVE_STRING_H=1 -DHAVE_ERRNO_H=1
   -DHAVE_LIMITS_H=1 -DHAVE_STDARG_H=1 -DHAVE_C99_VARARGS_MACROS=1 -DHAVE_COMPLEX_H=1 -DHAVE_MEMCPY_HACKS=1
   -DHAVE_FFTW3=1 -DHAVE_FFTW3F=1 -DHAVE_SNDFILE=1 -DHAVE_SAMPLERATE=1 -DHAVE_WAVREAD=1 -DHAVE_WAVWRITE=1 -DNDEBUG=1"
gcc -std=gnu17 $CFLAGS -fPIC $D -Isrc $(pkg-config --cflags fftw3f sndfile samplerate) -shared \
  -Wl,-soname,libaubio.so.5 $LDFLAGS -o libaubio.so.5.4.8 $(find src -name '*.c' | sort) \
  $(pkg-config --libs fftw3f sndfile samplerate) -lm
sed -e 's|@prefix@|/usr|;s|@exec_prefix@|/usr|;s|@libdir@|/usr/lib|;s|@includedir@|/usr/include|;s|@VERSION@|0.4.9|' \
  aubio.pc.in > aubio.pc""",
    package=r"""cd "$S"
install -Dm755 libaubio.so.5.4.8 "$DESTDIR/usr/lib/libaubio.so.5.4.8"
ln -s libaubio.so.5.4.8 "$DESTDIR/usr/lib/libaubio.so.5"
ln -s libaubio.so.5.4.8 "$DESTDIR/usr/lib/libaubio.so"
install -Dm644 aubio.pc "$DESTDIR/usr/lib/pkgconfig/aubio.pc"
cd src
find . -name '*.h' ! -name aubio_priv.h | while read -r h; do install -Dm644 "$h" "$DESTDIR/usr/include/aubio/$h"; done""",
    provides=["so:libaubio.so.5"])
pkg("lv2", "1.18.10", "https://lv2plug.in/spec/lv2-1.18.10.tar.xz",
    "LV2-Plugin-Schnittstelle (Header und Spezifikation)", "ISC", [], ["meson"], style="meson", arch="any",
    flags="-Ddocs=disabled -Dplugins=disabled -Dtests=disabled -Donline_docs=false")
pkg("zix", "0.6.2", DROBILLA + "zix-0.6.2.tar.xz", "Hilfsbibliothek (C) für serd/sord", "ISC", ["glibc"],
    ["meson"], style="meson", flags=DOCS_OFF + " -Dbenchmarks=disabled")
pkg("serd", "0.32.4", DROBILLA + "serd-0.32.4.tar.xz", "RDF-Syntax (Turtle) lesen und schreiben", "ISC",
    ["glibc"], ["meson"], style="meson", flags=DOCS_OFF + " -Dman=disabled")
pkg("sord", "0.16.18", DROBILLA + "sord-0.16.18.tar.xz", "RDF-Speicher im Arbeitsspeicher", "ISC",
    ["serd", "zix"], ["meson"], style="meson", flags=DOCS_OFF + " -Dman=disabled")
pkg("sratom", "0.6.18", DROBILLA + "sratom-0.6.18.tar.xz", "LV2-Atome als RDF", "ISC", ["serd", "sord", "lv2"],
    ["meson"], style="meson", flags=DOCS_OFF)
pkg("lilv", "0.24.26", DROBILLA + "lilv-0.24.26.tar.xz", "LV2-Plugins laden (Host-Bibliothek)", "ISC",
    ["serd", "sord", "sratom", "zix", "lv2", "libsndfile"], ["meson"], style="meson",
    flags=DOCS_OFF + " -Dbindings_py=disabled")
# Ardour: Release-Tarball wie upstream mit »waf dist« aus dem Git-Tag erzeugt (Workflow »Quellen spiegeln«, Release
# »quellen«). Ardour bietet keinen direkt ladbaren Tarball, GitHub-Archive sind per .gitattributes leer.
pkg("ardour", "9.8", "https://github.com/SymfonOS/SymfonOS/releases/download/quellen/Ardour-9.8.0.tar.bz2",
    "Digitale Audio-Workstation (Ardour)", "GPL-2.0-or-later",
    ["glibmm2.4", "libsigc++2", "cairomm1.0", "pangomm1.4", "cairo", "pango", "glib2", "libsndfile", "libsamplerate", "libarchive",
     "curl", "liblo", "taglib", "vamp-plugin-sdk", "rubberband", "aubio", "fftw", "lilv", "lv2", "serd", "sord",
     "sratom", "libxml2", "flac", "libogg", "fontconfig", "freetype", "harfbuzz", "alsa-lib", "pulseaudio",
     "libusb", "libx11", "libxext", "libxrandr", "boost", "readline", "hicolor-icon-theme"],
    ["python", "boost", "pkgconf", "gettext", "perl"], dir="Ardour-9.8.0", rel=5,
    build=r"""cd "$S"
# ohne --freedesktop: das verlangt itstool (Übersetzung der AppStream-Daten); Starter und Symbole legt package() an
# --no-execstack: Ardour linkt seine Programme sonst mit -z execstack (für alte, proprietäre Plugins); die
# Härtungsprüfung von syp lässt keinen ausführbaren Stack zu
python3 waf configure --prefix=/usr --configdir=/etc --no-phone-home --no-lrdf --cxx17 --no-execstack \
  --with-backends=alsa,pulseaudio,dummy
python3 waf build -j"$(nproc)"
python3 waf i18n_mo""",
    package=r"""cd "$S"
python3 waf install --destdir="$DESTDIR"
sed -e 's/@ARDOUR_EXEC@/ardour9/g; s/@ARDOUR_ICON@/ardour9/g' gtk2_ardour/ardour.desktop.in > ardour9.desktop
install -Dm644 ardour9.desktop "$DESTDIR/usr/share/applications/ardour9.desktop"
for n in 16 22 32 48 256 512; do
  install -Dm644 "gtk2_ardour/resources/Ardour-icon_${n}px.png" "$DESTDIR/usr/share/icons/hicolor/${n}x${n}/apps/ardour9.png"
done""")
# Qt für Python (PySide6 passend zu Qt 6.9): shiboken6 erzeugt die Anbindungen mit libclang. Gebaut werden nur
# die Module, die symfonOS-Programme und übliche Qt-Python-Programme brauchen (ohne WebEngine, 3D, Designer)
# Lokales Sprachmodell für den symfonOS-Assistenten: llama.cpp (llama-server, OpenAI-kompatibel). Die CPU-Teile
# liegen in allen x86-64-Varianten bei und werden zur Laufzeit passend zum Prozessor geladen; das Modell selbst
# lädt symfonos-assist-model bei Bedarf (nicht im ISO)
LLAMA = "12211"
pkg("llama-cpp", LLAMA, {"url": f"https://github.com/ggml-org/llama.cpp/archive/b{LLAMA}/llama.cpp-b{LLAMA}.tar.gz"},
    "Sprachmodelle lokal ausführen (llama.cpp)", "MIT", ["gcc", "openssl"], ["cmake", "ninja"], style="cmake",
    dir=f"llama.cpp-b{LLAMA}",
    flags="-DBUILD_SHARED_LIBS=ON -DGGML_NATIVE=OFF -DGGML_BACKEND_DL=ON -DGGML_CPU_ALL_VARIANTS=ON "
          "-DGGML_BACKEND_DIR=/usr/lib/ggml -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF "
          f"-DLLAMA_USE_PREBUILT_UI=OFF -DLLAMA_BUILD_UI=OFF -DBUILD_NUMBER={LLAMA} -DCMAKE_SKIP_RPATH=ON")
# OpenConnect (Cisco AnyConnect, GlobalProtect, Pulse/Ivanti, Fortinet …) als Befehl: die plasma-nm-Oberfläche
# braucht QtWebEngine (zu groß für eine CI-Etappe). SAML/SSO-Anmeldung über den Standardbrowser (kde-open)
VPNC = "ce9e961bd0f6b867e1c7c35f78f6fb973f6ff101"
pkg("vpnc-scripts", "20250727",
    {"url": f"https://gitlab.com/openconnect/vpnc-scripts/-/archive/{VPNC}/vpnc-scripts-{VPNC}.tar.gz",
     "filename": "vpnc-scripts-20250727.tar.gz"},
    "Netzwerk-Einrichtung für vpnc und OpenConnect (vpnc-script)", "GPL-2.0-or-later", ["bash", "iproute2"],
    arch="any", dir=f"vpnc-scripts-{VPNC}", build=":",
    package='cd "$S"\ninstall -Dm755 vpnc-script "$DESTDIR/etc/vpnc/vpnc-script"')
pkg("openconnect", "9.21", "https://www.infradead.org/openconnect/download/openconnect-9.21.tar.gz",
    "VPN-Client für AnyConnect, GlobalProtect, Pulse, Fortinet und andere", "LGPL-2.1-only",
    ["gnutls", "libxml2", "zlib", "lz4", "vpnc-scripts", "ca-certificates"], ["pkgconf"], style="autotools",
    flags="--disable-static --disable-docs --with-vpnc-script=/etc/vpnc/vpnc-script --with-builtin-json "
          "--without-stoken --without-libpskc --without-libproxy --without-libpcsclite --without-gssapi "
          "--without-java --with-system-cafile=/etc/ssl/certs/ca-certificates.crt "
          "--with-external-browser=/usr/bin/kde-open")
# notify-send für den Update-Hinweis von symfonos-tools (Plasma zeigt die Meldung über org.freedesktop.Notifications)
pkg("libnotify", "0.8.6", "https://download.gnome.org/sources/libnotify/0.8/libnotify-0.8.6.tar.xz",
    "Desktop-Benachrichtigungen (libnotify, notify-send)", "LGPL-2.1-or-later", ["glib2", "gdk-pixbuf"], ["meson"],
    style="meson", flags="-Dtests=false -Dintrospection=disabled -Dman=false -Dgtk_doc=false -Ddocbook_docs=disabled")
PYSIDE = "6.9.2"
PYSIDE_SRC = (f"https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-{PYSIDE}-src/"
              f"pyside-setup-everywhere-src-{PYSIDE}.tar.xz")
PYSIDE_DIR = f"pyside-setup-everywhere-src-{PYSIDE}/sources/"
PYSIDE_LIC = "LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only"
pkg("shiboken6", PYSIDE, PYSIDE_SRC, "Anbindungs-Generator und Laufzeit für Qt für Python", PYSIDE_LIC,
    ["python", QB, "llvm", "libxml2", "libxslt"], ["cmake", "ninja"], style="cmake", dir=PYSIDE_DIR + "shiboken6",
    flags="-DFORCE_LIMITED_API=no -DBUILD_TESTS=OFF -DCMAKE_SKIP_RPATH=ON -Wno-dev",
    # libshiboken bettet ein mit »python -m zipfile« gepacktes Archiv ein: Zeitstempel der Bauzeit und
    # Reihenfolge aus os.listdir machten die .so unreproduzierbar (Repro-Gate). Fest sortiert, Datum 1980-01-01.
    pre=r"""python3 - libshiboken/embed/embedding_generator.py <<'PY'
import sys
p = sys.argv[1]
s = open(p).read()
old = "    runpy(f'-m zipfile -c {zip_name} {files}')\n"
new = (
    "    import zipfile as _zf\n"
    "    with _zf.ZipFile(zip_name, 'w') as _z:\n"
    "        for _r, _d, _fs in sorted(os.walk('.')):\n"
    "            _d.sort()\n"
    "            for _f in sorted(_fs):\n"
    "                _p = os.path.normpath(os.path.join(_r, _f))\n"
    "                if _p == zip_name:\n"
    "                    continue\n"
    "                _i = _zf.ZipInfo(_p, (1980, 1, 1, 0, 0, 0))\n"
    "                _i.external_attr = 0o644 << 16\n"
    "                _z.writestr(_i, open(_p, 'rb').read())\n"
)
assert old in s, 'zipfile-Aufruf nicht gefunden'
open(p, 'w').write(s.replace(old, new))
PY""", rel=2)
pkg("pyside6", PYSIDE, PYSIDE_SRC, "Qt für Python (PySide6)", PYSIDE_LIC,
    ["python", "shiboken6", QB, QD, QS, QW], ["cmake", "ninja", "qt6-tools"], style="cmake",
    dir=PYSIDE_DIR + "pyside6",
    flags="-DFORCE_LIMITED_API=no -DBUILD_TESTS=OFF -DNO_QT_TOOLS=yes -DCMAKE_SKIP_RPATH=ON -Wno-dev "
          "-DMODULES='Core;Gui;Widgets;PrintSupport;Network;Concurrent;DBus;Xml;OpenGL;OpenGLWidgets;Svg;"
          "SvgWidgets;Qml;Quick;QuickControls2;QuickWidgets'")
# 3D (Blender 5.2): Bildbibliotheken der VFX-Referenzplattform (OpenEXR, OpenColorIO, OpenImageIO), oneTBB, fmt,
# NumPy. Versionen wie in Blenders build_files/build_environment/cmake/versions.cmake
CMAKE_OLD = " -DCMAKE_POLICY_VERSION_MINIMUM=3.5"
pkg("libdeflate", "1.27", {"url": "https://github.com/ebiggers/libdeflate/archive/v1.27/libdeflate-1.27.tar.gz"},
    "Schnelle DEFLATE-/zlib-/gzip-Kompression", "MIT", ["glibc"], ["cmake", "ninja"], style="cmake",
    dir="libdeflate-1.27", flags="-DLIBDEFLATE_BUILD_STATIC_LIB=OFF -DLIBDEFLATE_BUILD_GZIP=OFF")
pkg("openjph", "0.25.3", {"url": "https://github.com/aous72/OpenJPH/archive/0.25.3/OpenJPH-0.25.3.tar.gz"},
    "HTJ2K (JPEG 2000 Teil 15) für OpenEXR", "BSD-2-Clause", ["gcc"], ["cmake", "ninja"], style="cmake",
    dir="OpenJPH-0.25.3", flags="-DOJPH_BUILD_EXECUTABLES=OFF -DOJPH_ENABLE_TIFF_SUPPORT=OFF")
pkg("openexr", "3.4.19", {"url": "https://github.com/AcademySoftwareFoundation/openexr/archive/v3.4.19/openexr-3.4.19.tar.gz"},
    "Bilder mit hohem Dynamikumfang (OpenEXR)", "BSD-3-Clause", ["imath", "libdeflate", "openjph"],
    ["cmake", "ninja"], style="cmake", dir="openexr-3.4.19",
    flags="-DOPENEXR_BUILD_EXAMPLES=OFF -DOPENEXR_TEST_LIBRARIES=OFF -DOPENEXR_TEST_TOOLS=OFF "
          "-DOPENEXR_TEST_PYTHON=OFF -DOPENEXR_BUILD_PYTHON=OFF",
    security=["CVE-2026-41142", "CVE-2026-42216", "CVE-2026-42217", "CVE-2026-44663", "CVE-2026-45696",
              "CVE-2026-59184", "CVE-2026-65979", "CVE-2026-68515", "CVE-2026-68516"])
pkg("onetbb", "2022.3.0", {"url": "https://github.com/uxlfoundation/oneTBB/archive/v2022.3.0/oneTBB-2022.3.0.tar.gz"},
    "Threading Building Blocks (oneTBB)", "Apache-2.0", ["gcc"], ["cmake", "ninja"], style="cmake",
    dir="oneTBB-2022.3.0", flags="-DTBB_TEST=OFF -DTBB_STRICT=OFF -DTBB_EXAMPLES=OFF")
pkg("fmt", "12.1.0", {"url": "https://github.com/fmtlib/fmt/archive/12.1.0/fmt-12.1.0.tar.gz"},
    "Formatierung für C++ (fmt)", "MIT", ["gcc"], ["cmake", "ninja"], style="cmake", dir="fmt-12.1.0",
    flags="-DBUILD_SHARED_LIBS=ON -DFMT_TEST=OFF -DFMT_DOC=OFF")
pkg("robin-map", "1.3.0", {"url": "https://github.com/Tessil/robin-map/archive/v1.3.0/robin-map-1.3.0.tar.gz"},
    "Hash-Tabellen mit Robin-Hood-Hashing (C++-Header)", "MIT", [], ["cmake", "ninja"], style="cmake",
    arch="any", dir="robin-map-1.3.0", flags=CMAKE_OLD.strip())
pkg("yaml-cpp", "0.8.0", {"url": "https://github.com/jbeder/yaml-cpp/archive/0.8.0/yaml-cpp-0.8.0.tar.gz"},
    "YAML für C++", "MIT", ["gcc"], ["cmake", "ninja"], style="cmake", dir="yaml-cpp-0.8.0",
    pre="sed -i '1i #include <cstdint>' src/emitterutils.cpp",
    flags="-DYAML_BUILD_SHARED_LIBS=ON -DYAML_CPP_BUILD_TESTS=OFF -DYAML_CPP_BUILD_TOOLS=OFF" + CMAKE_OLD)
pkg("pystring", "1.1.5", {"url": "https://github.com/imageworks/pystring/archive/v1.1.5/pystring-1.1.5.tar.gz"},
    "Python-Zeichenkettenfunktionen für C++", "BSD-3-Clause", ["gcc"], ["cmake", "ninja"], style="cmake",
    dir="pystring-1.1.5", flags="-DBUILD_SHARED_LIBS=ON" + CMAKE_OLD,
    post='install -Dm644 "$S/pystring.h" "$DESTDIR/usr/include/pystring/pystring.h"')
# minizip-ng wie in OpenColorIOs eigenem Bau (nur zlib), ohne zlib-Kompatibilitätsschicht
pkg("minizip-ng", "4.0.10", {"url": "https://github.com/zlib-ng/minizip-ng/archive/4.0.10/minizip-ng-4.0.10.tar.gz"},
    "ZIP-Archive (minizip-ng)", "Zlib", ["zlib"], ["cmake", "ninja"], style="cmake", dir="minizip-ng-4.0.10",
    flags="-DBUILD_SHARED_LIBS=ON -DMZ_COMPAT=OFF -DMZ_BZIP2=OFF -DMZ_LZMA=OFF -DMZ_ZSTD=OFF -DMZ_PKCRYPT=OFF "
          "-DMZ_WZAES=OFF -DMZ_OPENSSL=OFF -DMZ_LIBBSD=OFF -DMZ_ICONV=OFF -DMZ_FETCH_LIBS=OFF -DMZ_ZLIB=ON")
# Achtung ABI: 2.5.2 hat neue virtuelle Funktionen mitten in GpuShaderDesc, der SONAME (libOpenColorIO.so.2.5) blieb
# gleich. Gegen 2.5.0 gebaute Programme rufen dann die falsche Funktion auf (Blender stürzte beim Start ab,
# 27.12.2026). Bei jedem Update blender, krita und openimageio neu bauen und die Mindestversion dort anheben.
pkg("opencolorio", "2.5.2",
    {"url": "https://github.com/AcademySoftwareFoundation/OpenColorIO/archive/v2.5.2/OpenColorIO-2.5.2.tar.gz"},
    "Farbmanagement für Film und Grafik (OpenColorIO)", "BSD-3-Clause",
    ["expat", "yaml-cpp", "pystring", "imath", "minizip-ng", "zlib"], ["cmake", "ninja"], style="cmake",
    dir="OpenColorIO-2.5.2",
    flags="-DOCIO_BUILD_APPS=OFF -DOCIO_BUILD_TESTS=OFF -DOCIO_BUILD_GPU_TESTS=OFF -DOCIO_BUILD_PYTHON=OFF "
          "-DOCIO_BUILD_DOCS=OFF -DOCIO_INSTALL_EXT_PACKAGES=NONE")
pkg("openimageio", "3.1.13.1",
    {"url": "https://github.com/AcademySoftwareFoundation/OpenImageIO/archive/v3.1.13.1/OpenImageIO-3.1.13.1.tar.gz"},
    "Bilder lesen und schreiben (OpenImageIO)", "Apache-2.0",
    ["openexr", "imath", "opencolorio>=2.5.2", "onetbb", "libtiff", "libpng", "libjpeg-turbo", "libwebp", "giflib",
     "openjpeg", "openjph", "libjxl", "ffmpeg", "freetype", "zlib"],
    ["cmake", "ninja", "fmt", "robin-map"], style="cmake", dir="OpenImageIO-3.1.13.1", rel=3,
    flags="-DOIIO_BUILD_TESTS=OFF -DBUILD_DOCS=OFF -DINSTALL_DOCS=OFF -DINSTALL_FONTS=OFF -DUSE_PYTHON=OFF "
          "-DUSE_QT=OFF -DUSE_OPENCV=OFF -DUSE_OPENVDB=OFF -DUSE_PTEX=OFF -DUSE_DCMTK=OFF -DUSE_LIBRAW=OFF "
          "-DSTOP_ON_WARNING=OFF -DOIIO_INTERNALIZE_FMT=ON")
pkg("python-pyproject-metadata", "0.9.1",
    "https://files.pythonhosted.org/packages/source/p/pyproject_metadata/pyproject_metadata-0.9.1.tar.gz",
    "Projektmetadaten aus pyproject.toml (PEP 621)", "MIT", ["python", "python-packaging"], ["python-flit-core"],
    style="python", arch="any", dir="pyproject_metadata-0.9.1")
pkg("python-meson-python", "0.18.0",
    "https://files.pythonhosted.org/packages/source/m/meson_python/meson_python-0.18.0.tar.gz",
    "Bau-Backend für Python-Pakete mit Meson", "MIT",
    ["python", "meson", "ninja", "python-pyproject-metadata", "python-packaging"], [], style="python", arch="any",
    dir="meson_python-0.18.0")
pkg("python-numpy", "2.3.4", "https://files.pythonhosted.org/packages/source/n/numpy/numpy-2.3.4.tar.gz",
    "Numerik für Python (NumPy, ohne externes BLAS)", "BSD-3-Clause", ["python"],
    ["python-cython", "python-meson-python", "ninja", "pkgconf"], style="python", dir="numpy-2.3.4",
    flags="--config-settings=setup-args=-Dblas=none --config-settings=setup-args=-Dlapack=none "
          "--config-settings=setup-args=-Dallow-noblas=true")
# PyQt6 für die Python-Erweiterungen in Krita: SIP-Werkzeug, PyQt-builder (Bau-Backend), sip-Modul und PyQt6
pkg("python-setuptools-scm", "8.3.1", "https://files.pythonhosted.org/packages/source/s/setuptools_scm/setuptools_scm-8.3.1.tar.gz",
    "Versionsnummern aus Git für setuptools", "MIT", ["python", "python-packaging", "python-setuptools"], [],
    style="python", arch="any", dir="setuptools_scm-8.3.1")
pkg("python-sip", "6.17.2", "https://files.pythonhosted.org/packages/source/s/sip/sip-6.17.2.tar.gz",
    "Generator für Python-Anbindungen an C/C++ (SIP)", "BSD-2-Clause",
    ["python", "python-packaging", "python-setuptools"], ["python-setuptools-scm"], style="python", arch="any",
    dir="sip-6.17.2")
pkg("python-pyqt-builder", "1.21.0", "https://files.pythonhosted.org/packages/source/p/pyqt_builder/pyqt_builder-1.21.0.tar.gz",
    "Bau-Backend für PyQt und PyQt-Erweiterungen", "BSD-2-Clause", ["python", "python-sip", "python-packaging"],
    ["python-setuptools-scm"], style="python", arch="any", dir="pyqt_builder-1.21.0")
pkg("python-pyqt6-sip", "13.13.0", "https://files.pythonhosted.org/packages/source/p/pyqt6_sip/pyqt6_sip-13.13.0.tar.gz",
    "sip-Laufzeitmodul für PyQt6", "BSD-2-Clause", ["python"], ["python-setuptools"], style="python",
    dir="pyqt6_sip-13.13.0")
pkg("python-pyqt6", "6.9.1", "https://files.pythonhosted.org/packages/source/p/pyqt6/pyqt6-6.9.1.tar.gz",
    "Python-Anbindung an Qt 6 (PyQt6)", "GPL-3.0-only",
    # qt6-webchannel: PyQt6 baut QtWebChannel mit, sobald es in der Bauumgebung liegt (sonst fehlt libQt6WebChannel)
    ["python", "python-pyqt6-sip", QB, "qt6-svg", "qt6-webchannel"], ["python-sip", "python-pyqt-builder", "qt6-webchannel"],
    style="python", dir="pyqt6-6.9.1", rel=2,
    flags="--config-settings=--qmake=/usr/lib/qt6/bin/qmake --config-settings=--confirm-license= "
          "--config-settings=--jobs=$(nproc)")
# Blender-Erweiterungen (Bearbeiten → Einstellungen → Erweiterungen): das Modul bl_pkg lädt cattrs und requests
def _pypi(name, version, datei, text, lizenz, depends=(), makedepends=(), **kw):
    pkg("python-" + name, version, f"https://files.pythonhosted.org/packages/source/{datei[0]}/{datei}/{datei}-{version}.tar.gz",
        text, lizenz, ["python", *depends], list(makedepends), style="python", dir=f"{datei}-{version}",
        arch="any", **kw)


HATCH = ["python-hatchling", "python-hatch-vcs", "python-setuptools-scm"]
_pypi("pathspec", "1.1.1", "pathspec", "Dateimuster wie in .gitignore", "MPL-2.0", (), ["python-flit-core"])
_pypi("pluggy", "1.7.0", "pluggy", "Plugin-Verwaltung", "MIT", (), ["python-setuptools", "python-setuptools-scm"])
_pypi("trove-classifiers", "2026.9.21.13", "trove_classifiers", "Liste der PyPI-Kategorien", "Apache-2.0", (),
      ["python-setuptools"],   # calver nur zum Bestimmen der Version, die hier schon feststeht
      pre="sed -i -e 's/use_calver=.*/version=\"2026.9.21.13\",/' -e '/setup_requires=/d' setup.py")
_pypi("poetry-core", "2.5.0", "poetry_core", "Bau-Backend von Poetry", "MIT")
_pypi("tomlkit", "0.15.3", "tomlkit", "TOML lesen und schreiben, Formatierung bleibt erhalten", "MIT", (),
      ["python-poetry-core"])
_pypi("hatchling", "1.33.0", "hatchling", "Bau-Backend von Hatch", "MIT",
      ["python-packaging", "python-pathspec", "python-pluggy", "python-tomlkit", "python-trove-classifiers"])
_pypi("hatch-vcs", "0.5.0", "hatch_vcs", "Hatch: Version aus Git", "MIT", ["python-hatchling", "python-setuptools-scm"])
_pypi("hatch-fancy-pypi-readme", "25.1.0", "hatch_fancy_pypi_readme", "Hatch: Beschreibung zusammensetzen", "MIT",
      ["python-hatchling"])
_pypi("typing-extensions", "4.16.0", "typing_extensions", "Neuere Typangaben für ältere Python-Fassungen", "PSF-2.0", (),
      ["python-flit-core"])
_pypi("attrs", "26.1.0", "attrs", "Klassen ohne Schreibarbeit", "MIT", (), [*HATCH, "python-hatch-fancy-pypi-readme"])
_pypi("cattrs", "26.2.1", "cattrs", "Daten in Klassen umwandeln und zurück", "MIT", ["python-attrs", "python-typing-extensions"],
      HATCH)
_pypi("idna", "3.22", "idna", "Internationale Domainnamen", "BSD-3-Clause", (), ["python-flit-core"])
_pypi("charset-normalizer", "3.5.3", "charset_normalizer", "Zeichensatz erkennen", "MIT", (), ["python-setuptools"])
_pypi("urllib3", "2.8.1", "urllib3", "HTTP-Client", "MIT", (), HATCH)
# Kein eigener Zertifikatspeicher: Es gelten die Zertifikate des Systems (ca-certificates), wie bei allen anderen Programmen
_pypi("certifi", "2026.11.20", "certifi", "Zertifikate des Systems für Python-Programme", "MPL-2.0", ["ca-certificates"],
      ["python-setuptools"], pre='''rm certifi/cacert.pem
sed -i 's|certifi/cacert.pem ||' MANIFEST.in
cat > certifi/core.py <<'PY'
"""symfonOS: die Zertifikate des Systems statt eines eigenen Speichers."""


def where() -> str:
    return "/etc/ssl/certs/ca-certificates.crt"


def contents() -> str:
    with open(where(), encoding="utf-8") as f:
        return f.read()
PY''')
_pypi("requests", "2.34.2", "requests", "HTTP für Menschen", "Apache-2.0",
      ["python-charset-normalizer", "python-idna", "python-urllib3", "python-certifi"], ["python-setuptools"])
# Blender: ohne Kamera-Tracking (libmv braucht Ceres), ohne OSL/Embree/OpenVDB/USD/OpenXR und ohne GPU-Rendern
# über CUDA/HIP; Cycles rendert auf der CPU, die Oberfläche läuft über OpenGL (X11 und Wayland)
pkg("blender", "5.2.3", "https://download.blender.org/source/blender-5.2.3.tar.xz",
    "3D-Modellierung, Animation und Rendern (Blender)", "GPL-3.0-or-later",
    ["python", "python-numpy", "python-cattrs", "python-requests", "openimageio", "opencolorio>=2.5.2", "openexr", "imath", "onetbb", "fmt", "libepoxy",
     "freetype", "harfbuzz", "fribidi", "libpng", "libjpeg-turbo", "zlib", "zstd", "fftw", "ffmpeg", "libsndfile",
     "openjpeg", "libwebp", "gmp", "pulseaudio", "pipewire", "libx11", "libxi", "libxfixes", "libxrender",
     "libxkbcommon", "wayland", "mesa", "hicolor-icon-theme", "shared-mime-info"],
    ["cmake", "ninja", "eigen5", "wayland-protocols", "pkgconf"], style="cmake", dir="blender-5.2.3", rel=3,
    flags="-DEigen3_ROOT=/usr/lib/eigen5 -DWITH_INSTALL_PORTABLE=OFF -DWITH_LIBS_PRECOMPILED=OFF -DWITH_BUILDINFO=OFF -DPYTHON_VERSION=3.13 "
          "-DWITH_PYTHON_INSTALL=OFF -DWITH_PYTHON_INSTALL_NUMPY=OFF -DWITH_PYTHON_INSTALL_ZSTANDARD=OFF "
          "-DWITH_PYTHON_INSTALL_REQUESTS=OFF -DWITH_LIBMV=OFF -DWITH_CYCLES_OSL=OFF -DWITH_CYCLES_EMBREE=OFF "
          "-DWITH_CYCLES_PATH_GUIDING=OFF -DWITH_CYCLES_DEVICE_CUDA=OFF -DWITH_CYCLES_DEVICE_OPTIX=OFF "
          "-DWITH_CYCLES_DEVICE_HIP=OFF -DWITH_OPENIMAGEDENOISE=OFF -DWITH_OPENVDB=OFF -DWITH_NANOVDB=OFF "
          "-DWITH_OPENSUBDIV=OFF -DWITH_USD=OFF -DWITH_MATERIALX=OFF -DWITH_HYDRA=OFF -DWITH_ALEMBIC=OFF "
          "-DWITH_XR_OPENXR=OFF -DWITH_MANIFOLD=OFF -DWITH_HARU=OFF -DWITH_POTRACE=OFF -DWITH_DRACO=OFF "
          "-DWITH_MESHOPTIMIZER=OFF -DWITH_VULKAN_BACKEND=OFF -DWITH_JACK=OFF -DWITH_OPENAL=OFF "
          "-DWITH_GHOST_CSD=OFF -DWITH_INPUT_NDOF=OFF -DWITH_HARFBUZZ=ON -DWITH_FRIBIDI=ON "
          "-DWITH_LINKER_LLD=OFF -DWITH_LINKER_MOLD=OFF -DWITH_DOC_MANPAGE=OFF -DWITH_GTESTS=OFF -Wno-dev")
pkg("potrace", "1.16", "https://potrace.sourceforge.net/download/1.16/potrace-1.16.tar.gz",
    "Bitmaps in Vektorgrafik umwandeln", "GPL-2.0-or-later", ["glibc", "zlib"], style="autotools",
    flags="--with-libpotrace --disable-static")
kde("glaxnimate", "0.6.0", "https://download.kde.org/stable/glaxnimate/0.6.0/",
    [QB] + KF_GUI + [QS, "qt6-tools", "karchive", "kcompletion", "kconfigwidgets", "ffmpeg", "potrace", "libarchive",
              "zlib", "python", "breeze-icons", "hicolor-icon-theme"],
    "Vektoranimationen (Glaxnimate, Titel in Kdenlive)", mk=["qt6-tools"], license="GPL-3.0-or-later", rel=2,
    flags="-DQT_MAJOR_VERSION=6 -DKF_MAJOR=6 -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF")
gear("kdenlive", KF_GUI + ["karchive", "kbookmarks", "kcodecs", "kconfigwidgets", "knotifyconfig", "knewstuff",
                           "kguiaddons", "ktextwidgets", "solid", "kfilemetadata", "purpose", "mlt", "opentimelineio",
                           "imath", "ffmpeg", "qt6-svg", "qt6-multimedia", "qt6-networkauth", "qt6-5compat",
                           "breeze-icons", "glaxnimate"], "Videoschnitt (Kdenlive)", mk=["kdoctools"], rel=2,
     flags="-DFETCH_OTIO=OFF -DBUILD_TESTING=OFF -DRELEASE_BUILD=ON")
gear("okular", KF_GUI + ["karchive", "kbookmarks", "kcompletion", "kconfigwidgets", "threadweaver", "kparts",
                         "kcolorscheme", "ktextwidgets", "kitemviews", "purpose", "kwallet", "plasma-activities",
                         "phonon", "qt6-speech", "qt6-svg", "poppler", "freetype", "libtiff", "zlib"],
     "Dokumentbetrachter (PDF, Bilder, Comics)", mk=["kdoctools"],
     # seltene Formate (DjVu, EPub, Mobipocket, Markdown, PostScript) und EXIF-Drehung vorerst ohne
     flags="-DFORCE_NOT_REQUIRED_DEPENDENCIES='LibSpectre;KExiv2Qt6;DjVuLibre;EPub;QMobipocket6;QMobiPocket6;Discount'")
gear("gwenview", KF_GUI + ["exiv2", "kimageannotator", "lcms2", "baloo", "kparts", "purpose", "libtiff", "libpng",
                           "libjpeg-turbo", "plasma-activities", "kimageformats", "qt6-imageformats", "wayland",
                           "qt6-wayland", "qt6-multimedia"],
     "Bildbetrachter", mk=["kdoctools", "wayland-protocols", "plasma-wayland-protocols"], rel=2)
gear("kcharselect", KF_GUI + ["kbookmarks"], "Sonderzeichen auswählen", mk=["kdoctools"])
pkg("libzip", "1.11.4", "https://libzip.org/download/libzip-1.11.4.tar.xz", "ZIP-Bibliothek", "BSD-3-Clause",
    ["zlib", "bzip2", "xz", "zstd", "openssl"], ["cmake", "ninja"], style="cmake",
    flags="-DBUILD_EXAMPLES=OFF -DBUILD_REGRESS=OFF -DBUILD_DOC=OFF -DENABLE_GNUTLS=OFF -DENABLE_MBEDTLS=OFF")
pkg("kcolorpicker", "0.3.1", {"url": "https://github.com/ksnip/kColorPicker/archive/v0.3.1/kColorPicker-0.3.1.tar.gz"},
    "Farbwähler (Qt)", "LGPL-3.0-or-later", [QB], ["cmake", "ninja"], style="cmake",
    flags="-DBUILD_WITH_QT6=ON -DBUILD_SHARED_LIBS=ON")
pkg("kimageannotator", "0.7.2", {"url": "https://github.com/ksnip/kImageAnnotator/archive/v0.7.2/kImageAnnotator-0.7.2.tar.gz"},
    "Bildanmerkungen (Qt)", "LGPL-3.0-or-later", [QB, QS, "kcolorpicker"], ["cmake", "ninja", "qt6-tools"],
    style="cmake", flags="-DBUILD_WITH_QT6=ON -DBUILD_SHARED_LIBS=ON")

# ---------------------------------------------------------------------------------------------------
# Prüfungsmodus (symfonos-exam, docs/SEB.md): Kiosk-Compositor cage, Kiosk-Browser cog (WPE WebKit),
# FUSE 2 für das AppImage des Community-Clients seb-linux und QEMU für eine Windows-VM mit dem offiziellen SEB
# ---------------------------------------------------------------------------------------------------
pkg("fuse2", "2.9.9", "https://github.com/libfuse/libfuse/releases/download/fuse-2.9.9/fuse-2.9.9.tar.gz",
    "Dateisysteme im Benutzerraum (FUSE 2, für AppImages)", "GPL-2.0-only AND LGPL-2.1-only", ["glibc"],
    style="autotools", dir="fuse-2.9.9",
    # glibc ≥ 2.34 deklariert closefrom() selbst; ulockmgr_server bringt eine eigene, gleichnamige Funktion mit
    pre="sed -i 's/closefrom/fuse_closefrom/g' util/ulockmgr_server.c",
    flags="--disable-example MOUNT_FUSE_PATH=/usr/bin UDEV_RULES_PATH=/usr/lib/udev/rules.d INIT_D_PATH=/tmp/fuse2-init.d",
    # /dev/fuse legt devtmpfs an; die udev-Regel liefert fuse3 (99-fuse3.rules), das Init-Skript braucht systemd nicht
    post='rm -rf "$DESTDIR/dev" "$DESTDIR/tmp" "$DESTDIR/etc" "$DESTDIR/usr/lib/udev"\n'
         'chmod u+s "$DESTDIR/usr/bin/fusermount"',
    options={"hardening_reason": "fusermount ist setuid (wie bei Fedora und Arch)"})
pkg("seatd", "0.9.1", {"url": "https://git.sr.ht/~kennylevinsen/seatd/archive/0.9.1.tar.gz",
                       "filename": "seatd-0.9.1.tar.gz"},
    "libseat: Sitzungszugriff auf Grafik- und Eingabegeräte (über logind)", "MIT", ["systemd"], ["meson"],
    style="meson", dir="seatd-0.9.1",
    flags="-Dlibseat-logind=systemd -Dlibseat-seatd=disabled -Dlibseat-builtin=disabled -Dserver=disabled "
          "-Dexamples=disabled -Dman-pages=disabled -Dwerror=false",
    # meson.build setzt -D_FORTIFY_SOURCE=2, die Bau-Umgebung =3: mit -Werror bricht das ab
    rel=2)
pkg("wlroots", "0.19.1", "https://gitlab.freedesktop.org/wlroots/wlroots/-/releases/0.19.1/downloads/wlroots-0.19.1.tar.gz",
    "Bibliothek für Wayland-Compositoren (für cage)", "MIT",
    ["wayland", "libdrm", "mesa", "libinput", "libxkbcommon", "pixman", "seatd", "libdisplay-info", "systemd", "lcms2"],
    ["meson", "wayland-protocols", "hwdata"], style="meson",
    flags="-Dxwayland=disabled -Dexamples=false -Drenderers=gles2 -Dbackends=drm,libinput -Dallocators=gbm "
          "-Dsession=enabled -Dlibliftoff=disabled -Dxcb-errors=disabled -Dcolor-management=enabled")
pkg("cage", "0.2.1", "https://github.com/cage-kiosk/cage/releases/download/v0.2.1/cage-0.2.1.tar.gz",
    "Wayland-Kiosk: genau eine Anwendung im Vollbild (Prüfungsmodus)", "MIT",
    ["wlroots", "wayland", "pixman", "libxkbcommon"], ["meson", "wayland-protocols"], style="meson",
    flags="-Dman-pages=disabled")
pkg("libslirp", "4.9.1", {"url": "https://gitlab.freedesktop.org/slirp/libslirp/-/archive/v4.9.1/libslirp-v4.9.1.tar.gz"},
    "Benutzer-Netzwerk für QEMU (NAT ohne Root)", "BSD-3-Clause", ["glib2"], ["meson"], style="meson",
    dir="libslirp-v4.9.1")
# QEMU nur für x86_64-Gäste (Windows-VM mit dem offiziellen SEB); Anzeige über SDL (Wayland, läuft in cage).
# Die Firmware (SeaBIOS, edk2/OVMF) kommt wie bei LFS aus dem QEMU-Quellarchiv.
pkg("qemu", "10.1.0", "https://download.qemu.org/qemu-10.1.0.tar.xz",
    "Virtuelle Maschinen (x86_64, KVM) für den Prüfungsmodus mit Windows-VM", "GPL-2.0-only AND LGPL-2.1-or-later",
    ["glib2", "pixman", "zlib", "zstd", "sdl2", "libslirp", "libseccomp", "libcap-ng", "libaio", "libusb", "mesa",
     "libepoxy", "libdrm", "systemd"],
    ["python", "ninja", "meson", "bzip2", "flex", "bison"], dir="qemu-10.1.0", provides=["qemu-desktop"],
    build='cd "$S"\n'
          './configure --prefix=/usr --sysconfdir=/etc --localstatedir=/var --libexecdir=/usr/lib/qemu '
          '--target-list=x86_64-softmmu --enable-kvm --enable-sdl --disable-gtk --enable-slirp --enable-seccomp '
          '--enable-cap-ng --enable-linux-aio --enable-libusb --enable-opengl --enable-zstd --disable-docs '
          '--disable-werror --disable-download\n'
          'make',
    package='cd "$S"\nmake DESTDIR="$DESTDIR" install')

# TPM-2.0-Emulator für die Windows-VM (Windows 11 verlangt ein TPM); GitHub-Archive ohne configure
pkg("libtpms", "0.10.3", {"url": "https://github.com/stefanberger/libtpms/archive/v0.10.3/libtpms-0.10.3.tar.gz"},
    "TPM-Bibliothek (TPM 1.2 und 2.0)", "BSD-3-Clause", ["openssl"], ["autoconf", "automake", "libtool"],
    build='cd "$S"\nautoreconf -fi\n./configure --prefix=/usr --disable-static --with-openssl --with-tpm2\nmake',
    package='cd "$S"\nmake DESTDIR="$DESTDIR" install',
    security=["CVE-2026-21444", "CVE-2026-6726", "CVE-2026-6727", "CVE-2026-85769"])
pkg("swtpm", "0.10.2", {"url": "https://github.com/stefanberger/swtpm/archive/v0.10.2/swtpm-0.10.2.tar.gz"},
    "TPM-Emulator für virtuelle Maschinen (QEMU)", "BSD-3-Clause",
    ["libtpms", "json-glib", "glib2", "openssl", "gnutls", "libtasn1", "libseccomp"],
    ["autoconf", "automake", "libtool", "python"],
    build='cd "$S"\nautoreconf -fi\n./configure --prefix=/usr --sysconfdir=/etc --localstatedir=/var --disable-static '
          '--disable-tests --with-openssl --with-gnutls --with-seccomp --without-selinux --without-cuse\nmake',
    package='cd "$S"\nmake DESTDIR="$DESTDIR" install',
    security=["CVE-2026-75900"])

# Große C++-Bauten (WebKit, Chromium) brauchen länger als eine CI-Etappe: ccache im Bau-chroot (Teil des
# Zwischenstands) übernimmt die schon übersetzten Teile in die nächste Etappe. DESTDIR gilt erst beim Paketieren.
# Mit voller Parallelität erstickten WebKit/Chromium den CI-Rechner (»runner lost communication«): 3 Jobs,
# niedrige Priorität (NINJAFLAGS gilt auch für den Chromium-Teil von Qt WebEngine)
HEAVY_BUILD = 'nice -n 15 cmake --build "$S/_build" -j3'
CCACHE_BUILD = ('unset DESTDIR\nexport NINJAFLAGS=-j3 CCACHE_DIR=/var/cache/ccache-{name} CCACHE_MAXSIZE=6G CCACHE_BASEDIR="$S" '
                'CCACHE_COMPILERCHECK=content CCACHE_SLOPPINESS=include_file_mtime,include_file_ctime,time_macros\n'
                'mkdir -p "$CCACHE_DIR"\n')
# Kiosk-Browser für den Prüfungsmodus: WPE WebKit (für eingebettete Geräte und Kiosks) mit dem Starter cog.
# Inhaltsfilter (WebKit Content Blocker) statt Firefox-Richtlinien; die Firewall-Allowlist gilt zusätzlich.
pkg("unifdef", "2.12", "https://dotat.at/prog/unifdef/unifdef-2.12.tar.xz", "Entfernt #ifdef-Zweige (für WebKit)",
    "BSD-2-Clause", ["glibc"], style="make", mf='prefix=/usr CFLAGS="$CFLAGS -std=gnu17"', rel=2,
    # unifdef.c nennt eine Variable »constexpr« – seit C23 (Standard von GCC 15) ein Schlüsselwort
    package='cd "$S"\nmake DESTDIR="$DESTDIR" prefix=/usr install')
pkg("ruby", "3.4.5", "https://cache.ruby-lang.org/pub/ruby/3.4/ruby-3.4.5.tar.xz", "Ruby (Bauwerkzeug für WebKit)",
    "Ruby OR BSD-2-Clause", ["glibc", "openssl", "libyaml", "zlib", "libffi", "gdbm", "readline"],
    style="autotools", flags="--enable-shared --disable-rpath --disable-install-doc --with-baseruby=no")
pkg("libpsl", "0.21.5", "https://github.com/rockdaboot/libpsl/releases/download/0.21.5/libpsl-0.21.5.tar.gz",
    "Public Suffix List (Cookies, Domains)", "MIT", ["icu"], ["python"], style="autotools",
    flags="--enable-runtime=libicu --enable-builtin --disable-man")
pkg("nghttp2", "1.72.0", "https://github.com/nghttp2/nghttp2/releases/download/v1.72.0/nghttp2-1.72.0.tar.xz",
    "HTTP/2-Bibliothek", "MIT", ["glibc"], style="autotools", flags="--enable-lib-only")
pkg("glib-networking", "2.80.1", "https://download.gnome.org/sources/glib-networking/2.80/glib-networking-2.80.1.tar.xz",
    "TLS für GIO (GnuTLS)", "LGPL-2.1-or-later", ["glib2", "gnutls"], ["meson"], style="meson",
    flags="-Dgnutls=enabled -Dopenssl=disabled -Dlibproxy=disabled -Dgnome_proxy=disabled -Denvironment_proxy=enabled")
pkg("libsoup3", "3.6.5", "https://download.gnome.org/sources/libsoup/3.6/libsoup-3.6.5.tar.xz",
    "HTTP-Bibliothek (libsoup 3)", "LGPL-2.0-or-later",
    ["glib2", "glib-networking", "libpsl", "nghttp2", "sqlite", "brotli", "zlib"], ["meson"], style="meson",
    dir="libsoup-3.6.5",
    flags="-Dintrospection=disabled -Dvapi=disabled -Dtests=false -Ddocs=disabled -Dsysprof=disabled "
          "-Dautobahn=disabled -Dpkcs11_tests=disabled -Dtls_check=false -Dgssapi=disabled -Dntlm=disabled "
          "-Dbrotli=enabled")
pkg("libwpe", "1.16.3", "https://wpewebkit.org/releases/libwpe-1.16.3.tar.xz", "Plattformschnittstelle für WPE WebKit",
    "BSD-2-Clause", ["libxkbcommon", "mesa"], ["meson"], style="meson", flags="-Dbuild-docs=false")
pkg("wpebackend-fdo", "1.16.1", "https://wpewebkit.org/releases/wpebackend-fdo-1.16.1.tar.xz",
    "Wayland-Backend für WPE WebKit", "BSD-2-Clause", ["libwpe", "wayland", "libepoxy", "glib2", "mesa"],
    ["meson", "wayland-protocols"], style="meson", flags="-Dbuild_docs=false")
# behobene Lücken seit 2.50.0, aus den Meldungen WSA-2025-0006 bis WSA-2026-0008 (https://wpewebkit.org/security/)
WPEWEBKIT_CVES = """
CVE-2024-1283 CVE-2024-4367 CVE-2024-7966 CVE-2024-8193 CVE-2024-8198 CVE-2024-8636 CVE-2024-9123 CVE-2024-43091
CVE-2024-43097 CVE-2024-43767 CVE-2024-43768 CVE-2025-0436 CVE-2025-0444 CVE-2025-8901 CVE-2025-9478 CVE-2025-10502
CVE-2025-13502 CVE-2025-13947 CVE-2025-14174 CVE-2025-26416 CVE-2025-32318 CVE-2025-43213 CVE-2025-43214
CVE-2025-43343 CVE-2025-43392 CVE-2025-43421 CVE-2025-43425 CVE-2025-43427 CVE-2025-43429 CVE-2025-43430
CVE-2025-43431 CVE-2025-43432 CVE-2025-43433 CVE-2025-43434 CVE-2025-43438 CVE-2025-43440 CVE-2025-43441
CVE-2025-43443 CVE-2025-43457 CVE-2025-43458 CVE-2025-43501 CVE-2025-43511 CVE-2025-43529 CVE-2025-43531
CVE-2025-43535 CVE-2025-43536 CVE-2025-43541 CVE-2025-46299 CVE-2025-48622 CVE-2025-54627 CVE-2025-66287
CVE-2026-0908 CVE-2026-3536 CVE-2026-3538 CVE-2026-3909 CVE-2026-3931 CVE-2026-4448 CVE-2026-4460 CVE-2026-4464
CVE-2026-5283 CVE-2026-5870 CVE-2026-6296 CVE-2026-6298 CVE-2026-6364 CVE-2026-7353 CVE-2026-7354 CVE-2026-7359
CVE-2026-7900 CVE-2026-7920 CVE-2026-7923 CVE-2026-7942 CVE-2026-7943 CVE-2026-7949 CVE-2026-8579 CVE-2026-9877
CVE-2026-9878 CVE-2026-9879 CVE-2026-9882 CVE-2026-9893 CVE-2026-9899 CVE-2026-9900 CVE-2026-9901 CVE-2026-9904
CVE-2026-9908 CVE-2026-9909 CVE-2026-9910 CVE-2026-9911 CVE-2026-9913 CVE-2026-9914 CVE-2026-9915 CVE-2026-9916
CVE-2026-9923 CVE-2026-9925 CVE-2026-9926 CVE-2026-9927 CVE-2026-9935 CVE-2026-9940 CVE-2026-9941 CVE-2026-9942
CVE-2026-9944 CVE-2026-9946 CVE-2026-9953 CVE-2026-9965 CVE-2026-9969 CVE-2026-9975 CVE-2026-9981 CVE-2026-9982
CVE-2026-9983 CVE-2026-9998 CVE-2026-10009 CVE-2026-10011 CVE-2026-10012 CVE-2026-10018 CVE-2026-10019
CVE-2026-10881 CVE-2026-10883 CVE-2026-10889 CVE-2026-10907 CVE-2026-10919 CVE-2026-10941 CVE-2026-10974
CVE-2026-10977 CVE-2026-10979 CVE-2026-10985 CVE-2026-10993 CVE-2026-10994 CVE-2026-11004 CVE-2026-11024
CVE-2026-11039 CVE-2026-11040 CVE-2026-11051 CVE-2026-11057 CVE-2026-11061 CVE-2026-11065 CVE-2026-11066
CVE-2026-11087 CVE-2026-11088 CVE-2026-11090 CVE-2026-11104 CVE-2026-11109 CVE-2026-11110 CVE-2026-11111
CVE-2026-11113 CVE-2026-11121 CVE-2026-11123 CVE-2026-11124 CVE-2026-11137 CVE-2026-11138 CVE-2026-11159
CVE-2026-11191 CVE-2026-11663 CVE-2026-11675 CVE-2026-13780 CVE-2026-13781 CVE-2026-13834 CVE-2026-13841
CVE-2026-13859 CVE-2026-13877 CVE-2026-13883 CVE-2026-13971 CVE-2026-14044 CVE-2026-14125 CVE-2026-14152
CVE-2026-14382 CVE-2026-14386 CVE-2026-14387 CVE-2026-14388 CVE-2026-14389 CVE-2026-14390 CVE-2026-14396
CVE-2026-14398 CVE-2026-14400 CVE-2026-14410 CVE-2026-14411 CVE-2026-14412 CVE-2026-14413 CVE-2026-14414
CVE-2026-14418 CVE-2026-14419 CVE-2026-14425 CVE-2026-14427 CVE-2026-14429 CVE-2026-15109 CVE-2026-15766
CVE-2026-15774 CVE-2026-16413 CVE-2026-16417 CVE-2026-17653 CVE-2026-17655 CVE-2026-17667 CVE-2026-17668
CVE-2026-17671 CVE-2026-17675 CVE-2026-17678 CVE-2026-17682 CVE-2026-17683 CVE-2026-17687 CVE-2026-17689
CVE-2026-17697 CVE-2026-17702 CVE-2026-17704 CVE-2026-17714 CVE-2026-17717 CVE-2026-17718 CVE-2026-17721
CVE-2026-17740 CVE-2026-17745 CVE-2026-17750 CVE-2026-17757 CVE-2026-17771 CVE-2026-17785 CVE-2026-17801
CVE-2026-17832 CVE-2026-17847 CVE-2026-17914 CVE-2026-19160 CVE-2026-19161 CVE-2026-19173 CVE-2026-19176
CVE-2026-20608 CVE-2026-20635 CVE-2026-20636 CVE-2026-20643 CVE-2026-20644 CVE-2026-20652 CVE-2026-20664
CVE-2026-20665 CVE-2026-20676 CVE-2026-20691 CVE-2026-28847 CVE-2026-28857 CVE-2026-28859 CVE-2026-28861
CVE-2026-28871 CVE-2026-28883 CVE-2026-28901 CVE-2026-28902 CVE-2026-28903 CVE-2026-28904 CVE-2026-28905
CVE-2026-28907 CVE-2026-28942 CVE-2026-28946 CVE-2026-28947 CVE-2026-28953 CVE-2026-28955 CVE-2026-28958
CVE-2026-28984 CVE-2026-39872 CVE-2026-43658 CVE-2026-43660 CVE-2026-43663 CVE-2026-43670 CVE-2026-43676
CVE-2026-43699 CVE-2026-43701 CVE-2026-43705 CVE-2026-43707 CVE-2026-43712 CVE-2026-43713 CVE-2026-43715
CVE-2026-43716 CVE-2026-43720 CVE-2026-43721 CVE-2026-43725 CVE-2026-43726 CVE-2026-43727 CVE-2026-43731
CVE-2026-43732 CVE-2026-43734 CVE-2026-43740 CVE-2026-43742 CVE-2026-43745 CVE-2026-43804 CVE-2026-64713
CVE-2026-64715 CVE-2026-64719 CVE-2026-64728 CVE-2026-64730 CVE-2026-64753 CVE-2026-64757 CVE-2026-64778
CVE-2026-64779 CVE-2026-64780 CVE-2026-64781 CVE-2026-64782 CVE-2026-64783 CVE-2026-64784 CVE-2026-64787
CVE-2026-65331 CVE-2026-65332 CVE-2026-65333 CVE-2026-65334 CVE-2026-65336 CVE-2026-65337 CVE-2026-65338
CVE-2026-65340 CVE-2026-65341 CVE-2026-65351 CVE-2026-76041 CVE-2026-78904 CVE-2026-78905 CVE-2026-78906
CVE-2026-78914 CVE-2026-78958 CVE-2026-78965 CVE-2026-79020 CVE-2026-79043 CVE-2026-79112 CVE-2026-79118
CVE-2026-79120 CVE-2026-79127 CVE-2026-79130 CVE-2026-79131 CVE-2026-79144 CVE-2026-79147 CVE-2026-79149
CVE-2026-79188 CVE-2026-79189 CVE-2026-79229 CVE-2026-79269 CVE-2026-79270 CVE-2026-79275 CVE-2026-84635
CVE-2026-86898 CVE-2026-86922 CVE-2026-86973 CVE-2026-86974 CVE-2026-86985 CVE-2026-86986 CVE-2026-112599
CVE-2026-112615 CVE-2026-112623 CVE-2026-112626 CVE-2026-112637 CVE-2026-112639 CVE-2026-112640 CVE-2026-112651
CVE-2026-112653 CVE-2026-112654 CVE-2026-112655 CVE-2026-112666 CVE-2026-112673 CVE-2026-112684 CVE-2026-112686
CVE-2026-112693 CVE-2026-112695 CVE-2026-112697 CVE-2026-112702 CVE-2026-113897 CVE-2026-113901 CVE-2026-113903
CVE-2026-113904 CVE-2026-113949 CVE-2026-132500 CVE-2026-135055 CVE-2026-146739 CVE-2026-154236
""".split()
WPEWEBKIT_FIX = r"""f="$S/Source/cmake/FindGStreamer.cmake"
sed -i 's/^    list(APPEND _GSTREAMER_REQUIRED_VARS .*/    if (GStreamer_FIND_REQUIRED_${_component})\n    &\n    endif ()/' "$f"
grep -q 'if (GStreamer_FIND_REQUIRED_' "$f"
# getDMABuf() braucht GStreamer-GL, wird aber auch ohne übersetzt
for f in gstreamer/VideoFrameGStreamer.cpp gstreamer/VideoFrameGStreamer.h texmap/coordinated/CoordinatedPlatformLayerBufferVideo.cpp; do
  f="$S/Source/WebCore/platform/graphics/$f"
  sed -i 's/^#if USE(GBM) && GST_CHECK_VERSION(1, 24, 0)$/#if USE(GBM) \&\& USE(GSTREAMER_GL) \&\& GST_CHECK_VERSION(1, 24, 0)/' "$f"
  grep -q '^#if USE(GBM) && USE(GSTREAMER_GL)' "$f"
done
sed -i 's/^#if GST_CHECK_VERSION(1, 24, 0)$/#if USE(GSTREAMER_GL) \&\& GST_CHECK_VERSION(1, 24, 0)/' "$f"
grep -q '^#if USE(GSTREAMER_GL) && GST_CHECK_VERSION' "$f"
# ohne das speichert ccache nichts, was vorkompilierte Header nutzt (JavaScriptCore, WebCore)
export CCACHE_SLOPPINESS="$CCACHE_SLOPPINESS,pch_defines" CXXFLAGS="$CXXFLAGS -fpch-preprocess" CFLAGS="$CFLAGS -fpch-preprocess"
"""
pkg("wpewebkit", "2.54.6", "https://wpewebkit.org/releases/wpewebkit-2.54.6.tar.xz",
    "WPE WebKit: Browser-Engine für Kiosk-Anwendungen", "LGPL-2.1-or-later AND BSD-2-Clause",
    ["glib2", "libsoup3", "libwpe", "wpebackend-fdo", "icu", "harfbuzz", "libjpeg-turbo", "libpng", "libwebp",
     "libxml2", "libxslt", "sqlite", "zlib", "libgcrypt", "libtasn1", "libepoxy", "mesa", "libdrm", "libxkbcommon",
     "cairo", "fontconfig", "freetype", "lcms2", "libavif", "libjxl", "bubblewrap", "xdg-dbus-proxy",
     "libseccomp", "systemd", "wayland", "gstreamer", "gst-plugins-base"],
    ["cmake", "ninja", "perl", "python", "ruby", "gperf", "unifdef", "wayland-protocols", "ccache"], security=WPEWEBKIT_CVES,
    # Video bleibt an (GStreamer): ohne ENABLE_VIDEO übersetzt WebCore nicht (DocumentFullscreen nutzt HTMLVideoElement)
    # OPTIONAL_COMPONENTS (gl, mpegts) verlangt FindGStreamer.cmake trotzdem: nur die Pflichtteile prüfen
    build=CCACHE_BUILD.format(name="wpewebkit") + WPEWEBKIT_FIX + 'cmake -S "$S" -B "$S/_build" -G Ninja -DCMAKE_INSTALL_PREFIX=/usr '
          '-DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER_LAUNCHER=ccache '
          '-DCMAKE_CXX_COMPILER_LAUNCHER=ccache -DPORT=WPE -DENABLE_DOCUMENTATION=OFF -DENABLE_INTROSPECTION=OFF -DENABLE_WEBDRIVER=OFF '
          "-DENABLE_WEB_AUDIO=OFF -DENABLE_MEDIA_STREAM=OFF -DENABLE_MEDIA_RECORDER=OFF "
          "-DUSE_GSTREAMER_GL=OFF -DUSE_GSTREAMER_MPEGTS=OFF -DUSE_GSTREAMER_WEBRTC=OFF "
          "-DENABLE_WEB_CODECS=OFF -DENABLE_MEDIA_SESSION=OFF -DENABLE_GAMEPAD=OFF -DENABLE_SPEECH_SYNTHESIS=OFF "
          "-DENABLE_ENCRYPTED_MEDIA=OFF -DUSE_ATK=OFF -DUSE_LIBBACKTRACE=OFF -DUSE_SYSPROF_CAPTURE=OFF "
          "-DUSE_WOFF2=OFF -DENABLE_WPE_PLATFORM=OFF -DENABLE_BUBBLEWRAP_SANDBOX=ON -DENABLE_JOURNALD_LOG=ON "
          "-DUSE_LIBHYPHEN=OFF -DENABLE_MINIBROWSER=OFF -DENABLE_API_TESTS=OFF "
          # keine Rechtschreibhilfe in Prüfungen (seit 2.52 sonst an, braucht enchant)
          "-DENABLE_SPELLCHECK=OFF -Wno-dev" + '\n' + HEAVY_BUILD + '\nccache -s || true',
    rel=2, package='DESTDIR="$DESTDIR" cmake --install "$S/_build"')
pkg("cog", "0.18.5", "https://wpewebkit.org/releases/cog-0.18.5.tar.xz",
    "Kiosk-Browser auf WPE WebKit (ohne Adressleiste, mit Inhaltsfilter)", "MIT",
    ["wpewebkit", "libwpe", "wpebackend-fdo", "libsoup3", "glib2", "wayland", "libxkbcommon", "cairo", "mesa"],
    ["meson", "wayland-protocols"], style="meson",
    flags="-Dplatforms=wayland,headless -Dwpe_api=2.0 -Dmanpages=false -Dlibmanette=disabled -Ddocumentation=false")

# Safe Exam Browser direkt im System: der Linux-Client seb-linux (Qt 6). Er braucht Qt WebEngine – sein
# WebKitGTK-Zweig ist nur ein Platzhalter. Qt WebEngine (Chromium) baut auf einem CI-Rechner länger als eine
# Bauetappe; ccache im Bau-chroot (/var/cache/ccache-qtwebengine, Teil des Zwischenstands) trägt die bereits
# übersetzten Teile in die nächste Etappe, bis der Bau einmal durchläuft.
pkg("xxhash", "0.8.4", {"url": "https://github.com/Cyan4973/xxHash/archive/v0.8.4/xxHash-0.8.4.tar.gz"},
    "Schnelle Prüfsummen (für ccache)", "BSD-2-Clause", ["glibc"], style="make", dir="xxHash-0.8.4",
    mf="PREFIX=/usr", package='cd "$S"\nmake DESTDIR="$DESTDIR" PREFIX=/usr install\nrm -f "$DESTDIR"/usr/lib/libxxhash.a')
pkg("ccache", "4.11.3", "https://github.com/ccache/ccache/releases/download/v4.11.3/ccache-4.11.3.tar.xz",
    "Compiler-Cache (setzt den Bau von Qt WebEngine über mehrere Etappen fort)", "GPL-3.0-or-later",
    ["zstd", "xxhash"], ["cmake", "ninja"], style="cmake",
    flags="-DDEPS=LOCAL -DREDIS_STORAGE_BACKEND=OFF -DHTTP_STORAGE_BACKEND=OFF -DENABLE_TESTING=OFF "
          "-DENABLE_DOCUMENTATION=OFF")
pkg("nodejs", "22.20.0", "https://nodejs.org/dist/v22.20.0/node-v22.20.0.tar.xz",
    "Node.js (Bauwerkzeug für Qt WebEngine)", "MIT", ["openssl", "zlib", "brotli", "icu", "nghttp2", "gcc"],
    ["python", "ninja"], dir="node-v22.20.0",
    build='cd "$S"\n./configure --prefix=/usr --shared-openssl --shared-zlib --shared-brotli --shared-nghttp2 '
          '--with-intl=system-icu --openssl-use-def-ca-store --ninja\nmake',
    package='cd "$S"\nmake DESTDIR="$DESTDIR" install')
pkg("python-six", "1.17.0", "https://files.pythonhosted.org/packages/source/s/six/six-1.17.0.tar.gz",
    "Python-2/3-Kompatibilität", "MIT", ["python"], ["python-setuptools", "python-wheel"], style="python", arch="any")
pkg("python-webencodings", "0.5.1", "https://files.pythonhosted.org/packages/source/w/webencodings/webencodings-0.5.1.tar.gz",
    "Zeichenkodierungen nach WHATWG", "BSD-3-Clause", ["python"], ["python-setuptools", "python-wheel"],
    style="python", arch="any")
pkg("python-html5lib", "1.1", "https://files.pythonhosted.org/packages/source/h/html5lib/html5lib-1.1.tar.gz",
    "HTML5-Parser (Bauwerkzeug für Qt WebEngine)", "MIT", ["python", "python-six", "python-webencodings"],
    ["python-setuptools", "python-wheel"], style="python", arch="any")
# Eigene Reihe seit 2026: hängt nicht mehr an der Qt-Version (verlangt Qt ab 6.8) und bekommt die Chromium-Korrekturen
# ICU aus dem Quellpaket: 6.140 verlangt ICU 78, unser 77.1 zu wechseln hieße Qt, Boost und deren Nutzer neu zu bauen
QTWEBENGINE = "6.140.1"
QTWEBENGINE_FLAGS = ("-DQT_BUILD_TESTS=OFF -DQT_BUILD_EXAMPLES=OFF -DQT_GENERATE_SBOM=OFF "
                     "-DFEATURE_qtpdf_build=OFF -DFEATURE_webengine_proprietary_codecs=OFF "
                     "-DFEATURE_webengine_rust_build=OFF -DFEATURE_webengine_kerberos=OFF -DFEATURE_webengine_spellchecker=OFF "
                     "-DFEATURE_webengine_system_icu=OFF -DFEATURE_webengine_system_libevent=OFF "
                     "-DFEATURE_webengine_system_ffmpeg=OFF -DFEATURE_webengine_system_libvpx=OFF "
                     "-DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache")
pkg("qt6-webengine", QTWEBENGINE, "https://download.qt.io/official_releases/qtwebengine/"
    f"{QTWEBENGINE.rsplit('.', 1)[0]}/{QTWEBENGINE}/src/qtwebengine-everywhere-src-{QTWEBENGINE}.tar.xz",
    "Qt WebEngine (Chromium) – Browser-Engine für den Safe Exam Browser", "LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only",
    ["qt6-base", "qt6-declarative", "qt6-webchannel", "qt6-positioning", "nss", "nspr", "dbus", "fontconfig",
     "freetype", "harfbuzz", "libjpeg-turbo", "libpng", "libwebp", "libxml2", "libxslt", "lcms2", "zlib",
     "opus", "alsa-lib", "pulseaudio", "pipewire", "libdrm", "mesa", "libxkbcommon", "libxcomposite", "libxdamage",
     "libxrandr", "libxtst", "libxshmfence", "libxkbfile", "pciutils", "glib2", "systemd"],
    ["cmake", "ninja", "pkgconf", "perl", "python", "python-html5lib", "nodejs", "gperf", "bison", "flex", "ccache",
     "qt6-tools"],
    # DESTDIR ist beim Bauen gesetzt: ohne »unset« installiert der Teilbau das Hilfsprogramm gn ins Paket statt
    # nach _build/install/bin, und der Chromium-Teil findet es nicht (»Could not find suitable gn to run«)
    # egl_dmabuf.h benutzt dev_t ohne <sys/types.h> (https://issues.webrtc.org/issues/597038059)
    build='f="$S/src/3rdparty/chromium/third_party/webrtc/modules/desktop_capture/linux/wayland/egl_dmabuf.h"\n'
          'grep -q "sys/types.h" "$f" || sed -i "s|^#include <gbm.h>|&\\n#include <sys/types.h>|" "$f"\n'
          'unset DESTDIR\nexport NINJAFLAGS=-j3 CCACHE_DIR=/var/cache/ccache-qtwebengine CCACHE_MAXSIZE=6G CCACHE_BASEDIR="$S" '
          'CCACHE_COMPILERCHECK=content CCACHE_SLOPPINESS=include_file_mtime,include_file_ctime,time_macros\n'
          'mkdir -p "$CCACHE_DIR"\n'
          'cmake -S "$S" -B "$S/_build" -G Ninja -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=Release '
          '-DCMAKE_SYSTEM_VERSION=6.0 ' + QTWEBENGINE_FLAGS + '\n'
          + HEAVY_BUILD + '\nccache -s || true',
    package='DESTDIR="$DESTDIR" cmake --install "$S/_build"\n' + QT_LINKS)
pkg("seb-linux", "0.6.0", {"url": "https://github.com/Jvr2022/seb-linux/archive/refs/tags/v0.6.0.tar.gz",
                           "filename": "seb-linux-0.6.0.tar.gz"},
    "Safe Exam Browser für Linux (Community-Client, Qt 6 mit Qt WebEngine)", "MPL-2.0",
    ["qt6-base", "qt6-webengine", "zlib", "hicolor-icon-theme", "shared-mime-info"], ["qt6-tools"],
    dir="seb-linux-0.6.0",
    build='cd "$S"\n/usr/lib/qt6/bin/qmake seb-linux-qt.pro CONFIG+=force_qtwebengine\nmake',
    package='cd "$S"\nmake INSTALL_ROOT="$DESTDIR" install')

# ---------------------------------------------------------------------------------------------------
# Schriften
# ---------------------------------------------------------------------------------------------------
FONT_PKG = '''cd "$SRCDIR"
find . -type f \\( -name '*.ttf' -o -name '*.ttc' -o -name '*.otf' \\) {filter} -print0 |
  while IFS= read -r -d '' f; do install -Dm644 "$f" "$DESTDIR/usr/share/fonts/{dir}/$(basename "$f")"; done
'''
pkg("inter-font", "4.1", {"url": "https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip"},
    "Schrift Inter (Oberfläche)", "OFL-1.1", ["fontconfig"], arch="any", build=":",
    package=FONT_PKG.format(filter="-not -path '*/web/*' -not -path '*/extras/*'", dir="inter"))
pkg("jetbrains-mono-font", "2.304", {"url": "https://github.com/JetBrains/JetBrainsMono/releases/download/v2.304/JetBrainsMono-2.304.zip"},
    "Schrift JetBrains Mono (Terminal, Code)", "OFL-1.1", ["fontconfig"], arch="any", build=":",
    package=FONT_PKG.format(filter="-path '*/fonts/ttf/*'", dir="jetbrains-mono"))
pkg("dejavu-fonts", "2.37", "https://github.com/dejavu-fonts/dejavu-fonts/releases/download/version_2_37/dejavu-fonts-ttf-2.37.tar.bz2",
    "Schriften DejaVu (große Zeichenabdeckung)", "Bitstream-Vera", ["fontconfig"], arch="any", build=":",
    package=FONT_PKG.format(filter="", dir="dejavu") +
            'install -d "$DESTDIR/usr/share/fontconfig/conf.avail"\n'
            'cp dejavu-fonts-ttf-2.37/fontconfig/*.conf "$DESTDIR/usr/share/fontconfig/conf.avail/"')
pkg("noto-color-emoji", "2.047", {"url": "https://github.com/googlefonts/noto-emoji/raw/v2.047/fonts/NotoColorEmoji.ttf",
                                  "filename": "NotoColorEmoji-2.047.ttf"},
    "Farbige Emoji (Noto)", "OFL-1.1", ["fontconfig"], arch="any", build=":",
    package='install -Dm644 "$SRCDIR/NotoColorEmoji-2.047.ttf" "$DESTDIR/usr/share/fonts/noto/NotoColorEmoji.ttf"')

# ---------------------------------------------------------------------------------------------------
# symfonOS: Desktop-Voreinstellungen und Metapaket
# ---------------------------------------------------------------------------------------------------
pkg("symfonos-desktop-config", "1.0", {"path": "@/desktop"},
    "symfonOS-Desktop: Farbschemata, globales Design, SDDM (Wayland), PAM, Voreinstellungen", "GPL-3.0-or-later",
    ["plasma-workspace", "sddm", "inter-font", "jetbrains-mono-font", "breeze-icons"], arch="any", build=":",
    package=r'''cd "$SRCDIR/desktop"
install -d "$DESTDIR/usr/share/color-schemes" "$DESTDIR/usr/share/plasma/look-and-feel" "$DESTDIR/etc/xdg/plasma-workspace/env"
cp color-schemes/*.colors "$DESTDIR/usr/share/color-schemes/"
cp -r look-and-feel/. "$DESTDIR/usr/share/plasma/look-and-feel/"
install -m644 xdg/kdeglobals xdg/kwinrc xdg/kxkbrc "$DESTDIR/etc/xdg/"
install -m644 xdg/plasma-workspace-env-symfonos.sh "$DESTDIR/etc/xdg/plasma-workspace/env/"
install -Dm644 branding/symfonos.svg "$DESTDIR/usr/share/icons/hicolor/scalable/apps/symfonos.svg"
install -Dm644 sddm/10-symfonos.conf "$DESTDIR/usr/lib/sddm/sddm.conf.d/10-symfonos.conf"
for f in pam.d/*; do install -Dm644 "$f" "$DESTDIR/etc/$f"; done
install -Dm644 /dev/stdin "$DESTDIR/usr/lib/systemd/system-preset/40-symfonos-desktop.preset" <<'PRE'
# grafischer Start (Alias default.target); »disable *« in 99-symfonos-default.preset nähme ihn sonst weg
enable graphical.target
enable sddm.service
enable accounts-daemon.service
enable upower.service
enable bluetooth.service
# Drucken: CUPS startet bei Bedarf über den Socket, Avahi findet Netzwerkdrucker
enable cups.socket
enable cups.path
enable avahi-daemon.service
enable avahi-daemon.socket
# Desktop-Netz über NetworkManager (WLAN über iwd); systemd-networkd darf dieselben Schnittstellen nicht verwalten
enable NetworkManager.service
# Mobilfunkmodems (LTE/5G über MBIM/QMI); startet nur Modems, die es auch gibt
enable ModemManager.service
disable systemd-networkd.service
disable systemd-networkd.socket
disable systemd-networkd-varlink.socket
disable systemd-networkd-wait-online.service
enable NetworkManager-wait-online.service
# Echtzeit-Priorität für PipeWire, Laufwerke im Dateimanager, Systemklänge beim Start und Herunterfahren
enable rtkit-daemon.service
enable udisks2.service
enable canberra-system-bootup.service
enable canberra-system-shutdown.service
enable canberra-system-shutdown-reboot.service
PRE
install -d "$DESTDIR/etc/systemd/system"
ln -s /usr/lib/systemd/system/graphical.target "$DESTDIR/etc/systemd/system/default.target"
# Firewall: mDNS/DNS-SD aus dem lokalen Netz (Avahi findet Drucker und Dienste; wie Fedoras Workstation-Zone)
install -Dm644 /dev/stdin "$DESTDIR/etc/nftables.d/50-mdns.nft" <<'NFT'
ip daddr 224.0.0.251 udp dport 5353 accept comment "mDNS (Avahi)"
ip6 daddr ff02::fb udp dport 5353 accept comment "mDNS (Avahi)"
NFT
''', backup=["etc/xdg/kdeglobals", "etc/xdg/kwinrc", "etc/xdg/kxkbrc", "etc/pam.d/kde",
                "etc/nftables.d/50-mdns.nft"], rel=13)

DESKTOP = ["symfonos-base", "symfonos-desktop-config", "plasma-desktop", "plasma-workspace", "kwin", "xwayland",
           "sddm", "sddm-kcm", "breeze", "breeze-icons", "qqc2-breeze-style", "qqc2-desktop-style",
           "plasma-integration", "xdg-desktop-portal-kde", "kscreen", "powerdevil", "plasma-pa", "kinfocenter",
           "systemsettings", "kde-cli-tools", "kmenuedit", "kwallet-pam", "ksshaskpass", "kwrited", "milou",
           "polkit-kde-agent-1", "plasma-systemmonitor", "ksystemstats", "kdeplasma-addons", "ocean-sound-theme",
           "kactivitymanagerd", "kglobalacceld", "kimageformats", "qt6-imageformats", "qt6-translations",
           "qt6-wayland", "mesa", "vulkan-loader", "libva", "pipewire", "wireplumber", "alsa-utils", "ffmpeg",
           "xdg-user-dirs", "networkmanager", "networkmanager-openvpn", "networkmanager-l2tp", "openconnect", "plasma-nm", "bluez", "bluedevil", "rtkit", "wireless-regdb", "udisks2", "cups", "cups-filters", "nss-mdns", "print-manager", "flatpak", "discover", "flatpak-kcm", "konsole", "dolphin", "kate", "ark", "gwenview", "okular", "dragon", "haruna", "elisa", "kdenlive", "krita", "blender", "ardour", "spectacle", "symfonos-tools", "kcalc", "kcharselect",
           "cage", "cog", "seb-linux", "fuse2",
           "inter-font", "jetbrains-mono-font", "dejavu-fonts", "noto-color-emoji", "hunspell", "upower",
           "accountsservice", "polkit"]
pkg("symfonos-desktop", "2025.10", [], "symfonOS-Desktop (KDE Plasma 6, Wayland, PipeWire)", "GPL-3.0-or-later",
    DESKTOP, arch="any", style="meta", rel=24)

# ---------------------------------------------------------------------------------------------------
# Rezepte schreiben
# ---------------------------------------------------------------------------------------------------


def q(s: str) -> str:
    """TOML-Zeichenkette: einzeilig mit "…", mehrzeilig als '''…''' (Literal, keine Escapes)."""
    if "\n" in s or '"' in s or "\\" in s:
        if "'''" in s:
            raise ValueError("''' in Skript")
        return "'''\n" + s.strip("\n") + "\n'''"
    return '"' + s + '"'


def arr(xs) -> str:
    return "[" + ", ".join(q(x) for x in xs) + "]"


def old_sums(path: Path) -> dict:
    if not path.exists():
        return {}
    sums, url = {}, None
    for line in path.read_text().splitlines():
        m = re.match(r'\s*url\s*=\s*"([^"]+)"', line)
        if m:
            url = m.group(1)
        m = re.match(r'\s*sha256\s*=\s*"([^"]+)"', line)
        if m and url:
            sums[url] = m.group(1)
    return sums


# Neu gebaut am 24.11.2026 mit festem Bauordner (syp 1.0.0-30): die veröffentlichten Pakete hielten den
# zufällig benannten Bauordner fest (CFLAGS in *-config, Python-Metadaten, Debug-Pfade) – je eine Revision mehr.
NEUBAU_BAUORDNER = {
    "ardour", "boost", "fftw", "icu", "krita", "libaom", "llvm", "opencv", "python-cython", "python-docutils",
    "python-mako", "python-meson-python", "python-numpy", "python-ply", "python-pyparsing",
    "python-pyproject-metadata", "python-pyqt-builder", "python-pyqt6", "python-pyqt6-sip", "python-pyyaml",
    "python-setuptools-scm", "python-sip", "qt6-base", "qt6-declarative", "udisks2"
}
for _p in PKGS:
    if _p["name"] in NEUBAU_BAUORDNER:
        _v, _r = _p["version"].rsplit("-", 1)
        _p["version"] = f"{_v}-{int(_r) + 1}"

# In dieser Version behobene Lücken laut Änderungsliste des Projekts (→ syp audit, automatische Sicherheitsupdates).
# Bei der nächsten Version durch deren Lücken ersetzen.
SECURITY = {
    "cups": [
        "CVE-2025-58436", "CVE-2025-61915", "CVE-2026-27447", "CVE-2026-34978", "CVE-2026-34979",
        "CVE-2026-34980", "CVE-2026-34990", "CVE-2026-39314", "CVE-2026-39316", "CVE-2026-41079",
        "CVE-2026-55453", "CVE-2026-55467", "CVE-2026-55480", "CVE-2026-61702", "CVE-2026-87875",
        "CVE-2026-87876", "CVE-2026-105326", "CVE-2026-107655", "CVE-2026-107885", "CVE-2026-107886",
        "CVE-2026-107888", "CVE-2026-107890", "CVE-2026-118978"],
    "ffmpeg": [
        "CVE-2025-1594", "CVE-2025-9951", "CVE-2025-59728", "CVE-2025-59731", "CVE-2025-59732",
        "CVE-2025-59733", "CVE-2025-71476", "CVE-2026-66037", "CVE-2026-75146",
        "CVE-2026-107698", "CVE-2026-144455", "CVE-2026-144456", "CVE-2026-154745", "CVE-2026-154749",
        "CVE-2026-154755"],
    "flatpak": [
        "CVE-2026-34078", "CVE-2026-34079"],
    "libpng": [
        "CVE-2025-64505", "CVE-2025-64506", "CVE-2025-64720", "CVE-2025-65018", "CVE-2025-66293",
        "CVE-2026-22695", "CVE-2026-22801", "CVE-2026-25646", "CVE-2026-33416", "CVE-2026-33636",
        "CVE-2026-34757", "CVE-2026-46675"],
    "libxml2": [
        "CVE-2025-10911", "CVE-2026-0989", "CVE-2026-0990", "CVE-2026-0992",
        "CVE-2026-1757"],
    "libxslt": [
        "CVE-2025-7424", "CVE-2025-11731"],
    "openvpn": [
        "CVE-2025-13751", "CVE-2026-11771", "CVE-2026-12932", "CVE-2026-12996", "CVE-2026-13117",
        "CVE-2026-13122", "CVE-2026-13698", "CVE-2026-35058", "CVE-2026-40215", "CVE-2026-63649",
        "CVE-2026-81738", "CVE-2026-81830", "CVE-2026-82312", "CVE-2026-84226", "CVE-2026-84256",
        "CVE-2026-84471", "CVE-2026-84732", "CVE-2026-84790", "CVE-2026-135412", "CVE-2026-142094"],
}
SECURITY["qt6-webengine"] = re.findall(r"CVE-\d+-\d+", (RECIPES.parent / "qt6-webengine-cve.txt").read_text())
for _p in PKGS:
    if _p["name"] in SECURITY:
        _p["security"] = SECURITY[_p["name"]]


def render(p: dict, sums: dict) -> str:
    L = ["# symfonOS-Rezept – Format: siehe docs/PAKETFORMAT.md", GENERATED, "[package]",
         f"name = {q(p['name'])}", f"version = {q(p['version'])}"]
    if p["arch"]:
        L.append(f"arch = {q(p['arch'])}")
    L += [f"summary = {q(p['summary'])}", f"license = {q(p['license'])}"]
    urls = [s["url"] if isinstance(s, dict) and "url" in s else s for s in p["sources"] if not isinstance(s, dict) or "url" in s]
    if p["url"] or urls:
        L.append(f"url = {q(p['url'] or urls[0].rsplit('/', 1)[0] + '/')}")
    deps = [d for d in dict.fromkeys(p["depends"]) if d != p["name"]]
    mk = [d for d in dict.fromkeys(p["makedepends"]) if d != p["name"] and d not in deps]
    if deps:
        L.append(f"depends = {arr(deps)}")
    if mk:
        L.append(f"makedepends = {arr(mk)}")
    if p["provides"]:
        L.append(f"provides = {arr(p['provides'])}")
    if p["backup"]:
        L.append(f"backup = {arr(p['backup'])}")
    if p["security"]:
        L.append(f"security = {arr(p['security'])}")
    for s in p["sources"]:
        s = {"url": s} if isinstance(s, str) else dict(s)
        L.append("")
        L.append("[[source]]")
        if "url" in s:
            L.append(f"url = {q(s['url'])}")
            L.append(f"sha256 = {q(sums.get(s['url'], 'TODO'))}")
            if "filename" in s:
                L.append(f"filename = {q(s['filename'])}")
            if s.get("extract") is False:
                L.append("extract = false")
        else:
            L.append(f"path = {q(s['path'])}")
    L += ["", "[build]"]
    if p["dir"]:
        L.append(f"dir = {q(p['dir'])}")
    if p["style"]:
        L.append(f"style = {q(p['style'])}")
        if p["flags"]:
            L.append(f"configure_flags = {q(p['flags'])}")
        if p["mf"]:
            L.append(f"make_flags = {q(p['mf'])}")
        if p["pre"]:
            L.append(f"pre_configure = {q(p['pre'])}")
        if p["post"]:
            L.append(f"post_install = {q(p['post'])}")
    elif p["pre"]:
        L.append("prepare = " + q('cd "$S"\n' + p["pre"]))
    for step in ("build", "package"):
        if p[step] is not None:
            L.append(f"{step} = {q(p[step])}")
    if p["style"] is None and p["build"] is None:
        raise SystemExit(f"{p['name']}: weder style noch build")
    opts = dict(p["options"])
    if opts:
        L += ["", "[options]"]
        for k, v in opts.items():
            L.append(f"{k} = {arr(v) if isinstance(v, list) else q(v) if isinstance(v, str) else str(v).lower()}")
    if p["scripts"]:
        L += ["", "[scripts]"] + [f"{k} = {q(v)}" for k, v in p["scripts"].items()]
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="nur prüfen (Exit 1, wenn ein Rezept abweicht)")
    ap.add_argument("--list", action="store_true", help="Paketnamen ausgeben")
    a = ap.parse_args()
    names = [p["name"] for p in PKGS]
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise SystemExit(f"doppelt: {sorted(dup)}")
    if a.list:
        print("\n".join(names))
        return 0
    known = {d.name for d in RECIPES.iterdir() if d.is_dir()} | set(names)
    provided = {x.split("=")[0] for p in PKGS for x in p["provides"]}
    for f in RECIPES.glob("*/SYPBUILD.toml"):
        m = re.search(r"^provides = \[(.*)\]", f.read_text(), re.M)
        if m:
            provided |= set(re.findall(r'"([^"]+)"', m.group(1)))
    missing = sorted({d for p in PKGS for d in p["depends"] + p["makedepends"]
                      # mit Versionsbedingung (»name>=1.2«) zählt nur der Name
                      if re.split(r"[<>=]", d)[0] not in known and d not in provided})
    if missing:
        raise SystemExit(f"unbekannte Abhängigkeiten: {missing}")
    changed = 0
    for p in PKGS:
        path = RECIPES / p["name"] / "SYPBUILD.toml"
        if path.exists() and GENERATED not in path.read_text():
            print(f"übersprungen (von Hand gepflegt): {p['name']}", file=sys.stderr)
            continue
        text = render(p, old_sums(path))
        if path.exists() and path.read_text() == text:
            continue
        changed += 1
        if a.check:
            print(f"veraltet: {path.relative_to(ROOT)}")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    print(f"{len(PKGS)} Rezepte, {changed} {'abweichend' if a.check else 'geschrieben'}", file=sys.stderr)
    return 1 if a.check and changed else 0


if __name__ == "__main__":
    sys.exit(main())
