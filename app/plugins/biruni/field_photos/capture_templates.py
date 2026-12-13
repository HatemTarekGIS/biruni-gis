"""Built-in capture templates: property surveys and five sector templates."""
from ..i18n import tr
from .capture import clean_schema


def _job_questions():
    return [
        {"name": "job_no", "label": tr("Job number"), "type": "text", "req": True, "title": True},
        {"name": "client", "label": tr("Client / owner"), "type": "text", "req": True},
        {"name": "deed_no", "label": tr("Deed number"), "type": "text"},
        {"name": "district", "label": tr("District"), "type": "text"},
    ]


def building_template():
    """Multi-floor building survey template."""
    return clean_schema({
        "biruni_capture": 1,
        "id": "building",
        "rev": 1,
        "title": tr("Building survey"),
        "job": _job_questions(),
        "nodes": [
            {
                "id": "facades",
                "label": tr("Facades"),
                "req": True,
                "nodes": [
                    {"id": "front", "label": tr("Front facade"), "photos": [1, 3], "req": True},
                    {"id": "right", "label": tr("Right facade"), "photos": [1, 3], "req": True},
                    {"id": "left", "label": tr("Left facade"), "photos": [1, 3], "req": True},
                    {"id": "back", "label": tr("Back facade"), "photos": [1, 3], "req": True},
                ],
            },
            {"id": "entrance", "label": tr("Entrance"), "photos": [1, 4], "req": True},
            {"id": "stairs", "label": tr("Stairs"), "photos": [1, 4], "req": True},
            {"id": "roof", "label": tr("Roof"), "photos": [1, 6], "req": False},
            {
                "id": "floors",
                "label": tr("Floor"),
                "req": True,
                "repeat": {"min": 1, "max": 60},
                "q": [
                    {"name": "floor_name", "label": tr("Floor number / name"), "type": "text", "title": True},
                ],
                "nodes": [
                    {
                        "id": "apts",
                        "label": tr("Apartment"),
                        "req": True,
                        "repeat": {"min": 0, "max": 40},
                        "q": [
                            {"name": "apt_no", "label": tr("Apartment number"), "type": "text",
                             "req": True, "title": True},
                            {"name": "use", "label": tr("Use"), "type": "choice", "req": True,
                             "choices": [tr("Residential"), tr("Commercial"), tr("Office")]},
                            {"name": "condition", "label": tr("Condition"), "type": "choice", "req": True,
                             "choices": [tr("Good"), tr("Fair"), tr("Poor")]},
                            {"name": "rooms_count", "label": tr("Rooms count"), "type": "integer",
                             "min": 1, "max": 30},
                        ],
                        "nodes": [
                            {
                                "id": "rooms",
                                "label": tr("Room"),
                                "req": True,
                                "repeat": {"min": 1, "max": 30},
                                "photos": [2, 10],
                                "q": [
                                    {"name": "room_type", "label": tr("Room type"), "type": "choice",
                                     "req": True, "title": True,
                                     "choices": [tr("Bedroom"), tr("Living room"), tr("Kitchen"),
                                                 tr("Bathroom"), tr("Reception"), tr("Balcony"), tr("Other")]},
                                ],
                            },
                        ],
                    },
                ],
            },
            {
                "id": "services",
                "label": tr("Services"),
                "req": False,
                "nodes": [
                    {"id": "elec_meter", "label": tr("Electricity meter"), "photos": [1, 3], "req": False},
                    {"id": "water_meter", "label": tr("Water meter"), "photos": [1, 3], "req": False},
                ],
            },
        ],
    })


