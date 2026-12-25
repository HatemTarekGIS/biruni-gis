"""Files named by a column of a returned copy (plan 3.8): a photo taken in the field comes with the value that
points to it. New files only: nothing is ever replaced. The value is never used as a path before it is proven to
stay inside the package and inside the project folder."""
import filecmp
import os
import shutil

ALLOWED = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".gif", ".bmp", ".webp", ".heic", ".pdf", ".mp3", ".wav",
           ".m4a", ".aac", ".ogg", ".mp4", ".mov", ".3gp", ".webm"}
LIMIT_EACH = 200 * 1024 ** 2


def relative(value):
    """The clean relative path a value names, or None."""
    from ..safe_files import _clean_parts

    if not isinstance(value, str) or not value or len(value) > 500 or any(c in value for c in '<>:"|?*\x00'):
        return None
    parts = _clean_parts(value)
    if parts is None or os.path.splitext(parts[-1])[1].lower() not in ALLOWED:
        return None
    return os.path.join(*parts)


def bring(values_taken, package, project_folder):
    """Copy the files that ``values_taken`` (values that are being written from the copy) name. -> (copied,
    [(value, why it was not copied)])."""
    from ..safe_files import MAX_TOTAL

    copied, left, total = 0, [], 0
    package, project_folder = os.path.realpath(package), os.path.realpath(project_folder)
    for value in sorted({v for v in values_taken if isinstance(v, str)}):
        rel = relative(value)
        if rel is None:
            continue
        src = os.path.realpath(os.path.join(package, rel))
        dst = os.path.realpath(os.path.join(project_folder, rel))
        if os.path.commonpath([package, src]) != package or os.path.commonpath([project_folder, dst]) != \
                project_folder or not os.path.isfile(src):
            continue
        size = os.path.getsize(src)
        if size > LIMIT_EACH or total + size > MAX_TOTAL:
            left.append((value, "too large"))
            continue
        if os.path.exists(dst):
            if not (os.path.isfile(dst) and filecmp.cmp(src, dst, shallow=False)):
                left.append((value, "another file has this name"))
            continue
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(src, "rb") as a, open(dst, "xb") as b:
                shutil.copyfileobj(a, b)
        except OSError:
            left.append((value, "could not be copied"))
            continue
        copied, total = copied + 1, total + size
    return copied, left
