"""Build the offline Biruni code atlas. Run with engine/bin/python-qgis.bat."""
import argparse
import ast
from collections import Counter, defaultdict
from fnmatch import fnmatchcase
from html import escape
import json
import os
from pathlib import Path
import re
import runpy
import tempfile
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = Path(r"D:\خريطة-البيروني")
PREFIX = "app/plugins/biruni/"
SKIP = set("_secrets _downloads _vendor _tools _excluded_backup node_modules build dist vendor .gradle "
           ".wrangler .git __pycache__".split())
PY = r"engine\bin\python-qgis.bat "
REBUILD = {
    "update": ("التحديث الذاتي", [PREFIX + "*"], [PY + r"scripts\publish_update.py SITE"]),
    "sites": ("صفحات الهاتف", ["scripts/build_bridge_page.py"], [PY + r"scripts\build_bridge_page.py"]),
    "map_site": ("صفحة الخريطة", ["scripts/build_map_page.py", PREFIX + "pubmap/web/*",
                                PREFIX + "resources/branding/logo.svg"], [PY + r"scripts\build_map_page.py OUT"]),
    "relay": ("الترحيل", ["relay/*", "scripts/build_org_relay.py", "scripts/deploy_relay.ps1"],
              [PY + r"scripts\build_org_relay.py", r".\scripts\deploy_relay.ps1"]),
    "stats": ("الإحصاءات", ["stats/*", "docs/site/assets/visitors-map.*", "scripts/deploy_stats.ps1",
                            "scripts/make_site_map.py"],
              [r".\scripts\deploy_stats.ps1", PY + r"scripts\make_site_map.py"]),
    "apk": ("أندرويد", ["android/*"], [r".\android\gradlew.bat -p android assembleRelease"]),
    "installer": ("المثبّت", ["launcher/*", "crashhandler/*", "installer/*", "engine/*", "app/boot/*",
                             "app/config/*", "app/python/*", "app/scripts/*", "scripts/patch_engine.py",
                             "scripts/trim_engine.py", "scripts/build.ps1"], [r".\scripts\build.ps1"]),
}
EXTRA = {"other": "خارج الشريط", "background": "مهام الخلفية", "network": "الهاتف والشبكة", "build": "البناء والنشر"}
SEARCH = runpy.run_path(str(ROOT / PREFIX / "search_text.py"))
fold = SEARCH["fold"]
lit = ast.literal_eval


def read(path):
    return (ROOT / path).read_text(encoding="utf-8-sig")


def paths():
    for base in ("android app/boot app/config app/python app/scripts app/plugins/biruni crashhandler design docs/guide "
                 "docs/site engine installer launcher marketing packaging relay scripts stats tests").split():
        for folder, dirs, names in os.walk(ROOT / base):
            dirs[:] = sorted(d for d in dirs if d not in SKIP and not (Path(folder) / d).is_symlink())
            if base in ("engine", "app/python"):
                dirs.clear()  # Bundled dependencies are represented by their top-level files.
            for name in sorted(names):
                path = (Path(folder) / name).relative_to(ROOT).as_posix()
                if name in ("local.properties", ".env") or name.startswith("."):
                    continue
                if base == "app/plugins/biruni" and not path.endswith(
                        (".py", ".json", ".js", ".css", ".html", "/branding/logo.svg")):
                    continue
                if base == "tests" and not name.endswith(".py"):
                    continue
                yield path


def assignments(node):
    result = {}
    for s in node.body:
        if not isinstance(s, ast.Assign):
            continue
        target = s.targets[0]
        if isinstance(target, ast.Name):
            result[target.id] = s.value
        elif isinstance(target, ast.Tuple) and isinstance(s.value, ast.Tuple):
            result.update((t.id, v) for t, v in zip(target.elts, s.value.elts) if isinstance(t, ast.Name))
    return result


def definitions(node):
    return {s.name: s for s in node.body if isinstance(s, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))}


def calls(node):
    return (n for n in ast.walk(node) if isinstance(n, ast.Call))


def leaf(node):
    return getattr(node, "id", getattr(node, "attr", ""))


def module(path):
    return path.removeprefix(PREFIX)[:-3].replace("/", ".").removesuffix(".__init__")


def imports(tree, current, modules):
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            if n.level:
                bits = current.split(".")[:-n.level]
                base = ".".join(bits + ([n.module] if n.module else []))
            elif (n.module or "").split(".")[0] == "biruni":
                base = n.module[6:].lstrip(".")
            else:
                continue
            for a in n.names:
                sub = (base + "." + a.name).strip(".")
                if sub in modules:
                    yield a.asname or a.name, sub, ""
                elif base in modules:
                    yield a.asname or a.name, base, a.name
        elif isinstance(n, ast.Import):
            for a in n.names:
                if a.name.startswith("biruni.") and a.name[7:] in modules:
                    yield a.asname or a.name, a.name[7:], ""


