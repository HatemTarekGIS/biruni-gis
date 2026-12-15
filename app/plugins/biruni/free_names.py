"""Names that are still free, so an import or an export never replaces something the user already has."""
import os


def free_path(path):
    """``path``, or the same name with _2, _3 … when a file of that name is already there."""
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{stem}_{n}{ext}"):
        n += 1
    return f"{stem}_{n}{ext}"


def free_table(gpkg, name):
    """``name``, or name_2, name_3 … when the GeoPackage already has a table of that name (SQLite ignores case).

    Raises OSError when the file exists but cannot be read: writing into it blindly could replace a layer."""
    if not os.path.exists(gpkg):
        return name
    import sqlite3
    from pathlib import Path

    try:
        con = sqlite3.connect(Path(gpkg).resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
        try:
            taken = {str(r[0]).lower() for r in con.execute("select name from sqlite_master")}
        finally:
            con.close()
    except sqlite3.Error as e:
        raise OSError(f"{gpkg}: {e}") from e
    out, n = name, 2
    while out.lower() in taken:
        out, n = f"{name}_{n}", n + 1
    return out
