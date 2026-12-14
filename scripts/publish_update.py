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

Bump VERSION in app/plugins/biruni/version.py first: a version not newer than the one published is refused
(--refresh publishes the same version again with a new "seq"/"expires", for a list that is about to expire).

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
    ap.add_argument("--source", default=PLUGIN)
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
    pinned, revoked = pinned_keys(a.source)
    if not pinned or pubs[0] != pinned[0]:
        sys.exit("the first key is not the one in version.py (UPDATE_KEY): Biruni would refuse the update")
    for pub in pubs:
        if pub in revoked:
            sys.exit("a key that is in UPDATE_KEYS_REVOKED cannot sign")
        if pub not in pinned:
            sys.exit("this key is not in version.py (UPDATE_KEYS): Biruni would refuse the update")
    version = boot.folder_version(a.source)
    out = os.path.join(a.site, "updates")
    old = os.path.join(out, "manifest.json")
    prev_seq = 0
    if os.path.isfile(old):
        with open(old, encoding="utf-8") as f:
            was_manifest = json.load(f)
        was = was_manifest.get("version", "")
        if isinstance(was_manifest.get("seq"), int):
            prev_seq = was_manifest["seq"]
        same = boot.parse_version(version) == boot.parse_version(was)
        if a.refresh:
            if not same:
                sys.exit(f"--refresh publishes the published version again ({was}); this source says {version}")
        elif boot.parse_version(version) <= boot.parse_version(was):
            sys.exit(f"version {version} is not newer than the published {was}: bump VERSION in version.py first")
    elif a.refresh:
        sys.exit("--refresh: nothing is published yet")
    files, new, new_bytes = {}, 0, 0
    for rel, path in sorted(client.files_of(a.source).items()):
        if os.path.basename(path).startswith(boot.KEEP_NAMES):
            continue
        sha, size = client.sha256_file(path), os.path.getsize(path)
        files[rel] = [sha, size]
        blob = os.path.join(out, "files", sha[:2], sha)
        if not os.path.isfile(blob):
            os.makedirs(os.path.dirname(blob), exist_ok=True)
            shutil.copyfile(path, blob)
            new += 1
            new_bytes += size
    seq = max(int(time.time()), prev_seq + 1)     # always higher than the list before: a copy refuses a lower one
    manifest = {"format": client.FORMAT, "version": version,
                "published": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "seq": seq, "expires": seq + 45 * 86400,
                "notes": {k: v for k, v in (("ar", a.notes_ar), ("en", a.notes_en)) if v},
                "files": files}
    if a.engine:
        manifest["engine"] = a.engine
    data = json.dumps(manifest, ensure_ascii=False, indent=0, sort_keys=True).encode("utf-8")
    sig = crypto.sign(seeds[0], data).hex()                    # the legacy signature: first key, raw bytes
    assert client.verify(data, sig, pubs[0])
    sigs = {"sigs": [{"k": pub[:16], "s": crypto.sign(sd, boot.SIG_PREFIX + data).hex()} for sd, pub in zip(seeds, pubs)]}
    for e, pub in zip(sigs["sigs"], pubs):
        assert boot.verify_manifest(data, json.dumps({"sigs": [e]}), "", [pub]) == "sigs"
    with open(os.path.join(out, "manifest.json"), "wb") as f:
        f.write(data)
    with open(os.path.join(out, "manifest.sig"), "w", encoding="ascii") as f:
        f.write(sig + "\n")
    with open(os.path.join(out, "manifest.sigs"), "w", encoding="ascii") as f:
        json.dump(sigs, f, indent=0)
    with open(os.path.join(out, f"manifest-{version}.json"), "wb") as f:
        f.write(data)
    print(f"version {version}: {len(files)} files, {new} new ({new_bytes / 1e6:.2f} MB) in {out}; "
          f"seq {seq}, {len(seeds)} signature(s)")


if __name__ == "__main__":
    main()
