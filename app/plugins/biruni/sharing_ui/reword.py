"""At most 25 old sentences and their plain replacements (lane C); the integrator applies them by hand.

Each row: (file under app/plugins/biruni, old English sentence, new English sentence). Each old sentence is one whole
tr() string that stands once in its file. Values and behaviour do not change. ways/failures.py knows both the old and
the new wording of the sentences it listens for."""

TABLE = (
    ("field_photos/dock.py",
     "Phone anywhere - fixed code, nothing to set up (Biruni bridge)",
     "Phone anywhere (recommended)"),
    ("field_photos/dock.py",
     "Phone anywhere - my own fixed address (Cloudflare tunnel)",
     "Phone anywhere, through my own address (advanced)"),
    ("field_photos/dock.py",
     "Phones can send through Google Drive only with the Biruni bridge. Photos already in the office's folder are "
     "still received.",
     "Phones can send through Google Drive only with «Phone anywhere (recommended)». Photos already in the office's "
     "folder are still received."),
    ("field_photos/dock.py",
     "Makes a new code for the bridge. Phones that scanned the old one can no longer send to this computer.",
     "Makes a new code. Phones that scanned the old one can no longer send to this computer."),
    ("field_photos/dock.py",
     "No relay can be reached. Check this computer's internet connection.",
     "This computer is not connected to the internet now. Phones keep what they take and send it later."),
    ("field_photos/dock.py",
     "The bridge stopped ({e}). Press Stop, then «Start receiving photos».",
     "The connection stopped ({e}). Press Stop, then «Start receiving photos»."),
    ("live_share/dock.py",
     "No relay can be reached. Check this computer's internet connection.",
     "This computer is not connected to the internet now. Viewers cannot reach the map until it is."),
    ("live_share/dock.py",
     "A viewer's network did not allow a direct link. They can try another network or Wi-Fi.",
     "A viewer's network did not allow a direct link. Send a map link instead; it opens on every network."),
    ("live_share/dock.py",
     "Only layers that are on the map are shared, and only those you chose if you made a choice. Stopping, or closing "
     "the project, ends the link for everyone. A few networks block direct links; a viewer on one of them can try "
     "another network or Wi-Fi.",
     "Only layers that are on the map are shared, and only those you chose if you made a choice. Stopping, or closing "
     "the project, ends the link for everyone. A few networks block direct links; send a viewer on one of them a map "
     "link instead."),
    ("team/dock.py",
     "Directly with this computer: instant, and it must stay on",
     "Same office network: instant, and this computer must stay on"),
)
