r"""A chip holds its own words. Its width was the whole-number width of the text, which is rounded down, and painting
elides to the room: in the real Windows style every short Arabic chip lost its last letters («خطوط المياه» showed as
«خطوط المـ…»), and «Roads» as «Roa…». Offscreen text widths come out whole, so the measure is given a fraction here.

Run:  engine\bin\python-qgis.bat tests\test_sweep_chip_width.py        (offscreen only)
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
from qgis.PyQt.QtGui import QFontMetrics, QFontMetricsF  # noqa: E402

from biruni.ui_kit import chips  # noqa: E402


class Real(QFontMetricsF):
    """The widths of a real screen: a third of a pixel more than a whole number."""

    def horizontalAdvance(self, text):
        return int(QFontMetrics(self.font_).horizontalAdvance(text)) + 0.3125

    def __init__(self, font):
        super().__init__(font)
        self.font_ = font


if hasattr(chips, "QFontMetricsF"):
    chips.QFontMetricsF = Real

for text in ("خطوط المياه", "Roads", "مياه"):
    chip = chips.Chip(text, checkable=True)
    room = chip.sizeHint().width() - 20
    check(room >= Real(chip._font()).horizontalAdvance(text), "the chip holds: " + text)

long = chips.Chip("Land parcels and plots of the northern industrial area, second phase")
long.resize(long.sizeHint())
check(getattr(long, "is_cut", lambda: False)(), "a chip too narrow for a long name knows it (its tooltip gives the name)")
short = chips.Chip("Roads")
short.resize(short.sizeHint())
check(not getattr(short, "is_cut", lambda: True)(), "and one that holds its words does not say so")

done()
