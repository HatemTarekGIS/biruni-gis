"""What the installer is built from: the lists under scripts/ agree with each other, with the notices and with CI."""
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + what)


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8-sig") as f:
        return f.read()


def rows(name):
    return [[c.strip() for c in line.split("|")] for line in read("scripts", name).splitlines()
            if line.strip() and not line.startswith("#")]


# ---- CI accepts the installer that is really released (0.5.3, the first slim one: 309,042,585 bytes)
workflow = read(".github", "workflows", "build-installer.yml")
low, high = map(int, re.search(r"\$mb -lt (\d+) -or \$mb -gt (\d+)", workflow).groups())
check(low <= 309042585 / 1048576 <= high, "CI's size check accepts the released installer")
check(low >= 200, "CI still refuses an installer that lacks most of the engine")

# ---- every tool has a download address for exactly its archive
fetch = read("scripts", "fetch_build_inputs.ps1")
tools = {r[0]: r for r in rows("engine-tools.txt")}
for name, archive, _sha, _files in tools.values():
    check(re.search(r'"%s"\s*=\s*"https://[^"]+/%s"' % (re.escape(archive), re.escape(archive)), fetch) is not None,
          "fetch_build_inputs.ps1 downloads " + archive)

# ---- LibreDWG: one version and one hash everywhere it is named
_n, archive, sha, _f = tools["libredwg"]
version = re.search(r"libredwg-([\d.]+)-win64", archive).group(1)
source, notice = read("scripts", "tool-licenses", "libredwg", "SOURCE.txt"), read("NOTICE.txt")
check(tuple(map(int, version.split("."))) >= (0, 15), "LibreDWG is 0.15 or newer (0.14 has published memory faults)")
check(archive in source and sha in source and "LibreDWG %s " % version in source, "SOURCE.txt names the shipped build")
src = re.search(r"libredwg-%s\.tar\.xz\s*\n\s*\(sha256 ([0-9a-f]{64})\)" % re.escape(version), source)
check(src is not None and src.group(1) in notice and "libredwg-%s.tar.xz" % version in notice
      and "LibreDWG %s " % version in notice, "NOTICE.txt names the same version and source archive")

# ---- packages that are one program move together
packages = {r[0]: r[1] for r in rows("engine-packages.txt")}


def together(*names):
    got = {packages.get(n, "none").split("-")[0] for n in names}
    check(len(got) == 1 and "none" not in got, "one version: " + ", ".join(names))


together("gdal313-runtime", "gdal", "python3-gdal", "gdal-hdf5", "gdal-mss", "gdal-sosi")
together("proj9-runtime", "proj", "proj-runtime-data")
together("curl", "curl-ca-bundle")
together("arrow-cpp", "python3-pyarrow")
check(not {"gdal-ecw", "gdal-mrsid", "gdal-oracle", "oci"} & set(packages), "no package of the excluded parts is fetched")

# ---- a stage can be made without Inno Setup, and elsewhere than dist\
build = read("scripts", "build.ps1")
check("[switch]$StageOnly" in build and build.index("if ($StageOnly)") < build.index("& $Iscc"),
      "build.ps1 -StageOnly stops before Inno Setup")
print("FAILED" if bad else "all passed")
raise SystemExit(1 if bad else 0)
