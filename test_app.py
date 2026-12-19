"""Run: python test_app.py — boots the real card on this OS (Windows or macOS) and checks the platform glue:
the card shows, the Alt/⌥+1..3 hotkeys register and release, actions run, the clipboard guard works."""
import sys

from PySide6.QtCore import QMimeData
from PySide6.QtWidgets import QApplication

import app
import detect

qa = QApplication(sys.argv)
copied = []
card = app.Card(copied.append)

card.present(detect.detect("$49.99"), "$49.99")
assert card.isVisible() and card.hotkeys_on
assert card.hotkey_ok == [True, True, True], f"hotkeys failed to register: {card.hotkey_ok} (another app owns them?)"
assert card.btn_row.itemAt(0).widget().text().endswith(f"{app.KEY}1")
card.run(0)
assert copied and copied[0].startswith("₹"), copied
card.dismiss()
assert not card.hotkeys_on and card.hotkey_ok == [], "hotkeys must be released when the card goes away"

# registering again after release works (no leaked registrations)
card.present(detect.detect("5 ft 11 in"), "5 ft 11 in")
assert card.hotkey_ok == [True, True, True], card.hotkey_ok
card.dismiss()

# Stop: a long AI answer can be cut off mid-stream, the stream is closed, and no more text reaches the card
import threading
import time

closed = threading.Event()


def slow_stream(task, text, cfg):
    try:
        for i in range(200):
            yield f"w{i} "
            time.sleep(0.03)
    finally:
        closed.set()  # runs when the worker abandons the stream


def pump(until, secs=3):
    end = time.time() + secs
    while not until() and time.time() < end:
        qa.processEvents()
        time.sleep(0.01)


pump(lambda: False, 1.0)  # let the earlier copy's auto-dismiss timer fire first, so it can't cancel the next test
app.ai.stream = slow_stream
long_text = "lorem ipsum dolor sit amet " * 40
card.present(detect.detect(long_text), long_text)
card.run(0)  # TL;DR
pump(lambda: "w2" in card.result.text())
assert card.busy and card.actions[0].kind == "stop", card.actions
worker = card.worker
card.run(0)  # Stop
assert card.worker is None and not card.busy and "Stopped" in card.footer.text()
assert card.actions and card.actions[0].label == "Copy answer", "partial answer should still be copyable"
frozen = card.result.text()
assert worker.wait(3000) and closed.is_set(), "stopping must end the thread and close the stream"
pump(lambda: False, 0.3)
assert card.result.text() == frozen, "no text may arrive after Stop"

# a new copy while an answer streams replaces it cleanly
card.present(detect.detect(long_text), long_text)
card.run(0)
pump(lambda: "w1" in card.result.text())
worker = card.worker
card.present(detect.detect("$49.99"), "$49.99")
assert worker.wait(3000) and not card.result.isVisible() and card.actions[0].label != "Stop"
pump(lambda: False, 0.3)
assert "w" not in card.result.text(), "old answer leaked into the new card"
card.dismiss()

md = QMimeData()
md.setText("hello")
assert app.excluded(md) is False, "ordinary copies must not be treated as secret"
print(f"app on {sys.platform}: card, hotkeys ({app.KEY}1-3) and clipboard guard OK")
