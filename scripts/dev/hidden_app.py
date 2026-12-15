"""Start the full application for a test without any window reaching the user's screen.

QT_QPA_PLATFORM=offscreen is not enough for qgis-bin.exe: on Windows the application sets that variable again for
itself while it starts (dark title bars), so a "hidden" run still opens a real window.  Here the process is started on
a separate Windows desktop that is never shown.  Its windows, message boxes and child processes all stay there.

The whole process tree is in a job object, so close() or the end of this Python process ends all of it, even after a
crash or a killed test.

    with HiddenApp([exe, "--nologo"], env=env) as app:
        app.wait(60)
        print(app.poll(), app.windows())
"""
import ctypes
import os
import subprocess
from ctypes import wintypes as w

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
u32 = ctypes.WinDLL("user32", use_last_error=True)

STILL_ACTIVE = 259
_GENERIC_ALL = 0x10000000
_SUSPENDED, _UNICODE_ENV, _NO_WINDOW = 0x4, 0x400, 0x08000000
_USESTDHANDLES = 0x100
_KILL_ON_CLOSE = 0x2000


class _Startup(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("r1", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR), ("x", w.DWORD),
                ("y", w.DWORD), ("xs", w.DWORD), ("ys", w.DWORD), ("xc", w.DWORD), ("yc", w.DWORD), ("fill", w.DWORD),
                ("flags", w.DWORD), ("show", w.WORD), ("cb2", w.WORD), ("r2", ctypes.c_void_p), ("inp", w.HANDLE),
                ("out", w.HANDLE), ("err", w.HANDLE)]


