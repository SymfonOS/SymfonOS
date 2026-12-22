#!/usr/bin/env bash
# Kompletter Test von symfonOS in VMs, mit Bericht und Bildschirmfotos.
#   komplett.sh [--basis ISO] [--desktop ISO] [--out ORDNER] [STUFE …]
# Ohne ISO werden die aktuellen Nightlies geladen und geprüft (sha256). Stufen (ohne Angabe: alle):
#   start         Basis-ISO startet, keine fehlgeschlagenen Dienste           (tools/smoke-test.sh)
#   oberflaeche   Desktop-ISO: Plasma, jedes Programm öffnen und fotografieren (vm.py)
#   installation  Installation, Update, Rollback im installierten System      (tools/install-test.sh, root)
#   bios-grub uefi-grub bios-grub-luks uefi-systemd-boot-luks uefi-systemd-boot-tpm desktop-luks
#                 wie auf echter Hardware: Firmware → Installation → Neustart  (tools/vm-test.py)
# PROGRAMME="krita blender": in »oberflaeche« nur diese Programme öffnen.
# Ergebnis: ORDNER/bericht.md, je Stufe ein Protokoll und Bilder. Exit 1, wenn eine Stufe scheitert.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd) ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
VM=$HERE/vm.py OUT=/var/tmp/symfonos-vm/komplett BASIS="" DESKTOP="" STUFEN=()
ALLE=(start oberflaeche installation bios-grub uefi-grub bios-grub-luks uefi-systemd-boot-luks uefi-systemd-boot-tpm desktop-luks)
while (($#)); do
  case $1 in
    --basis) BASIS=$(realpath -e "$2") || exit 2; shift 2 ;;
    --desktop) DESKTOP=$(realpath -e "$2") || exit 2; shift 2 ;;
    --out) OUT=$(realpath -m "$2"); shift 2 ;;
    -h | --help) sed -n '2,12s/^# \{0,1\}//p' "$0"; exit 0 ;;
    *) [[ " ${ALLE[*]} " == *" $1 "* ]] || { echo "unbekannte Stufe: $1 (${ALLE[*]})" >&2; exit 2; }
       STUFEN+=("$1"); shift ;;
  esac
done
((${#STUFEN[@]})) || STUFEN=("${ALLE[@]}")
mkdir -p "$OUT/iso"
KVM=0; [[ -w /dev/kvm ]] && KVM=1
LANG_S=1; ((KVM)) || LANG_S=6                      # ohne KVM: Zeitgrenzen wie in tools/vm-test.py strecken
REPO_SLUG=${GITHUB_REPOSITORY:-SymfonOS/SymfonOS}

iso() {   # iso basis|desktop → Pfad; lädt das Nightly einmal
  local tag=source-nightly n f base
  [[ $1 == desktop ]] && { [[ -n $DESKTOP ]] && { echo "$DESKTOP"; return; }; tag=desktop-nightly; }
  [[ $1 == basis && -n $BASIS ]] && { echo "$BASIS"; return; }
  n=$(gh api "repos/$REPO_SLUG/releases/tags/$tag" -q '.assets[].name|select(endswith(".iso"))' | head -1)
  [[ -n $n ]] || { echo "kein ISO im Release $tag" >&2; return 1; }
  base=https://github.com/$REPO_SLUG/releases/download/$tag
  for f in "$n.sha256" "$n"; do
    [[ -s $OUT/iso/$f ]] || { curl -fsSL --retry 5 -o "$OUT/iso/$f.teil" "$base/$f" && mv "$OUT/iso/$f.teil" "$OUT/iso/$f"; } || return 1
  done
  (cd "$OUT/iso" && sha256sum -c "$n.sha256" >&2) || return 1
  echo "$OUT/iso/$n"
}

oberflaeche() {
  local i d rc=0 app text
  i=$(iso desktop) || return 1
  export SYMFONOS_VM_DIR=$OUT/oberflaeche
  "$VM" --name k status >/dev/null && "$VM" --name k down
  "$VM" --name k up "$i" --fresh || return 1
  if ! "$VM" --name k wait --desktop --timeout $((300 * LANG_S)); then "$VM" --name k down; return 1; fi
  "$VM" --name k wait --drawn --timeout 120
  "$VM" --name k shot desktop
  for app in ${PROGRAMME:-dolphin konsole okular symfonos-store symfonos-design syp-convert-gui symfonos-assist-gui krita kdenlive blender ardour9}; do
    # Text, der erst im fertigen Hauptfenster steht: Startbildschirm oder ein leeres Fenster (»Reagiert nicht«) zählen nicht
    case $app in
      dolphin) text='Dolphin' ;; konsole) text='Neues Unterfenster' ;; okular) text='Zuletzt ge' ;;
      symfonos-store) text='Anwendungen suchen' ;; symfonos-design) text='Akzentfarbe' ;;
      syp-convert-gui) text='Pakete hierher' ;; symfonos-assist-gui) text='Frage stellen' ;;
      krita) text='Neues Bild' ;; kdenlive) text='Kdenlive|Zeitleiste' ;; blender) text='Modeling|Sculpting' ;;
      ardour9) text='Willkommen bei Ardour' ;; *) echo "✗ $app: kein erwarteter Text hinterlegt"; rc=1; continue ;;
    esac
    "$VM" --name k app "exec $app" || { echo "✗ $app: Start abgelehnt"; rc=1; continue; }
    d=0
    "$VM" --name k wait --text "$text" --timeout $((90 * LANG_S)) >/dev/null && d=1
    "$VM" --name k shot "app-$app"
    if ((d)); then echo "✓ $app"; else echo "✗ $app: »$text« nicht auf dem Bildschirm"; rc=1; fi
    "$VM" --name k run "pkill -u live -f '(^|/)$app'; sleep 2; pkill -9 -u live -f '(^|/)$app'; true" >/dev/null
    "$VM" --name k wait --still 3 --timeout 60 >/dev/null
  done
  "$VM" --name k check || ((KVM == 0)) || rc=1     # ohne KVM sind Zeitüberschreitungen von Diensten zu erwarten
  "$VM" --name k sheet
  "$VM" --name k down
  return $rc
}

