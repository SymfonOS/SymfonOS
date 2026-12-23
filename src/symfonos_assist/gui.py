"""symfonOS-Assistent – Chatfenster."""
from __future__ import annotations

import html
import json
import os
import sys
import tempfile
import threading

from PySide6.QtCore import QObject, QProcess, QTimer, Qt, Signal
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMainWindow, QMessageBox, QPushButton, QTextBrowser, QVBoxLayout,
                               QWidget)

import symfonos_ui

from . import llm, safety
from .agent import Assistant


class Job(QObject):
    """Arbeit im Hintergrund. Ein Python-Daemon-Thread statt QThread: das Fenster lässt sich jederzeit schließen,
    auch während das Modell noch rechnet (QThread bricht dann das ganze Programm ab)."""
    token = Signal(str)
    done = Signal(object, str)      # Ergebnis, Fehlertext

    def __init__(self, fn):
        super().__init__()
        self.fn, self.cancelled = fn, False

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        result, err = None, ""
        try:
            result = self.fn(self)
        except llm.LLMError as e:
            err = str(e)
        except Exception as e:      # sonst bliebe das Fenster für immer beschäftigt
            err = f"Unerwarteter Fehler: {e}"
        try:
            self.done.emit(result, err)
        except RuntimeError:        # Fenster schon geschlossen
            pass

    def stream(self, it):
        for t in it:
            if self.cancelled:
                it.close()          # schließt die Verbindung: der Dienst hört auf zu rechnen
                return
            self.token.emit(t)