def dynamic(tree, modules, gaps, f):
    for n in calls(tree):
        key = leaf(n.func)
        if key not in ("_mod", "__import__", "import_module"):
            continue
        arg = n.args[0] if n.args else None
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            mod = arg.value.removeprefix("biruni.")
            if mod in modules and (key == "_mod" or arg.value.startswith("biruni.")):
                yield mod
                continue
            if key != "_mod" and not arg.value.startswith("biruni."):
                continue
        gaps.append(dict(f=f, line=n.lineno, expr=ast.unparse(n)[:160]))


def quoted(tree):
    return {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


class Sources:
    def __init__(self):
        self.files, self.trees, self.modules, self.gaps = [], {}, {}, []
        self.refs = defaultdict(list)
        self.graph = {}
        for path in sorted(paths()):
            i = len(self.files)
            own = path.startswith(PREFIX)
            mod = module(path) if own and path.endswith(".py") else ""
            area = path.removeprefix(PREFIX).split("/")[0] if own else path.split("/")[0]
            code = path.endswith((".py", ".cs", ".js", ".kt", ".kts", ".css", ".html", ".ps1", ".iss", ".json"))
            src = ""
            if code and not path.startswith(("engine/", "app/python/")):
                src = read(path) if mod else (ROOT / path).read_bytes()
            targets = [k for k, (_, patterns, _) in REBUILD.items() if any(fnmatchcase(path, g) for g in patterns)]
            contract = bool(mod) and "BiruniNative" in src
            self.files.append(dict(path=path, lines=len(src.splitlines()) if src else None, area=area,
                                   rebuild=targets, possible=[], contract=contract, imports=[]))
            if mod:
                self.modules[mod] = i
                self.trees[mod] = ast.parse(src, path)
        for m, tree in self.trees.items():
            i = self.modules[m]
            path = self.files[i]["path"]
            self.graph[m] = {x for _, x, _ in imports(tree, self.context(m), self.modules)}
            self.graph[m].update(dynamic(tree, self.modules, self.gaps, i))
            self.graph[m].discard(m)
            self.files[i]["imports"] = sorted(self.modules[x] for x in self.graph[m])
            if m not in ("commands", "command_needs", "command_tips", "workbench", "toolbox_catalog"):
                for key in quoted(tree):
                    if re.fullmatch("[a-z_][a-z_0-9]*", key):
                        self.refs[key].append(i)
        counts = Counter(x for edges in self.graph.values() for x in edges)
        # a file that is a part of its own on the map (mindmap_extra.json names it) is never mere shared ground
        own = {g for row in json.loads(read(HERE / "mindmap_extra.json")) if len(row["globs"]) == 1 for g in row["globs"]}
        self.hubs = {x for x, n in counts.items() if n >= 25 and self.files[self.modules[x]]["path"] not in own}
        self.hubs |= {"plugin", "ribbon", "shell"}
        self.targets()

    def context(self, m):
        return m + ".__init__" if self.files[self.modules[m]]["path"].endswith("/__init__.py") else m

    def val(self, m, key):
        return lit(assignments(self.trees[m])[key])

    def targets(self):
        for target, script in (("sites", "bridge"), ("map_site", "map")):
            tree = ast.parse(read(f"scripts/build_{script}_page.py"))
            todo = {m for _, m, _ in imports(tree, "", self.modules)}
            seen = set()
            depth = 0
            while todo:
                seen.update(todo)
                for m in sorted(todo):
                    key = "possible" if target == "sites" and depth == 2 else "rebuild"
                    self.files[self.modules[m]][key].append(target)
                if depth == 2 and target == "sites":
                    break
                todo = {x for m in todo for x in self.graph[m]
                        if target == "map_site" or x.split(".")[0] == m.split(".")[0]} - seen
                depth += 1

    def tiers(self, roots):
        home, deps = set(), set()
        for root in roots:
            prefix = root.split(".")[0]
            if prefix != "algorithms" and ("." in root or self.context(root) != root):
                todo = {root}
                while todo:
                    home.update(todo)
                    todo = {x for m in todo for x in self.graph[m] if x.split(".")[0] == prefix} - home - self.hubs
            else:
                stem = root.removesuffix("_dialog")
                home.update(x for x in self.modules if x == stem or x.startswith(stem + "_"))
                deps.update(x for m in self.graph[root] - self.hubs for x in self.graph[m])
        deps.update(x for m in home for x in self.graph[m])
        return dict(home=sorted(self.modules[x] for x in home - self.hubs),
                    deps=sorted(self.modules[x] for x in deps - home - self.hubs))

    def location(self, m, name, cls=None):
        node = self.trees[m]
        if cls:
            node = definitions(node)[cls]
        item = definitions(node).get(name)
        if item:
            return dict(f=self.modules[m], name=name, line=item.lineno)
        for alias, other, original in imports(node, self.context(m), self.modules):
            if alias == name and original and original in definitions(self.trees[other]):
                return self.location(other, original)
        return None


def classes(s):
    algorithms, docks = {}, {}
    for m, tree in s.trees.items():
        for name, node in definitions(tree).items():
            if not isinstance(node, ast.ClassDef):
                continue
            fields = assignments(node)
            if (m.startswith("algorithms.") or m == "export_gdb") and "ID" in fields and lit(fields["ID"]):
                data = {k: lit(fields[k]) for k in ("ID", "NAME", "HELP")}
                group = fields.get("GROUP")
                if group is None:
                    group = assignments(definitions(tree)[leaf(node.bases[0])])["GROUP"]
                if isinstance(group, ast.Name):
                    src = next(mod for a, mod, _ in imports(tree, m, s.modules) if a == group.id)
                    group = assignments(s.trees[src])[group.id]
                data["GROUP"] = lit(group)
                algorithms["biruni:" + data["ID"]] = (m, name, data)
            if any(leaf(b) == "QDockWidget" for b in node.bases):
                for c in calls(definitions(node).get("__init__", ast.Module(body=[]))):
                    if ast.unparse(c.func) == "self.setObjectName" and isinstance(c.args[0], ast.Constant):
                        docks[lit(c.args[0])] = (m, name)
    return algorithms, docks


def plugin_parts(s):
    tree = s.trees["plugin"]
    classes = {a: (m, name) for a, m, name in imports(tree, "plugin", s.modules)}
    return {leaf(n.targets[0]): classes[leaf(n.value.func)] for n in ast.walk(tree)
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and leaf(n.value.func) in classes}


def run_entry(s, m, node, parts):
    if isinstance(node, ast.Name):
        return s.location(m, node.id), [m]
    call = node.body if isinstance(node, ast.Lambda) else node      # a factory: _sharing("field", ...)
    for c in calls(call):
        if leaf(c.func) == "_dialog":
            mod, name = map(lit, c.args[1:3])
            return s.location(mod, name), [mod]
        if isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Call):
            obj = c.func.value
            if leaf(obj.func) == "_mod":
                mod = lit(obj.args[0])
                return s.location(mod, c.func.attr), [mod]
            if leaf(obj.func) == "_selsets":
                return s.location("selection_sets", c.func.attr), ["selection_sets"]
    if isinstance(call.func, ast.Attribute):
        mod, cls = parts[leaf(call.func.value)]
        return s.location(mod, call.func.attr, cls), [mod]
    name = call.func.id
    if name == "_spatial_filter":
        fn = "apply" if lit(call.args[1]) else "clear"
        return s.location("spatial_filter", fn), ["spatial_filter"]
    if name == "_toolbox_category":
        return s.location(m, name), ["toolbox"]
    helper = definitions(s.trees[m])[name]
    roots = []
    for alias, mod, original in imports(helper, m, s.modules):
        if mod in ("i18n", "version"):
            continue
        roots.append(mod)
        for c in calls(helper):
            fn = c.func
            if isinstance(fn, ast.Name) and fn.id == alias:
                entry = s.location(mod, original)
            elif isinstance(fn, ast.Attribute) and ast.unparse(fn.value) == alias:
                entry = s.location(mod, fn.attr)
            else:
                continue
            if entry:
                return entry, roots
    return s.location(m, name), roots or [m]


