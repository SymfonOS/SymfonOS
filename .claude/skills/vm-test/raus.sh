#!/bin/bash
# Kommt ein Dienst mit diesen Einstellungen ins Netz? Gegenstelle: python3 -m http.server 8099 auf dem Host
timeout 4 bash -c "exec 3<>/dev/tcp/10.0.2.2/8099" 2>/dev/null && echo offen || echo gesperrt
