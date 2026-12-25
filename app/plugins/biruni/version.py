APP_NAME = "Biruni GIS"
VERSION = "0.11.0"
# GitHub "owner/name" of the public repository; empty disables update checks
# and problem-report links until the repository is published.
REPO = "HatemTarekGIS/biruni-gis"
# Public project page.
HOMEPAGE = f"https://github.com/{REPO}" if REPO else ""
# Voluntary donations to Biruni (GitHub Sponsors). Empty hides the "Support Biruni" entries until the
# sponsors profile is approved; Biruni stays free either way.
SPONSOR_URL = ""
# Updates of Biruni's own code (update/client.py, scripts/publish_update.py): where the signed list is, and the
# public half of the key that signs it. A list signed with any other key is refused.
UPDATE_URL = "https://biruni-gis.com/updates/"
# The list's file name there. "manifest" is the one read by versions up to 0.5.0, which download one file at a time: it can
# name a small step that only brings the faster downloader (scripts/publish_update.py --step).
UPDATE_LIST = "latest"
UPDATE_KEY = "ece4cf1d6f94010b495c5f537698205a7e83f56397508223d1e9047e5bf0c461"
# Keys that may sign an update list (update/client.py, update/boot.py): the first is UPDATE_KEY, the one old copies of
# Biruni know and the publisher's legacy signature file uses. A second line - the public half of an offline spare key
# that was made beforehand - is added here in a release; with it, a lost or leaked key can be replaced by an update
# instead of a reinstall (rules for it: scripts/publish_update.py). Keep the strings in quotes on their own lines:
# update/boot.py reads this file as text to know which keys to trust before anything of Biruni is imported.
UPDATE_KEYS = (
    UPDATE_KEY,
    "f920067c96005baf8fefbeef7258569ae52feecd15dfce051cb253fda6dd222a",   # the spare, kept off this computer
)
# Public halves of keys that were lost or leaked: a list signed by one of them is refused whatever else signed it.
UPDATE_KEYS_REVOKED = (
)
# Keys that sign the pages of the website the phones open (secure/door.py). Empty: UPDATE_KEYS are used.
SITE_KEYS = (
)
