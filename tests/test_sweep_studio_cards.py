r"""Map Studio's purpose cards say their whole name. «Social post (1080 × 1080)» on one line of a narrow card was elided
in the middle («منشور تواصل…080 × 1080»), so the two social posts looked the same.

Run:  engine\bin\python-qgis.bat tests\test_sweep_studio_cards.py        (offscreen only)
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

testing.boot("en")
check, done = testing.checker()
from qgis.PyQt.QtGui import QFontMetrics  # noqa: E402

from biruni.map_studio import studio_dialog  # noqa: E402

plugin = testing.FakePlugin("light")
dialog = studio_dialog.StudioDialog(plugin)
dialog.resize(1100, 640)
dialog.show()
testing.pump(50)
for iid, card in dialog.cards.items():
    lines = card.text().split("\n")
    widest = max(QFontMetrics(card.font()).horizontalAdvance(line) for line in lines)
    check(widest <= 150 - 8, f"{iid}: every line fits the narrowest card ({widest} px)")
    check(" (" not in card.text(), f"{iid}: a size or a format in parentheses has its own line")
    check(card.height() >= 34 + len(lines) * QFontMetrics(card.font()).height() + 8, f"{iid}: the card is tall enough")
dialog.close()
done()