def villa_template():
    """Residential villa survey template."""
    return clean_schema({
        "biruni_capture": 1,
        "id": "villa",
        "rev": 1,
        "title": tr("Villa survey"),
        "job": _job_questions(),
        "nodes": [
            {
                "id": "exterior",
                "label": tr("Exterior & yard"),
                "req": True,
                "nodes": [
                    {"id": "street_view", "label": tr("Street view & gate"), "photos": [1, 4], "req": True},
                    {"id": "yard", "label": tr("Courtyard / garden"), "photos": [1, 4], "req": True},
                    {"id": "parking", "label": tr("Parking / garage"), "photos": [1, 3], "req": False},
                    {"id": "annex", "label": tr("External annex"), "photos": [1, 4], "req": False},
                ],
            },
            {
                "id": "v_floors",
                "label": tr("Floor"),
                "req": True,
                "repeat": {"min": 1, "max": 6},
                "q": [
                    {"name": "level_name", "label": tr("Floor"), "type": "choice", "req": True, "title": True,
                     "choices": [tr("Basement"), tr("Ground floor"), tr("First floor"),
                                 tr("Upper annex"), tr("Roof")]},
                ],
                "nodes": [
                    {
                        "id": "v_rooms",
                        "label": tr("Room"),
                        "req": True,
                        "repeat": {"min": 1, "max": 25},
                        "photos": [2, 8],
                        "q": [
                            {"name": "room_type", "label": tr("Room type"), "type": "choice",
                             "req": True, "title": True,
                             "choices": [tr("Reception"), tr("Living room"), tr("Bedroom"),
                                         tr("Kitchen"), tr("Bathroom"), tr("Balcony"), tr("Other")]},
                            {"name": "condition", "label": tr("Condition"), "type": "choice",
                             "choices": [tr("Good"), tr("Fair"), tr("Poor")]},
                        ],
                    },
                ],
            },
            {
                "id": "v_services",
                "label": tr("Services"),
                "req": False,
                "nodes": [
                    {"id": "v_elec", "label": tr("Electricity meter"), "photos": [1, 2], "req": False},
                    {"id": "v_water", "label": tr("Water meter"), "photos": [1, 2], "req": False},
                ],
            },
        ],
    })


def vacant_land_template():
    """Vacant land / plot survey template."""
    return clean_schema({
        "biruni_capture": 1,
        "id": "vacant_land",
        "rev": 1,
        "title": tr("Vacant land survey"),
        "job": _job_questions() + [
            {"name": "plot_no", "label": tr("Plot number"), "type": "text", "req": True},
            {"name": "plan_no", "label": tr("Plan number"), "type": "text"},
        ],
        "nodes": [
            {
                "id": "corners",
                "label": tr("Corner"),
                "req": True,
                "repeat": {"min": 3, "max": 30},
                "photos": [1, 3],
                # corners are surveyed points: average the fixes while the phone is still, without making anyone wait
                "gps": {"avg": "auto"},
                "q": [
                    {"name": "corner_id", "label": tr("Corner number"), "type": "text",
                     "req": True, "title": True},
                    {"name": "marker_type", "label": tr("Boundary marker"), "type": "choice", "req": True,
                     "choices": [tr("Iron peg"), tr("Concrete monument"), tr("Wall corner"),
                                 tr("Paint mark"), tr("Unmarked")]},
                ],
            },
            {
                "id": "boundaries",
                "label": tr("Boundaries"),
                "req": True,
                "nodes": [
                    {"id": "north_bound", "label": tr("North boundary"), "photos": [1, 3], "req": True},
                    {"id": "east_bound", "label": tr("East boundary"), "photos": [1, 3], "req": True},
                    {"id": "south_bound", "label": tr("South boundary"), "photos": [1, 3], "req": True},
                    {"id": "west_bound", "label": tr("West boundary"), "photos": [1, 3], "req": True},
                ],
            },
            {
                "id": "access_road",
                "label": tr("Access road"),
                "req": True,
                "photos": [1, 4],
                "q": [
                    {"name": "road_type", "label": tr("Road surface"), "type": "choice", "req": True,
                     "choices": [tr("Paved"), tr("Unpaved"), tr("No road")]},
                    {"name": "road_width", "label": tr("Road width (m)"), "type": "number", "min": 0, "max": 200},
                ],
            },
            {
                "id": "encroachments",
                "label": tr("Encroachments"),
                "req": False,
                "photos": [0, 10],
                "q": [
                    {"name": "has_encroachment", "label": tr("Encroachment present?"), "type": "yesno"},
                    {"name": "encroachment_desc", "label": tr("Encroachment details"), "type": "text"},
                ],
            },
        ],
    })


