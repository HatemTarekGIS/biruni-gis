r"""Download, verify and vendor the reader-only zxing-wasm barcode scanner assets.

Downloads the pinned npm tarball zxing-wasm@3.1.9 from registry.npmjs.org, verifies its
SHA-512 integrity from the npm registry metadata (and against the pinned digest), extracts:
  - zxing_reader.wasm       (package/dist/reader/zxing_reader.wasm)
  - zxing_reader.iife.js    (package/dist/iife/reader/index.js, unmodified IIFE reader glue)
  - LICENSE-zxing-wasm.txt  (package/LICENSE, MIT)
  - LICENSE-zxing-cpp.txt   (Apache-2.0 from the matching zxing-cpp GitHub commit)
writes VERSION.json with SHA-256 hashes and source URLs, and builds vendor/zxing/scan.js
from the vendored glue plus bridge.SCAN_WORKER_JS (for the LAN photo server).

Usage: engine\bin\python-qgis.bat scripts\vendor_zxing.py
"""
import base64
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import urllib.request

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))

from biruni.field_photos import bridge  # noqa: E402

PACKAGE = "zxing-wasm"
VERSION = "3.1.9"
REGISTRY_URL = f"https://registry.npmjs.org/{PACKAGE}/{VERSION}"
PINNED_INTEGRITY = "sha512-JcAPYEebzxAg739eg3d3x9CQEFFDL/kjeFExjAT976w2ULqdOz5spxSZhi+QC/Ge8vF6Q8jGHhNsjGtoNSeu/Q=="

WASM_MEMBER = "package/dist/reader/zxing_reader.wasm"
GLUE_MEMBER = "package/dist/iife/reader/index.js"
LICENSE_MEMBER = "package/LICENSE"
SHARE_MEMBER = "package/dist/es/share.js"

OUT_DIR = bridge.ZXING_DIR


def _fetch(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "BiruniGIS-vendor-zxing"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def _verify_integrity(data, integrity):
    if not isinstance(integrity, str) or not integrity.startswith("sha512-"):
        raise ValueError(f"unsupported integrity format: {integrity!r}")
    got = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode("ascii")
    if got != integrity:
        raise ValueError(f"tarball integrity mismatch: got {got}, expected {integrity}")


def _extract_member(tf, member_name):
    f = tf.extractfile(member_name)
    if f is None:
        raise FileNotFoundError(f"{member_name} not found in tarball")
    return f.read()


def _find_zxing_cpp_commit(share_text, glue_text):
    for text in (share_text, glue_text):
        m = re.search(r"\b([0-9a-f]{40})\b", text)
        if m:
            return m.group(1)
    raise ValueError("could not determine zxing-cpp commit hash from package")


def _find_embedded_wasm_sha256(glue_text):
    m = re.search(r"ZXING_WASM_SHA256\s*=\s*[`\"']([0-9a-f]{64})[`\"']", glue_text)
    if m:
        return m.group(1)
    m = re.search(r"\b([0-9a-f]{64})\b", glue_text)
    return m.group(1) if m else ""


def _write_bytes(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def main():
    meta = json.loads(_fetch(REGISTRY_URL).decode("utf-8"))
    if meta.get("name") != PACKAGE or meta.get("version") != VERSION:
        raise ValueError(f"unexpected registry metadata: {meta.get('name')}@{meta.get('version')}")

    dist = meta.get("dist") or {}
    tarball_url = dist.get("tarball") or ""
    integrity = dist.get("integrity") or ""
    if not tarball_url or not integrity:
        raise ValueError("registry metadata missing dist.tarball or dist.integrity")
    if integrity != PINNED_INTEGRITY:
        raise ValueError(f"registry integrity changed: got {integrity}, pinned {PINNED_INTEGRITY}")

    tgz = _fetch(tarball_url)
    _verify_integrity(tgz, integrity)
    tarball_sha256 = _sha256_hex(tgz)

    with tarfile.open(fileobj=io.BytesIO(tgz), mode="r:gz") as tf:
        wasm_bytes = _extract_member(tf, WASM_MEMBER)
        glue_bytes = _extract_member(tf, GLUE_MEMBER)
        wasm_license_bytes = _extract_member(tf, LICENSE_MEMBER)
        share_text = _extract_member(tf, SHARE_MEMBER).decode("utf-8")

    glue_text = glue_bytes.decode("utf-8")
    wasm_sha256 = _sha256_hex(wasm_bytes)
    embedded_sha = _find_embedded_wasm_sha256(glue_text)
    if embedded_sha and embedded_sha != wasm_sha256:
        raise ValueError(f"wasm sha256 {wasm_sha256} does not match package constant {embedded_sha}")

    cpp_commit = _find_zxing_cpp_commit(share_text, glue_text)
    cpp_license_url = f"https://raw.githubusercontent.com/zxing-cpp/zxing-cpp/{cpp_commit}/LICENSE"
    cpp_license_bytes = _fetch(cpp_license_url)
    cpp_license_text = cpp_license_bytes.decode("utf-8")
    if "Apache License" not in cpp_license_text or "Version 2.0" not in cpp_license_text:
        raise ValueError("downloaded zxing-cpp LICENSE does not look like Apache-2.0")

    os.makedirs(OUT_DIR, exist_ok=True)
    vendored = [
        (bridge.SCAN_WASM_NAME, wasm_bytes, tarball_url, WASM_MEMBER),
        (bridge.SCAN_GLUE_NAME, glue_bytes, tarball_url, GLUE_MEMBER),
        ("LICENSE-zxing-wasm.txt", wasm_license_bytes, tarball_url, LICENSE_MEMBER),
        ("LICENSE-zxing-cpp.txt", cpp_license_bytes, cpp_license_url, None),
    ]

    files_meta = {}
    for name, data, src_url, member in vendored:
        _write_bytes(os.path.join(OUT_DIR, name), data)
        entry = {
            "sha256": _sha256_hex(data),
            "bytes": len(data),
            "source_url": src_url,
        }
        if member:
            entry["tarball_path"] = member
        files_meta[name] = entry

    version_doc = {
        "package": PACKAGE,
        "version": VERSION,
        "registry_url": REGISTRY_URL,
        "tarball_url": tarball_url,
        "tarball_integrity": integrity,
        "tarball_sha256": tarball_sha256,
        "zxing_cpp_commit": cpp_commit,
        "files": files_meta,
    }
    version_path = os.path.join(OUT_DIR, "VERSION.json")
    with open(version_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(version_doc, f, indent=2, sort_keys=True)
        f.write("\n")

    # Build vendor/zxing/scan.js from the vendored glue for the LAN server route (/scan.js).
    worker_js = bridge.scan_worker_js()
    worker_path = os.path.join(OUT_DIR, "scan.js")
    with open(worker_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(worker_js)

    print(f"Vendored {PACKAGE}@{VERSION} (zxing-cpp {cpp_commit[:12]}) into {OUT_DIR}")
    for name, info in files_meta.items():
        print(f"  {name:26s} {info['bytes']:10d} bytes  sha256={info['sha256']}")
    print(f"  {'scan.js (generated)':26s} {len(worker_js.encode('utf-8')):10d} bytes")


if __name__ == "__main__":
    main()
