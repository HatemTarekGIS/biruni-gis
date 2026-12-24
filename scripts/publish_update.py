r"""Publish an update of Biruni's own code: only what changed reaches the users (app/plugins/biruni/update/).

Writes into SITE/updates/ (the gh-pages checkout, served at version.UPDATE_URL):
  manifest.json       every file of app/plugins/biruni with its SHA-256 and size, the version, notes, "seq" (the
                      publishing time in unix seconds, always higher than the one before) and "expires" (seq + 45 days)
  manifest.sig        the Ed25519 signature (hex) of the FIRST --key over the raw manifest bytes - what every Biruni
                      that has the updater reads, and the only signature a list without "seq" ever had
  manifest.sigs       {"sigs": [{"k": first 16 hex of the key, "s": hex}]}: one entry for every --key, each over
                      b"biruni-update-1\n" + the manifest bytes. A Biruni accepts the list when any entry verifies
                      with a key it trusts (version.UPDATE_KEYS) that is not revoked (version.UPDATE_KEYS_REVOKED)
  files/ab/<sha256>   each file once, by its SHA-256 (a file already there is not written again)
  manifest-<version>.json, a copy kept
  latest.json / .sigs / .sig   the same three files for the versions after 0.5.0 (version.UPDATE_LIST), which download
                      several files at once. Normally both lists name the same version. With --step FOLDER, manifest.* names the
                      code in FOLDER instead: a small version that only brings the faster downloader to copies up to 0.4.1.
                      Both lists always carry the same "seq": a copy that goes from one to the other, or back after an
                      update that did not start, refuses a list with a lower one. Copies of 0.5.0 itself read manifest.*:
                      while a step is there they see nothing new, so a later release goes out without --step.

Bump VERSION in app/plugins/biruni/version.py first: a version not newer than the one published is refused

--refresh is for a list that is about to expire: it signs the ALREADY PUBLISHED file map again with a new "seq" and
"expires" (each list its own, so a step stays a step). No file is taken from the source tree; only its version.py is
read for the trusted keys, and the published list must verify with one of them first.

A normal publish refuses a plugin folder in a git work tree that has uncommitted or untracked files (every file of the
folder reaches every user); --allow-uncommitted publishes it anyway.

The key file (default _secrets/update-signing.key) is read by secure.crypto.load_signing_seed: the plain hex file used so
far works exactly as before, with no question asked; a protected file (BKS1, made with --protect-key) asks for its
passphrase. Every key used must have its public half in UPDATE_KEYS of the version.py being published, the first one
must be UPDATE_KEY, and none may be in UPDATE_KEYS_REVOKED.

Rotating or replacing a key (do it while the old key still works, or Biruni copies already installed cannot follow):
  1. Make a spare key on another computer (--new-key --key PATH) and keep it offline. Its public half goes into
     UPDATE_KEYS of version.py in a normal release signed with the old key: from then on every updated Biruni trusts it.
  2. If the first key is lost or leaked: put its public half in UPDATE_KEYS_REVOKED and publish a release signed with
     the spare key (--key SPARE only, with UPDATE_KEY moved to the spare in version.py). Copies that never saw the
     revocation still trust the old key until they take that release, so sign it with BOTH keys when the old key is
     still in your hands, and with the spare alone when it is not: those copies then need the next installer.
  3. A copy refuses a list whose "seq" is lower than one it has seen, so never lower the clock, and never publish with
     a key that is revoked.

usage:
  engine\bin\python-qgis.bat scripts\publish_update.py SITE --notes-ar "..." --notes-en "..."
  engine\bin\python-qgis.bat scripts\publish_update.py SITE --refresh --notes-ar "..." --notes-en "..."
  engine\bin\python-qgis.bat scripts\publish_update.py SITE --key KEY1 --key KEY2 --notes-ar "..." --notes-en "..."
  engine\bin\python-qgis.bat scripts\publish_update.py SITE --step FOLDER --notes-ar "..." --notes-en "..."
  engine\bin\python-qgis.bat scripts\publish_update.py --new-key      (once: makes the key, prints the public half)
  engine\bin\python-qgis.bat scripts\publish_update.py --protect-key [--key PATH]   (asks for a passphrase twice and
                                                                      replaces the plain key file with a protected one)
"""
import argparse
import datetime as dt
import getpass
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PLUGIN = os.path.join(ROOT, "app", "plugins", "biruni")
KEY = os.path.join(ROOT, "_secrets", "update-signing.key")
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))
os.environ.setdefault("BIRUNI_NO_UPDATES", "1")   # this script uses the code as it is in the repository

