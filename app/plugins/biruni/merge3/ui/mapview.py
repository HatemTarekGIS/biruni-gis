"""Three shapes on the map canvas. Lane A."""


class Shapes:
    """``show``, ``clear``, ``teardown``."""

    def __init__(self, canvas):
        self.canvas = canvas

    def show(self, base, ours, theirs, layer_id):
        raise NotImplementedError

    def clear(self):
        raise NotImplementedError

    def teardown(self):
        raise NotImplementedError