hardware() {  # hardware STUFE: Matrix wie .github/workflows/vm-tests.yml
  local i v=base args
  case $1 in
    bios-grub) args="--firmware bios --boot grub" ;;
    uefi-grub) args="--firmware uefi --boot grub" ;;
    bios-grub-luks) args="--firmware bios --boot grub --encrypt" ;;
    uefi-systemd-boot-luks) args="--firmware uefi --boot systemd-boot --encrypt" ;;
    uefi-systemd-boot-tpm) args="--firmware uefi --boot systemd-boot --encrypt --tpm" ;;
    desktop-luks) args="--firmware uefi --boot systemd-boot --encrypt"; v=desktop ;;
  esac
  i=$(iso "${v/base/basis}") || return 1
  # shellcheck disable=SC2086
  "$ROOT/tools/vm-test.py" "$i" $args --variant "$v" --strict --out "$OUT/$1" --memory "$([[ $v == desktop ]] && echo 6144 || echo 4096)"
}

stufe() {
  case $1 in
    start) local i; i=$(iso basis) && LOG=$OUT/start/serial.log STRICT=1 TIMEOUT=$((900 * (KVM ? 1 : 2))) "$ROOT/tools/smoke-test.sh" "$i" ;;
    oberflaeche) oberflaeche ;;
    installation) local i su=()
      ((EUID)) && su=(sudo -E)
      for i in vfat btrfs squashfs overlay; do      # die Platte wird hier auf dem Host eingehängt
        grep -qw "$i" /proc/filesystems || "${su[@]}" modprobe "$i" 2>/dev/null ||
          { echo "Kernel des Hosts ohne $i – die uefi-/bios-Stufen installieren stattdessen in der VM"; return 77; }
      done
      i=$(iso basis) && "${su[@]}" env "PATH=$PATH" LOG="$OUT/installation/serial.log" UPGRADE=1 TIMEOUT=$((900 * (KVM ? 1 : 2))) \
        "$ROOT/tools/install-test.sh" "$i" ;;
    *) hardware "$1" ;;
  esac
}

abbruch() {   # laufende Stufe samt Kindern beenden, die VM der Oberflächenstufe herunterfahren
  local p; for p in $(pgrep -P $$); do pkill -TERM -P "$p"; kill "$p" 2>/dev/null; done
  SYMFONOS_VM_DIR=$OUT/oberflaeche "$VM" --name k down >/dev/null 2>&1
  echo ":: abgebrochen"; exit 130
}
trap abbruch INT TERM
fehler=0
{ echo "# symfonOS-Komplettest $(date '+%Y-%m-%d %H:%M')"; echo
  echo "Stand $(git -C "$ROOT" rev-parse --short HEAD), $( ((KVM)) && echo KVM || echo 'ohne KVM (emuliert)')"; echo
  echo "| Stufe | Ergebnis | Dauer | Protokoll |"; echo "|---|---|---|---|"; } > "$OUT/bericht.md"
for s in "${STUFEN[@]}"; do
  mkdir -p "$OUT/$s"; t=$SECONDS
  echo ":: $s"
  stufe "$s" > "$OUT/$s/protokoll.txt" 2>&1 &      # im Hintergrund, damit ein Abbruch sofort wirkt
  wait $!; rc=$?                                   # 77: auf diesem Rechner nicht möglich
  case $rc in 0) e="✓" ;; 77) e="übersprungen" ;; *) e="✗"; fehler=1 ;; esac
  d=$((SECONDS - t))
  echo "$e $s (${d} s) – $OUT/$s/protokoll.txt"
  echo "| $s | $e | $((d / 60)):$(printf %02d $((d % 60))) | $s/protokoll.txt |" >> "$OUT/bericht.md"
  [[ $e != ✓ ]] && tail -15 "$OUT/$s/protokoll.txt" | cut -c1-400
done
{ echo; echo "## Bilder"; echo; (cd "$OUT" && find . -name '*.png' ! -name aktuell.png ! -name ocr.png | sort | sed 's/^/- /'); } >> "$OUT/bericht.md"
echo ":: Bericht: $OUT/bericht.md"
exit $fehler
