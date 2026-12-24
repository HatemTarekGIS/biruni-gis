"""Ribbon and header contents. Labels here are translated before presentation."""
from qgis.core import QgsApplication, QgsDataSourceUri, QgsProject, QgsVectorLayer

from ... import i18n, row_count, version, workbench
from ...command_tips import tip_for
from ...commands import CATALOG
from ...i18n import tr
from ..plate import PlateFacts, isolate
from ..spec import MenuSpec, Row, Section


def simple(*rows):
    return MenuSpec((Section("", rows),))


def commands(ids):
    return tuple(Row(cid, cid=cid, tip=_tip(cid)) for cid in ids)


def _tip(cid):
    """The one-sentence explanation of a command, shown as the tooltip of its row."""
    cmd = CATALOG.get(cid)
    sentence = tip_for(cmd) if cmd is not None else ""
    return tr(sentence) if sentence else ""


# A menu of the ribbon that is long enough to need headings: {menu id: ((heading, how many of its commands), ...)}
SECTIONS = {"vector_tools": (("Overlay", 4), ("Zones and points", 3), ("Layers", 2))}


def display_rows(plugin):
    mode = plugin.theme.mode() if hasattr(plugin.theme, "mode") else "system"
    return tuple(Row(key, tr(label), glyph, run="theme", args=(key,), checked=key == mode)
                 for key, label, glyph in (("system", "Follow Windows", "device-desktop"), ("light", "Light", "sun"),
                                           ("dark", "Dark", "moon")))


def workspace(plugin):
    ribbon = plugin.shell.ribbon if plugin.shell else None
    current = ribbon.workbench if ribbon else workbench.current()
    rows = [Row(name, tr(w.title), w.icon, run="plugin.choose_workbench", args=(name,), checked=current == name,
                tip=tr(w.tip)) for name, w in workbench.WORKBENCHES.items()]
    rows.append(Row("display", tr("Display"), "sun-moon", children=display_rows(plugin)))
    rows.append(Row("hint", tr("Hidden buttons are still found by the search box"), "info-circle",
                    reason=tr("Hidden buttons are still found by the search box")))
    return simple(*rows)


def updates(plugin):
    return Row("auto", tr("Check for updates automatically"), run="toggle", args=("auto",),
               checked=plugin.support.auto_enabled())


def help_spec(plugin):
    rows = [*commands(("learn", "report_problem", "system_health", "check_updates")), updates(plugin)]
    more = []
    if version.SPONSOR_URL:
        more.append(Row("donate", tr("Support Biruni (donate)…"), "heart", run="url", args=(version.SPONSOR_URL,)))
    more.extend(commands(("about",)))
    more.extend((Row("keys", tr("Keyboard Shortcuts"), "keyboard", native="mActionConfigureShortcuts"),))
    return MenuSpec((Section("", tuple(rows)), Section("", tuple(more))))


def selections(plugin):
    from ... import selection_sets as sets
    from ...layer_info import REMOTE

    layer = plugin.iface.activeLayer()
    valid = isinstance(layer, QgsVectorLayer) and layer.isValid()
    lid = layer.id() if valid else ""
    count = layer.selectedFeatureCount() if valid else 0
    reason = "" if valid else tr("Needs a vector layer")
    rows = []
    for op, label, enabled, hint, glyph in (
            ("save_selection", "Save the current selection…", count, "Select some features first.", "device-floppy"),
            ("select_previous", "Select previous", valid and sets.can_go(layer, -1),
             "There is no earlier selection on this layer.", "arrow-back"),
            ("select_next", "Select next", valid and sets.can_go(layer, 1),
             "There is no later selection on this layer.", "arrow-forward")):
        rows.append(Row(op, tr(label), glyph, run="selection", args=(lid, op),
                        reason="" if enabled else reason or tr(hint)))
    if not valid:
        return simple(*rows)
    total = row_count.shown(layer) if layer.providerType() not in REMOTE else None
    total = -1 if total is None else total
    status = tr("{selected} of {total} selected").format(selected=isolate(count), total=isolate(total)) \
        if total >= 0 else tr("{n} selected").format(n=isolate(count))
    header = PlateFacts("select", layer.name() + " · " + status)
    for index, item in enumerate(sets.sets(layer)):
        name = item["name"]
        n = tr("expression") if item.get("expression") else isolate(len(item.get("fids", ())))
        children = tuple(Row(f"{index}-{op}", tr(label), glyph, run="selection", args=(lid, op, name))
                         for op, label, glyph in (("replace", "Select these", "select"),
                                                  ("add", "Add to the selection", "plus"),
                                                  ("remove", "Remove from the selection", "layers/remove"),
                                                  ("intersect", "Keep only the common ones", "layers-intersect"),
                                                  ("delete", "Delete this saved selection", "trash")))
        rows.append(Row(str(index), f"{name} ({n})", "bookmarks", children=children))
    return MenuSpec((Section("", tuple(rows)),), header, True)


