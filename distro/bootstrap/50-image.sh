#!/usr/bin/env bash
# Stufe 5: bootfähiges Live-/Installations-ISO ausschließlich aus dem eigenen syp-Repository.
#   SYP_PUB=release.pub [VARIANT=base|desktop] ./50-image.sh [ausgabe.iso]
# base: Konsole (symfonos-base); desktop: KDE Plasma unter Wayland mit SDDM (symfonos-desktop)
# shellcheck source-path=SCRIPTDIR source=config.sh
. "$(dirname "$0")/config.sh"
: "${SYP_PUB:?SYP_PUB (öffentlicher Release-Schlüssel) setzen}"
VARIANT=${VARIANT:-base}
case $VARIANT in
  base) META=symfonos-base ;;
  desktop) META=symfonos-desktop ;;
  *) echo "VARIANT muss base oder desktop sein" >&2; exit 2 ;;
esac
OUTISO=${1:-$REPO_ROOT/out/symfonos-$VARIANT-$(date +%Y.%m.%d)-x86_64.iso}
WORK=$SYM/var/tmp/image            # liegt in der Werkzeugwurzel, damit mksquashfs/grub-mkrescue dort laufen
IMG=$WORK/rootfs ISO=$WORK/iso
LABEL=SYMFONOS
# Reste eines abgebrochenen Laufs: erst aushängen, dann prüfen, dann löschen (nie rm -rf über /dev-Bindungen)
if [[ -d $WORK ]]; then
  # grep ohne Treffer (nichts eingehängt, z. B. nach dem Basis-Image) darf mit pipefail nicht abbrechen
  findmnt -rn -o TARGET | { grep "^$WORK" || true; } | sort -r | while read -r m; do umount -l "$m"; done
  # ohne -q: grep -q bräche findmnt per SIGPIPE ab, und mit pipefail fiele die Prüfung dann still aus
  if findmnt -rn -o TARGET | grep "^$WORK" >/dev/null; then echo "unter $WORK ist noch etwas eingehängt" >&2; exit 1; fi
  rm -rf --one-file-system "$WORK"
fi
mkdir -p "$IMG/etc/syp/keys" "$ISO"/{boot,LiveOS}
for m in dev proc sys run; do mkdir -p "$SYM/$m"; mountpoint -q "$SYM/$m" || mount --bind "/$m" "$SYM/$m"; done
trap 'for m in run sys proc dev; do mountpoint -q "$IMG/$m" && umount -l "$IMG/$m"; mountpoint -q "$SYM/$m" && umount -l "$SYM/$m"; done; true' EXIT

# Der Installer kopiert das Live-System (samt Paketdatenbank); ein zusätzliches Paket-Repository auf dem
# Medium würde jedes Programm doppelt enthalten. INCLUDE_REPO=1 legt es trotzdem bei (Offline-Paketauswahl).
if [[ ${INCLUDE_REPO:-0} == 1 ]]; then
  log "Repository ins ISO übernehmen"
  cp -a "$PKGREPO"/. "$ISO/repo/"
  cp "$SYP_PUB" "$ISO/repo/symfonos-release.pub"
fi

