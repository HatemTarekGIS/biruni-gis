"""RTKLIB-EX's rnx2rtkp.exe: find it, write its configuration, run it, read its ``.pos`` output.

The program is the unmodified prebuilt release (engine\\tools\\rtklib, scripts/engine-tools.txt); a PC that was
brought up to date by self-update (which replaces the plugin folder only) can fetch the same pinned zip once
(backup/tools.py, hash-checked) with ``locate(download=True)``. It only needs KERNEL32, USER32 and WINMM.
RTKLIB is run in a work folder whose path is plain ASCII: its C file functions use the ANSI code page, so a folder
with Arabic letters in its name would not open.
"""
import datetime as _dt
import os
import tempfile

import numpy as np

from . import gtime

EXE_NAME = "rnx2rtkp.exe"
TOOL = "rtklib"


class RtklibError(Exception):
    pass


# ---- finding the program ------------------------------------------------------------------------------------------------
def _repo_tools_dir():
    here = os.path.dirname(os.path.abspath(__file__))
    # <root>/app/plugins/biruni/gnsspp -> <root>/engine/tools (the same layout in a source tree and an installation)
    return os.path.normpath(os.path.join(here, "..", "..", "..", "..", "engine", "tools"))


def locate(download=False, progress=None):
    """Full path of rnx2rtkp.exe, hash-checked against the pin in backup/tools.py, or None when it is not here.
    ``BIRUNI_RNX2RTKP`` (a developer's own build) wins and is not hash-checked. RtklibError for a copy that does not
    match its pin. ``download=True`` fetches the pinned release zip over https when nothing is installed."""
    env = os.environ.get("BIRUNI_RNX2RTKP")
    if env and os.path.isfile(env):
        return env
    from ..backup import tools as bt

    try:
        for base in filter(None, [os.environ.get("BIRUNI_TOOLS"), _repo_tools_dir()]):
            p = os.path.join(base, TOOL, EXE_NAME)
            if os.path.isfile(p):
                return bt.verified(p, TOOL)
        found = bt.find(TOOL)
        if found:
            return found
        if download:
            return bt.download(TOOL, progress=progress)
    except bt.ToolError as e:
        raise RtklibError(str(e)) from e
    return None


def _env():
    env = dict(os.environ)
    try:
        from .. import external_tools as xt

        b = os.path.join(xt.engine_root(), "bin")
        if os.path.isdir(b):
            env["PATH"] = b + os.pathsep + env.get("PATH", "")
    except Exception:  # noqa: BLE001 - plain Python: nothing to add
        pass
    return env


# ---- work folder ---------------------------------------------------------------------------------------------------------
def ascii_workdir(prefix="biruni_gnss_", parent=None):
    """A new empty folder whose path is ASCII (RTKLIB cannot open others). ``parent`` is tried first."""
    for base in (parent, tempfile.gettempdir(), os.environ.get("PUBLIC"), os.environ.get("SystemDrive", "C:") + "\\"):
        if not base or not os.path.isdir(base) or not base.isascii():
            continue
        try:
            return tempfile.mkdtemp(prefix=prefix, dir=base)
        except OSError:
            continue
    raise RtklibError("no work folder with a plain ASCII path could be made")


# ---- configuration ---------------------------------------------------------------------------------------------------------
def write_conf(path, opts):
    """Write the options (an ordered dict of conf keys) as an rnx2rtkp ``-k`` file."""
    with open(path, "w", encoding="ascii", newline="\r\n") as f:
        f.write("# rnx2rtkp options written by Biruni GIS (gnsspp)\n\n")
        for k, v in opts.items():
            f.write("%-18s =%s\n" % (k, v))
    return path


# ---- running -----------------------------------------------------------------------------------------------------------------
class RunResult:
    def __init__(self, code, output, pos_path, args):
        self.code, self.output, self.pos_path, self.args = code, output, pos_path, args

    def tail(self, n=12):
        lines = [ln for ln in self.output.replace("\r", "\n").splitlines() if ln.strip() and "processing" not in ln]
        return "\n".join(lines[-n:])


