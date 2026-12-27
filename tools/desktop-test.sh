#!/usr/bin/env bash
# Grafischer Boot-Test des Desktop-ISO (wie openQA bei Fedora, vereinfacht): bootet in QEMU mit
# virtio-GPU, wartet auf SDDM, KWin und die Plasma-Sitzung des Live-Benutzers und hält Bildschirmfotos fest.
#   tools/desktop-test.sh out/symfonos-desktop-*.iso [ausgabeverzeichnis]
#   APPEND="enforcing=1" …     zusätzliche Kernel-Parameter (z. B. SELinux erzwingen)
#   INPUTTEST=1                Eingabetest: KRunner per Tastatur, Konsole starten, Befehl tippen (QEMU sendkey);
#                              Fehlschlag lässt den Test scheitern (INPUTTEST_STRICT=0: nur Warnung)
#   APPTEST=1                  Programmstart-Test: Endet ein Programm von selbst (Absturz), fehlt es oder fehlt ihm
#                              ein Python-Modul, scheitert der Test (APPTEST_STRICT=0: nur Warnung)
#   NEEDLE_STRICT=1            Bildvergleich mit distro/needles als Gate (sonst nur Warnung)
# Erfolg: graphical.target erreicht, kwin_wayland und plasmashell laufen, kein Absturz (Coredump/Segfault).
set -euo pipefail
ISO=$(realpath "$1")
OUT=$(realpath -m "${2:-desktop-test}")
mkdir -p "$OUT"
T=$(mktemp -d)
qpid=""
cleanup() { [[ -n $qpid ]] && kill "$qpid" 2>/dev/null; rm -rf "$T"; }
trap cleanup EXIT
label=$(isoinfo -d -i "$ISO" 2>/dev/null | awk -F': ' '/Volume id/ {print $2}') ||
  label=$(blkid -o value -s LABEL "$ISO")
xorriso -osirrox on -indev "$ISO" -extract /boot/vmlinuz "$T/vmlinuz" -extract /boot/initramfs.img "$T/initrd" >/dev/null 2>&1
accel=tcg; [[ -w /dev/kvm ]] && accel=kvm
echo ":: Boote $ISO grafisch (Label $label, $accel)"
timeout "${TIMEOUT:-1500}" qemu-system-x86_64 -machine q35,accel=$accel -m 6144 -smp 4 \
  -cdrom "$ISO" -kernel "$T/vmlinuz" -initrd "$T/initrd" \
  -append "root=live:CDLABEL=$label rd.live.image console=ttyS0,115200 systemd.journald.forward_to_console=1 ${APPEND:-}$([[ ${INPUTTEST:-0} == 1 ]] && echo " symfonos.inputtest")" \
  -device virtio-vga -display none -device virtio-tablet-pci -device virtio-keyboard-pci \
  -audiodev none,id=snd0 -device ich9-intel-hda -device hda-output,audiodev=snd0 \
  -serial file:"$T/serial.log" -monitor unix:"$T/mon.sock",server,nowait -no-reboot &
qpid=$!

shot() {   # Bildschirmfoto über den QEMU-Monitor (PPM, dann PNG falls möglich)
  printf 'screendump %s\n' "$T/$1.ppm" | socat - UNIX-CONNECT:"$T/mon.sock" >/dev/null 2>&1 || return 0
  sleep 1
  if command -v convert >/dev/null; then convert "$T/$1.ppm" "$OUT/$1.png" 2>/dev/null || cp "$T/$1.ppm" "$OUT/"
  else cp "$T/$1.ppm" "$OUT/"; fi
}
# serial.log entsteht erst, wenn QEMU läuft: fehlende Datei darf mit set -e nicht abbrechen
clean() { sed 's/\x1b\[[0-9;]*m//g' "$T/serial.log" 2>/dev/null || true; }

graphical=0 session=0
for i in $(seq "${TIMEOUT:-1500}"); do
  log=$(clean)
  ((graphical)) || { grep -aq "Reached target.*Graphical Interface" <<<"$log" && { graphical=1; echo ":: graphical.target nach ${i}s"; }; }
  # Erst die Benutzerdienste der Sitzung zählen: KWin läuft auch für den Anmeldebildschirm, und »plasmashell«
  # taucht schon beim Startversuch im Log auf. plasma-plasmashell.service (Type=dbus) gilt erst als gestartet,
  # wenn plasmashell seinen D-Bus-Namen hält.
  if grep -aqE "systemd\[[0-9]+\]: Started KDE Plasma Workspace" <<<"$log" &&
     grep -aqE "systemd\[[0-9]+\]: Started KDE Window Manager" <<<"$log"; then
    session=1; echo ":: Plasma-Sitzung nach ${i}s"; break
  fi
  grep -aqE "Kernel panic|emergency mode|Failed to mount" <<<"$log" && break
  kill -0 "$qpid" 2>/dev/null || break
  ((i % 120 == 0)) && shot "zwischenstand-$i"
  sleep 1
