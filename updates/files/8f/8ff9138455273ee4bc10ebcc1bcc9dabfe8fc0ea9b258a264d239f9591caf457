"""Where the command-line tools shipped beside the engine live, and how they are run.

The release puts each in engine/tools/<name>/ (scripts/add_tools.py, from scripts/engine-tools.txt): the
free and open WhiteboxTools core, LibreDWG and RTKLIB's rnx2rtkp. BIRUNI_TOOLS (a folder holding <name>/ folders) overrides it,
for a developer's copy.
"""
import os
import re
import subprocess

TOOLS = {"whitebox": "whitebox_tools.exe", "libredwg": "dwg2dxf.exe", "rtklib": "rnx2rtkp.exe"}


def engine_root():
    from qgis.core import QgsApplication

    return os.path.normpath(os.path.join(QgsApplication.prefixPath(), "..", ".."))


def tool_dir(name):
    """The folder of a shipped tool, or None when it is not there."""
    exe = TOOLS.get(name, name)
    for base in filter(None, [os.environ.get("BIRUNI_TOOLS"), os.path.join(engine_root(), "tools")]):
        d = os.path.join(base, name)
        if os.path.isfile(os.path.join(d, exe)):
            return d
    return None


_RUNNABLE = (".exe", ".com", ".cmd", ".bat")


def _with_ext(base):
    """The names a program may have on disk: the name as given if it has an extension, else with each."""
    return [base] if os.path.splitext(base)[1].lower() in _RUNNABLE else [base + e for e in _RUNNABLE]


def safe_which(name):
    """Where a program is installed, never in the folder Biruni happens to be running in.

    shutil.which looks in the current folder first on Windows, so a planted ODAFileConverter.exe or pdal.exe
    next to a project would run when a command needs it. Here: the program folders first (Program Files,
    <name>\\<name>.exe or one level down), then PATH entries that are absolute folders - never ".", an empty
    entry, a relative one or the current folder. Returns the full path or None."""
    if not name or os.path.basename(name) != name:       # a name, not a path
        return None
    names = _with_ext(name)
    cwd = os.path.normcase(os.path.abspath(os.getcwd()))
    tried = []
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if not root or not os.path.isabs(root):
            continue
        stem = os.path.splitext(name)[0]
        for folder in (os.path.join(root, stem), os.path.join(root, stem, "bin")):
            tried.append(folder)
        try:
            tried += [os.path.join(root, d) for d in sorted(os.listdir(root))]
        except OSError:
            pass
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        entry = entry.strip().strip('"')
        if entry and os.path.isabs(entry) and os.path.splitdrive(entry)[0]:
            tried.append(entry)
    for folder in tried:
        if os.path.normcase(os.path.abspath(folder)) == cwd:
            continue        # the current folder is not a place programs are installed
        for n in names:
            p = os.path.join(folder, n)
            if os.path.isfile(p):
                return os.path.abspath(p)
    return None


def exe(name, program=None):
    """The full path of a program of a shipped tool (its main one by default), or None."""
    d = tool_dir(name)
    if d is None:
        return None
    p = os.path.join(d, program or TOOLS.get(name, name))
    if os.path.isfile(p):
        return p
    return safe_which(program or TOOLS.get(name, name))


class ToolError(Exception):
    pass


_PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")


class RunOutput(str):
    """The text a tool printed. ``timed_out`` is True when the process was stopped because ``timeout`` ran out
    (as opposed to the user cancelling); the code returned with it is None in both cases."""

    timed_out = False


def run(args, cwd=None, feedback=None, progress=None, timeout=None, env=None):
    """Run a command line; returns (code, output). Lines with a percentage move ``progress(p)``; cancelling the
    feedback (or passing ``timeout`` seconds) stops the process (code None). When it was the timeout,
    ``output.timed_out`` is True."""
    import time

    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                            creationflags=flags, bufsize=1, text=True, encoding="utf-8", errors="replace")
    out = []
    start = time.time()
    import threading

    def reader():
        for line in proc.stdout:
            out.append(line)
            if progress is not None:
                m = _PERCENT.search(line)
                if m:
                    try:
                        progress(min(100.0, float(m.group(1))))
                    except Exception:  # noqa: BLE001 - a progress callback never stops the tool
                        pass

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    while proc.poll() is None:
        th.join(0.2)
        cancelled = feedback is not None and feedback.isCanceled()
        timed_out = bool(timeout) and time.time() - start > timeout
        if cancelled or timed_out:
            proc.kill()
            proc.wait()
            th.join(1)
            proc.stdout.close()
            text = RunOutput("".join(out))
            text.timed_out = timed_out and not cancelled
            return None, text
    th.join(2)
    proc.stdout.close()
    return proc.returncode, RunOutput("".join(out))


# folders the tools of this program make in the temporary folder; a crash or a forced close leaves them behind.
# Always whole names of a tool, never a shared "biruni_": a wide prefix would also take the folders of something else
STALE_TEMP_PREFIXES = ("biruni_dwg_", "biruni_dxf_", "biruni_pdal_", "biruni_ground_", "biruni_align_", "biruni_pkg_",
                        "biruni_wbt_", "biruni_arcpy_", "biruni_clip_", "biruni_cut_", "biruni_dem_drv_",
                        "biruni_dem_task_", "biruni_drive_", "biruni_gb_", "biruni_gnss_", "biruni_mapservice_",
                        "biruni_ocr_", "biruni_osm_", "biruni_pack_", "biruni_photos_", "biruni_portal_",
                        "biruni_pubmap_", "biruni_s2_", "biruni_scan_", "biruni_site_", "biruni_charter_")
STALE_TEMP_DAYS = 1


def sweep_stale_temp(max_age_days=STALE_TEMP_DAYS, base=None, prefixes=STALE_TEMP_PREFIXES, marker_dir=None):
    """Delete the leftover work folders of the tools above that are older than ``max_age_days``. Only folders of
    the temporary folder whose names start with one of the known prefixes are touched. Nothing is deleted while
    another run of Biruni is alive: a folder's date does not move while a long job fills it, so an old date does not
    prove that nobody uses it. Returns how many went."""
    import shutil
    import tempfile
    import time

    from . import instances

    if instances.others_alive(marker_dir):
        return 0
    base = base or tempfile.gettempdir()
    limit = time.time() - max_age_days * 86400
    removed = 0
    try:
        names = os.listdir(base)
    except OSError:
        return 0
    for name in names:
        if not name.startswith(tuple(prefixes)):
            continue
        path = os.path.join(base, name)
        try:
            if os.path.islink(path) or not os.path.isdir(path) or os.path.getmtime(path) > limit:
                continue
            shutil.rmtree(path, ignore_errors=True)
            removed += not os.path.exists(path)
        except OSError:
            continue
    return removed


def sweep_stale_temp_later():
    """The same sweep on a background thread (a drone-cloud work folder holds gigabytes): called once at start-up."""
    import threading

    threading.Thread(target=sweep_stale_temp, name="biruni-temp-sweep", daemon=True).start()
