"""``for feature in source.getFeatures()`` must not take the program down.

A processing source stops at an invalid shape (the engine's default) by throwing from inside the feature iterator.
``nextFeature`` turns that into a Python error. ``__next__`` of the engine (QGIS 4.2.3) does not: the C++ exception
goes straight through the Python interpreter, which then crashes, or hangs at the next error raised anywhere - for
example the refusal of a following tool. So ``__next__`` is replaced by one written on ``nextFeature``, for every
feature iterator of the process: Biruni's tools, the engine's Python tools and the user's scripts."""
from qgis.core import QgsFeature, QgsFeatureIterator


def _next(self):
    feature = QgsFeature()
    if self.nextFeature(feature):
        return feature
    raise StopIteration


QgsFeatureIterator.__next__ = _next