def menu_ids(tree):
    ids = set()
    for c in calls(tree):
        if leaf(c.func) in ("command", "commands") and c.args:
            ids.update(quoted(c.args[0]))
        if leaf(c.func) == "Row":
            for k in c.keywords:
                if k.arg == "cid":
                    ids.update(quoted(k.value))
    for n in ast.walk(tree):
        if isinstance(n, ast.GeneratorExp) and any(leaf(c.func) == "command" for c in calls(n.elt)):
            for loop in n.generators:
                ids.update(quoted(loop.iter))
    return ids


class Atlas:
    def __init__(self, s):
        self.s = s
        self.ar = json.loads(read(PREFIX + "i18n/ar.json"))
        self.lines = {}
        for i, line in enumerate(read(PREFIX + "i18n/ar.json").splitlines(), 1):
            if line.strip().startswith('"'):
                self.lines[json.JSONDecoder().raw_decode(line.strip())[0]] = i
        self.tabs, self.groups, self.features = {}, {}, {}
        self.alg, self.docks = classes(s)
        self.parts = plugin_parts(s)
        self.tips = s.val("command_tips", "TIPS")
        self.toolbox = s.val("toolbox_catalog", "COMMANDS")
        self.needs = s.val("command_needs", "NEEDS")
        self.unresolved = []
        self.children = {}
        self.workspaces = self.workbench()

    def workbench(self):
        fields = assignments(self.s.trees["workbench"])
        self.core = lit(fields["CORE"].args[0])

        def values(n):
            if isinstance(n, ast.Name):
                return values(fields[n.id])
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
                return values(n.left) + values(n.right)
            return lit(n)

        data = fields["WORKBENCHES"]
        return {lit(k): dict(ar=self.ar[lit(v.args[0])], **{a.arg: values(a.value) for a in v.keywords})
                for k, v in zip(data.keys, data.values)}

    def label(self, key):
        return dict(en=key.replace("\n", " "), raw=key, ar=self.ar[key].replace("\n", " "), line=self.lines[key])

    def feature(self, cid, label, icon, kind, origin, entry, roots, source, alg="", tip=None, desc=None):
        if cid in self.features:
            raise ValueError(cid)
        s = self.s
        if not entry and origin == "ours" and kind != "part":
            self.unresolved.append(cid)
        if entry:
            m = module(s.files[entry["f"]]["path"])
            if m not in roots:
                roots.append(m)
        help_text = self.alg[alg][2]["HELP"] if alg in self.alg else ""
        choices = [("tip", tip), ("TIPS", self.tips.get(cid)), ("toolbox", self.toolbox.get(cid, ("", "", ""))[2]),
                   ("alg_help", help_text)]
        if not desc:
            desc = next((dict(src=k, ar=self.ar[t]) for k, t in choices if t and self.ar.get(t)), None)
        if not desc and entry:
            doc = ast.get_docstring(s.trees[m])
            if doc:
                desc = dict(src="docstring", ar="", en=doc.split("\n\n")[0][:700])
        files = s.tiers(roots)
        f = dict(id=cid, kind=kind, origin=origin, icon=icon, entry=entry, alg=alg, files=files, places=[],
                 needs=self.needs.get(cid, ()), hidden_in=[], tests=[], aka=dict(ar=[], en=[], arcgis=[]),
                 desc=desc or dict(src="none", ar=""), strings=dict(ar_json_line=label.get("line", 0),
                 tr_count=sum(leaf(c.func) == "tr" for x in roots for c in calls(s.trees[x]))), **label)
        if alg in self.alg:
            data = self.alg[alg][2]
            f["algorithm"] = dict(name=data["NAME"], group=data["GROUP"])
        f["def"] = source
        self.features[cid] = f
        return f

    def command(self, m, c):
        cid, title, icon = map(lit, c.args)
        kw = {k.arg: k.value for k in c.keywords}
        kind = next(k for k in ("run", "alg", "action", "dock", "menu") if k in kw)
        value = lit(kw[kind]) if kind not in ("run", "menu") else ""
        alg = value if kind == "alg" else ""
        entry, roots = None, []
        ours = kind in ("run", "menu") or value.startswith(("Biruni", "biruni:"))
        if kind == "run":
            entry, roots = run_entry(self.s, m, kw[kind], self.parts)
        elif kind == "menu":
            mod, name = ("stops", "fill_menu") if cid == "map_stops" else ("menus.specs.app_ribbon", "ribbon_spec")
            entry, roots = self.s.location(mod, name), [mod]
        elif ours:
            mod, name = self.alg[value][:2] if alg else self.docks[value]
            entry, roots = self.s.location(mod, name), [mod]
        if isinstance(kw.get("menu"), ast.List):
            self.children[cid] = lit(kw["menu"])
        f = self.feature(cid, self.label(title), icon, kind, "ours" if ours else "engine", entry, roots,
                         dict(f=self.s.modules[m], line=c.lineno), alg, lit(kw["tip"]) if "tip" in kw else None)
        f["binding"] = value
        f["command"] = True

    def catalog(self):
        for m, tree in self.s.trees.items():
            if m == "commands" or (m.startswith("menus.extra.") and not m.split(".")[-1].startswith("_")):
                target = "_c" if m == "commands" else "command"
                for c in sorted(calls(tree), key=lambda n: n.lineno):
                    if leaf(c.func) == target:
                        self.command(m, c)
        for alg, (m, name, data) in self.alg.items():
            if not any(f["alg"] == alg for f in self.features.values()):
                entry = self.s.location(m, name)
                self.feature(alg, self.label(data["NAME"]), "", "algorithm", "ours", entry, [m], entry, alg)
        for parent, children in self.children.items():
            for cid in children:
                if cid != parent:
                    self.features[cid]["places"].append(dict(via="dropdown", parent=parent))
        for cat, title, _, items in self.s.val("toolbox_catalog", "CATEGORIES"):
            for f in self.features.values():
                if "cmd:" + f["id"] in items or f["alg"] in items:
                    f["places"].append(dict(via="toolbox", cat=cat, ar=self.ar.get(title, title)))
        for m, tree in self.s.trees.items():
            if m.startswith("menus.specs."):
                for cid in sorted(menu_ids(tree) & self.features.keys()):
                    self.features[cid]["places"].append(dict(via="menu", f=self.s.modules[m]))

    def group(self, tab, title, extra=False):
        key = tab + "/" + title
        label = dict(ar=title, en="") if extra else self.label(title)
        return self.groups.setdefault(key, dict(id=key, tab=tab, items=[], **label))

    def ribbon(self):
        methods = definitions(definitions(self.s.trees["plugin"])["BiruniPlugin"])
        env = {"page": "plugins"}

        def value(n):
            return env[n.id] if isinstance(n, ast.Name) else lit(n)

        def visit(body):
            for st in body:
                if isinstance(st, ast.For):
                    for cid in lit(st.iter):
                        env[st.target.id] = cid
                        visit(st.body)
                    continue
                if isinstance(st, ast.Try):      # the choice "three doors or the old buttons": the map shows the doors
                    continue
                if isinstance(st, ast.If):
                    if ast.unparse(st.test) in ("doors", "not doors"):
                        visit(st.body if ast.unparse(st.test) == "doors" else st.orelse)
                        continue
                    if ast.unparse(st.test) != "cid in CATALOG":
                        raise ValueError(ast.unparse(st))
                    visit(st.body if env["cid"] in self.features else st.orelse)
                    continue
                call = st.value
                op = leaf(call.func)
                args = [value(a) for a in call.args] if op != "build_plugins_tab" else []
                if op == "add_tab":
                    tab, title = args
                    self.tabs[tab] = dict(id=tab, **self.label(title))
                    if isinstance(st, ast.Assign):
                        env[st.targets[0].id] = tab
                elif op == "group":
                    env["g"] = self.group(*args)
                elif op in ("large", "smalls"):
                    for cid in args:
                        self.place(env["g"], cid, "L" if op == "large" else "S", st.lineno)
                elif op != "build_plugins_tab":
                    raise ValueError(ast.unparse(st))

        visit(methods["build_ribbon"].body)
        body = methods["build_plugins_tab"].body
        visit(body[next(i for i, n in enumerate(body) if ast.unparse(n).startswith("g = r.group")):
                   next(i for i, n in enumerate(body) if ast.unparse(n).startswith("known ="))])

    def place(self, group, cid, size, line):
        group["items"].append(cid)
        key = group["id"]
        hidden = [k for k, w in self.workspaces.items() if cid not in self.core and
                  (group["tab"] in w["tabs"] or key in w["groups"] or cid in w["buttons"]
                   or key + "/" + cid in w["buttons"])]
        f = self.features[cid]
        f["places"].append(dict(via="ribbon", group=key, size=size, line=line, hidden_in=hidden))
        f["hidden_in"] = sorted(set(f["hidden_in"] + hidden))

    def extras(self):
        for tab, title in EXTRA.items():
            self.tabs[tab] = dict(id=tab, ar=title, en="")
        for cid, f in self.features.items():
            f["refs"] = self.s.refs[cid]
            if not any(p["via"] == "ribbon" for p in f["places"]):
                group = "أوامر أخرى" if f.get("command") else "خوارزميات مستقلة"
                self.group("other", group, True)["items"].append(cid)
                if f.get("command") and not f["places"] and not f["refs"]:
                    f["places"].append(dict(via="search"))
        plugin = definitions(self.s.trees["plugin"])["BiruniPlugin"]
        methods = definitions(plugin)
        startup = methods["_install_extras"]
        nested = definitions(startup)
        parts = {lit(k): v for k, v in (p.elts for p in assignments(startup)["parts"].elts)}
        docks = definitions(methods["_add_docks"])
        for row in json.loads(read(HERE / "mindmap_extra.json")):
            key, tab = row["key"], row["tab"]
            indices = set()
            for pattern in row["globs"]:
                hits = {i for i, file in enumerate(self.s.files) if fnmatchcase(file["path"], pattern)}
                if not hits:
                    raise ValueError(pattern)
                indices.update(hits)
            cid = "part_" + key.replace(" ", "_")
            f = self.feature(cid, dict(ar=row["ar"], en=key), "", "part", "ours", None, [], None,
                             desc=dict(src="registry", ar=row["desc"]))
            if tab == "background":
                if key in parts:
                    node = parts[key]
                    fn = nested.get(leaf(node)) or methods.get(leaf(node))
                    if not fn:
                        f["entry"] = self.s.location(node.value.id, node.attr)
                else:
                    fn = methods[{"handlers": "_install_handlers", "engine texts": "initGui"}[key]] if key not in docks else docks[key]
                if fn:
                    f["entry"] = dict(f=self.s.modules["plugin"], line=fn.lineno, name=fn.name)
                    indices.update(self.s.modules[x] for _, x, _ in imports(fn, "plugin", self.s.modules))
                    indices.update(self.s.modules[x] for x in dynamic(fn, self.s.modules, [], 0))
            elif key == "phone":
                f["entry"] = self.s.location("field_photos.bridge", "phone_page")
            f["files"]["home"] = sorted(indices - {self.s.modules[x] for x in self.s.hubs})
            self.group(tab, EXTRA[tab], True)["items"].append(cid)

    def aliases(self):
        synonyms = json.loads(read(PREFIX + "i18n/synonyms/ar.json"))
        for f in self.features.values():
            keys = {f["id"], f["alg"]} - {""}
            aka = f["aka"]
            aka["ar"].extend(synonyms.get(f.get("raw"), []))
            for target, en, ar in self.tasks:
                if target in keys:
                    aka["ar"].extend(ar)
                    aka["en"].extend(en)
            aka["arcgis"] = [name for name, target, _ in self.terms if target in keys]
            words = [f["ar"], f["en"], *sorted(keys), *sum(aka.values(), [])]
            if "algorithm" in f:
                words.extend(f["algorithm"].values())
            for g in self.groups.values():
                if f["id"] in g["items"]:
                    t = self.tabs[g["tab"]]
                    words.extend((g["ar"], g["en"], t["ar"], t["en"]))
            refs = file_ids(f) | set(f["files"]["neighbors"])
            words.extend(self.s.files[i]["path"].removeprefix(PREFIX) for i in sorted(refs))
            if f["def"]:
                words.append(self.s.files[f["def"]["f"]]["path"])
            f["hay"] = fold(" ".join(words))
            home = f["files"]["home"] + ([f["entry"]["f"]] if f["entry"] else [])
            for prop in ("rebuild", "possible"):
                f[prop] = sorted({k for i in home for k in self.s.files[i][prop]})
            f["possible"] = sorted(set(f["possible"]) - set(f["rebuild"]))
            f["contract"] = any(self.s.files[i]["contract"] for i in home)


