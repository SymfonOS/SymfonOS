#!/usr/bin/env python3
"""Prüfungsseite für den VM-Test des Prüfungsmodus (läuft im Gast, ohne Internet).

»localhost:8000« ist die erlaubte Prüfung, 127.0.0.2:8000 steht für eine fremde Seite. Jeder Abruf landet in
der Datei argv[1]: Kommt dort 127.0.0.2 vor, hat der Browserfilter versagt (die Firewall lässt loopback durch).
"""
import http.server
import sys
import threading

SEITE = """<!doctype html><meta charset=utf-8><title>Prüfung</title><body style="font:28px sans-serif;margin:60px">
<h1>Probeprüfung Deutsch</h1><p>Frage 1: Wie lautet die Hauptstadt von Zypern?</p>
<input autofocus size=30 style="font:28px sans-serif" oninput="fetch('/eingabe?'+encodeURIComponent(this.value))">
<p><a href="http://127.0.0.2:8000/link">Fremde Seite</a> · <a href="http://localhost:8000@127.0.0.2:8000/getarnt">Getarnter Link</a></p>
<iframe src="http://127.0.0.2:8000/rahmen"></iframe> <iframe src="http://localhost:8000@127.0.0.2:8000/rahmen-getarnt"></iframe>
<script>fetch('/geladen')</script>"""


class Seite(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ip = self.server.server_address[0]
        with open(sys.argv[1], "a", encoding="utf-8") as f:
            f.write(f"{ip} {self.path}\n")
        body = (SEITE if ip == "127.0.0.1" else "<h1>FREMDE SEITE OFFEN</h1>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


for adresse in ("127.0.0.2", "127.0.0.1"):
    server = http.server.ThreadingHTTPServer((adresse, 8000), Seite)
    threading.Thread(target=server.serve_forever).start()
