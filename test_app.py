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

md = QMimeData()
md.setText("hello")
assert app.excluded(md) is False, "ordinary copies must not be treated as secret"
print(f"app on {sys.platform}: card, hotkeys ({app.KEY}1-3) and clipboard guard OK")
