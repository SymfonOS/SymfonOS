"""Reserve-Kernel: Beim Update bleibt der laufende Kernel im Startmenü (Paket linux, kernel-hook, syp)."""
from __future__ import annotations

import os
import subprocess
import time
import tomllib

import pytest

from helpers import ROOT, keygen, make_pkg, publish, setup_root, syp

HOOK = ROOT / "system/usr/lib/syp/kernel-hook"
REZEPT = tomllib.loads((ROOT / "distro/recipes/linux/SYPBUILD.toml").read_text())
ALT, NEU = "6.16.1-symfonos", "6.18.71-2-symfonos"


@pytest.fixture
def system(tmp_path):
    """Kleine Systemwurzel; dracut, uname und grub-mkconfig sind Attrappen und schreiben mit, wofür sie liefen."""
    r, b, log = tmp_path / "r", tmp_path / "bin", tmp_path / "log"
    b.mkdir()
    log.write_text("")
    (r / "etc/kernel").mkdir(parents=True)
    (r / "etc/kernel/cmdline").write_text("root=UUID=x rw\n")
    for name, text in {
        "uname": f'cat "{tmp_path}/laufend"',
        "dracut": f'for z; do :; done; echo "dracut $z" >> "{log}"; echo "neu $*" > "$z"',
        "grub-mkconfig": f'echo grub-mkconfig >> "{log}"',
        "grub-editenv": f'echo "grub-editenv $2 $3" >> "{log}"',
        "bootctl": f'[ "$1" != set-default ] || echo "bootctl set-default [$2]" >> "{log}"',
        "symfonos-secureboot": "exit 0",
    }.items():
        (b / name).write_text(f"#!/bin/sh\n{text}\n")
        (b / name).chmod(0o755)

    class S:
        root, mod, aufrufe = r, r / "usr/lib/modules", log
        env = {**os.environ, "PATH": f"{b}:{os.environ['PATH']}", "KERNEL_HOOK_ROOT": str(r)}

        def laeuft(self, k):
            (tmp_path / "laufend").write_text(k + "\n")

        def kernel(self, k):
            (self.mod / k / "kernel").mkdir(parents=True)
            (self.mod / k / "vmlinuz").write_text(k)
            (self.mod / k / "kernel/tun.ko").write_text(k)

        def hook(self, *args):
            log.write_text("")
            subprocess.run(["sh", HOOK, *args], env=self.env, check=True, capture_output=True, text=True)
            return log.read_text()

        def skript(self, name, alt, neu):
            text = REZEPT["scripts"][name].replace("/usr/lib/modules", str(self.mod))
            subprocess.run(["sh", "-ec", text], check=True,
                           env={**self.env, "SYP_OLD_VERSION": alt, "SYP_NEW_VERSION": neu})

        def update(self, alt, neu, von, nach):
            """wie syp: pre_upgrade, neue Dateien, alte Paketdateien löschen, post_upgrade"""
            self.skript("pre_upgrade", alt, neu)
            self.kernel(nach)
            if not (self.mod / von / ".syp-reserve").exists():
                subprocess.run(["rm", "-r", self.mod / von], check=True)
            self.skript("post_upgrade", alt, neu)

    s = S()
    s.laeuft(ALT)
    s.kernel(ALT)
    return s


def efi(s):
    (s.root / "efi/loader").mkdir(parents=True)
    (s.root / "efi/loader/loader.conf").write_text("timeout 3\n")
    return s.root / "efi/EFI/Linux"


def test_update_behaelt_laufenden_kernel_uefi(system):
    s = system
    uki = efi(s)
    s.hook()
    (uki / f"symfonos-{ALT}.efi").write_text("bewährt")
    s.update("6.16.1-7", "6.18.71-2", ALT, NEU)
    assert (s.mod / ALT / "kernel/tun.ko").read_text() == ALT
    assert (s.mod / ALT / ".syp-reserve").exists() and not (s.mod / NEU / ".syp-reserve").exists()
    assert not (s.mod / ".reserve").exists()
    aufrufe = s.hook()
    assert NEU in aufrufe and ALT not in aufrufe
    # die bewährten Startdateien der Reserve bleiben unverändert
    assert (uki / f"symfonos-{ALT}.efi").read_text() == "bewährt"
    assert (uki / f"symfonos-{NEU}+3.efi").exists()      # drei Startversuche, sonst zurück zur Reserve
    # neue Kommandozeile (z. B. lockdown= mit Secure Boot): gilt auch für die Reserve
    t = time.time() + 10
    os.utime(s.root / "etc/kernel/cmdline", (t, t))
    assert ALT in s.hook()


