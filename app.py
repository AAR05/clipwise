"""Clipwise: copy anything, and the obvious next step is one keystroke away.

Run: python app.py   (lives in the system tray; copy an address, a date, a price, an error...)
"""
import ctypes
import os
import shutil
import subprocess
import sys
import threading

from PySide6.QtCore import Qt, QTimer, QPropertyAnimation, QPointF, QUrl, QThread, Signal
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QFont, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame,
                               QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QLineEdit, QMenu, QProgressBar,
                               QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget)

import ai
import detect

LIFETIME_MS = 7000
ACCENT = "#7C9CFF"

STYLE = f"""
#card {{ background: #18181E; border: 1px solid rgba(255,255,255,28); border-radius: 14px; }}
QLabel {{ color: #EDEDF2; }}
#kind {{ color: {ACCENT}; font-size: 11px; font-weight: 600; letter-spacing: 1px; }}
#preview {{ font-size: 14px; }}
#result {{ font-size: 13px; color: #D8D8E0; background: rgba(255,255,255,10); border-radius: 8px; padding: 8px; }}
#footer {{ color: #8A8A99; font-size: 11px; }}
QPushButton {{ color: #EDEDF2; background: rgba(255,255,255,16); border: none; border-radius: 8px;
              padding: 7px 12px; font-size: 12px; }}
QPushButton:hover {{ background: rgba(255,255,255,30); }}
QPushButton#primary {{ background: {ACCENT}; color: #0E0E14; font-weight: 600; }}
QPushButton#primary:hover {{ background: #98B1FF; }}
QPushButton#close {{ background: transparent; color: #8A8A99; padding: 0 4px; font-size: 13px; }}
QProgressBar {{ background: transparent; border: none; max-height: 2px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 1px; }}
"""


def excluded(md) -> bool:
    """Password managers flag their copies; we never look at those."""
    for f in md.formats():
        if "ExcludeClipboardContentFromMonitorProcessing" in f:
            return True
        if "CanIncludeInClipboardHistory" in f and bytes(md.data(f))[:4] == b"\0\0\0\0":
            return True
    return False


class AIWorker(QThread):
    chunk = Signal(str)
    failed = Signal(str)

    def __init__(self, task, text, cfg):
        super().__init__()
        self.task, self.text, self.cfg = task, text, cfg

    def run(self):
        try:
            for t in ai.stream(self.task, self.text, self.cfg):
                self.chunk.emit(t)
        except ai.AIError as e:
            self.failed.emit(str(e))
        except Exception as e:  # surface every failure in the card; never crash the tray app
            self.failed.emit(f"AI error: {type(e).__name__}")


class Settings(QDialog):
    """Pick any provider: Claude, any OpenAI-compatible API key, or a local model."""

    def __init__(self):
        super().__init__(None, Qt.WindowStaysOnTopHint)
        self.setWindowTitle("Clipwise · AI settings")
        self.setMinimumWidth(440)
        cfg = ai.load_config() or {"preset": "Ollama (local)", **ai.PRESETS["Ollama (local)"], "api_key": ""}
        self.preset = QComboBox()
        self.preset.addItems(ai.PRESETS)
        self.base = QLineEdit(cfg.get("base_url", ""))
        self.key = QLineEdit(cfg.get("api_key", ""), echoMode=QLineEdit.Password,
                             placeholderText="leave empty for local models")
        self.model = QComboBox(editable=True)
        self.model.setEditText(cfg.get("model", ""))
        self.model.lineEdit().setPlaceholderText("paste a key, then Load models")
        load = QPushButton("Load models")
        load.clicked.connect(self._load_models)
        model_row = QHBoxLayout()
        model_row.addWidget(self.model, 1)
        model_row.addWidget(load)
        self.status = QLabel(wordWrap=True)
        form = QFormLayout(self)
        form.addRow("Provider", self.preset)
        form.addRow("Base URL", self.base)
        form.addRow("API key", self.key)
        form.addRow("Model", model_row)
        form.addRow(self.status)
        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        test = btns.addButton("Test", QDialogButtonBox.ActionRole)
        form.addRow(btns)
        self.preset.setCurrentText(cfg.get("preset", "Ollama (local)"))
        self._sync_fields()
        self.preset.currentTextChanged.connect(self._apply_preset)
        test.clicked.connect(self._test)
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)

    def _apply_preset(self, name):
        p = ai.PRESETS[name]
        self.base.setText(p["base_url"])
        self.model.clear()
        self.model.setEditText(p["model"])
        self.status.setText("")
        self._sync_fields()

    def _load_models(self):
        self.status.setText("Loading models…")
        QApplication.processEvents()
        try:
            ids = ai.list_models(self._cfg())
        except ai.AIError as e:
            self.status.setText(f"✗ {e}")
            return
        current = self.model.currentText()
        self.model.clear()
        self.model.addItems(ids)
        self.model.setEditText(current if current in ids or not ids else ids[0])
        self.status.setText(f"✓ {len(ids)} models available. Pick one, then Test.")

    def _sync_fields(self):
        self.base.setEnabled(ai.PRESETS[self.preset.currentText()]["provider"] != "anthropic")

    def _cfg(self):
        p = ai.PRESETS[self.preset.currentText()]
        return {"preset": self.preset.currentText(), "provider": p["provider"], "base_url": self.base.text().strip(),
                "api_key": self.key.text().strip(), "model": self.model.currentText().strip()}

    def _test(self):
        self.status.setText("Testing…")
        self.tester = AIWorker("ping", "ping", self._cfg())
        got = []
        self.tester.chunk.connect(got.append)
        self.tester.failed.connect(lambda m: self.status.setText(f"✗ {m}"))
        self.tester.finished.connect(lambda: got and self.status.setText(f"✓ Works. Model replied: {''.join(got)[:60]}"))
        self.tester.start()

    def _save(self):
        ai.save_config(self._cfg())
        self.accept()


