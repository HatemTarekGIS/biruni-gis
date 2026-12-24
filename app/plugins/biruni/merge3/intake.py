"""The only code that opens a returned file (plan section 6): read-only, with the ticket's driver,
within limits. Raises merge3.Refused, which never falls back. Lane B."""


LIMITS = {
    "bytes": 2 * 1024 ** 3, "rows_factor": 10, "rows_extra": 100_000, "columns": 1000, "text": 1024 ** 2,
    "vertices": 2_000_000, "shape_bytes": 64 * 1024 ** 2, "sidecar": 16 * 1024 ** 2,
}


class Copy:
    """A returned copy, open read-only."""

    def fields(self, table):
        """-> [model.Field]"""
        raise NotImplementedError

    def crs(self, table):
        """-> WKT, "" for none."""
        raise NotImplementedError

    def rows(self, table):
        """-> iterator of (copy_fid, uid or None, model.State)"""
        raise NotImplementedError

    def close(self):
        raise NotImplementedError


def open_copy(path, driver, tables, limits=LIMITS):
    """-> Copy; raises merge3.Refused."""
    raise NotImplementedError