def test_update_behaelt_laufenden_kernel_grub(system):
    s = system
    (s.root / "boot/grub").mkdir(parents=True)
    s.hook()
    s.update("6.16.1-7", "6.18.71-2", ALT, NEU)
    assert ALT not in s.hook()
    assert {p.name for p in (s.root / "boot").glob("*-symfonos*")} == {
        f"vmlinuz-{ALT}", f"initramfs-{ALT}.img", f"vmlinuz-{NEU}", f"initramfs-{NEU}.img"}


def test_reserve_nur_eine_und_nie_beim_zurueckgehen(system):
    s = system
    s.update("6.16.1-7", "6.18.71-2", ALT, NEU)
    # der neue Kernel startet nicht, die Reserve läuft weiter: sie bleibt auch beim nächsten Update
    s.update("6.18.71-2", "6.18.80-1", NEU, "6.18.80-1-symfonos")
    assert sorted(p.name for p in s.mod.iterdir()) == [ALT, "6.18.80-1-symfonos"]
    # der neue läuft: beim nächsten Update löst er die alte Reserve ab
    s.laeuft("6.18.80-1-symfonos")
    s.update("6.18.80-1", "6.18.81-1", "6.18.80-1-symfonos", "6.18.81-1-symfonos")
    assert {p.parent.name for p in s.mod.glob("*/.syp-reserve")} == {"6.18.80-1-symfonos"}
    assert len(list(s.mod.iterdir())) == 2
    # zurück zur älteren Fassung: die neuere stünde sonst weiter oben im Startmenü
    s.laeuft("6.18.81-1-symfonos")
    s.skript("pre_upgrade", "6.18.81-1", "6.18.80-1")
    assert not (s.mod / ".reserve").exists()


@pytest.mark.parametrize("weg", ["uefi", "grub"])
def test_aufraeumen_nach_sieben_tagen(system, weg):
    s = system
    if weg == "uefi":
        start = efi(s) / f"symfonos-{ALT}.efi"
    else:
        (s.root / "boot/grub").mkdir(parents=True)
        start = s.root / f"boot/vmlinuz-{ALT}"
    s.hook()
    s.update("6.16.1-7", "6.18.71-2", ALT, NEU)
    s.hook()
    s.laeuft(NEU)
    marke = s.mod / ALT / ".syp-reserve"
    assert s.hook("--aufraeumen") == "" and start.exists()       # noch keine sieben Tage alt
    alt = time.time() - 8 * 86400
    os.utime(marke, (alt, alt))
    s.laeuft(ALT)
    s.hook("--aufraeumen")
    assert start.exists() and marke.exists()                     # läuft gerade: nie entfernen
    s.laeuft(NEU)
    assert ("grub-mkconfig" in s.hook("--aufraeumen")) == (weg == "grub")
    assert not start.exists() and not (s.mod / ALT).exists() and (s.mod / NEU / "vmlinuz").exists()


@pytest.mark.parametrize("weg,gemerkt,zurueck", [
    ("uefi", f"symfonos-{ALT}.efi", True), ("uefi", "auto-windows", False),
    ("grub", f"gnulinux-advanced-1a2b>gnulinux-{ALT}-advanced-1a2b", True),
    ("grub", "osprober-efi-ABCD", False), ("grub", "gnulinux-simple-1a2b", False),
])
def test_gemerkter_alter_kernel_wird_zurueckgesetzt(system, weg, gemerkt, zurueck):
    """Sonst startete nach dem Update dauerhaft der alte Kernel, und weil er läuft, würde er nie entfernt."""
    s = system
    if weg == "uefi":
        efi(s)
        v = s.root / "sys/firmware/efi/efivars/LoaderEntryDefault-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f"
        v.parent.mkdir(parents=True)
        v.write_bytes(b"\x07\0\0\0" + (gemerkt + "\0").encode("utf-16-le"))
        aufruf = "bootctl set-default []"
    else:
        (s.root / "boot/grub").mkdir(parents=True)
        (s.root / "boot/grub/grubenv").write_text(f"# GRUB Environment Block\nsaved_entry={gemerkt}\n####")
        aufruf = "grub-editenv unset saved_entry"
    s.hook()
    assert aufruf not in s.hook()                        # derselbe Kernel (z. B. Firmware-Update): Auswahl bleibt
    s.update("6.16.1-7", "6.18.71-2", ALT, NEU)
    assert (aufruf in s.hook()) == zurueck
    assert aufruf not in s.hook()


