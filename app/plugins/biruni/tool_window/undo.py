"""Taking back a run that changed a layer in its edit buffer."""


def mark(layer_ids):
    """Before a run. -> token"""
    raise NotImplementedError


def can(token):
    return False


def undo(token):
    """-> how many layers were taken back"""
    raise NotImplementedError