def file_ids(f):
    return set(f["files"]["home"] + f["files"]["deps"]) | ({f["entry"]["f"]} if f["entry"] else set())


def attach_neighbors(s, features, hubs):
    claimed = set().union(*(file_ids(f) for f in features.values()))
    remaining = set(s.modules.values()) - claimed - set(hubs)
    by_package = defaultdict(list)
    for i in sorted(remaining):
        path = s.files[i]["path"].removeprefix(PREFIX)
        if "/" in path:
            by_package[path.split("/")[0]].append(i)
    for f in features.values():
        packages = {s.files[i]["area"] for i in f["files"]["home"]}
        neighbors = sorted(i for key in packages for i in by_package.get(key, ()))
        f["files"]["neighbors"] = neighbors
        remaining.difference_update(neighbors)
    for i in remaining:
        doc = ast.get_docstring(s.trees[module(s.files[i]["path"])]) or ""
        s.files[i]["doc"] = re.split(r"(?<=[.!?؟])\s+|\n\s*\n", doc.strip(), 1)[0].replace("\n", " ")
    return sorted(remaining)


def test_index(s, features):
    skipped = re.findall(r'"(test_\w+)"', re.search(r"(?m)^\$skip = .*", read("scripts/run_tests.ps1"))[0])
    trees = {Path(f["path"]).stem: ast.parse(read(f["path"]), f["path"])
             for f in s.files if f["path"].startswith("tests/") and f["path"].endswith(".py")}
    tests = []
    candidates = []
    for f in features.values():
        home = set(f["files"]["home"])
        if f["entry"] and f["kind"] != "part":
            home.add(f["entry"]["f"])
        paths_ = [s.files[j]["path"] for j in home]
        names = {f["id"], *(p.removeprefix(PREFIX).split("/")[0].removesuffix(".py") for p in paths_)}
        if f["alg"]:
            names.update(Path(p).stem for p in paths_ if "/algorithms/" in p)
        names.difference_update({"algorithms", "plugin", "__init__"})
        prefixes = tuple(sorted(x for x in names if len(x) >= 4))
        if f["entry"]:
            entry = Path(s.files[f["entry"]["f"]]["path"]).stem
            if entry not in {"plugin", "__init__"}:
                names.add(entry)
        candidates.append((f, home, paths_, names, prefixes))
    for i, file in enumerate(s.files):
        path = file["path"]
        stem = Path(path).stem
        kotlin = path.startswith("android/") and path.endswith("Test.kt")
        if kotlin:
            run = r".\android\gradlew.bat -p android :app:testDebugUnitTest --tests *." + stem
            doc, refs, strings = "", set(), set()
        elif path.startswith("tests/test_") and path.endswith(".py"):
            doc = ast.get_docstring(trees[stem]) or ""
            run = PY + path.replace("/", "\\")
            refs, strings, seen, todo = set(), set(), set(), {stem}
            while todo:
                key = todo.pop()
                seen.add(key)
                tree = trees[key]
                refs.update(s.modules[m] for _, m, _ in imports(tree, "", s.modules))
                refs.update(s.modules[m] for m in dynamic(tree, s.modules, [], i))
                strings.update(quoted(tree))
                for n in ast.walk(tree):
                    if isinstance(n, ast.ImportFrom):
                        names = [n.module or "", *(a.name for a in n.names if n.module == "tests")]
                    elif isinstance(n, ast.Import):
                        names = [a.name for a in n.names]
                    else:
                        continue
                    siblings = {x.split(".")[-1] for x in names}
                    todo.update((siblings & trees.keys()) - seen)
        else:
            continue
        match = re.search(r"(?im)^\s*Run:\s*([^\n]+)", doc)
        tests.append(dict(f=i, run=run, documented=match[1].strip() if match else "", skipped=stem in skipped,
                          doc=re.split(r"(?<=\.)\s|\n\n", doc.replace("\n", " "), 1)[0][:350]))
        for f, home, paths_, names, prefixes in candidates:
            if kotlin:
                if not any(Path(p).stem == stem[:-4] for p in paths_):
                    continue
                how = "pair"
            elif refs & home:
                how = "import"
            elif f["id"] in strings or (f["alg"].startswith("biruni:") and f["alg"] in strings):
                how = "id"
            elif f["kind"] == "part" and f["en"] in ("relay", "stats", "crashhandler", "launcher", "installer",
                                                     "android", "apk") and ("android" if f["en"] == "apk"
                                                                           else f["en"]) in strings:
                how = "path"
            elif stem[5:] in names or stem[5:].startswith(prefixes):
                how = "name"
            else:
                continue
            f["tests"].append(dict(t=len(tests) - 1, how=how))
    strength = {"pair": 0, "import": 1, "id": 2, "path": 3, "name": 4}
    for f, _, _, names, _ in candidates:
        prefixes = tuple(n + "_" for n in names)

        def rank(hit):
            path = Path(s.files[tests[hit["t"]]["f"]]["path"])
            stem = path.stem.removeprefix("test_").removesuffix("Test")
            match = 0 if stem in names else 1 if stem.startswith(prefixes) else 2
            return match, strength[hit["how"]], path.name, path.as_posix()

        f["tests"].sort(key=rank)
    return tests


