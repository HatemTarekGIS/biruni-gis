r"""Write the survey and sector capture templates as JSON files people can import (Field Photos > Jobs and templates >
Import…). They are served with the training books.

Run:  engine\bin\python-qgis.bat scripts\export_sample_templates.py
"""
import json
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
OUT = os.path.join(HERE, "..", "docs", "guide", "samples", "fieldbook")

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from biruni import i18n  # noqa: E402
from biruni.field_photos import capture_library as lib  # noqa: E402
from biruni.field_photos import capture_templates as t  # noqa: E402

FILES = {
    "building-survey": t.building_template, "villa-survey": t.villa_template,
    "vacant-land-survey": t.vacant_land_template, "shop-survey": t.shop_template,
    "outlet-census": t.outlet_census_template, "cooler-audit": t.asset_audit_template,
    "proof-of-visit": t.visit_proof_template, "work-order": t.work_order_template,
    "utility-inspection": t.utility_inspect_template,
}

for code in ("ar", "en"):
    i18n.init(code)
    for name, func in FILES.items():
        path = os.path.join(OUT, f"{name}-{code}.json")
        lib.export_template(func(), path)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text.rstrip("\n") + "\n")
        print(os.path.basename(path), len(text), json.loads(text)["title"], flush=True)
os._exit(0)
