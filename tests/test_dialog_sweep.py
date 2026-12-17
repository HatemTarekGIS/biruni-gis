r"""Static AST check for the ST-08 dialog sweep: fails if any file swept to ``run_dialog``
gains a new bare ``.exec()`` on a local dialog made in the same function and not returned or
stored, with an explicit allow list for kind-3 sites (async worker/thread/timer or returned)
and pre-existing sites outside ``dialog_leaks.txt``.

Run:  engine\bin\python-qgis.bat tests\test_dialog_sweep.py
"""
import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_ROOT = os.path.normpath(os.path.join(HERE, "..", "app", "plugins", "biruni"))

# Every file edited by the ST-08 sweep (relative to app/plugins/biruni, forward slashes).
CHANGED_FILES = (
    "branding.py",
    "mapsheet_dialog.py",
    "project.py",
    "project_package.py",
    "rules.py",
    "support.py",
    "table_tools_dialog.py",
    "timesheet.py",
    "trends_ui.py",
    "arcgis/export_ui.py",
    "arcgis/ui.py",
    "arcgis_services/ui.py",
    "dwg/ui.py",
    "editing/create_pane.py",
    "lightsync/ui.py",
    "live_share/dock.py",
    "map_studio/studio_dialog.py",
    "map_studio/thematic_dialog.py",
    "map_studio/tools_ui.py",
    "migrate/dialog.py",
    "project_ui/doctor.py",
    "quality/health_dialog.py",
    "secure/dialogs.py",
    "secure/runtime.py",
    "share/sales_map_dialog.py",
    "team/dock.py",
    "team/rules_ui.py",
    "team_compute/ui.py",
    "team_vault/ui.py",
)

# Kind-3 sites inside CHANGED_FILES that are intentionally left as bare .exec(), with reasons.
# (Returned-dialog sites such as dwg/ui.py:import_cad_ui, project_ui/doctor.py:open_dialog, and
# team_vault/ui.py:open_dialog are already excluded by the "not returned" rule below.)
KIND3_ALLOW = {
    ("team/dock.py", "join_room", "JoinDialog"):
        "JoinDialog starts a daemon threading.Thread in _go() that may still run after cancel/close",
    ("team_compute/ui.py", "run_ui", "RunDialog"):
        "RunDialog starts an owner.Owner background thread and QTimer; reject() cancels asynchronously",
}

# Pre-existing bare .exec() sites in CHANGED_FILES that were not in dialog_leaks.txt (kept untouched
# to avoid widening the ST-08 sweep).
PRE_EXISTING_ALLOW = {
    ("lightsync/ui.py", "receive_bytes", "ReceiveDialog"):
        "not in dialog_leaks.txt; manages QCamera / QMediaCaptureSession",
    ("lightsync/ui.py", "send_file_ui", "_Passphrase"):
        "not in dialog_leaks.txt; private helper dialog",
    ("lightsync/ui.py", "open_received", "_Passphrase"):
        "not in dialog_leaks.txt; private helper dialog created in a retry loop",
    ("map_studio/tools_ui.py", "caption", "QDialog"):
        "not in dialog_leaks.txt; bare QDialog",
    ("project.py", "package", "PackageDialog"):
        "not in dialog_leaks.txt",
    ("secure/dialogs.py", "_ends", "QDialog"):
        "not in dialog_leaks.txt; bare QDialog",
}

ALLOWED = {**KIND3_ALLOW, **PRE_EXISTING_ALLOW}

# Non-dialog Qt classes that also expose .exec().
NON_DIALOG_CLASSES = frozenset({
    "QApplication",
    "QCoreApplication",
    "QDrag",
    "QEventLoop",
    "QGuiApplication",
    "QMenu",
    "QMessageBox",
    "QSqlQuery",
    "QThread",
})


def _call_name(call):
    """Short name of the callee (e.g. ``FooDialog`` for ``mod.FooDialog(...)``), or ``""``."""
    fn = call.func
    if isinstance(fn, ast.Name):
        return fn.id
    if isinstance(fn, ast.Attribute):
        return fn.attr
    return ""


def _walk_own_scope(fn_node):
    """Yield AST nodes belonging directly to ``fn_node`` without descending into nested defs/classes."""
    stack = list(fn_node.body)
    while stack:
        node = stack.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            stack.append(child)


def _name_in_expr(expr, target):
    if expr is None:
        return False
    return any(isinstance(n, ast.Name) and n.id == target for n in ast.walk(expr))