def symbols(features):
    base = ROOT / PREFIX / "resources/icons"
    aliases = json.loads(read(base / "aliases.json"))
    icons = {}
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    for key in sorted({f["icon"] for f in features.values() if f["icon"]}):
        path = base / (aliases.get(key, key) + ".svg")
        svg = ET.parse(path).getroot()
        svg.tag = "symbol"
        svg.set("id", "i-" + key)
        for attr in ("width", "height", "class"):
            svg.attrib.pop(attr, None)
        icons[key] = ET.tostring(svg, encoding="unicode")
    return icons


def flow(s):
    nodes = {"office": ("المكتب", "field_photos.bridge"), "phone": ("صفحة الهاتف", "field_photos.server"),
             "apk": ("تطبيق أندرويد", "field_photos.page_gnss"),
             "drive": ("Google Drive", "field_photos.drive_page"),
             "relay": ("خادم الترحيل", "field_photos.org_relay"), "public": ("خوادم عامة", "field_photos.relay_pool"),
             "tunnel": ("النفق", "field_photos.tunnel"), "update": ("موقع التحديث", "update.client")}
    edges = []
    for a, b, m, keys in [("office", "phone", "field_photos.bridge", "PAGE_URL"),
                          ("office", "relay", "field_photos.bridge", "OWN ORG"),
                          ("office", "public", "field_photos.bridge", "RELAYS NTFY MQTT"),
                          ("office", "tunnel", "field_photos.bridge", "TUNNEL"),
                          ("office", "update", "version", "UPDATE_URL"),
                          ("phone", "drive", "field_photos.drive_page", "HELPER API")]:
        for key in keys.split():
            edges.append(dict(a=a, b=b, key=key, f=s.modules[m], line=assignments(s.trees[m])[key].lineno))
    intake = s.location("field_photos.drive", "DriveIntake")
    edges.append(dict(a="drive", b="office", key=intake["name"], f=intake["f"], line=intake["line"]))
    native = next(i for i, f in enumerate(s.files) if f["path"].endswith("/MainActivity.kt"))
    line = next(i for i, x in enumerate(read(s.files[native]["path"]).splitlines(), 1) if '"BiruniNative"' in x)
    edges.append(dict(a="phone", b="apk", key="BiruniNative", f=native, line=line))
    return dict(nodes={k: dict(ar=v, f=s.modules[m]) for k, (v, m) in nodes.items()}, edges=edges)