done
sleep "${SETTLE:-60}"   # Sitzung fertig aufbauen lassen, späte Abstürze erfassen
shot desktop
inputtest=- layout=1
if [[ ${INPUTTEST:-0} == 1 ]] && ((session)); then
  # Tastatur wie ein Mensch (QEMU sendkey, US-Belegung; nur Zeichen, die auf de und us gleich liegen):
  # KRunner (Alt+F2) → »konsole« → in der Konsole »logger inputtest ok« → steht im Journal (Konsole)
  echo ":: Eingabetest"
  key() { printf 'sendkey %s\n' "$1" | socat - UNIX-CONNECT:"$T/mon.sock" >/dev/null 2>&1 || true; sleep 0.3; }
  typ() { local s=$1 k c; for ((k = 0; k < ${#s}; k++)); do c=${s:k:1}; [[ $c == " " ]] && c=spc; key "$c"; done; }
  key alt-f2; sleep 4; shot input-krunner
  typ konsole; key ret; sleep 20; shot input-konsole
  typ "logger inputtest ok"; key ret; sleep 5; shot input-befehl
  inputtest=0
  for i in $(seq 30); do
    grep -aqE "\]: inputtest ok" <<<"$(clean)" && { inputtest=1; break; }
    sleep 1
  done
  # Tastaturbelegung: die Taste »y« (US-Lage) muss auf der deutschen Belegung ein z ergeben. Gate seit dem 25.12.2026
  # (fünf bestandene Läufe in Folge)
  if ((inputtest)); then
    typ "logger belegung y"; key ret; layout=0
    for i in $(seq 30); do
      grep -aqE "\]: belegung z" <<<"$(clean)" && { layout=1; break; }
      sleep 1
    done
    if ((layout)); then echo ":: Tastaturbelegung: deutsch"
    elif grep -aqE "\]: belegung y" <<<"$(clean)"; then
      echo "::error title=Tastaturbelegung::die Plasma-Sitzung nutzt nicht die deutsche Belegung (/etc/xdg/kxkbrc)"
    else shot input-belegung; echo "::error title=Tastaturbelegung::der getippte Befehl kam nicht an, siehe input-belegung.png"
    fi
  fi
  # der Programmstart-Test wartet darauf (/usr/lib/symfonos/apptest)
  typ "touch fertig"; key ret
  echo ":: Eingabetest: $( ((inputtest)) && echo bestanden || echo 'nicht bestanden')"
fi
if [[ ${APPTEST:-0} == 1 ]] && ((session)); then
  # Programmstart-Test (Skript /usr/lib/symfonos/apptest im Live-System): je Programm ein Bildschirmfoto
  echo ":: Programmstart-Test"
  declare -A shotdone=()
  for i in $(seq "${APPTIMEOUT:-1200}"); do
    log=$(clean)
    while read -r app; do
      [[ -n $app && -z ${shotdone[$app]:-} ]] || continue
      shotdone[$app]=1; shot "app-$app"
    done < <(grep -aoE "symfonos-apptest\[[0-9]+\]: läuft [a-z0-9-]+" <<<"$log" | awk '{print $3}')
    # Ende: Meldung des Skripts, oder der Dienst ist beendet (falls eine Kernel-Meldung die Zeile zerrissen hat)
    grep -aqE "symfonos-apptest\[[0-9]+\]: ende|apptest@autostart\.service: (Consumed|Deactivated)" <<<"$log" && break
    kill -0 "$qpid" 2>/dev/null || break
    sleep 1
  done
fi
kill "$qpid" 2>/dev/null || true
qpid=""
# Bildvergleich mit Referenzausschnitten (distro/needles, tools/needle.py) auf den unveränderten PPM-Bildern;
# vorerst nur Warnung (NEEDLE_STRICT=1: Abweichung lässt den Test scheitern)
needlefail=0
if ((session)); then
  python3 "$(dirname "$0")/needle.py" check "$T" > "$OUT/needles.txt" 2>&1 || needlefail=1
  echo ":: $(tail -1 "$OUT/needles.txt")"
  if ((needlefail)); then
    lvl=error
    [[ ${NEEDLE_STRICT:-0} == 1 ]] || { lvl=warning; needlefail=0; }
    echo "::$lvl title=Bildvergleich::$(grep -E 'NICHT gefunden|passen' "$OUT/needles.txt" | tail -c 3000 | sed ':a;N;$!ba;s/%/%25/g;s/\n/%0A/g')"
  fi
fi
clean > "$OUT/serial.log"
log=$(cat "$OUT/serial.log")
# SELinux-Verweigerungen je Regel (vollständig, wenn APPEND auditd maskiert und das printk-Ratenlimit abschaltet)
python3 "$(dirname "$0")/avc-summary.py" "$OUT/serial.log" > "$OUT/avc.txt" 2>&1 || true
echo ":: SELinux: $(tail -1 "$OUT/avc.txt")"
appfail=0
if [[ ${APPTEST:-0} == 1 ]]; then
  grep -aE "symfonos-apptest\[[0-9]+\]: " <<<"$log" | sed -E 's/.*symfonos-apptest\[[0-9]+\]: //' > "$OUT/apptest.txt" || true
  # vollständig: »ende« gelesen, oder der Dienst ist beendet und alle zehn Programme sind abgehandelt
  # (eine Kernel-Meldung auf der Konsole kann die Zeile mit »ende« zerreißen)
  done_n=$(grep -cE '^(läuft|beendet|fehlt) ' "$OUT/apptest.txt" || true)
  grep -q '^ende' "$OUT/apptest.txt" ||
    { ((done_n >= 10)) && grep -aqE 'apptest@autostart\.service: (Consumed|Deactivated)' <<<"$log"; } ||
    echo "::warning title=Programmstart-Test::nicht vollständig durchgelaufen"
  ok=$(grep -c '^läuft ' "$OUT/apptest.txt" || true)
  echo ":: Programmstart-Test: $ok gestartet"
  # Gate seit dem 27.12.2026: Blender stürzte nach einem Bibliotheksupdate beim Start ab, und die CI meldete das nur
  # als Warnung. Veröffentlicht hätte sie es trotzdem.
  lvl=error; [[ ${APPTEST_STRICT:-1} == 1 ]] || lvl=warning
  for app in $(grep -oE '^(beendet|fehlt|modulfehlt) [a-z0-9-]+' "$OUT/apptest.txt" | awk '{print $2}' | sort -u); do
    [[ $lvl == warning ]] || appfail=1
    echo "::$lvl title=Programmstart $app::$(grep -E "^(beendet|fehlt|modulfehlt) $app|^  $app: " "$OUT/apptest.txt" | tail -c 3000 | sed ':a;N;$!ba;s/%/%25/g;s/\r//g;s/\n/%0A/g')"
  done
fi
crashes=$(grep -aE "segfault at|general protection fault|Oops|BUG:|dumped core|Process [0-9]+ \(.*\) of user [0-9]+ dumped core" <<<"$log" | awk '!s[$0]++' | head -15 || true)
fails=$(grep -a "\[FAILED\]" <<<"$log" | awk '!s[$0]++' | head -15 || true)
echo ":: graphical=$graphical session=$session"
# Gate seit drei bestandenen Läufen in Folge (INPUTTEST_STRICT=0: nur Warnung); Bildschirmfotos input-*.png
inputfail=0
if [[ $inputtest == 0 ]]; then
  if [[ ${INPUTTEST_STRICT:-1} == 1 ]]; then
    inputfail=1
    echo "::error title=Eingabetest::Tastatureingabe (KRunner → Konsole → logger) nicht im Journal angekommen, siehe input-*.png"
  else
    echo "::warning title=Eingabetest::Tastatureingabe (KRunner → Konsole → logger) nicht im Journal angekommen, siehe input-*.png"
  fi
fi
((layout)) || inputfail=1
if ((graphical && session && !inputfail && !needlefail && !appfail)) && [[ -z $crashes && ( -z $fails || ${STRICT:-1} == 0 ) ]]; then
  echo ":: Desktop startet: SDDM → KWin (Wayland) → Plasma"
  exit 0
fi
ctx=$(grep -aiE "sddm|kwin|plasma|\[FAILED\]|segfault|dumped core|error" <<<"$log" | awk '!s[$0]++' | tail -40 || true)
echo "::error title=Desktop-Test (graphical=$graphical, Sitzung=$session)::$( { echo "$crashes"; echo "$fails"; echo "$ctx"; } | tail -c 3500 | sed ':a;N;$!ba;s/%/%25/g;s/\r//g;s/\n/%0A/g')"
exit 1