def _is_returned_or_stored_or_deleted(fn_node, var):
    """True when local ``var`` is returned, stored on an object/container, passed to a container mutator,
    or explicitly scheduled with ``var.deleteLater()`` in ``fn_node``."""
    for node in _walk_own_scope(fn_node):
        if isinstance(node, ast.Return) and node.value is not None:
            if isinstance(node.value, ast.Name) and node.value.id == var:
                return True
            if isinstance(node.value, (ast.Tuple, ast.List)) and any(
                isinstance(e, ast.Name) and e.id == var for e in node.value.elts
            ):
                return True
        if isinstance(node, ast.Assign):
            if _name_in_expr(node.value, var) and any(
                isinstance(t, (ast.Attribute, ast.Subscript)) for t in node.targets
            ):
                return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if (
                node.func.attr == "deleteLater"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == var
            ):
                return True
            if node.func.attr in ("append", "extend", "insert", "add", "setdefault") and any(
                isinstance(a, ast.Name) and a.id == var for a in node.args
            ):
                return True
    return False


def find_bare_dialog_execs(source, rel_path):
    """Return list of ``(rel_path, fn_name, class_name, lineno)`` for bare ``.exec()`` calls on local
    dialogs made in the same function and not returned, stored or explicitly ``deleteLater()``'d."""
    tree = ast.parse(source, filename=rel_path)
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        # Map local variable name -> constructed class name within this function's own scope.
        local_ctors = {}
        for sub in _walk_own_scope(node):
            if isinstance(sub, ast.Assign) and isinstance(sub.value, ast.Call):
                cname = _call_name(sub.value)
                if cname and cname not in NON_DIALOG_CLASSES and (cname[0].isupper() or cname.startswith("_")):
                    for tgt in sub.targets:
                        if isinstance(tgt, ast.Name):
                            local_ctors[tgt.id] = cname
        # Inspect every .exec() call in this function's own scope.
        for sub in _walk_own_scope(node):
            if not (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "exec"):
                continue
            recv = sub.func.value
            if isinstance(recv, ast.Call):
                cname = _call_name(recv)
                if cname and cname not in NON_DIALOG_CLASSES and (cname[0].isupper() or cname.startswith("_")):
                    hits.append((rel_path, node.name, cname, sub.lineno))
            elif isinstance(recv, ast.Name) and recv.id in local_ctors:
                if not _is_returned_or_stored_or_deleted(node, recv.id):
                    hits.append((rel_path, node.name, local_ctors[recv.id], sub.lineno))
    return hits


failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


# 1. Self-tests on synthetic snippets so the AST detector itself is verified.
check(
    len(find_bare_dialog_execs("def f(self):\n    d = FooDialog(self)\n    d.exec()\n", "x.py")) == 1,
    "detector catches local var.exec()",
)
check(
    len(find_bare_dialog_execs("def f(self):\n    FooDialog(self).exec()\n", "x.py")) == 1,
    "detector catches direct Class(...).exec()",
)
check(
    len(find_bare_dialog_execs("def f(self):\n    d = FooDialog(self)\n    run_dialog(d)\n", "x.py")) == 0,
    "detector accepts run_dialog(d)",
)
check(
    len(find_bare_dialog_execs("def f(self):\n    d = FooDialog(self)\n    d.exec()\n    return d\n", "x.py")) == 0,
    "detector ignores returned dialog",
)
check(
    len(find_bare_dialog_execs("def f(self):\n    d = FooDialog(self)\n    self._d = d\n    d.exec()\n", "x.py")) == 0,
    "detector ignores dialog stored on self",
)
check(
    len(find_bare_dialog_execs("def f(self):\n    d = FooDialog(self)\n    d.exec()\n    d.deleteLater()\n", "x.py")) == 0,
    "detector ignores dialog with explicit deleteLater()",
)
check(
    len(find_bare_dialog_execs("def f(self):\n    b = QMessageBox(self)\n    b.exec()\n", "x.py")) == 0,
    "detector ignores QMessageBox.exec()",
)

# 2. Scan every file changed by the ST-08 sweep.
seen_allowed = set()
unexpected = []
for rel in CHANGED_FILES:
    path = os.path.join(PLUGIN_ROOT, rel.replace("/", os.sep))
    check(os.path.isfile(path), f"changed file exists: {rel}")
    if not os.path.isfile(path):
        continue
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    for _r, fn, cls, lineno in find_bare_dialog_execs(src, rel):
        key = (rel, fn, cls)
        if key in ALLOWED:
            seen_allowed.add(key)
        else:
            unexpected.append((rel, lineno, fn, cls))

check(
    not unexpected,
    "no unexpected bare .exec() on local dialogs in swept files"
    + ("" if not unexpected else f" (found: {unexpected})"),
)
stale = sorted(set(ALLOWED) - seen_allowed)
check(
    not stale,
    "all allow-listed entries match an active site"
    + ("" if not stale else f" (stale: {stale})"),
)

print(f"\nChecked {len(CHANGED_FILES)} swept files ({len(seen_allowed)} allow-listed sites, {len(unexpected)} unexpected).")
sys.exit(1 if failures else 0)