def run(rover_obs, nav_files, out_pos, opts, base_obs=None, precise_files=(), conf_path=None, start=None, end=None,
        interval=None, rover_xyz=None, timeout=None, feedback=None, progress=None, exe=None):
    """Run rnx2rtkp. ``nav_files``: broadcast navigation (RINEX); ``precise_files``: .sp3/.clk(/.eph); ``start``/``end``:
    GPS-time datetimes to cut the session. Returns a RunResult; RtklibError when the program is missing or wrote nothing."""
    exe = exe or locate()
    if not exe:
        raise RtklibError("rnx2rtkp.exe is not installed")
    from .. import external_tools as xt

    conf = conf_path or os.path.splitext(out_pos)[0] + ".conf"
    write_conf(conf, opts)
    args = [exe, "-k", conf, "-o", out_pos]
    if start is not None:
        args += ["-ts", start.strftime("%Y/%m/%d"), start.strftime("%H:%M:%S")]
    if end is not None:
        args += ["-te", end.strftime("%Y/%m/%d"), end.strftime("%H:%M:%S")]
    if interval:
        args += ["-ti", "%g" % interval]
    if rover_xyz:
        args += ["-r", "%.4f" % rover_xyz[0], "%.4f" % rover_xyz[1], "%.4f" % rover_xyz[2]]
    args.append(rover_obs)
    if base_obs:
        args.append(base_obs)
    args += list(nav_files) + list(precise_files)
    code, output = xt.run(args, cwd=os.path.dirname(os.path.abspath(out_pos)), feedback=feedback, progress=progress,
                          timeout=timeout, env=_env())
    res = RunResult(code, output, out_pos, args)
    if code is None:
        raise RtklibError("rnx2rtkp was cancelled or timed out")
    if not os.path.isfile(out_pos) or os.path.getsize(out_pos) == 0:
        raise RtklibError("rnx2rtkp wrote no solution (exit %s): %s" % (code, res.tail()))
    return res


# ---- reading the .pos --------------------------------------------------------------------------------------------------------
Q_FIX, Q_FLOAT, Q_DGPS, Q_SINGLE, Q_PPP = 1, 2, 4, 5, 6


class PosFile:
    """Solutions of one run: numpy arrays t (GPS seconds), lat, lon, h, q, ns, sdn, sde, sdu, ratio (and age)."""

    def __init__(self):
        self.header = []
        self.t = self.lat = self.lon = self.h = self.q = self.ns = None
        self.sdn = self.sde = self.sdu = self.sdne = self.sdeu = self.sdun = self.age = self.ratio = None

    def __len__(self):
        return 0 if self.t is None else len(self.t)

    def select(self, mask):
        out = PosFile()
        out.header = self.header
        for k in ("t", "lat", "lon", "h", "q", "ns", "sdn", "sde", "sdu", "sdne", "sdeu", "sdun", "age", "ratio"):
            setattr(out, k, getattr(self, k)[mask])
        return out

    def quality_counts(self):
        u, c = np.unique(self.q, return_counts=True)
        return {int(a): int(b) for a, b in zip(u, c)}


def parse_pos(path):
    """Read an rnx2rtkp .pos file written with out-timeform=hms (the presets' default)."""
    rows = []
    pf = PosFile()
    with open(path, "r", encoding="ascii", errors="replace") as f:
        for line in f:
            if line.startswith("%") or not line.strip():
                pf.header.append(line.rstrip())
                continue
            p = line.split()
            if len(p) < 15:
                continue
            try:
                d = _dt.datetime.strptime(p[0] + " " + p[1], "%Y/%m/%d %H:%M:%S.%f")
                t = (d - gtime.GPS_EPOCH).total_seconds()
                rows.append([t] + [float(x) for x in p[2:15]])
            except ValueError:
                continue
    a = np.array(rows, dtype=float).reshape(-1, 14) if rows else np.zeros((0, 14))
    pf.t, pf.lat, pf.lon, pf.h = a[:, 0], a[:, 1], a[:, 2], a[:, 3]
    pf.q, pf.ns = a[:, 4].astype(int), a[:, 5].astype(int)
    pf.sdn, pf.sde, pf.sdu, pf.sdne, pf.sdeu, pf.sdun = (a[:, i] for i in range(6, 12))
    pf.age, pf.ratio = a[:, 12], a[:, 13]
    return pf