class Card(QWidget):
    HOTKEY_BASE = 0xC11

    def __init__(self, on_copy):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedWidth(400)
        self.setStyleSheet(STYLE)
        self.on_copy = on_copy
        self.actions, self.text, self.worker, self.hotkeys_on = [], "", None, False
        self.hovered = self.busy = False
        self.saved = 0

        frame = QFrame(self, objectName="card")
        frame.setGraphicsEffect(QGraphicsDropShadowEffect(blurRadius=32, offset=QPointF(0, 8), color=QColor(0, 0, 0, 150)))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.addWidget(frame)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(16, 12, 12, 10)
        lay.setSpacing(8)

        head = QHBoxLayout()
        self.kind = QLabel(objectName="kind")
        close = QPushButton("✕", objectName="close", cursor=Qt.PointingHandCursor)
        close.clicked.connect(self.dismiss)
        head.addWidget(self.kind)
        head.addStretch()
        head.addWidget(close)
        lay.addLayout(head)

        self.preview = QLabel(objectName="preview", wordWrap=True)
        self.preview.setMaximumHeight(60)
        lay.addWidget(self.preview)
        self.result = QLabel(objectName="result", wordWrap=True, textInteractionFlags=Qt.TextSelectableByMouse)
        self.result.hide()
        lay.addWidget(self.result)
        self.btn_row = QHBoxLayout()
        self.btn_row.setSpacing(6)
        lay.addLayout(self.btn_row)
        self.footer = QLabel(objectName="footer")
        lay.addWidget(self.footer)
        self.bar = QProgressBar(textVisible=False, maximum=LIFETIME_MS)
        lay.addWidget(self.bar)

        self.remaining = 0
        self.tick = QTimer(self, interval=30, timeout=self._tick)
        self.fade = QPropertyAnimation(self, b"windowOpacity", duration=160)
        self._after_fade = None
        self.fade.finished.connect(lambda: self._after_fade and self._after_fade())

    # ----- lifecycle -----
    def present(self, s: detect.Suggestion, text: str):
        self.text, self.busy = text, False
        self.kind.setText(f"{s.icon}  {s.kind.upper()}")
        self.preview.setText(s.preview)
        self.result.hide()
        self.result.setText("")
        self._set_actions(s.actions)
        self.remaining = LIFETIME_MS
        self.bar.setValue(LIFETIME_MS)
        self.adjustSize()
        self._place()
        if not self.isVisible():
            self.setWindowOpacity(0)
            self.show()
            self._fade(1)
        self._hotkeys(True)
        self.tick.start()

    def dismiss(self):
        self.tick.stop()
        self._hotkeys(False)
        self._fade(0, then=self.hide)

    def _fade(self, to, then=None):
        self.fade.stop()
        self._after_fade = then
        self.fade.setStartValue(self.windowOpacity())
        self.fade.setEndValue(to)
        self.fade.start()

    def _place(self):
        # bottom-right of the screen the user is on: predictable, never covers what they're working on
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        g = screen.availableGeometry()
        self.move(g.right() - self.width() - 8, g.bottom() - self.height() - 8)

    def _tick(self):
        if self.hovered or self.busy:
            return
        self.remaining -= 30
        self.bar.setValue(max(self.remaining, 0))
        if self.remaining <= 0:
            self.dismiss()

    def enterEvent(self, e):
        self.hovered = True

    def leaveEvent(self, e):
        self.hovered = False

    # ----- actions -----
    def _set_actions(self, actions):
        self.actions = actions[:3]
        while self.btn_row.count():
            w = self.btn_row.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, a in enumerate(self.actions):
            b = QPushButton(f"{a.label}   Alt+{i + 1}", cursor=Qt.PointingHandCursor)
            if i == 0:
                b.setObjectName("primary")
            b.clicked.connect(lambda _=False, i=i: self.run(i))
            self.btn_row.addWidget(b)
        self.btn_row.addStretch()
        mins = self.saved * 15 // 60
        streak = f"  ·  ⚡ {self.saved} done today" + (f", ~{mins} min saved" if mins else "") if self.saved else ""
        self.footer.setText(f"Alt+1 runs it, no clicking needed{streak}")

    def run(self, i):
        if i >= len(self.actions):
            return
        a = self.actions[i]
        if a.kind == "open":
            QDesktopServices.openUrl(QUrl(a.payload))
            self._done("Opened ✓")
        elif a.kind == "copy":
            self.on_copy(a.payload)
            self._done("Copied ✓  — just paste")
        elif a.kind == "ai":
            self._ask_ai(a.payload)

    def _done(self, msg):
        self.saved += 1
        self.footer.setText(msg)
        self._hotkeys(False)
        self.tick.stop()
        QTimer.singleShot(700, self.dismiss)

    def _ask_ai(self, task):
        self.busy = True
        self.bar.setValue(LIFETIME_MS)
        self.result.setText("Thinking…")
        self.result.show()
        self._set_actions([])
        self.footer.setText("Reading it for you…")
        self.adjustSize()
        self._place()
        first = [True]

        def on_chunk(t):
            if first[0]:
                self.result.setText("")
                first[0] = False
            self.result.setText(self.result.text() + t)
            self.adjustSize()
            self._place()

        def on_end():
            self.busy = False
            self.remaining = LIFETIME_MS * 3  # give time to read
            if not first[0]:
                self.saved += 1
                self._set_actions([detect.Action("Copy answer", "copy", self.result.text().strip())])
                self.footer.setText("Alt+1 copies the answer")

        def on_fail(msg):
            first[0] = True  # nothing worth copying
            self.result.setText(msg)
            self.footer.setText("Local actions still work without AI")
            self.adjustSize()
            self._place()

        self.worker = AIWorker(task, self.text, ai.load_config())
        self.worker.chunk.connect(on_chunk)
        self.worker.failed.connect(on_fail)
        self.worker.finished.connect(on_end)
        self.worker.start()

    # ----- global hotkeys: registered only while the card is on screen, so we never steal keys otherwise -----
    def _hotkeys(self, on):
        if sys.platform != "win32" or on == self.hotkeys_on:
            return
        user32, hwnd = ctypes.windll.user32, int(self.winId())
        for i in range(3):
            if on:
                user32.RegisterHotKey(hwnd, self.HOTKEY_BASE + i, 0x0001 | 0x4000, 0x31 + i)  # MOD_ALT|MOD_NOREPEAT, '1'..'3'
            else:
                user32.UnregisterHotKey(hwnd, self.HOTKEY_BASE + i)
        self.hotkeys_on = on

    def nativeEvent(self, event_type, message):
        if sys.platform == "win32":
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0312:  # WM_HOTKEY
                self.run(msg.wParam - self.HOTKEY_BASE)
                return True, 0
        return False, 0


