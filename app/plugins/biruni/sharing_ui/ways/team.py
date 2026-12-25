"""The ways of door "team" (lane C)."""

WAYS = ("room_show", "room_drive", "room_direct", "room_files", "room_join", "copy_ticket", "copy_plain",
        "package_zip", "review_page",)


def run(plugin, parent, plan, who=""):
    """Open or press the old tool of plan.way -> model.Outcome."""
    raise NotImplementedError
