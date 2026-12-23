# Audio und Musikproduktion

symfonOS nutzt PipeWire mit JACK-Kompatibilität (`pipewire-jack`); Echtzeit-Rechte vergibt `rtkit` von selbst. Ardour und Plugins (LV2/VST3/CLAP) laufen direkt.

## Knacksen und Aussetzer (XRUNs)
Der Ton knackst, stottert oder setzt aus, z. B. in Ardour:
1. Puffer erhöhen: `pw-metadata -n settings 0 clock.force-quantum 512`, bei Bedarf 1024 (zurück mit 0).
2. Abtastrate festlegen: `pw-metadata -n settings 0 clock.force-rate 48000` (zurück mit 0).
3. Last beobachten: `pw-top`. Steigt dort die Spalte ERR, ist der Puffer noch zu klein oder der Rechner ausgelastet.
4. Läuft die Echtzeit-Freigabe? `systemctl status rtkit-daemon`

## Kein Ton
`wpctl status` zeigt Ausgänge (Sinks) und Lautstärke, der Stern markiert den gewählten. Stumm? `wpctl set-mute @DEFAULT_AUDIO_SINK@ 0`. Anderen Ausgang wählen: Lautsprecher-Symbol in der Leiste.

## Audio-Interface wird nicht erkannt
`wpctl status` listet Geräte. USB-Interfaces nach dem Anschließen in `journalctl -k -n 50` prüfen.
