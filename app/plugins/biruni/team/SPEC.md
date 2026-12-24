# Team rooms through a shared folder (`team/folder.py`, `team/drive_ui.py`)

A room's changes, joins, and code rotations can travel through any shared folder (Google Drive for desktop,
OneDrive, Dropbox, a NAS/SMB share, or a USB stick) without the host and members ever being online at the same
time.

## Layout

`<parent>/biruni-room-<tag16>/`

- `room-<epoch:04d>-<maker8>.bpr` — marker, sealed with the room key (`biruni-room-marker-1`) and signed by
  the host (its body carries the maker's `rank`). Stops silent re-creation when a folder is deleted or binned.
  The maker's id is in the name so that two members who take the room at the same moment write two files, not one
  over the other. `room-<epoch:04d>.bpr` (no maker) is written too, but only when no file of that name exists:
  computers of version 0.4.1 read only that name.
- `d-<member id>/` — one subfolder per computer, written by that computer only:
  - `head-<n:06d>.bph` — write-once, sealed and signed index of `{name: sha256}` and host `from` sequence.
  - `snap-<hi:08d>-<part:02d>.bpf` — write-once snapshot of the last `DOWN_KEEP` (20,000) entries.
  - `<seq:06d>-<sha12>.bpf` — write-once envelopes of pigeon packs (`up` from members, `down` from host).
  - `join-<n:06d>.bpj` — sealed, signed join (or `rebase`) request written by a joining/behind computer.
  - `base-<pkg_id:12>-<i:04d>.bpb` — 8 MiB chunks of a vectors-only zip base package (at most 2 GB total, extra
    vector layers capped at 100 MB, rasters omitted), sealed with a random `pkg_key`.
  - `welcome-<joiner16>-<n:04d>.bpw` — `box_seal`ed to the joiner's X25519 `xpub` and signed by the host,
    carrying `pkg_key` and `room_info` (or `"refused"`).
  - `rekey-<at>.bpk` — sealed with the old room key (`biruni-room-rekey-1`) and signed by the host, carrying
    `box_seal`ed new-code boxes for active members; kept 90 days.

## Security

- **Folder access without the code:** sizes, times and ids only. It can delete, hold back or replay, but cannot
  read, forge, or even ask to join.
- **Code and folder access, but not approved:**
  - it can read the marker, the join requests (names and public keys), the heads and the stream packs, up to the
    last 20,000 changes;
  - it cannot read the base data, whose key is sealed only to approved members' keys;
  - it cannot write, because it is not in the roster.
- So approval protects the base data, and later changes are protected by the code alone. Give the code only to
  people you would approve.
- A removed member keeps what it already received. Change the code, and unshare the folder in Drive.
- The host right is checked by every computer against the owner's signature (`rules.may_host`). A computer that
  makes itself host without it is followed by nobody.

## Data-entry right and locked fields (`rules.py`, `hub.py`, `node.py`)

- **Data-entry right (`data`):** Members with `"data"` on a layer can edit attributes of existing features only.
  `Hub.decide_op` refuses adds (`cur is None`), deletes (`kind == "del"`), and geometry changes (compared against
  the host's current `cur` via `features.same_geometry`, never against `op["base"]`), pins `result["g"] = cur["g"]`,
  and skips shared-node propagation. Schema changes (`kind == "field"`) from any non-host member are refused
  regardless of right (`"only the host changes fields"`). On the member's computer, `_shape_guard` undoes
  geometry/add/delete edits in the edit buffer.
- **Locked fields (`field_locks`):** Stored in `ROOM_SETTINGS` as `{layer_key: {"doc", "sig"}}` signed by a rank-0
  owner (`rules.make_field_lock` / `rules.locked_fields`). `Hub.decide_op` (for rank != 0, including a host by
  host-grant) refuses any change to a locked field on an existing feature (`"locked field: <name>"`), and on a new
  feature clears locked fields to `None` unless empty or within the author's own signed number range
  (`rules.in_ranges`). `Hub.local` reverts changed locked fields when a rank != 0 host edits locally.
  `_apply_field_locks` sets locked fields read-only in the layer's edit form config for rank != 0.
- **Limits:**
  - The read-only form and the shape guard are a courtesy, and the host's decision is the guarantee.
  - Only the owner, while hosting, sets locks.
  - Renaming a locked field drops its lock.

## Direct peer apply (`lww.py`, `peer.py`, `rules.py`, `hub.py`, `folder.py`)

- **Mode:** `peer_apply` (`rules.PKEY`) is an owner-signed room setting (`rules.make_peer_apply` / `rules.peer_apply`).
  Off by default for existing and LAN rooms; turned on automatically only when the owner creates the folder in the
  Google Drive wizard.
- **LWW & HLC:** Every field (`"a:<field>"`), the whole geometry (`"g"`), and the tombstone (`"del"`) are LWW
  registers stamped `(l, c, author, uid)` with `l` in ms and `c` as HLC counter. A feature is alive iff it has no
  tombstone or `max(non-del stamps) > tombstone`; dead values live in `lww_dead` so a newer edit revives all last
  values.
- **Future clocks:** Ops with `l > wall_ms + 300_000` wait in `peer_wait` (`"future"`) without advancing HLC.
- **Host authority:** Peers verify signatures (`Hub._signed`) and `rules.check_op` before applying. The host decides
  the authoritative stream and publishes `<uid>:x` corrections stamped `[l, c+1]` when refusing an op peers may have
  applied (or when refusing held deletes).
- **Limits:**
  - A correction is stamped just after the refused op, so an older in-flight legitimate edit of the same field loses
    to it.
  - A clock that is behind loses until that computer reads a teammate's edit, which lifts it through the HLC.
  - A removed member's undelivered work is dropped, as today.
  - Computers on an older version follow the host only.

## Two hosts at the same epoch (`folder.py`: `read_marker`, `_scan`)

Two members with the host right can take the room at once (neither has seen the other's marker), both at epoch
N+1. Every computer reads the markers the same way and gets the same answer:

1. the newest epoch with a valid marker (signed by a roster member who is not removed);
2. among the markers of that epoch, the earlier in the join order (the maker's `rank` in the roster; the rank the
   marker carries when there is no roster), then the smaller maker id;
3. a host reading a marker of ANOTHER maker at its own epoch counts it only when that maker may host (the owner's
   signed list). A member without the right cannot make a host step down by writing one.

The host that loses takes the same path as at a later epoch (`_apply_takeover`): it becomes a member of the winner,
replays its own changes since the winner's starting point and its outbox, and rebuilds its copy from the winner's
base package. Nothing it did is lost. Computers of version 0.4.1 see only the legacy file name, i.e. whoever wrote it
first: in this rare case (two hosts at one epoch AND a 0.4.1 follower) the follower may follow the first writer
instead of the winner, and meets the winner at the next change of host.

A big first package (up to 2 GB) is zipped into a file in `.biruni/team/stage/`, read 8 MB at a time, sealed part by
part (each part waits in a file until the worker moves it into the folder), and unpacked the same way: the highest
memory is a few parts, whatever the size of the project.

## When a computer may take the room (`node.py`: `takes_over`, `_on_found`)

A member never makes itself host when its address is a link or https (it reached the host from outside), the room is
external, the folder carrier has not given it the right, it reaches no relay, it is on another network than the one it
joined from, or it still has entries not written into its files. It keeps its changes and keeps looking. Between two
hosts that meet, the epoch decides first, then the join order (`finder.host_key`; `ORDER` in the announcement says a
host follows this). The team room window no longer offers members outside the network: they use the Drive folder.
Rooms already external keep their link.

A layer file that another program holds is not written: the host answers `wait` (the author keeps the change and
sends it again), a member keeps the entry aside and applies it when the file is free. `refused` is only for what the
file will never take.

The owner key (`session.export_owner_key`) is this computer's room identity under a password; loading it on a new
computer lets that computer go on hosting.

## Reaching a room from outside the office (`link.py`, `finder.py`, `hub.py`)

No server of ours and no account. The hosts' and members' hidden Chromium pages meet through the public signalling
relays (Nostr, MQTT, and Biruni's own relay) under a meeting name made from the room key, and carry the room's
sealed requests over a WebRTC channel; ntfy is only a last step.

- **The pages.** A page is served over **https** on 127.0.0.1 with this computer's own certificate (as the photo
  bridge does); the relay of ours takes pages of that origin only (`LOCAL_ORIGIN_RE`). The page's own socket to the
  program is a plain `ws://127.0.0.1` (a page may reach a loopback address). The address of a page carries
  `side=h|m`, `nt=0` (no ntfy as a relay) and the plain port `w`.
- **Host side / member side.** The host's page is the host side of the relays (5 Nostr + 3 MQTT, our own relay at
  once). A member's page is a phone's: 3 Nostr + 2 MQTT, our own relay only when the direct link has not opened in
  10 s, closed again once it has worked for a minute. A member's link never acts as a host towards the relays.
- **Finding the host.** `finder.Finder`: the local network (each round), then `who` / `here` over the relays, then
  ntfy. A member's page sends `who` (a random id); a host's page passes it to the program, which answers with
  `hub.where(url=...)` - the signed announcement a LAN answer carries - and the page sends it as `here`. The member
  checks the signature against the roster as it does any announcement. The relays are asked after pauses of 5 s
  doubling to 2 min. ntfy is read only after **60 s in which nothing answered**, then after pauses of 30 s doubling
  to 15 min; any answer starts the minute again. A room that is not open to the outside (no `external` setting) asks
  neither. A host that is only looking for another host asks the local network, and the relays too when its room is
  external.
- **What the host leaves on ntfy.** The address is no longer published every 4 minutes: once when the room is opened
  to the outside, then once an hour (`node.PUBLISH_S`).

### Who can meet whom

| Host | Member | How they meet |
|---|---|---|
| 0.4.1 | 0.4.1 | ntfy (the host posts every 4 minutes; the member reads) |
| new | new | `who` / `here` over the relays; ntfy only after a silent minute |
| new | 0.4.1 | ntfy only: the new host posts once at the start and once an hour, and a 0.4.1 member accepts an address only while the message is no more than 10 minutes old (`wire.MAX_AGE`), so it finds the host for ten minutes after each post - **not between them**. The member goes on following the host it has; it cannot find a new one in the hours between posts. A room with 0.4.1 members that has to be found from outside at any hour needs the host to be the 0.4.1 version, or those members to update. |
| 0.4.1 | new | the new member asks the relays (no answer from a 0.4.1 host), and after a silent minute reads ntfy, where the old host posts every 4 minutes: found after the silent minute (about 62 s). Joining waits up to 75 s for this. |

Everything else is compatible both ways: the room's requests, the sealing and the announcement's fields are those of
0.4.1; a `who` is a new message type that 0.4.1 pages ignore; a 0.4.1 member's page is a host-side page of the relays
(more connections than the new ones), which only costs the relays.

### Limits (a room can be reached by whoever has its code)

- **A host's page** (`link.py`): 64 connections at once; 5 offers a second (the rest are dropped); a connection that
  has not opened in 20 s is closed; `who` is answered once per question id and 5 a second; offers longer than 30 KB
  are ignored.
- **The program behind it:** per peer at most 4 unfinished messages and 96 MB announced for them (256 MB for all
  peers); a message that grows past its announced size is dropped at once; at most 32 requests of one peer being
  answered (429 over that), by a pool of 256 threads.
- **The host's server** (`hub.py`): 256 join nonces (the oldest go), 32 people waiting for the host's answer (the
  next ones are told `waiting` again, as every version understands), 120 hellos a minute from one address (the
  loopback, where every member of a link comes from, 2000), 400 requests waiting for the main thread (503 over
  that), 500 changes in one push (413).
- **A removed member** whose pull was waiting gets 401 and no changes.

### The clock

A message older or newer than 10 minutes is refused with an empty 403 (the answer says nothing to a stranger). The
member compares its own clock with the host's `Date` header (over a link, the host's `Date` comes as `X-Host-Date`);
when they are further apart than 9 minutes it says "the clock of this computer is wrong" instead of "HTTP 403". The
host's answer is unchanged, so 0.4.1 members are not affected.
