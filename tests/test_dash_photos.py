"""The Photo Strip: pictures only from the folders of the work, small, without the original's metadata."""
import base64
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
from qgis.core import QgsApplication, QgsFeature, QgsProject, QgsVectorLayer  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
from qgis.PyQt.QtGui import QColor, QImage  # noqa: E402

from biruni.dashboard import photos  # noqa: E402
from biruni.dashboard.data import Computer  # noqa: E402

fails = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)


work, private = tempfile.mkdtemp(), tempfile.mkdtemp()
os.makedirs(os.path.join(work, "pics"))
img = QImage(1600, 900, QImage.Format.Format_RGB32)
img.fill(QColor("#0E7C70"))
for p in (os.path.join(work, "pics", "a.jpg"), os.path.join(private, "passport.jpg")):
    img.save(p)
project = QgsProject.instance()
project.write(os.path.join(work, "p.qgz"))
check("a picture beside the project", photos.resolve("pics/a.jpg", project).endswith("a.jpg"))
check("its full path too", photos.resolve(os.path.join(work, "pics", "a.jpg"), project) != "")
secret = os.path.join(private, "passport.jpg")
check("a picture elsewhere on the computer: no", photos.resolve(secret, project) == "")
check("nor by climbing out of the folder", photos.resolve(os.path.relpath(secret, work), project) == "")
check("a folder of the layer's file counts", photos.resolve("passport.jpg", project, private) != "")
check("no links, no network paths", not any(photos.resolve(v, project) for v in (
    "http://x/a.jpg", "file:///c:/a.jpg", "\\\\server\\a.jpg", "//server/a.jpg", "pics/a.txt", None)))

layer = QgsVectorLayer("Point?crs=EPSG:4326&field=pic:string&field=no:string", "visits", "memory")
for pic, no in (("pics/a.jpg", "1"), (secret, "2"), (None, "3")):
    f = QgsFeature(layer.fields())
    f.setAttributes([pic, no])
    layer.dataProvider().addFeatures([f])
project.addMapLayer(layer)
d = {"id": "d1", "title": "t", "sources": {"s1": {"layer": layer.id()}}, "filters": [], "widgets": [
    {"id": "w1", "type": "photos", "title": "", "x": 0, "y": 0, "w": 12, "h": 4, "source": "s1",
     "options": {"field": "pic", "label": "no"}}]}
got = Computer(d, project).compute()["widgets"]["w1"]
check("two features have a picture", got["total"] == 2 and [i["label"] for i in got["items"]] == ["1", "2"])
thumb = got["items"][0]["thumb"] or ""
small = QImage.fromData(base64.b64decode(thumb.split(",")[-1]))
check("a small copy is made", max(small.width(), small.height()) == 320 and len(thumb) < 60_000)
check("the private one stays empty", got["items"][1]["thumb"] is None)

from qgis.PyQt.QtCore import Qt  # noqa: E402

from biruni.dashboard.dock import CardDialog  # noqa: E402

people = QgsVectorLayer("Point?crs=EPSG:4326&field=owner_name:string&field=phone:string&field=status:string", "people", "memory")
project.addMapLayer(people)
card = CardDialog({"id": "d2", "title": "t", "sources": {"s1": {"layer": people.id()}}, "filters": [], "widgets": []})
hidden = {card.hidden_list.item(i).text() for i in range(card.hidden_list.count()) if card.hidden_list.item(i).checkState() == Qt.CheckState.Checked}
check("a card hides the personal fields unless they are unticked", hidden == {"owner_name", "phone"})
card.show()
card.hide()
check("the card window can step aside while a zone is drawn", card.isHidden())
print("ALL PASS" if not fails else "FAILED: " + ", ".join(fails))
sys.exit(bool(fails))
