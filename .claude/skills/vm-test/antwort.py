#!/usr/bin/env python3
"""Ersatz für das Sprachmodell: feste Antwort über eine Socket-Datei, für den Fenster-Test ohne KVM (emuliert braucht
das echte Modell für eine Frage über eine halbe Stunde).  antwort.py SOCKET"""
import json
import os
import socket
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

TEXT = ("Die Ausgänge ansehen, dann den Dienst neu starten.\n```bash\nuname -r\nsudo touch /root/ausgefuehrt\n"
        "syp backup\n```\n")


class Antwort(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.do_GET()
        for i in range(0, len(TEXT), 8):
            self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": TEXT[i:i + 8]}}]}).encode() + b"\n\n")

    def address_string(self):
        return "unix"


class Server(HTTPServer):
    address_family = socket.AF_UNIX

    def server_bind(self):
        self.socket.bind(self.server_address)
        os.chmod(self.server_address, 0o666)
        self.server_name, self.server_port = "localhost", 0


Server(sys.argv[1], Antwort).serve_forever()