from biruni.secure import crypto  # noqa: E402
from biruni.update import boot, client  # noqa: E402


def new_key(path):
    if os.path.exists(path):
        sys.exit(f"{path} exists already: a new key would make every Biruni refuse the updates signed with it")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    seed = os.urandom(32)
    with open(path, "w", encoding="ascii") as f:
        f.write(seed.hex() + "\n")
    print("key written to", path)
    print("public key (put it in version.py as UPDATE_KEY):", crypto.public_key(seed).hex())


def protect_key(path):
    """Replaces a plain hex key file with a protected one (asks for the passphrase twice). The new file is read back
    and must give the same public key before it takes the old one's place."""
    with open(path, encoding="ascii", errors="replace") as f:
        if crypto.is_protected_seed(f.read()):
            sys.exit(f"{path} is protected already")
    seed = crypto.load_signing_seed(path)
    first = getpass.getpass("New passphrase for the signing key: ")
    if len(first) < 10:
        sys.exit("use a passphrase of at least 10 characters")
    if getpass.getpass("Again: ") != first:
        sys.exit("the two passphrases differ: nothing was changed")
    tmp = path + ".new"
    with open(tmp, "w", encoding="ascii", newline="\n") as f:
        f.write(crypto.protect_seed(seed, first))
    if crypto.public_key(crypto.load_signing_seed(tmp, passphrase=first)) != crypto.public_key(seed):
        os.remove(tmp)
        sys.exit("the protected file did not read back: nothing was changed")
    os.replace(tmp, path)
    print("the key file is protected now. Keep an offline copy of the passphrase; publish_update.py asks for it.")


def pinned_keys(source):
    """(keys, revoked) of the version.py that is being published: the keys every installed Biruni will have."""
    with open(os.path.join(source, "version.py"), encoding="utf-8") as f:
        return boot.pins_from_text(f.read())


def read_list(out, name):
    """(version, seq) of a list that is published, ("", 0) when there is none."""
    path = os.path.join(out, name + ".json")
    if not os.path.isfile(path):
        return "", 0
    with open(path, encoding="utf-8") as f:
        m = json.load(f)
    return m.get("version", ""), m["seq"] if isinstance(m.get("seq"), int) else 0


def uncommitted(source):
    """The files of ``source`` that are not exactly as committed (changed, deleted, untracked or ignored by git but
    still shipped). [] for a folder outside any git work tree (a copy made for a step or a test)."""
    here = os.path.abspath(source)
    while not os.path.exists(os.path.join(here, ".git")):
        if os.path.dirname(here) == here:
            return []
        here = os.path.dirname(here)
    # python-qgis.bat starts with a PATH of the engine's own: git is also looked for where its installer puts it
    exe = shutil.which("git") or next((p for p in (os.path.join(os.environ.get(v, ""), "Git", "cmd", "git.exe")
                                                   for v in ("ProgramFiles", "ProgramW6432", "LOCALAPPDATA",
                                                             "ProgramFiles(x86)")) if os.path.isfile(p)), "git")

    def git(*args):
        r = subprocess.run([exe, "-C", source, "-c", "core.quotepath=off", *args], capture_output=True,
                           encoding="utf-8", errors="replace")
        return r.returncode, r.stdout

    try:
        status = git("status", "--porcelain", "--untracked-files=all", "--", ".")
        tracked = git("ls-files", "-z", "--", ".")
    except OSError:
        sys.exit("git was not found, so the folder cannot be checked: use --allow-uncommitted to publish it anyway")
    if status[0] or tracked[0]:
        sys.exit("git could not check the folder: use --allow-uncommitted to publish it anyway")
    bad = [line[3:] for line in status[1].splitlines() if line]
    bad += sorted(set(client.files_of(source)) - set(tracked[1].split("\0")))
    return list(dict.fromkeys(bad))


def put_blob(out, path, sha, size):
    """Copy a file into files/ under its sha. -> True when it was written. A blob left half-copied by an interrupted
    publish is written again: every user who needed it would fail its check for ever."""
    blob = os.path.join(out, "files", sha[:2], sha)
    if os.path.isfile(blob) and os.path.getsize(blob) == size and client.sha256_file(blob) == sha:
        return False
    os.makedirs(os.path.dirname(blob), exist_ok=True)
    shutil.copyfile(path, blob + ".part")
    os.replace(blob + ".part", blob)
    return True