def build():
    s = Sources()
    a = Atlas(s)
    a.catalog()
    a.ribbon()
    a.extras()
    a.tasks = s.val("learn.tasks", "TASKS")
    a.terms = s.val("learn.dictionary", "TERMS")
    hubs = sorted(s.modules[m] for m in s.hubs)
    unclaimed = attach_neighbors(s, a.features, hubs)
    a.aliases()
    tests = test_index(s, a.features)
    tokens = s.val("theme", "TOKENS")
    rings = re.findall(r"--ring\d:(#[0-9A-Fa-f]+)", read("design/astrolabe/index.html"))
    for j, mode in enumerate(("light", "dark")):
        for i in range(3):
            tokens[mode]["ring" + str(i + 1)] = rings[3 * j + i]
    meta = dict(version=s.val("version", "VERSION"), unresolved=a.unresolved, dynamic=s.gaps, hubs=hubs,
                unclaimed=unclaimed, workspaces=a.workspaces,
                bands=s.val("astrolabe.disc", "BANDS"), hub=s.val("astrolabe.disc", "HUB"))
    targets = [dict(id=k, ar=v[0], globs=v[1], commands=v[2]) for k, v in REBUILD.items()]
    return dict(meta=meta, files=s.files, tabs=list(a.tabs.values()), groups=list(a.groups.values()),
                features=list(a.features.values()), tests=tests, targets=targets, flow=flow(s),
                fold={chr(k): v for k, v in SEARCH["_MAP"].items()}, icons=symbols(a.features), tokens=tokens)


