"""What a project remembers: decisions about operations, the ones in use when it was saved, and their history."""


def history(project):
    """-> [{"when", "who", "from", "to", "metres", "what"}], newest first"""
    raise NotImplementedError


def install(plugin):
    """Watches projects as they open and are saved. -> undo"""
    return None