def shop_template():
    """Commercial shop / unit survey template."""
    return clean_schema({
        "biruni_capture": 1,
        "id": "shop",
        "rev": 1,
        "title": tr("Shop survey"),
        "job": _job_questions(),
        "nodes": [
            {
                "id": "signboard",
                "label": tr("Facade & signboard"),
                "req": True,
                "photos": [1, 4],
                "q": [
                    {"name": "shop_name", "label": tr("Commercial name"), "type": "text",
                     "req": True, "title": True},
                    {"name": "activity", "label": tr("Activity"), "type": "text", "req": True},
                    {"name": "frontage_m", "label": tr("Frontage width (m)"), "type": "number",
                     "min": 0.5, "max": 200},
                ],
            },
            {
                "id": "hall",
                "label": tr("Main hall"),
                "req": True,
                "photos": [2, 8],
                "q": [
                    {"name": "area_m2", "label": tr("Approximate area (m²)"), "type": "number",
                     "min": 1, "max": 50000},
                    {"name": "condition", "label": tr("Condition"), "type": "choice", "req": True,
                     "choices": [tr("Good"), tr("Fair"), tr("Poor")]},
                ],
            },
            {"id": "mezzanine", "label": tr("Mezzanine"), "req": False, "photos": [1, 4]},
            {"id": "storage", "label": tr("Storage / back room"), "req": False, "photos": [1, 4]},
            {
                "id": "safety",
                "label": tr("Safety & services"),
                "req": True,
                "photos": [1, 4],
                "q": [
                    {"name": "fire_ext", "label": tr("Fire extinguisher present?"), "type": "yesno", "req": True},
                    {"name": "license_shown", "label": tr("License displayed?"), "type": "yesno"},
                ],
            },
        ],
    })


def _sector_job_questions(job_label=None):
    return [
        {"name": "job_no", "label": job_label or tr("Job number"), "type": "text", "req": True, "title": True},
        {"name": "client", "label": tr("Client"), "type": "text", "req": True},
        {"name": "district", "label": tr("District"), "type": "text"},
        {"name": "ref_no", "label": tr("Reference no."), "type": "text"},
    ]


def outlet_census_template():
    """Retail outlet census along a route or district."""
    return clean_schema({
        "biruni_capture": 1,
        "id": "outlet_census",
        "rev": 1,
        "title": tr("Outlet census"),
        "job": _sector_job_questions(),
        "nodes": [
            {
                "id": "outlets",
                "label": tr("Outlet"),
                "req": True,
                "repeat": {"min": 1, "max": 200},
                "q": [
                    {"name": "outlet_name", "label": tr("Outlet name"), "type": "text", "req": True, "title": True},
                    {"name": "outlet_type", "label": tr("Outlet type"), "type": "choice", "req": True,
                     "choices": [tr("Grocery"), tr("Supermarket"), tr("Kiosk"), tr("Pharmacy"), tr("Other")]},
                    {"name": "outlet_open", "label": tr("Open at the time of the visit?"), "type": "yesno", "req": True},
                    {"name": "shelf_m", "label": tr("Shelf length (m)"), "type": "number", "min": 0, "max": 200},
                    {"name": "cold_drinks", "label": tr("Sells cold drinks?"), "type": "yesno"},
                ],
                "nodes": [
                    {"id": "storefront", "label": tr("Storefront and sign"), "photos": [1, 3], "req": True},
                    {"id": "outlet_inside", "label": tr("Inside the outlet"), "photos": [0, 4], "req": False},
                ],
            },
        ],
    })


