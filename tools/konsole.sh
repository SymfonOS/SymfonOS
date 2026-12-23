# shellcheck shell=bash
# Suche im Protokoll der seriellen Konsole (eingebunden von tools/install-test.sh).
#
# Auf ttyS0 schreiben die Anmeldung und das Journal (forward_to_console) gleichzeitig. agetty gibt den Rechnernamen
# und » login: « getrennt aus; Journalzeilen können also mitten in »symfonos-test login:« landen:
#   symfonos-test[    6.989203] sddm-helper[733]: …
#    login: [    7.002412] …
# So geschehen am 23.12.2026: Das System lief, der Test wartete trotzdem bis zum Zeitlimit.

# konsole_hat LOG MUSTER: Muster steht im Log, wie geschrieben oder nach Entfernen dazwischengeschobener Zeilen
# (Zeitstempel des Kernels bis Zeilenende)
konsole_hat() {
  grep -aq -- "$2" "$1" 2>/dev/null && return 0
  [[ -r $1 ]] || return 1
  # nicht grep -q in der Pipe: Es beendet sich beim ersten Treffer, sed bekäme SIGPIPE (pipefail: Fehler trotz Treffer)
  sed -zE 's/\x1b\[[0-9;]*m//g; s/\[ *[0-9]+\.[0-9]{6}\] [^\n]*\n//g' "$1" | grep -a -- "$2" >/dev/null
}