def bidi(text):
    return '<bdi dir="ltr">' + escape(text) + "</bdi>"


def arabic(text):
    return "".join(bidi(p) if i % 2 else escape(p) for i, p in
                   enumerate(re.split(r"([A-Za-z][A-Za-z0-9_.:/+-]*(?: [A-Za-z][A-Za-z0-9_.:/+-]*)*)", text)))


def listing(d):
    features = {f["id"]: f for f in d["features"]}
    for tab in d["tabs"]:
        yield f'<details class="branch"><summary>{arabic(tab["ar"])}</summary>'
        for g in d["groups"]:
            if g["tab"] != tab["id"]:
                continue
            yield f'<details><summary>{arabic(g["ar"])}</summary>'
            for cid in g["items"]:
                f = features[cid]
                desc = f["desc"]
                text = arabic(desc["ar"]) or (bidi(desc["en"]) if desc.get("en") else "لا يوجد وصف.")
                entry = f["entry"] or f["def"]
                path = d["files"][entry["f"]]["path"] + ":" + str(entry["line"]) if entry else ""
                yield (f'<details data-id="{cid}"><summary>{arabic(f["ar"])} {bidi(cid)}</summary>'
                       f'<a href="#f={cid}">{bidi(f["en"])}</a><p>{text}</p>{bidi(path)}</details>')
            yield "</details>"
        yield "</details>"