def basemaps():
    from ...plugin import BASEMAPS
    urls = {QgsDataSourceUri(layer.source()).param("url") for layer in QgsProject.instance().mapLayers().values()
            if layer.providerType() == "wms"}
    rows = tuple(Row(key, isolate(name) + " · " + tr("online"), "map-2", run="plugin.add_basemap", args=(key,),
                     checked=url in urls) for key, name, url, *_ in BASEMAPS)
    return MenuSpec((Section("", rows), Section("", (
        Row("offline_basemap", tr("Offline basemap (PMTiles)…"), cid="offline_basemap"),
        Row("add_xyz", tr("Other XYZ / WMTS service…"), cid="add_xyz")))))


def ribbon_spec(plugin, key):
    if key == "workspace":
        return workspace(plugin)
    if key == "theme":
        return simple(*display_rows(plugin))
    if key == "language":
        current = i18n.current_code()
        rows = tuple(Row(code, name, run="plugin.change_language", args=(code,), checked=code == current)
                     for code, name in i18n.LANGUAGES)
        return simple(*rows, Row("translate", tr("Help translate Biruni…"), "language",
                                 run="url", args=(i18n.HELP_TRANSLATE_URL,)))
    if key == "help":
        return help_spec(plugin)
    if key == "all":
        return simple()         # the menus of the engine and of plugins, added by menus/built.py
    if key == "check_updates":
        return simple(Row(key, cid=key), updates(plugin))
    if key == "saved_selections":
        return selections(plugin)
    if key == "autosave":
        from ...autosave import CHOICES, interval_label, minutes
        current = minutes()
        return simple(*(Row(str(n), interval_label(n), run="autosave", args=(n,), checked=n == current)
                        for n in CHOICES))
    if key == "map_products":
        from ...map_studio.products import PRODUCTS
        return simple(*(Row(pid, tr(label), "files", run="product", args=(pid,)) for pid, label in PRODUCTS.items()))
    if key == "my_country":
        from ...regions import COUNTRIES, detect
        cc = detect.saved() or plugin.menu_host.country_code or detect.from_locale()
        country = COUNTRIES.get(cc)
        title = tr("My country: {c}").format(c=country.ar if i18n.lang() == "ar" else country.en) \
            if country else tr("Choose my country…")
        rows = [Row("country", title, "world-pin", run="country")]
        registry = QgsApplication.processingRegistry()
        tools = plugin.menu_host.country_tools if cc == plugin.menu_host.country_code else ()
        for tid in tools:
            algorithm = registry.algorithmById(tid)
            if algorithm is not None:
                rows.append(Row(tid, algorithm.displayName(), "settings", run="algorithm", args=(tid,)))
        # tools that only serve some countries: here, not between the buttons of everybody
        return MenuSpec((Section("", tuple(rows)), Section(tr("National services"), commands(
            ("open_national", "export_national", "cadastre_lookup", "eudr_check")))))
    if key == "basemap":
        return basemaps()
    ids = CATALOG[key].menu
    if key == "cad_more":
        return MenuSpec((Section(tr("Coordinates"), commands((*ids[:2], *ids[6:8]))),
                         Section(tr("Exchange"), commands(ids[2:6])),
                         Section(tr("Downloads"), commands(ids[8:]))))
    if key in SECTIONS:
        sections, start = [], 0
        for title, count in SECTIONS[key]:
            sections.append(Section(tr(title), commands(ids[start:start + count])))
            start += count
        return MenuSpec(tuple(sections))
    return simple(*commands(ids))
