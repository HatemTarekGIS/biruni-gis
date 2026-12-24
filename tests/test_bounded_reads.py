r"""Files somebody else made: zip members are read within a limit, and a DOCTYPE is refused wherever it stands
before the root element (review G1-13, L12-18).

Run:  engine\bin\python-qgis.bat tests\test_bounded_reads.py
"""
import os
import sys
import tempfile
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from biruni import dead_places, safe_files  # noqa: E402
from biruni.migrate import modelbuilder as mb  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def refused(data):
    try:
        safe_files.safe_xml_bytes(data)
    except safe_files.UnsafeFile:
        return True
    return False


late = b"<!--" + b"x" * (80 * 1024) + b"-->"
bomb = b'<!DOCTYPE r [<!ENTITY a "aaaaaaaaaa">]><r>&a;</r>'
check(refused(late + bomb), "a DOCTYPE after 80 KB of comment is refused")
check(refused((late + bomb).decode().encode("utf-16")), "also in UTF-16")
check(not refused(late + b"<r><![CDATA[<!DOCTYPE x>]]></r>"), "the same words inside the document are only text")
check(safe_files.safe_xml_bytes(b"<?xml version='1.0'?><!-- c --><r a='1'/>").get("a") == "1", "plain XML still reads")

work = tempfile.mkdtemp()
mb.MEMBER_LIMIT, dead_places.PROJECT_LIMIT = 2 * 1024 * 1024, 2 * 1024 * 1024       # small, so the test is quick
big = b" " * (3 * 1024 * 1024)


def toolbox(name, members):
    path = os.path.join(work, name)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for member, data in members.items():
            z.writestr(member, data)
    return path


good = toolbox("good.atbx", {"toolbox.content": b'{"displayname": "Box", "toolsets": {"<root>": {"tools": ["a"]}}}',
                             "a.tool/tool.content": b'{"type": "ScriptTool"}',
                             "a.tool/tool.script.execute.py": b"print(1)"})
check(mb.read_toolbox(good).tools[0].script == "print(1)", "an ordinary toolbox reads")
for member in ("toolbox.content", "a.tool/tool.content", "a.tool/tool.model", "a.tool/tool.script.execute.py"):
    members = {"toolbox.content": b'{"toolsets": {"<root>": {"tools": ["a"]}}}', "a.tool/tool.content": b"{}",
               member: (b"{" if member.endswith("model") else b"") + big}
    try:
        mb.read_toolbox(toolbox("big.atbx", members))
        said = False
    except mb.ToolboxError:
        said = True
    check(said, f"an oversized {member} refuses the toolbox")

project = toolbox("p.qgz", {"p.qgs": b"<qgis><datasource>//host/x.shp</datasource></qgis>"})
check("//host/x.shp" in dead_places.project_text(project), "an ordinary project's sources are read")
huge = toolbox("h.qgz", {"h.qgs": b"<datasource>//host/x.shp</datasource>" + big})
check(dead_places.project_text(huge) == "", "an oversized project is not inflated")

print("ALL PASS" if not failures else f"{len(failures)} FAILED")
sys.exit(1 if failures else 0)