def page(d, raw):
    styles = []
    for mode, tokens in d["tokens"].items():
        styles.append(f'html[data-theme="{mode}"]' + "{" +
                      "".join(f"--{k}:{v};" for k, v in tokens.items() if isinstance(v, str)) + "}")
    css = read(HERE / "mindmap.css")
    js = read(HERE / "mindmap.js")
    data = raw.replace("<", "\\u003c")
    return f"""<!doctype html>
<html lang="ar" dir="rtl" data-theme="dark"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy"
content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>خريطة Biruni</title><style>{''.join(styles)}{css}</style></head>
<body><svg width="0" height="0" style="position:absolute"><defs>{''.join(d['icons'].values())}</defs></svg>
<header><div class="brand"><svg viewBox="-25 -25 50 50" width="43" height="43" aria-hidden="true">
<circle r="19"/><circle r="13"/><path d="M0 -24V24M-24 0H24M-13 13L-3 -3L13 -13L3 3Z"/>
<circle r="3" fill="currentColor"/></svg><div><strong>خريطة <bdi dir="ltr">Biruni</bdi></strong>
كل ميزة، وكيف تُفتح، وأين شيفرتها</div></div>
<label class="search"><svg viewBox="0 0 24 24" width="21"><circle cx="10" cy="10" r="7"/>
<path d="M15 15L22 22"/></svg><input id="query" type="search" placeholder="ابحث عن أداة أو ملف أو أمر…"
aria-label="بحث"><kbd>/</kbd></label><select id="work" aria-label="مساحة العمل"></select>
<button id="theme" title="تبديل المظهر"></button><button id="print">طباعة</button></header>
<nav aria-label="طرق العرض"></nav>
<main><section id="stage"><div id="plot"></div><div id="legend"></div></section>
<aside></aside></main><section id="list"><h1>فهرس البيروني</h1>{''.join(listing(d))}</section>
<div id="toast" role="status"></div><script id="data" type="application/json">{data}</script>
<script>{js}</script></body></html>"""


def generate(out):
    d = build()
    raw = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    index = ["# خريطة Biruni", "", "كل ميزة، وكيف تُفتح، وأين شيفرتها", ""]
    for f in d["features"]:
        ref = f["entry"] or f["def"]
        i = ref["f"] if ref else f["files"]["home"][0]
        path = d["files"][i]["path"] + (":" + str(ref["line"]) if ref else "")
        tick = chr(96)
        tests = [d["files"][d["tests"][hit["t"]]["f"]]["path"] for hit in f["tests"]]
        suffix = f" — {tick}{tests[0]}{tick}" if tests else ""
        if len(tests) > 1:
            suffix += f" (+{len(tests) - 1})"
        index.append(f"- {tick}{f['id']}{tick} {f['ar']} — {tick}{path}{tick}{suffix}")
    out.mkdir(parents=True, exist_ok=True)
    for name, content in (("data.json", raw), ("INDEX.md", "\n".join(index) + "\n"), ("index.html", page(d, raw))):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", delete=False, dir=out) as tmp:
            tmp.write(content)
        os.replace(tmp.name, out / name)
    print(f"{len(d['features'])} features, {len(d['tests'])} tests, {len(d['meta']['unresolved'])} unresolved")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    generate(parser.parse_args().out)
