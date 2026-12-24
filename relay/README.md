# Biruni Relay (`relay.biruni-gis.com`)

Minimal Cloudflare Worker + Durable Object WebSocket relay for the Biruni bridge fallback ladder.

## Free-tier note and fair-use budget
- One hub object (`HubDO` named `"hub"`) serves all rooms in memory. No logging of topics or addresses.
- `ROOM_PER_HOUR` (`600`): each room has a token bucket refilling at `600` messages/hour (one share per 4 sockets, at most 8 shares, so a bigger team gets more); when it is empty the room is blocked for 10 minutes and joins/messages close with `1013`. Inside a room one socket may use at most half of the hourly share (never less than 300): a flooding socket is closed alone and the room carries on.
- `DAY_BUDGET` (`1600000`): total accepted messages per UTC day across the hub; above the budget every message and join closes with `1013` until the UTC day changes. New rooms are refused from 85% of the budget on, so rooms that already exist keep working to 100%.
- At any limit the client backs off for up to 10 minutes (close code `1013`), and the other levels of the ladder carry on.

## Abuse limits per network (no address is stored)
- The Worker reads `CF-Connecting-IP`, cuts IPv6 to its /64 and hands that to the hub in a header (`X-Biruni-Ip`, always overwritten; a header from the caller never gets through). The hub turns it into the first 16 hex characters of `SHA-256(daily random key | network)`. The key is kept in the object's storage as `salt:<utc day>` and older keys are deleted. The code lives only in memory and in each socket's attachment (so it survives hibernation); it is never logged and never written to storage. It cannot be turned back into an address without the day's key.
- Per network: at most 48 open sockets, 30 new rooms per hour, and 1/16 of `DAY_BUDGET` messages per day; over any of them the join or message closes with `1013`. These per-network counters are in memory only: they start again when the object hibernates (which needs every socket idle).
- Replay (the last 60 seconds for a socket that joins late) is bounded by bytes: at most 8 messages and 256 KB per room, and 24 MB for the whole hub; the oldest goes first, and a dropped message frees its text at once, so the bytes counted are the bytes held. Expired messages are removed on every join and message (up to 20 rooms per call, round robin); the object keeps no timer, so it can hibernate.

## What survives a hibernation
The day's message count and the blocked rooms are written to the object's storage (`snap`, a few hundred bytes) every 256 accepted messages, when the UTC day changes, and when a room becomes blocked, and are read back when the object wakes. So the daily budget and a room block are not reset by a hibernation, except for at most 255 messages.

## Mailbox (organization relays with R2)
- `/v` answers `{"rel":4,"mb":<bool>}` (`rel` 3 = per-network limits, byte-bounded replay, persisted counters, mailbox caps; 4 = a dropped replay message also frees its memory).
- `POST /mb/sign` is refused (`411` no declared length, `413` over 1 KB) before the body is read. `PUT /mb/rc/...` checks the token first, then the declared length (at most 256 KB), and reads at most that much.
- Quotas on `/mb/sign`: at most 1000 objects and 2 GB per device, and about 2000 objects per room; over, the answer is `429` with `Retry-After: 3600`.

## Deploy
Organizations that want an unbudgeted relay of their own can deploy the same bundle (`org_relay_worker.js`) from Biruni's one-click dialog; the dialog sets `ROOM_PER_HOUR` (1200 by default) and `DAY_BUDGET` (1000000 by default) and tells the owner to set a Cloudflare usage notification. Redeploy Biruni's own relay with `scripts\deploy_relay.ps1` (exact wrangler from `package-lock.json`, installed with `npm ci --ignore-scripts`; a Cloudflare token made for this script only). After every change in `hub.js` or `worker.js` run `engine\bin\python-qgis.bat scripts\build_org_relay.py` so `org_relay_worker.js` matches.
