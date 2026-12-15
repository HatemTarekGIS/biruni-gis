"""Gallery data of the built-in capture templates: an icon and a one-line description each.

capture_library.entries() reads catalog() and merges it under the meta of an office copy. No categories are shown
in the gallery, so categories() stays empty. Every text goes through tr() with an English key."""
from ..i18n import tr


def catalog():
    """{template id: {icon, desc}} for the shipped templates, with the description in the UI language."""
    return {
        "street_lights": {
            "icon": "bulb",
            "desc": tr("Survey lighting poles and their control cabinets: type, lamp, faults and position."),
        },
        "building_violations": {
            "icon": "alert-triangle",
            "desc": tr("Inspect buildings against their permit and record each violation with photos."),
        },
    }


def categories():
    """The gallery shows no categories; the list is kept for callers that group by category."""
    return []
