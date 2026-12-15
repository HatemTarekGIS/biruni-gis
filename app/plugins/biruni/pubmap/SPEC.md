# Publish My Map (pubmap/)

A map that opens in any browser while the publisher's PC is off. No Biruni server takes part, and nothing costs money.

| File | Role |
|---|---|
| `build.py` | layers + chosen columns -> the parts of the file |
| `pack.py` | the `.bmap` file: encryption, signature, the link |
| `maps.py` | this PC's record of published maps (key protected with DPAPI) |
| `dialog.py` | the window |
| `page.py`, `web/` | the static viewer, https://map.biruni-gis.com/ |

## The file
    "BMAP1\n"  u32 header length  header  AES-256-GCM ciphertext
    header (readable by a host): v, id (random), rev, n (nonce)
    plaintext: Ed25519 signature (64)  u32 index length  index (JSON)  map.pmtiles  attrs.json.gz
- The header is the associated data; the signature covers the header and the SHA-256 of what follows it.
- Limit 25,000,000 bytes, checked by both sides. Detail is lowered (zoom 16 down to 12) before a map is refused.
- `attrs`: `{layer id: {fields, rows: [[fid, [w, s, e, n], values...]]}}`.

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
- Policy (`_headers`): own scripts only, no inline code; connections only to the site itself and, when the reader turns
  streets on, to OpenStreetMap.
- The copy kept on the device is the encrypted file. At most 20 maps or 200 MB, dropped after 30 days without use.
- Without WebGL the search and the details still work.

## Not done yet
Reading from and uploading to Google Drive (one whole-file download per revision, no retries when Google blocks a
network, a manual download instead, copies erased when the map is removed), a password, a basemap inside the file.