def write_list(out, names, source, version, seq, seeds, pubs, notes, engine=""):
    """Put the files of ``source`` that are not there yet, and its signed list under every name of ``names``."""
    files, new, new_bytes = {}, 0, 0
    for rel, path in sorted(client.files_of(source).items()):
        if os.path.basename(path).startswith(boot.KEEP_NAMES):
            continue
        sha, size = client.sha256_file(path), os.path.getsize(path)
        files[rel] = [sha, size]
        if put_blob(out, path, sha, size):
            new += 1
            new_bytes += size
    manifest = {"format": client.FORMAT, "version": version,
                "published": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "seq": seq, "expires": seq + 45 * 86400, "notes": notes, "files": files}
    if engine:
        manifest["engine"] = engine
    sign_list(out, names, manifest, seeds, pubs)
    print(f"version {version}: {len(files)} files, {new} new ({new_bytes / 1e6:.2f} MB) in {out}; "
          f"seq {seq}, {len(seeds)} signature(s)")


def sign_list(out, names, manifest, seeds, pubs):
    version = manifest["version"]
    data = json.dumps(manifest, ensure_ascii=False, indent=0, sort_keys=True).encode("utf-8")
    sig = crypto.sign(seeds[0], data).hex()                    # the legacy signature: first key, raw bytes
    assert client.verify(data, sig, pubs[0])
    sigs = {"sigs": [{"k": pub[:16], "s": crypto.sign(sd, boot.SIG_PREFIX + data).hex()} for sd, pub in zip(seeds, pubs)]}
    for e, pub in zip(sigs["sigs"], pubs):
        assert boot.verify_manifest(data, json.dumps({"sigs": [e]}), "", [pub]) == "sigs"
    for name in names:
        with open(os.path.join(out, name + ".json"), "wb") as f:
            f.write(data)
        with open(os.path.join(out, name + ".sig"), "w", encoding="ascii") as f:
            f.write(sig + "\n")
        with open(os.path.join(out, name + ".sigs"), "w", encoding="ascii") as f:
            json.dump(sigs, f, indent=0)
    with open(os.path.join(out, f"manifest-{version}.json"), "wb") as f:
        f.write(data)


def published_list(out, name, keys, revoked):
    """The published list ``name`` after checking that one of Biruni's own keys signed it and that every file it names
    is whole: nothing else is ever signed again."""
    def read(suffix, default=None):
        try:
            with open(os.path.join(out, name + suffix), "rb") as f:
                return f.read()
        except OSError:
            return default

    data = read(".json")
    if not boot.verify_manifest(data, read(".sigs", b""), read(".sig", b"").decode("ascii", "replace").strip(),
                                keys, revoked):
        sys.exit(f"--refresh: {name}.json is not signed by a key of version.py: nothing was changed")
    manifest = json.loads(data.decode("utf-8"))
    for rel, (sha, size) in manifest["files"].items():
        blob = os.path.join(out, "files", sha[:2], sha)
        if not os.path.isfile(blob) or os.path.getsize(blob) != size or client.sha256_file(blob) != sha:
            sys.exit(f"--refresh: the published file of {rel} is missing or damaged: nothing was changed")
    return manifest