log "Live-System mit syp aufbauen"
cat > "$IMG/etc/syp/syp.toml" <<CONF
arch = "x86_64"
[[repo]]
name = "symfonos"
url = "file://$PKGREPO"
[snapshots]
enabled = false
# Live-Medium schlank halten (eine Download-Datei unter 2 GiB): Doku, fremde Übersetzungen und Firmware
# reiner Server- und ARM-Hardware werden nicht ausgepackt, bleiben aber den Paketen zugeordnet.
# Das installierte System bekommt die normale Konfiguration; »syp reinstall« holt Ausgelassenes nach.
[install]
exclude = ["/usr/share/doc/*", "/usr/share/gtk-doc/*", "/usr/share/info/*", "/usr/share/help/*",
           "/usr/share/locale/*", "/usr/share/qt6/translations/*", "/usr/share/man/??/*", "/usr/share/man/??_??/*",
           "/usr/lib/firmware/netronome/*", "/usr/lib/firmware/liquidio/*", "/usr/lib/firmware/mellanox/*",
           "/usr/lib/firmware/mlxsw_spectrum/*", "/usr/lib/firmware/cxgb4/*", "/usr/lib/firmware/bnx2x/*",
           "/usr/lib/firmware/qed/*", "/usr/lib/firmware/qcom/*", "/usr/lib/firmware/mrvl/prestera/*",
           "/usr/lib/firmware/dpaa2/*", "/usr/lib/firmware/ti-keystone/*", "/usr/lib/firmware/meson/*",
           "/usr/lib/firmware/imx/*", "/usr/lib/firmware/arm/*", "/usr/lib/firmware/cnm/*",
           "/usr/lib/firmware/inside-secure/*", "/usr/lib/firmware/ql2*", "/usr/lib/firmware/phanfw.bin*"]
include = ["/usr/share/locale/de/*", "/usr/share/locale/de_*", "/usr/share/locale/en/*", "/usr/share/locale/en_*",
           "/usr/share/locale/locale.alias", "/usr/share/qt6/translations/*_de.qm", "/usr/share/qt6/translations/*_en.qm",
           "/usr/share/qt6/translations/qtwebengine_locales/de.pak", "/usr/share/qt6/translations/qtwebengine_locales/en-US.pak",
           "/usr/share/help/de/*", "/usr/share/help/C/*", "/usr/share/doc/HTML/de/*",
           "/usr/share/doc/symfonos/*"]   # Handbuch: der Assistent durchsucht es (auch ohne Sprachmodell)
