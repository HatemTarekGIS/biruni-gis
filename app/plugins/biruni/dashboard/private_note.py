"""Said once: the widgets of a dashboard that are no longer shown because they are built on a personal column."""
import json

from qgis.core import QgsProject

from ..i18n import tr
from . import model

GROUP = "BiruniDashboard"


def news(d, project=None):
    """The text to show, or "" when there is nothing that was not said before. Remembered in the project."""
    project = project or QgsProject.instance()
    gone = model.dropped_for_privacy(d, project)
    key = f"/private_said/{d.get('id')}"
    try:
        said = set(json.loads(project.readEntry(GROUP, key, "[]")[0]))
    except (TypeError, ValueError):
        said = set()
    if not {i for i, _t in gone} - said:
        return ""
    project.writeEntry(GROUP, key, json.dumps(sorted(said | {i for i, _t in gone})))
    return tr("These widgets are no longer shown because they use a column marked personal: {w}. Nothing was deleted "
              "from the dashboard.").format(w=", ".join("\u2068" + t + "\u2069" for _i, t in gone))