def test_syp_uebernimmt_reserve_beim_zurueckgehen(tmp_path):
    """Dateien ohne Paket sind sonst ein Konflikt; ohne Ausnahme scheiterte die Rückkehr zum alten Kernel."""
    key, pub = keygen(tmp_path)
    repo = tmp_path / "repo"
    root = setup_root(tmp_path, repo, pub)
    publish(repo, key, make_pkg(tmp_path, "linux", "1-1", {"usr/lib/modules/1-1/vmlinuz": "paket"}, key))
    syp("-r", root, "sync")
    d = root / "usr/lib/modules/1-1"
    d.mkdir(parents=True)
    (d / "vmlinuz").write_text("reserve")
    r = syp("-r", root, "-y", "install", "linux", check=False)
    assert r.returncode == 1 and "keinem Paket zugeordnet" in r.stderr
    (d / ".syp-reserve").touch()
    syp("-r", root, "-y", "install", "linux")
    assert (d / "vmlinuz").read_text() == "paket" and not (d / ".syp-reserve").exists()


def test_aufraeumen_laeuft_taeglich():
    unit = (ROOT / "system/usr/lib/systemd/system/syp-sync.service").read_text()
    assert "ExecStartPost=-/usr/lib/syp/kernel-hook --aufraeumen" in unit


def namen(uki):
    return sorted(p.name.removeprefix("symfonos-").removesuffix(".efi") for p in uki.iterdir())


def test_startversuche_nur_mit_reserve(system):
    """systemd-boot zählt »+3« herunter und nimmt nach drei gescheiterten Starts die Reserve."""
    s = system
    uki = efi(s)
    s.hook()
    assert namen(uki) == [ALT]                           # einziger Kernel: nichts zum Zurückfallen, kein Zähler
    s.update("6.16.1-7", "6.18.71-2", ALT, NEU)
    s.hook()
    assert namen(uki) == [ALT, f"{NEU}+3"]
    # stürzt der unbewährte Kernel ab, startet er von selbst neu; der bewährte behält die Kommandozeile
    assert " panic=30 " in (uki / f"symfonos-{NEU}+3.efi").read_text()
    assert "panic=" not in (uki / f"symfonos-{ALT}.efi").read_text()
    # zweimal gestartet, nie angekommen; ein Firmware-Update erzeugt das Abbild neu: wieder drei Versuche
    (uki / f"symfonos-{NEU}+3.efi").rename(uki / f"symfonos-{NEU}+1-2.efi")
    s.hook()
    assert namen(uki) == [ALT, f"{NEU}+3"]
    # bewährt (systemd-bless-boot nimmt den Zähler weg): bleibt so
    (uki / f"symfonos-{NEU}+3.efi").rename(uki / f"symfonos-{NEU}.efi")
    s.hook()
    assert namen(uki) == [ALT, NEU]


def test_rueckfall_auf_die_reserve(system):
    s = system
    uki, hinweis = efi(s), s.root / "run/syp/kernel-rueckfall"
    s.hook()
    s.update("6.16.1-7", "6.18.71-2", ALT, NEU)
    s.hook()
    s.hook("--gestartet")
    assert not hinweis.exists()                          # der neue wurde noch nicht versucht
    (uki / f"symfonos-{NEU}+3.efi").rename(uki / f"symfonos-{NEU}+0-3.efi")
    s.hook("--gestartet")
    assert hinweis.read_text() == NEU + "\n" and namen(uki) == [ALT, f"{NEU}+0-3"]
    r = syp("-r", s.root, "doctor", check=False)
    assert f"Kernel {NEU} startet auf diesem Gerät nicht" in r.stdout and r.returncode == 1
    # neue Firmware: ein weiterer Versuch, nicht drei
    s.hook()
    assert namen(uki) == [ALT, f"{NEU}+1"]
    s.laeuft(NEU)
    s.hook("--gestartet")
    assert not hinweis.exists()
    # nächstes Kernel-Update, während die Reserve läuft: der gescheiterte verschwindet samt Startabbild
    s.laeuft(ALT)
    (uki / f"symfonos-{NEU}+1.efi").rename(uki / f"symfonos-{NEU}+0-1.efi")
    s.update("6.18.71-2", "6.18.80-1", NEU, "6.18.80-1-symfonos")
    s.hook()
    assert namen(uki) == [ALT, "6.18.80-1-symfonos+3"]


def test_reserve_mit_grub_ohne_zaehler(system):
    s = system
    (s.root / "boot/grub").mkdir(parents=True)
    s.hook()
    s.update("6.16.1-7", "6.18.71-2", ALT, NEU)
    s.hook()
    assert not list((s.root / "boot").glob("*+*"))


def test_startmeldung_ist_eingebunden():
    """Ohne diesen Dienst gälte ein Kernel schon nach sysinit als bewährt."""
    unit = (ROOT / "system/usr/lib/systemd/system/syp-boot-ok.service").read_text()
    assert "Before=boot-complete.target" in unit and "After=multi-user.target graphical.target" in unit
    rezept = (ROOT / "distro/recipes/syp/SYPBUILD.toml").read_text()
    assert "boot-complete.target.requires multi-user.target.wants" in rezept