CONF
cp "$SYP_PUB" "$IMG/etc/syp/keys/symfonos-release.pub"
"$SYP" -r "$IMG" sync
# Paketskripte und Trigger laufen per chroot; systemd-tmpfiles braucht /proc
mkdir -p "$IMG/proc"; mountpoint -q "$IMG/proc" || mount -t proc proc "$IMG/proc"
# vorläufige Konfiguration und den vorab kopierten Schlüssel durch die Paketversionen ersetzen
"$SYP" -r "$IMG" -y install --overwrite /etc/syp/syp.toml --overwrite "/etc/syp/keys/*" "$META" symfonos-installer
# Lokaler Bau mit eigenem Schlüssel (nicht dem aus symfonos-keyring): weiter vertrauen, sonst lehnt das Image
# die eigenen Pakete ab
if ! grep -qxF "$(grep '^id: ' "$SYP_PUB")" "$IMG"/etc/syp/keys/*.pub; then
  cp "$SYP_PUB" "$IMG/etc/syp/keys/local-build.pub"
fi
# Für das installierte System zeigt die Konfiguration wieder auf die Online-Repos
cp "$REPO_ROOT/system/etc/syp/syp.toml" "$IMG/etc/syp/syp.toml"
# Der mitgebrachte Index stammt aus diesem Bau und kann neuer sein als das veröffentlichte Repo (das ISO erscheint
# vor dem Repo; scheitern die Desktop-Tests, bleibt das Repo auf dem alten Stand): als Erst-Index markieren,
# sonst hielte »syp sync« auf dem installierten System das Online-Repo für einen Rollback-Angriff.
for idx in "$IMG"/var/lib/syp/sync/*.index.json.zst; do [ -e "$idx" ] && touch "$idx.seed"; done
# Fehlende Laufzeitabhängigkeiten (Bibliothek nicht installiert) zeigen sich sonst erst beim Programmstart
if ! libs=$(python3 -I "$REPO_ROOT/tools/check-libs.py" "$IMG"); then
  log "Bibliotheken fehlen im Live-System: Programme würden nicht starten. Meist hat ein Update den Bibliotheksnamen"
  log "geändert (quazip 1.7: Krita), dann die Nutzer neu bauen (rel erhöhen) oder das Update zurücknehmen."
  while read -r l; do log "  $l"; echo "::error title=Fehlende Bibliothek ($VARIANT)::$l"; done <<<"$libs"
  exit 1
fi
# Ohne setuid gehen sudo/su, das Entsperren des Bildschirms (unix_chkpwd) und KAuth-Helfer nicht
log "setuid/setgid: $(cd "$IMG" && find usr -xdev -type f -perm /6000 | sort | tr '\n' ' ')"
for f in usr/bin/sudo usr/bin/su usr/bin/passwd usr/bin/unix_chkpwd usr/lib/dbus-daemon-launch-helper; do
  if [ -e "$IMG/$f" ] && [ ! -u "$IMG/$f" ]; then
    log "Warnung: /$f ist nicht setuid"; echo "::warning title=setuid fehlt ($VARIANT)::/$f"
  fi
done

log "Live-Konfiguration"
in_img() { chroot "$IMG" /usr/bin/env -i PATH=/usr/bin:/usr/sbin HOME=/root /bin/bash -euo pipefail -c "$1"; }
for m in dev proc sys run; do mkdir -p "$IMG/$m"; mountpoint -q "$IMG/$m" || mount --bind "/$m" "$IMG/$m"; done
in_img "systemd-sysusers; systemd-tmpfiles --create || true
  useradd -m -G wheel,audio,video,input -s /bin/bash -c 'symfonOS Live' live; passwd -d live
  echo 'live ALL=(ALL:ALL) NOPASSWD: ALL' > /etc/sudoers.d/90-live; chmod 440 /etc/sudoers.d/90-live
  systemctl preset-all >/dev/null 2>&1 || true   # Firewall, Audit, Zeit, DNS wie bei einer Installation
  systemctl --global preset-all >/dev/null 2>&1 || true   # Benutzerdienste (PipeWire, WirePlumber)
  # Desktop: NetworkManager (WLAN über iwd) statt systemd-networkd; beide dürfen nicht dieselben Schnittstellen verwalten
  net=systemd-networkd; [ -e /usr/lib/systemd/system/NetworkManager.service ] && net=NetworkManager
  systemctl enable \$net systemd-resolved systemd-timesyncd iwd
  # networkd startet sonst über seinen Netlink-Socket trotzdem
  if [ \$net = NetworkManager ]; then for u in systemd-networkd.service systemd-networkd.socket systemd-networkd-varlink.socket; do systemctl disable \$u >/dev/null 2>&1 || true; done; fi
  : > /etc/machine-id"
if [[ $VARIANT == desktop ]]; then
  # Live-Benutzer meldet sich automatisch in Plasma (Wayland) an; der Installer entfernt das wieder
  mkdir -p "$IMG/etc/sddm.conf.d"
  cat > "$IMG/etc/sddm.conf.d/20-live.conf" <<'CONF'
[Autologin]
User=live
Session=plasma
Relogin=false
CONF
  # Live-Sitzung ohne Bildschirmsperre und ohne Abschalten des Bildschirms (kein Passwort, Vorführungen)
  mkdir -p "$IMG/home/live/.config"
  printf '[Daemon]\nAutolock=false\nLockOnResume=false\n' > "$IMG/home/live/.config/kscreenlockerrc"
  printf '[AC][Display]\nDimDisplayWhenIdle=false\nTurnOffDisplayWhenIdle=false\n\n[AC][SuspendAndShutdown]\nAutoSuspendAction=0\n' \
    > "$IMG/home/live/.config/powerdevilrc"
  in_img "chown -R live:live /home/live/.config"
  # Programmstart-Test für tools/desktop-test.sh (APPTEST=1): ohne den Kernel-Parameter symfonos.apptest
  # beendet sich das Skript sofort. Jedes Programm startet einzeln; läuft es nach der Wartezeit noch,
  # gilt es als gestartet (der Test hält dann ein Bildschirmfoto fest), sonst landet seine Ausgabe im Journal.
  mkdir -p "$IMG/usr/lib/symfonos" "$IMG/etc/xdg/autostart"
  cat > "$IMG/usr/lib/symfonos/apptest" <<'SH'
#!/bin/bash
grep -qw symfonos.apptest /proc/cmdline || exit 0
log() { logger -t symfonos-apptest -- "$*"; }
sleep 90   # Bildschirmfoto der leeren Arbeitsfläche abwarten
# … und den Eingabetest: Er legt am Ende ~/fertig an. Sonst nimmt das erste Programm der Konsole mitten im Tippen
# den Fokus weg (25.12.2026, Krita). Scheitert die Eingabe, geht es nach zweieinhalb Minuten trotzdem weiter
if grep -qw symfonos.inputtest /proc/cmdline; then
  for _ in $(seq 150); do [ -e ~/fertig ] && break; sleep 1; done
fi
log "beginn"
for app in krita blender kdenlive ardour9 symfonos-store symfonos-design syp-convert-gui symfonos-assist-gui \
           dolphin okular; do
  if ! command -v "$app" >/dev/null; then log "fehlt $app"; continue; fi
  out=$(mktemp)
  "$app" >"$out" 2>&1 &
  pid=$!
  sleep 45
  if kill -0 "$pid" 2>/dev/null; then
    log "läuft $app"
    sleep 10   # Zeit für das Bildschirmfoto
    kill "$pid" 2>/dev/null; sleep 5; kill -9 "$pid" 2>/dev/null
    # läuft, aber ein Teil fehlt (Blender ohne python-cattrs: keine Erweiterungen)
    grep -aq ModuleNotFoundError "$out" && log "modulfehlt $app: $(grep -am1 ModuleNotFoundError "$out")"
  else
    wait "$pid"; log "beendet $app (Exit $?)"
    tail -n 20 "$out" | while IFS= read -r l; do log "  $app: $l"; done
  fi
  rm -f "$out"
  sleep 3
done
# zweimal: eine Kernel-Meldung auf der seriellen Konsole kann eine Zeile zerreißen (desktop-test.sh liest dort mit)
log "ende"; sleep 2; log "ende"
SH
  chmod 755 "$IMG/usr/lib/symfonos/apptest"
  cat > "$IMG/etc/xdg/autostart/symfonos-apptest.desktop" <<'CONF'
[Desktop Entry]
Type=Application
Name=symfonOS Programmstart-Test
Exec=/usr/lib/symfonos/apptest
NoDisplay=true
OnlyShowIn=KDE;
CONF
else
  mkdir -p "$IMG/etc/systemd/system/getty@tty1.service.d"
  cat > "$IMG/etc/systemd/system/getty@tty1.service.d/autologin.conf" <<'CONF'
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin live --noclear %I $TERM
CONF
fi
cat > "$IMG/etc/motd" <<CONF

  symfonOS Live ($([[ $VARIANT == desktop ]] && echo "Desktop" || echo "Basissystem"))
  Installieren:  sudo symfonos-install
  Netzwerk:      iwctl  (WLAN)  ·  networkctl status
  Hilfe:         man syp  ·  https://github.com/SymfonOS/SymfonOS

CONF
# Paket-Cache leeren: syp kopiert auch aus dem file://-Repo jedes Paket nach /var/cache/syp/pkg, im Live-System
# läge damit jedes Programm zweimal (installiert und als .syp). Der Installer braucht den Cache nicht.
rm -rf "${IMG:?}"/var/cache/syp/pkg/*
# Größenübersicht (das ISO muss als eine Datei unter 2 GiB bleiben)
log "Größe des Live-Systems: $(du -sxm "$IMG" | cut -f1) MiB"
# head schließt die Pipe vorzeitig; sort bekommt dann SIGPIPE, das darf mit pipefail nicht abbrechen
{ du -xm --max-depth=3 "$IMG/usr" 2>/dev/null | sort -rn || true; } | head -25 | while read -r mb d; do log "Größe: ${mb} MiB ${d#"$IMG"}"; done
KVER=$(ls "$IMG/usr/lib/modules" | head -1)
log "Initramfs (dracut, dmsquash-live) für Kernel $KVER"
in_img "dracut --force --no-hostonly --no-hostonly-cmdline --add 'dmsquash-live' --kver '$KVER' /boot/initramfs-live.img"
cp "$IMG/usr/lib/modules/$KVER/vmlinuz" "$ISO/boot/vmlinuz"
mv "$IMG/boot/initramfs-live.img" "$ISO/boot/initramfs.img"
for m in run sys proc dev; do umount -l "$IMG/$m"; done

# SELinux-Dateikontexte setzen (wie Fedora-Live-Medien); SquashFS übernimmt die xattrs
FC=$IMG/etc/selinux/refpolicy/contexts/files/file_contexts
if [[ -r $FC ]]; then
  log "SELinux-Kontexte setzen"
  # Das Live-System startet im Modus enforcing: ohne Labels käme es nicht über den Start von journald hinaus
  chroot "$IMG" setfiles -F /etc/selinux/refpolicy/contexts/files/file_contexts / \
    -e /proc -e /sys -e /dev -e /run || { log "Fehler: setfiles fehlgeschlagen"; exit 1; }
  # Stichprobe: tragen die Dateien wirklich ein Label? (sonst erscheinen sie zur Laufzeit als unlabeled_t)
  for f in usr/bin/bash usr/lib/systemd/systemd etc/passwd; do
    lbl=$(getfattr --absolute-names -n security.selinux --only-values "$IMG/$f" 2>/dev/null | tr -d '\0')
    log "SELinux-Label /$f: ${lbl:-FEHLT}"
    [[ -n $lbl ]] || { log "Fehler: /$f ohne SELinux-Label"; exit 1; }
  done
else
  log "Fehler: keine file_contexts unter $FC – Richtlinie nicht im Store"; exit 1
fi

log "SquashFS"
chroot "$SYM" mksquashfs "/var/tmp/image/rootfs" "/var/tmp/image/iso/LiveOS/squashfs.img" \
  -comp xz -Xbcj x86 -b 1M -noappend -no-progress   # xz + x86-Filter: deutlich kleiner als zstd

log "GRUB (UEFI + BIOS) und ISO"
mkdir -p "$ISO/boot/grub"
cat > "$ISO/boot/grub/grub.cfg" <<CONF
set timeout=5
set default=0
insmod all_video
menuentry "symfonOS Live ($VARIANT)" {
  linux /boot/vmlinuz root=live:CDLABEL=$LABEL rd.live.image quiet
  initrd /boot/initramfs.img
}
menuentry "symfonOS Live – in den Arbeitsspeicher kopieren" {
  linux /boot/vmlinuz root=live:CDLABEL=$LABEL rd.live.image rd.live.ram=1 quiet
  initrd /boot/initramfs.img
}
menuentry "symfonOS Live – sichere Grafik" {
  linux /boot/vmlinuz root=live:CDLABEL=$LABEL rd.live.image nomodeset
  initrd /boot/initramfs.img
}
CONF
# Ohne freetype gibt es keine unicode.pf2; das Textmenü braucht weder Schrift noch Theme
chroot "$SYM" grub-mkrescue --fonts= --locales= --themes= -o "/var/tmp/image/out.iso" "/var/tmp/image/iso" -- -volid "$LABEL"
mkdir -p "$(dirname "$OUTISO")"
mv "$WORK/out.iso" "$OUTISO"
( cd "$(dirname "$OUTISO")" && sha256sum "$(basename "$OUTISO")" > "$(basename "$OUTISO").sha256" )
log "Fertig: $OUTISO"
