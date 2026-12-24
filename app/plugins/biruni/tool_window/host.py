"""What the check and the result know of the window. They call this and never touch the widget."""


class Host:
    alg = None
    alg_id = ""
    in_place = False

    def parameters(self):
        """-> dict; never raises; {} when the form is incomplete"""
        raise NotImplementedError

    def context(self):
        """-> QgsProcessingContext"""
        raise NotImplementedError

    def set_value(self, name, value):
        raise NotImplementedError

    def mark(self, name, severity):
        """Marks a field of the form ("" takes the mark off)."""
        raise NotImplementedError

    def side_run(self, alg_id, params, done):
        """A helper tool run in the background; ``done(ok, results)``."""
        raise NotImplementedError

    def for_next_run(self, fn):
        """``fn(context)``, applied once, when the next run is about to start."""
        raise NotImplementedError

    def recheck(self):
        raise NotImplementedError

    def window(self):
        """-> QWidget"""
        raise NotImplementedError
