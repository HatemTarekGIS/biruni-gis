"""The last runs, read from the engine's own history."""


def recent(n=10):
    """-> [{"alg_id", "name", "when", "parameters", "entry"}], newest first"""
    return []


def rerun(entry):
    """Opens the tool filled in as it was run; does not start it."""
    raise NotImplementedError