class _Info(ctypes.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


class _Limits(ctypes.Structure):
    _fields_ = [("t1", ctypes.c_int64), ("t2", ctypes.c_int64), ("flags", w.DWORD), ("mn", ctypes.c_size_t),
                ("mx", ctypes.c_size_t), ("active", w.DWORD), ("affinity", ctypes.c_size_t), ("prio", w.DWORD),
                ("sched", w.DWORD), ("io", ctypes.c_uint64 * 6), ("m1", ctypes.c_size_t), ("m2", ctypes.c_size_t),
                ("m3", ctypes.c_size_t), ("m4", ctypes.c_size_t)]


_EnumProc = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

u32.CreateDesktopW.restype = w.HANDLE
u32.CreateDesktopW.argtypes = [w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.c_void_p]
u32.CloseDesktop.argtypes = [w.HANDLE]
u32.EnumDesktopWindows.argtypes = [w.HANDLE, _EnumProc, w.LPARAM]
u32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
u32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
u32.IsWindowVisible.argtypes = [w.HWND]
k32.CreateJobObjectW.restype = w.HANDLE
k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
k32.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
k32.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
k32.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
k32.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
k32.ResumeThread.argtypes = [w.HANDLE]
k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
k32.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
k32.CloseHandle.argtypes = [w.HANDLE]
k32.CreateProcessW.argtypes = [w.LPCWSTR, w.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, w.BOOL, w.DWORD,
                               ctypes.c_void_p, w.LPCWSTR, ctypes.POINTER(_Startup), ctypes.POINTER(_Info)]


def _fail(what):
    raise ctypes.WinError(ctypes.get_last_error(), what)


def _titles(desktop, pids=None):
    """[(pid, title)] of the visible windows on a desktop (None: the user's own)."""
    found = []

    def each(hwnd, _):
        pid = w.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if u32.IsWindowVisible(hwnd) and (pids is None or pid.value in pids):
            text = ctypes.create_unicode_buffer(300)
            u32.GetWindowTextW(hwnd, text, 300)
            found.append((pid.value, text.value))
        return True

    u32.EnumDesktopWindows(desktop, _EnumProc(each), 0)
    return found


def on_screen(pid):
    """Titles of the visible windows this process has on the user's own desktop: must stay empty."""
    return [t for _, t in _titles(None, {pid})]


class HiddenApp:
    def __init__(self, cmd, env=None, cwd=None, output=None):
        """`output`: a file path that receives stdout and stderr (default: thrown away)."""
        self.process = self.job = self.desktop = None
        self.pid, self._code = 0, None
        name = "biruni_test_%d_%d" % (os.getpid(), id(self) & 0xFFFFFF)
        self.desktop = u32.CreateDesktopW(name, None, None, 0, _GENERIC_ALL, None)
        if not self.desktop:  # never fall back to the visible desktop
            _fail("CreateDesktop")
        sink = open(output or os.devnull, "wb")
        try:
            self._start(cmd, env, cwd, name, sink)
        except BaseException:
            self.close()
            raise
        finally:
            sink.close()

    def _start(self, cmd, env, cwd, name, sink):
        import msvcrt
        self.job = k32.CreateJobObjectW(None, None)
        limits = _Limits(flags=_KILL_ON_CLOSE)
        if not self.job or not k32.SetInformationJobObject(self.job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            _fail("job object")
        handle = msvcrt.get_osfhandle(sink.fileno())
        os.set_handle_inheritable(handle, True)
        si = _Startup(desktop=name, flags=_USESTDHANDLES, out=handle, err=handle)
        si.cb = ctypes.sizeof(si)
        block = None
        if env is not None:
            text = "".join("%s=%s\0" % kv for kv in sorted(env.items(), key=lambda kv: kv[0].upper())) + "\0"
            block = ctypes.create_unicode_buffer(text, len(text) + 1)
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
        info = _Info()
        if not k32.CreateProcessW(None, line, None, None, True, _SUSPENDED | _UNICODE_ENV | _NO_WINDOW, block, cwd,
                                  ctypes.byref(si), ctypes.byref(info)):
            _fail("CreateProcess " + cmd[0])
        self.process, self.pid = info.process, info.pid
        try:
            if not k32.AssignProcessToJobObject(self.job, self.process):
                error = ctypes.get_last_error()
                k32.TerminateProcess(self.process, 1)
                raise ctypes.WinError(error, "AssignProcessToJobObject")
            k32.ResumeThread(info.thread)
        finally:
            k32.CloseHandle(info.thread)

    def poll(self):
        """The exit code, or None while it runs."""
        if self._code is None and self.process:
            if k32.WaitForSingleObject(self.process, 0) == 0:
                code = w.DWORD()
                k32.GetExitCodeProcess(self.process, ctypes.byref(code))
                self._code = code.value
        return self._code

    @property
    def returncode(self):
        return self.poll()

    def wait(self, timeout):
        """Wait at most `timeout` seconds; the exit code, or None when it is still running."""
        k32.WaitForSingleObject(self.process, int(timeout * 1000))
        return self.poll()

    def windows(self):
        """Titles of the visible windows on the hidden desktop."""
        return [t for _, t in _titles(self.desktop)] if self.desktop else []

    def kill(self):
        """End the application and everything it started."""
        if self.job:
            k32.TerminateJobObject(self.job, 1)
            if self.process:
                k32.WaitForSingleObject(self.process, 10000)

    def close(self):
        self.kill()
        self.poll()
        for name in ("process", "job"):
            handle = getattr(self, name)
            if handle:
                k32.CloseHandle(handle)
                setattr(self, name, None)
        if self.desktop:
            u32.CloseDesktop(self.desktop)
            self.desktop = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def run_biruni(inner, timeout=150, profile=None, env=None):
    """Start this copy's engine with Biruni, run the Python text `inner` in it and give back what it wrote as JSON to
    the file named in BG_OUT (write it under another name first, then os.replace). An empty profile unless `profile`
    names a folder. -> (result, titles of windows that reached the user's screen: must be empty)."""
    import json
    import shutil
    import tempfile
    import time

    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    eng = os.path.join(root, "engine")
    tmp = tempfile.mkdtemp(prefix="biruni_hidden_")
    code, out, shown = os.path.join(tmp, "inner.py"), os.path.join(tmp, "out.json"), []
    try:
        with open(code, "w", encoding="utf-8") as f:
            f.write(inner)
        e = {k: v for k, v in os.environ.items() if k not in ("BIRUNI_LAUNCHER", "QT_QPA_PLATFORM")}
        bins = [os.path.join(eng, *p) for p in (("apps", "qgis", "bin"), ("apps", "qt6", "bin"), ("apps", "Python312"),
                                                ("bin",))]
        e.update(OSGEO4W_ROOT=eng, QGIS_PREFIX_PATH=eng.replace("\\", "/") + "/apps/qgis",
                 PYTHONHOME=os.path.join(eng, "apps", "Python312"), PYTHONPATH=os.path.join(eng, "apps", "qgis", "python"),
                 PYTHONUTF8="1", BIRUNI_NO_LIVE="1", BIRUNI_NO_UPDATES="1", BIRUNI_NO_SPLASH="1",
                 QGIS_PLUGINPATH=os.path.join(root, "app", "plugins"), BIRUNI_HOME=os.path.join(root, "app"),
                 BIRUNI_ROOT=root, BG_OUT=out, BG_CODE=code, PROJ_LIB=os.path.join(eng, "share", "proj"),
                 QT_PLUGIN_PATH=os.path.join(eng, "apps", "qgis", "qtplugins") + ";"
                 + os.path.join(eng, "apps", "qt6", "plugins"),
                 PATH=";".join(bins + [r"C:\Windows\System32", r"C:\Windows"]))
        e.update(env or {})
        cmd = [os.path.join(eng, "bin", "qgis-bin.exe"), "--profiles-path", profile or os.path.join(tmp, "prof"),
               "--globalsettingsfile", os.path.join(root, "app", "config", "qgis_global_settings.ini"), "--nologo",
               "--noversioncheck", "--code", code]
        with HiddenApp(cmd, env=e) as app:
            end = time.time() + timeout
            while time.time() < end and app.poll() is None and not os.path.exists(out):
                shown += on_screen(app.pid)
                time.sleep(0.2)
            if os.path.exists(out):     # let it end by itself: an exit is part of the test
                app.wait(20)
            result = {"error": f"no result (windows {app.windows()})"}
            if os.path.exists(out):
                with open(out, encoding="utf-8") as f:
                    result = json.load(f)
            result["exit_code"] = app.poll()
        return result, shown
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
