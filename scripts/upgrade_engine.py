"""Replace single packages of the extracted QGIS engine with newer ones from OSGeo4W (safe to repeat).

    python -I upgrade_engine.py <engine folder> <folder of the archives>

The QGIS installer is assembled from the OSGeo4W packages of its build day. When one of them gets a security fix
and no newer QGIS of the same series exists, engine-packages.txt names the fixed package. It is put in the way
OSGeo4W itself does it: the files of the old package (its list in etc/setup) go, the new ones come in, the list and
installed.db are written again. Run it before engine-exclude.txt, patch_engine.py and trim_engine.py.
Every archive is checked against its sha256 first; a missing or different one stops the build.
"""
import gzip
import hashlib
import os
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))


def entries(path=os.path.join(HERE, "engine-packages.txt")):
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                name, version, sha, _where = (p.strip() for p in line.split("|"))
                yield name, version, sha.lower()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _db(engine):
    return os.path.join(engine, "etc", "setup", "installed.db")


def installed(engine):
    """{package: version} of installed.db."""
    out = {}
    with open(_db(engine), encoding="utf-8") as f:
        for line in f:
            p = line.split()
            if len(p) >= 2 and p[1].startswith(p[0] + "-") and p[1].endswith(".tar.bz2"):
                out[p[0]] = p[1][len(p[0]) + 1:-len(".tar.bz2")]
    return out


def listed_files(engine, name):
    """The files the installed package brought (etc/setup/<name>.lst.gz is the output of `tar tv`)."""
    out = []
    with gzip.open(os.path.join(engine, "etc", "setup", name + ".lst.gz"), "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.rstrip("\r\n")
            if not line or line[0] not in "-hl":
                continue
            rel = line.split(None, 5)[5]            # mode owner size date time name
            for sep in (" link to ", " -> "):
                rel = rel.split(sep)[0]
            out.append(rel)
    return out


def _inside(engine, rel):
    path = os.path.realpath(os.path.join(engine, rel))
    if not path.startswith(os.path.realpath(engine) + os.sep):
        raise SystemExit(f"a path outside the engine: {rel}")
    return path


def _set_version(engine, name, version):
    with open(_db(engine), encoding="utf-8", newline="") as f:
        lines = f.read().splitlines(keepends=True)
    for i, line in enumerate(lines):
        p = line.split()
        if len(p) >= 2 and p[0] == name:
            lines[i] = line.replace(p[1], f"{name}-{version}.tar.bz2", 1)
    with open(_db(engine), "w", encoding="utf-8", newline="") as f:
        f.writelines(lines)


def upgrade(engine, name, version, archive):
    """The files of the old version that the new one does not have are gone afterwards; returns (new, dropped)."""
    old = listed_files(engine, name)
    with tarfile.open(archive, "r:bz2") as t:
        members = [m for m in t.getmembers() if not m.isdir()]
        for m in members:
            _inside(engine, m.name)
            if m.islnk() or m.issym():
                _inside(engine, m.linkname if m.islnk() else os.path.join(os.path.dirname(m.name), m.linkname))
            elif not m.isfile():
                raise SystemExit(f"{name}: {m.name} is not an ordinary file")
        for rel in old:
            path = _inside(engine, rel)
            if os.path.isfile(path):
                os.remove(path)
        new = []
        for m in members:
            path = _inside(engine, m.name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with t.extractfile(m) as a, open(path, "wb") as b:      # a link becomes a copy of its file
                while chunk := a.read(1 << 20):
                    b.write(chunk)
            new.append(f"-rw-r--r-- 0/0 {os.path.getsize(path)} 2000-01-01 00:00 {m.name}\n")
    with gzip.open(os.path.join(engine, "etc", "setup", name + ".lst.gz"), "wt", encoding="utf-8", newline="") as f:
        f.writelines(new)
    _set_version(engine, name, version)
    names = {m.name.lower() for m in members}
    return len(members), [r for r in old if r.lower() not in names]


def main(engine, archives):
    for name, version, sha in entries():
        have = installed(engine).get(name)
        if have is None:
            raise SystemExit(f"the engine has no package {name}")
        if have == version:
            print(f"{name}: already {version}")
            continue
        archive = os.path.join(archives, f"{name}-{version}.tar.bz2")
        if not os.path.isfile(archive):
            raise SystemExit(f"missing archive: {archive}")
        got = sha256(archive)
        if got != sha:
            raise SystemExit(f"{archive}: sha256 {got}, expected {sha}")
        n, dropped = upgrade(engine, name, version, archive)
        print(f"{name}: {have} -> {version} ({n} files, {len(dropped)} old ones gone)")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
