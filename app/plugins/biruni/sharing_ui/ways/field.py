"""The ways of door "field" (lane C)."""

WAYS = ("fp_keep", "fp_bridge", "fp_local", "fleet_start", "gps_bridge", "qfield", "phone_beside",
        "fp_own_address", "fp_org_server", "surveyor_codes",)


def run(plugin, parent, plan, who=""):
    """Open or press the old tool of plan.way -> model.Outcome."""
    raise NotImplementedError
