"""Tools that stay in the engine's plain window, with the reason.

Not listed here because they are told apart by what they are: models, scripts and project models, in-place edits, the
batch window, and tools that bring a window of their own which is not the engine's (createCustomParametersWidget)."""

REASONS = {}                                    # {"provider:tool": why}
PROVIDERS = ("model", "script", "project")      # whole providers: what the user wrote keeps the engine's window


def reason(alg_id):
    """-> why this tool stays in the engine's window, "" when it gets Biruni's."""
    if alg_id in REASONS:
        return REASONS[alg_id]
    return "the user's own model or script" if alg_id.split(":")[0] in PROVIDERS else ""
