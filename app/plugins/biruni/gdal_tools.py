"""The GDAL tools written in Python (merge, raster calculator, polygonize, sieve, proximity, fill nodata ...).

The engine starts them as ``gdal_merge.bat`` and so on. Installers before 0.7.0 left the scripts behind those files
unwritten, so each of these tools ended with "can't open file". The files in ``resources/gdal_tools`` start GDAL's own
modules directly; their folder goes to the front of the search path of this program only when the engine lacks a script.
"""
import os

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "gdal_tools")


def tools():
    return sorted(os.path.splitext(f)[0] for f in os.listdir(HERE) if f.endswith(".bat"))


def missing(root=None):
    """The tools whose script the engine lacks. None when this is not an engine of our kind."""
    root = root or os.environ.get("OSGEO4W_ROOT", "")
    scripts = os.path.join(root, "apps", "Python312", "Scripts")
    if not root or not os.path.isfile(os.path.join(root, "apps", "Python312", "python.exe")):
        return []
    return [t for t in tools() if not os.path.isfile(os.path.join(scripts, t + ".py"))]


def install(root=None):
    if not missing(root):
        return None
    before = os.environ.get("PATH", "")
    os.environ["PATH"] = HERE + os.pathsep + before

    def undo():
        parts = os.environ.get("PATH", "").split(os.pathsep)
        if HERE in parts:
            parts.remove(HERE)
            os.environ["PATH"] = os.pathsep.join(parts)

    return undo