class Window(QMainWindow):
    def __init__(self, colors: dict):
        super().__init__()
        self.c = colors
        self.a = Assistant()
        self.setWindowTitle("Assistent – symfonOS")
        self.resize(820, 720)
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(18, 16, 18, 16)
        head = QHBoxLayout()
        head.addWidget(QLabel("Assistent", objectName="title"))
        ok = llm.available(self.a.s)
        self.state = QLabel(("● lokal bereit · " if ok else "○ Modell nicht erreichbar · ") + self.a.s.model,
                            objectName="muted")
        head.addStretch()
        head.addWidget(self.state)
        lay.addLayout(head)
        note = QLabel("Läuft vollständig auf diesem Rechner. Befehle werden nur nach deiner "
                      "Bestätigung ausgeführt.", objectName="muted")
        lay.addWidget(note)
        self.view = QTextBrowser(openExternalLinks=True)
        self.view.setAccessibleName("Gesprächsverlauf")
        lay.addWidget(self.view, 1)
        self.cards = QVBoxLayout()
        lay.addLayout(self.cards)
        row = QHBoxLayout()
        self.input = QLineEdit(placeholderText="Frage stellen, z. B. „Mein Ton knackst in Ardour“")
        self.input.returnPressed.connect(self.send)
        self.diag_btn = QPushButton("System prüfen")
        self.diag_btn.clicked.connect(self.diagnose)
        self.send_btn = QPushButton("Senden", objectName="primary")
        self.send_btn.clicked.connect(self.send_or_stop)
        row.addWidget(self.input, 1)
        row.addWidget(self.diag_btn)
        row.addWidget(self.send_btn)
        lay.addLayout(row)
        self.job: Job | None = None
        self.terminals: list[QProcess] = []

    def bubble(self, who: str, text: str):
        color = self.c["muted"]
        self.view.append(f'<p style="color:{color};margin-bottom:0">{who}</p>'
                         f'<p style="margin-top:2px;white-space:pre-wrap">{html.escape(text)}</p>')

    def _start(self, fn, on_result):
        """fn(job) im Hintergrund ausführen; solange ist nur »Stopp« möglich."""
        job = self.job = Job(fn)
        job.token.connect(self.on_token)
        job.done.connect(lambda result, err: self._finished(job, result, err, on_result))
        self.send_btn.setText("Stopp")
        self.state.setText("◌ denkt nach …")      # nach einer Pause lädt der Dienst erst das Modell: das dauert
        self.diag_btn.setEnabled(False)
        job.start()

    def _finished(self, job: Job, result, err: str, on_result):
        if job is not self.job:     # inzwischen angehalten
            return
        self._idle()
        if err:
            self.bubble("Fehler", err)
        else:
            on_result(result)

    def _idle(self):
        self.job = None
        self.refresh_state()
        self.send_btn.setText("Senden")
        self.diag_btn.setEnabled(True)

    def stop(self):
        self.job.cancelled = True
        self.job.token.disconnect(self.on_token)
        self._idle()
        self.bubble("symfonOS", "Angehalten.")

    def send_or_stop(self):
        if self.job:
            self.stop()
        else:
            self.send()

    def closeEvent(self, ev):
        if self.job:
            self.job.cancelled = True
            self.job = None
        super().closeEvent(ev)

    def _stream(self, it, label="symfonOS"):
        self.clear_cards()
        self.view.append(f'<p style="color:{self.c["muted"]};margin-bottom:0">{label}</p>')
        self.view.append("")
        self.answer_at = self.view.document().characterCount() - 1
        self._start(lambda job: job.stream(it), lambda _: self.add_proposals())

    def on_token(self, t: str):
        cur = self.view.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        cur.insertText(safety.clean(t))
        self.view.ensureCursorVisible()

    def add_proposals(self):
        cur = self.view.textCursor()        # die Zäune der Befehlsblöcke (```bash) sind nur für die Auswertung da
        cur.setPosition(self.answer_at)
        cur.movePosition(cur.MoveOperation.End, cur.MoveMode.KeepAnchor)
        lines = cur.selectedText().split("\u2029")
        cur.insertText("\n".join(x for x in lines if not x.lstrip().startswith(("```", "~~~"))).rstrip())
        for p in self.a.proposals():
            self.add_card(p)
        # die Karten machen den Verlauf kleiner: danach wieder die neueste Antwort zeigen
        QTimer.singleShot(50, lambda: self.view.verticalScrollBar().setValue(self.view.verticalScrollBar().maximum()))

    def send(self):
        q = self.input.text().strip()
        if not q or self.job:       # erst die laufende Antwort abwarten oder anhalten
            return
        self.input.clear()
        self.bubble("Du", q)
        if not self.refresh_state():
            # ohne Modell: Handbuch durchsuchen statt einer technischen Fehlermeldung
            self.clear_cards()
            self.bubble("symfonOS (ohne Sprachmodell)", self.a.offline_answer(q))
            self.add_setup_card()
            return
        self._stream(self.a.ask(q))

    def refresh_state(self) -> bool:
        ok = llm.available(self.a.s)
        self.state.setText(("● lokal bereit · " if ok else "○ Modell nicht erreichbar · ") + self.a.s.model)
        return ok

    def add_setup_card(self):
        f = QFrame(objectName="card")
        h = QHBoxLayout(f)
        h.addWidget(QLabel("Sprachmodell einrichten (lädt einmalig etwa 2,5 GB, braucht Internet)"), 1)
        go = QPushButton("Modell einrichten …", objectName="primary")
        go.clicked.connect(lambda: self.setup_model(f))
        h.addWidget(go)
        self.cards.addWidget(f)

    def setup_model(self, card: QFrame):
        # im Terminal, damit Passwortabfrage und Download-Fortschritt sichtbar sind
        if not QProcess.startDetached("konsole", ["--hold", "-e", "sudo", "symfonos-assist-model"]):
            QMessageBox.warning(self, "Assistent", "Konsole ließ sich nicht starten. Im Terminal ausführen:\n"
                                "sudo symfonos-assist-model")
            return
        card.deleteLater()
        self.bubble("symfonOS", "Das Modell wird im Terminalfenster eingerichtet. Danach einfach die Frage "
                                "noch einmal senden.")

    def diagnose(self):
        self.clear_cards()
        self.bubble("symfonOS", "Logs und Dienste werden gelesen …")
        self._start(lambda job: self.a.diagnose(), self._diagnosed)

    def _diagnosed(self, result):
        offline, findings, stream = result
        self.bubble("Regelbasierte Analyse", offline)
        if stream:
            self._stream(stream, "KI-Analyse")
        for _, cmds in findings:
            for c in cmds:
                self.add_card(safety.Proposal(c, safety.classify(c)))

    def clear_cards(self):
        while self.cards.count():
            w = self.cards.takeAt(0).widget()
            if w:
                w.deleteLater()

    def add_card(self, p: safety.Proposal):
        f = QFrame(objectName="card")
        h = QHBoxLayout(f)
        color = {"lesend": "ok", "ändernd": "warn", "gefährlich": "err"}[p.risk]
        lab = QLabel(f'<code>{html.escape(p.command)}</code> '
                     f'<span style="color:{self.c[color]}">· {html.escape(p.problem or p.risk)}</span>')
        lab.setWordWrap(True)
        lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
        run = QPushButton("Ausführen …")
        if p.problem:
            run.hide()
        run.clicked.connect(lambda: self.run(p, f))
        skip = QPushButton("Ablehnen")
        skip.clicked.connect(f.deleteLater)
        h.addWidget(lab, 1)
        h.addWidget(skip)
        h.addWidget(run)
        self.cards.addWidget(f)

    def run(self, p: safety.Proposal, card: QFrame):
        if p.needs_strong_confirm:
            text, ok = QInputDialog.getText(self, "Gefährlicher Befehl",
                                            f"{p.command}\n\nKann Daten unwiderruflich verändern.\n"
                                            "Zum Ausführen AUSFÜHREN eingeben:")
            if not ok or text.strip() != "AUSFÜHREN":
                return
        elif QMessageBox.question(self, "Befehl ausführen?", f"{p.command}\n\nRisiko: {p.risk}",
                                  defaultButton=QMessageBox.Yes if p.risk == "lesend" else QMessageBox.No) \
                != QMessageBox.Yes:
            return
        if self.job:
            QMessageBox.information(self, "Assistent", "Bitte erst die laufende Antwort abwarten oder anhalten.")
            return
        if p.risk == "lesend":
            card.deleteLater()
            self._start(lambda job: safety.run(p.command), lambda r: self._ran(p, *r))
        elif self._run_in_konsole(p):
            card.deleteLater()

    def _run_in_konsole(self, p: safety.Proposal) -> bool:
        """Ändernde Befehle in einem Terminalfenster: dort sind Passwortabfrage und der Plan von syp zu sehen."""
        fd, result = tempfile.mkstemp(prefix="symfonos-assist-")
        os.close(fd)
        proc = QProcess(self)

        def finished(*_):
            self.terminals.remove(proc)
            try:
                with open(result) as f:
                    code, out = json.load(f)
            except (OSError, ValueError):       # Fenster vor dem Ende geschlossen
                self.bubble(f"$ {p.command}", "(abgebrochen, kein Ergebnis)")
            else:
                self._ran(p, code, out)
            finally:
                os.unlink(result)

        proc.finished.connect(finished)
        proc.start("konsole", ["--nofork", "-e", sys.executable, "-P", "-m", "symfonos_assist.safety", p.command, result])
        if not proc.waitForStarted(5000):
            os.unlink(result)
            QMessageBox.warning(self, "Assistent", f"Konsole ließ sich nicht starten. Im Terminal ausführen:\n{p.command}")
            return False
        self.terminals.append(proc)
        self.bubble(f"$ {p.command}", "Läuft im Terminalfenster.")
        return True

    def _ran(self, p: safety.Proposal, code: int, out: str):
        self.bubble(f"$ {p.command} (Exit {code})", out[-3000:] or "(keine Ausgabe)")
        if not self.job and llm.available(self.a.s):
            self._stream(self.a.feed_output(p.command, code, out))


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("symfonos-assist")
    app.setDesktopFileName("org.symfonos.Assist")
    try:
        w = Window(symfonos_ui.apply(app))
    except ValueError as e:
        QMessageBox.critical(None, "Assistent", str(e))
        return 2
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
