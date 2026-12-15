r"""Build the site of the published maps' viewer (https://map.biruni-gis.com/, branch `map`).

usage: engine\bin\python-qgis.bat scripts\build_map_page.py <out folder>
Other files in the folder (the test page t/) are left as they are.
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
if len(sys.argv) != 2:
    sys.exit(__doc__)
from biruni.pubmap import page  # noqa: E402

print("\n".join(page.write_site(sys.argv[1])))