def refresh(out, seeds, pubs, keys, revoked, notes, engine):
    names = [n for n in ("latest", "manifest") if os.path.isfile(os.path.join(out, n + ".json"))]
    if not names:
        sys.exit("--refresh: nothing is published yet")
    lists = {n: published_list(out, n, keys, revoked) for n in names}       # all checked before any is written
    lists.setdefault("latest", lists[names[0]])
    lists.setdefault("manifest", lists[names[0]])
    seq = max(int(time.time()), *(m.get("seq", 0) + 1 for m in lists.values()))
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    newest = max(lists.values(), key=lambda m: boot.parse_version(m["version"]))
    for name, manifest in sorted(lists.items(), key=lambda kv: kv[1] is newest):   # the newest keeps its kept copy
        manifest = dict(manifest, seq=seq, expires=seq + 45 * 86400, published=now)
        if notes and lists[name] is newest:
            manifest["notes"] = notes
        if engine:
            manifest["engine"] = engine
        sign_list(out, (name,), manifest, seeds, pubs)
        print(f"{name}: version {manifest['version']} signed again, {len(manifest['files'])} files unchanged; "
              f"seq {seq}, {len(seeds)} signature(s)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("site", nargs="?")
    ap.add_argument("--notes-ar", default="")
    ap.add_argument("--notes-en", default="")
    ap.add_argument("--engine", default="", help="the oldest engine version this code runs on")
    ap.add_argument("--key", action="append", help="a signing key file; repeat for several (the first is the legacy "
                                                   "signer and must be UPDATE_KEY)")
    ap.add_argument("--new-key", action="store_true")
    ap.add_argument("--protect-key", action="store_true", help="protect the key file with a passphrase")
    ap.add_argument("--refresh", action="store_true", help="publish the current version again with a new seq/expires")
    ap.add_argument("--allow-uncommitted", action="store_true",
                    help="publish a folder with uncommitted or untracked files")
    ap.add_argument("--source", default=PLUGIN)
    ap.add_argument("--step", help="a folder of Biruni's code for manifest.*, the list that copies up to 0.5.0 read")
    ap.add_argument("--step-notes-ar", default="")
    ap.add_argument("--step-notes-en", default="")
    a = ap.parse_args()
    keyfiles = a.key or [KEY]
    if a.new_key:
        return new_key(keyfiles[0])
    if a.protect_key:
        return protect_key(keyfiles[0])
    if not a.site:
        ap.error("SITE is needed")
    seeds = []
    for path in keyfiles:
        try:
            seeds.append(crypto.load_signing_seed(path))
        except (OSError, crypto.CryptoError) as e:
            sys.exit(f"cannot read the key file {path}: {e}")
    pubs = [crypto.public_key(sd).hex() for sd in seeds]
    for source in filter(None, (a.source, None if a.refresh else a.step)):
        pinned, revoked = pinned_keys(source)
        if not pinned or pubs[0] != pinned[0]:
            sys.exit("the first key is not the one in version.py (UPDATE_KEY): Biruni would refuse the update")
        for pub in pubs:
            if pub in revoked:
                sys.exit("a key that is in UPDATE_KEYS_REVOKED cannot sign")
            if pub not in pinned:
                sys.exit("this key is not in version.py (UPDATE_KEYS): Biruni would refuse the update")
    out = os.path.join(a.site, "updates")
    notes = {k: v for k, v in (("ar", a.notes_ar), ("en", a.notes_en)) if v}
    if a.refresh:      # the published file map again: --source gives the trusted keys only, --step nothing
        return refresh(out, seeds, pubs, *pinned_keys(a.source), notes, a.engine)
    for source in filter(None, () if a.allow_uncommitted else (a.source, a.step)):
        bad = uncommitted(source)
        if bad:
            sys.exit(f"{len(bad)} uncommitted or untracked files in {source} would reach every user: "
                     f"{', '.join(bad[:5])}. Commit or remove them (or --allow-uncommitted).")
    version = boot.folder_version(a.source)
    (was_old, seq_old), (was_new, seq_new) = read_list(out, "manifest"), read_list(out, "latest")
    was = max(was_old, was_new, key=boot.parse_version)
    if was and boot.parse_version(version) <= boot.parse_version(was):
        sys.exit(f"version {version} is not newer than the published {was}: bump VERSION in version.py first")
    step = boot.folder_version(a.step) if a.step else ""
    if a.step:
        with open(os.path.join(a.step, "version.py"), encoding="utf-8") as f:
            if 'UPDATE_LIST = "latest"' not in f.read():
                sys.exit("the step does not read latest.json: copies that take it would stay there")
        if not boot.VERSION_RE.match(step) or boot.parse_version(step) >= boot.parse_version(version):
            sys.exit(f"the step ({step or 'no version'}) must be older than the version being published ({version})")
    seq = max(int(time.time()), seq_old + 1, seq_new + 1)     # always higher than before: a copy refuses a lower one
    write_list(out, ("latest",) if a.step else ("latest", "manifest"), a.source, version, seq, seeds, pubs, notes, a.engine)
    if a.step:
        step_notes = {k: v for k, v in (("ar", a.step_notes_ar), ("en", a.step_notes_en)) if v}
        write_list(out, ("manifest",), a.step, step, seq, seeds, pubs, step_notes, a.engine)


if __name__ == "__main__":
    main()
