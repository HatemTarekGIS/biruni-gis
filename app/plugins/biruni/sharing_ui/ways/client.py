"""The ways of door "client" (lane C)."""

WAYS = ("pub_drive", "pub_file", "web_file", "live_view", "dash_publish", "dash_live", "dash_make",
        "sales_page", "delivery_list",)


def run(plugin, parent, plan, who=""):
    """Open or press the old tool of plan.way -> model.Outcome."""
    raise NotImplementedError