def asset_audit_template():
    """Field asset and cooler audit along a route or district."""
    return clean_schema({
        "biruni_capture": 1,
        "id": "asset_audit",
        "rev": 1,
        "title": tr("Asset audit"),
        "job": _sector_job_questions(tr("Audit number")),
        "nodes": [
            {
                "id": "assets",
                "label": tr("Asset"),
                "req": True,
                "repeat": {"min": 1, "max": 200},
                "photos": [1, 3],
                "q": [
                    {"name": "asset_tag", "label": tr("Asset tag"), "type": "barcode", "req": True, "title": True},
                    {"name": "site_name", "label": tr("Site or outlet name"), "type": "text", "req": True},
                    {"name": "condition", "label": tr("Condition"), "type": "choice", "req": True,
                     "choices": [tr("Good"), tr("Needs service"), tr("Out of order")]},
                    {"name": "powered", "label": tr("Powered on?"), "type": "yesno", "req": True},
                    {"name": "temp_c", "label": tr("Temperature (°C)"), "type": "number", "min": -30, "max": 30},
                    {"name": "own_share", "label": tr("Our products (%)"), "type": "integer", "min": 0, "max": 100},
                    {"name": "action", "label": tr("Required action"), "type": "choice",
                     "choices": [tr("None"), tr("Maintenance"), tr("Replace asset"), tr("Withdraw asset")]},
                ],
                "nodes": [
                    {"id": "tag_photo", "label": tr("Asset tag label"), "photos": [1, 1], "req": True},
                    {"id": "outlet_front", "label": tr("Site front"), "photos": [0, 2], "req": False},
                ],
            },
        ],
    })


def visit_proof_template():
    """Proof of visit and shelf photos along a route."""
    return clean_schema({
        "biruni_capture": 1,
        "id": "visit_proof",
        "rev": 1,
        "title": tr("Proof of visit"),
        "job": _sector_job_questions(tr("Route number")),
        "nodes": [
            {
                "id": "visits",
                "label": tr("Visit"),
                "req": True,
                "repeat": {"min": 1, "max": 200},
                "q": [
                    {"name": "outlet_name", "label": tr("Outlet name"), "type": "text", "req": True, "title": True},
                    {"name": "outcome", "label": tr("Visit outcome"), "type": "choice", "req": True,
                     "choices": [tr("Order taken"), tr("No need now"), tr("Outlet closed")]},
                    {"name": "comment", "label": tr("Comments"), "type": "text"},
                ],
                "nodes": [
                    {"id": "arrival", "label": tr("Storefront on arrival"), "photos": [1, 1], "req": True},
                    {
                        "id": "shelves",
                        "label": tr("Shelf section"),
                        "req": True,
                        "repeat": {"min": 1, "max": 8},
                        "photos": [1, 3],
                        "q": [
                            {"name": "category", "label": tr("Category"), "type": "choice", "req": True, "title": True,
                             "choices": [tr("Beverages"), tr("Snacks"), tr("Dairy"), tr("Other")]},
                            {"name": "facings", "label": tr("Facings"), "type": "integer", "min": 0, "max": 100},
                            {"name": "out_of_stock", "label": tr("Any out-of-stock item?"), "type": "yesno"},
                        ],
                    },
                    {
                        "id": "display",
                        "label": tr("Promo display"),
                        "req": False,
                        "photos": [0, 2],
                        "q": [
                            {"name": "display_ok", "label": tr("Display matches the plan?"), "type": "yesno"},
                        ],
                    },
                ],
            },
        ],
    })


