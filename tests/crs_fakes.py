"""Shared by the tests of the windows about coordinate systems: stand-ins for the parts built beside them
(operations, control points, heights, history) and small layers."""
import json
import os
from contextlib import contextmanager
from unittest.mock import patch

from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsRectangle, QgsVectorLayer

from biruni import i18n
from biruni.crs import control, heights, names, operations, record


def load_strings(lang):
    """The strings that are not merged into the language files yet (BIRUNI_CRS_STRINGS: the builder's strings.json)."""
    path = os.environ.get("BIRUNI_CRS_STRINGS", "")
    names.EXTRA.clear()
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        names.EXTRA.update(data)
        i18n._strings.update(data.get(lang, {}))
    names.reset()


def point_layer(crs, points, name="parcels"):
    layer = QgsVectorLayer(f"Point?field=id:integer&field=name:string", name, "memory")
    from qgis.core import QgsCoordinateReferenceSystem

    layer.setCrs(QgsCoordinateReferenceSystem(crs) if crs else QgsCoordinateReferenceSystem())
    features = []
    for i, (x, y) in enumerate(points):
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        f.setAttributes([i + 1, f"P{i + 1}"])
        features.append(f)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    return layer


ARABIA = QgsRectangle(34.51, 16.37, 55.67, 32.16)


def fake_candidates():
    """What builder A would give for Ain el Abd at Riyadh."""
    direct = operations.Operation("epsg:1111", "Ain el Abd to WGS 84 (2)", "+proj=noop", 18.0,
                                  [("EPSG:1111", "Ain el Abd to WGS 84 (2)", 18.0)], "Saudi Arabia - onshore", ARABIA,
                                  inside=True)
    chain = operations.Operation("chain:9362+9383", "Ain el Abd to WGS 84 through KSA-GRF17", "+proj=noop", 3.0,
                                 [("EPSG:9362", "Ain el Abd to KSA-GRF17 (1)", 2.0),
                                  ("EPSG:9383", "KSA-GRF17 to WGS 84 (1)", 1.0)], "Saudi Arabia - onshore", ARABIA,
                                 chain=True, inside=True)
    aramco = operations.Operation("epsg:9363", "Ain el Abd to KSA-GRF17 (2)", "+proj=noop", 0.1,
                                  [("EPSG:9363", "Ain el Abd to KSA-GRF17 (2)", 0.1)], "Saudi Arabia - onshore", ARABIA,
                                  grids=[{"name": "ARAMCO_AAA-KSAGRF_6.tac", "url": "", "size": 0, "open": False,
                                          "here": False}], available=False, inside=True)
    open_grid = operations.Operation("epsg:grid", "Ain el Abd grid example", "+proj=noop", 1.0,
                                     [("EPSG:0", "Ain el Abd grid example", 1.0)], "Saudi Arabia - onshore", ARABIA,
                                     grids=[{"name": "sa_example_grid.tif",
                                             "url": "https://cdn.proj.org/sa_example_grid.tif", "size": 2_600_000,
                                             "open": True, "here": False}], available=False, inside=True)
    bahrain = operations.Operation("epsg:1110", "Ain el Abd to WGS 84 (1)", "+proj=noop", 44.0,
                                   [("EPSG:1110", "Ain el Abd to WGS 84 (1)", 44.0)], "Bahrain - onshore",
                                   QgsRectangle(50.39, 25.53, 50.85, 26.34), inside=False)
    return [chain, direct, aramco, open_grid, bahrain]


SHIFTS = {"chain:9362+9383": (-8.3, 7.8), "epsg:9363": (-8.6, 8.1), "epsg:grid": (-7.9, 7.2), "epsg:1110": (12.0, -4.0),
          "epsg:1111": (0.0, 0.0)}


class Fakes:
    def __init__(self):
        self.ops = fake_candidates()
        self.pinned, self.undone, self.points = [], [], []
        self.history = [{"when": "2026-12-24", "who": "Surveyor", "what": "Use this transformation",
                         "from": "EPSG:1111", "to": "EPSG:9362+9383", "metres": 11.4}]

    def candidates(self, src, dst, lonlat=(), context=None):
        return list(self.ops)

    def in_use(self, src, dst, project, lonlat=()):
        return operations.InUse(self.ops[1], "engine")

    def shift(self, a, b, src, dst, lonlat):
        return SHIFTS[b.key]

    def affected(self, project, op, src, dst):
        return ([("a", "b")], ["one", "two", "three"])

    def pin(self, project, op, src, dst):
        self.pinned.append(op.key)
        return "token"

    def undo(self, project, token):
        self.undone.append(token)

    def check(self, points, src, dst, ops):
        chain = next(o for o in ops if o.key.startswith("chain"))
        direct = next(o for o in ops if o.key == "epsg:1111")
        return [control.Score(chain, [(0.004, 0.003)] * len(points), 0.005),
                control.Score(direct, [(8.3, -7.8)] * len(points), 11.39)]


@contextmanager
def builders(fakes=None):
    """Puts the stand-ins where the other parts will be."""
    fakes = fakes or Fakes()
    with patch.multiple(operations, candidates=fakes.candidates, in_use=fakes.in_use, shift=fakes.shift,
                        affected=fakes.affected, pin=fakes.pin, undo=fakes.undo), \
            patch.multiple(control, check=fakes.check, load=lambda _p: list(fakes.points),
                           save=lambda _p, points: fakes.points.__init__(points)), \
            patch.multiple(heights, undulation=lambda lat, lon, model=heights.EGM96: -12.34,
                           kind_of=lambda layer: (heights.AS_GIVEN, "as given"), grids=lambda: []), \
            patch.object(record, "history", lambda _p: list(fakes.history)):
        yield fakes


@contextmanager
def no_builders():
    """Every part of the others raises, as before they are built."""
    def missing(*_a, **_k):
        raise NotImplementedError

    with patch.multiple(operations, candidates=missing, in_use=missing, shift=missing, affected=missing, pin=missing,
                        undo=missing), \
            patch.multiple(control, check=missing, load=missing, save=missing), \
            patch.multiple(heights, undulation=missing, kind_of=missing, grids=missing), \
            patch.object(record, "history", missing):
        yield