def tray_icon():
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(ACCENT))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(4, 4, 56, 56, 14, 14)
    p.setPen(QColor("#0E0E14"))
    p.setFont(QFont("Segoe UI", 30, QFont.Bold))
    p.drawText(pm.rect(), Qt.AlignCenter, "C")
    p.end()
    return QIcon(pm)


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Segoe UI", 10))
    detect.refresh_rates()
    threading.Thread(target=detect.warm_dates, daemon=True).start()

    cb = app.clipboard()
    state = {"paused": False, "mine": None, "err": None}

    def copy_text(t):
        state["mine"] = t
        cb.setText(t)

    card = Card(copy_text)

    def on_change():
        md = cb.mimeData()
        if state["paused"] or md is None or not md.hasText() or excluded(md):
            return
        text = md.text()
        if text == state["mine"]:  # our own write
            state["mine"] = None
            return
        s = detect.detect(text)
        err = detect.CUSTOM["error"]
        if err and err != state["err"]:  # tell once per new problem, not on every copy
            tray.showMessage("Custom actions file has a problem", err, QSystemTrayIcon.MessageIcon.Warning, 8000)
        state["err"] = err
        if s:
            card.present(s, text)

    debounce = QTimer(singleShot=True, interval=60, timeout=on_change)  # apps often fire several change events per copy
    cb.dataChanged.connect(debounce.start)

    tray = QSystemTrayIcon(tray_icon())
    menu = QMenu()
    pause = menu.addAction("Pause")

    def toggle():
        state["paused"] = not state["paused"]
        pause.setText("Resume" if state["paused"] else "Pause")
        tray.setToolTip("Clipwise (paused)" if state["paused"] else "Clipwise")
    pause.triggered.connect(toggle)
    menu.addAction("AI settings…", lambda: Settings().exec())

    def edit_custom():
        if not os.path.exists(detect.CUSTOM_PATH):
            shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "actions.example.toml"), detect.CUSTOM_PATH)
        subprocess.Popen(["notepad.exe", detect.CUSTOM_PATH])  # .toml has no default app on most PCs
    menu.addAction("Custom actions…", edit_custom)
    menu.addAction("Quit", app.quit)
    tray.setContextMenu(menu)
    tray.setToolTip("Clipwise")
    tray.show()
    tray.showMessage("Clipwise is on", "Copy an address, a date, a price, an error… Alt+1 does the rest.",
                     tray_icon(), 3000)
    print("Clipwise running. Copy something. (Quit from the tray icon)")
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