def work_order_template():
    """Maintenance work order template."""
    return clean_schema({
        "biruni_capture": 1,
        "id": "work_order",
        "rev": 1,
        "title": tr("Maintenance work order"),
        "job": _sector_job_questions(tr("Work order number")),
        "nodes": [
            {"id": "before", "label": tr("Before the work"), "photos": [1, 3], "req": True},
            {
                "id": "fault",
                "label": tr("Fault"),
                "req": True,
                "q": [
                    {"name": "fault_type", "label": tr("Fault type"), "type": "choice", "req": True,
                     "choices": [tr("Electrical"), tr("Cooling"), tr("Mechanical"), tr("Other")]},
                    {"name": "severity", "label": tr("Priority"), "type": "choice", "req": True,
                     "choices": [tr("Normal"), tr("Medium"), tr("Urgent")]},
                    {"name": "cause", "label": tr("Likely cause"), "type": "text"},
                ],
            },
            {
                "id": "parts",
                "label": tr("Replaced part"),
                "req": False,
                "repeat": {"min": 0, "max": 10},
                "photos": [1, 2],
                "q": [
                    {"name": "part_name", "label": tr("Part name"), "type": "text", "req": True, "title": True},
                    {"name": "qty", "label": tr("Quantity"), "type": "integer", "min": 1, "max": 50},
                ],
            },
            {"id": "after", "label": tr("After the work"), "photos": [1, 3], "req": True},
            {
                "id": "signoff",
                "label": tr("Customer sign-off"),
                "req": True,
                "photos": [0, 1],
                "q": [
                    {"name": "tested_ok", "label": tr("Tested and working?"), "type": "yesno", "req": True},
                    {"name": "hours", "label": tr("Hours worked"), "type": "number", "min": 0, "max": 24},
                ],
            },
        ],
    })


def utility_inspect_template():
    """Utility asset inspection template."""
    return clean_schema({
        "biruni_capture": 1,
        "id": "utility_inspect",
        "rev": 1,
        "title": tr("Utility asset inspection"),
        "job": _sector_job_questions(tr("Inspection number")),
        "nodes": [
            {"id": "site", "label": tr("Inspection site"), "photos": [1, 2], "req": True},
            {
                "id": "assets",
                "label": tr("Asset"),
                "req": True,
                "repeat": {"min": 1, "max": 200},
                "photos": [1, 3],
                "q": [
                    {"name": "asset_code", "label": tr("Asset code"), "type": "barcode", "req": True, "title": True},
                    {"name": "asset_type", "label": tr("Asset type"), "type": "choice", "req": True,
                     "choices": [tr("Valve"), tr("Meter"), tr("Pump"), tr("Light pole"), tr("Manhole")]},
                    {"name": "condition", "label": tr("Condition"), "type": "choice", "req": True,
                     "choices": [tr("Sound"), tr("Needs maintenance"), tr("Worn out")]},
                    {"name": "leak", "label": tr("Any leak?"), "type": "yesno"},
                ],
                "nodes": [
                    {"id": "nameplate", "label": tr("Nameplate"), "photos": [0, 1], "req": False},
                ],
            },
            {
                "id": "hazards",
                "label": tr("Hazards"),
                "req": False,
                "photos": [0, 3],
                "q": [
                    {"name": "hazard", "label": tr("Hazard type"), "type": "multi",
                     "choices": [tr("Open pit"), tr("Exposed cables"), tr("Leak"), tr("None")]},
                ],
            },
        ],
    })


def builtin_templates():
    """Return all nine built-in templates in order."""
    return [
        building_template(),
        villa_template(),
        vacant_land_template(),
        shop_template(),
        outlet_census_template(),
        asset_audit_template(),
        visit_proof_template(),
        work_order_template(),
        utility_inspect_template(),
    ]


def is_builtin_template(schema):
    """True only for an unchanged shipped template, not an office override reusing its ID."""
    return any(schema == template for template in builtin_templates())


def template_by_id(template_id):
    for t in builtin_templates():
        if t["id"] == template_id:
            return t
    return None
