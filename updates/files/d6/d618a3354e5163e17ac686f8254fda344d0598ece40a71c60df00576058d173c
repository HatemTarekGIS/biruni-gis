# Publish My Map (pubmap/)

A map that opens in any browser while the publisher's PC is off. No Biruni server takes part, and nothing costs money.

| File | Role |
|---|---|
| `build.py` | layers + chosen columns -> the parts of the file |
| `pack.py` | the `.bmap` file: encryption, signature, the link |
| `maps.py` | this PC's record of published maps (key protected with DPAPI) |
| `gdrive.py` | the publisher's Google Drive: sign in, upload, share by link, pause, remove |
| `dialog.py` | the window |
| `page.py`, `web/` | the static viewer, https://map.biruni-gis.com/ |

## The file
    "BMAP1\n"  u32 header length  header  AES-256-GCM ciphertext
    header (readable by a host): v, id (random), rev, n (nonce)
    plaintext: Ed25519 signature (64)  u32 index length  index (JSON)  map.pmtiles  attrs.json.gz
- The header is the associated data; the signature covers the header and the SHA-256 of what follows it.
- Limit 25,000,000 bytes, checked by both sides. Detail is lowered (zoom 16 down to 12) before a map is refused.
- `attrs`: `{layer id: {fields, rows: [[fid, [w, s, e, n], values...]], g: [a short fingerprint of each shape]}}`.

## The link
`https://map.biruni-gis.com/#f=<Drive file, optional>&k=<key>&p=<first 32 hex digits of the signer's public key>`
Browsers do not send what follows `#`. Whoever has the link can read the map, but cannot forge one for it.

## What is never published
Only chosen columns. Columns whose name or values look personal start unchosen. Labels and legend texts are values too:
they are left out when their expression reads a column that was not chosen, or when that cannot be told (`eval`,
`attribute()`, `@feature`, other layers...). Features that the style does not draw are not published.
Not covered: geometry, layer names, the title, and colours themselves (a reader can tell classes apart).

## The viewer
- Everything in a file is untrusted: text goes in as text, styles are copied by an allow-list, unpacking is capped.
- Policy (`_headers`): own scripts only, no inline code; connections only to the site itself, to Google Drive's file
  service and, when the reader turns streets on, to OpenStreetMap.
- The copy kept on the device is the encrypted file. At most 20 maps or 200 MB, dropped after 30 days without use.
- Without WebGL the search and the details still work.

## Google Drive
Publisher (`gdrive.py`, `signin_page.py`): the browser opens https://drive.biruni-gis.com/desktop/ (repository
biruni-drive), which asks Google with the project's web client and posts the permission to this PC's loopback address.
Google's desktop client type needs a secret at the token address even with PKCE, so it is not used. Scope `drive.file`. The permission lives in memory for at most an hour; nothing is kept. The file has a name that says nothing,
is readable by link and not searchable. Every publish updates the same file, so the link stays, and deletes the older
revisions. Pause removes the link permission; remove deletes the file. 30 uploads a day for a map, 60 seconds apart.
With `BIRUNI_PUBMAP_FILE_ONLY` set the window only saves files.

Reader (`web/app.js`): the copy on the device at once; then one metadata request, at most every 10 minutes on opening
and 30 while visible; then one whole download when the revision is another. One download at a time across tabs, 20 an
hour and 60 a day for a browser, 3 failures a day for a map. A network that Google refuses is not tried again (pause of
40 minutes, doubling to 4 hours, cleared when the network changes): the reader may tap to try, or download by hand.
A newer version waits until the reader taps or opens the page again, and is compared with the one before it on the
device. "Not found" or trashed: the copy on the device is erased, the next time the page is opened with internet.

`config.json` `{key, driveEnabled, blocked: [SHA-256 of Drive file ids]}` is written on the host by `build.sh` from the
variables `DRIVE_KEY` and `DRIVE_ENABLED` and from `blocked.txt`. The key never enters this repository. Without it the
page works with files only.

## Not done yet
A password, a basemap inside the file, removing a copy from a device that never connects again (not possible).
