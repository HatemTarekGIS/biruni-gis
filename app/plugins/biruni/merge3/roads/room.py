"""Team rooms. The room's "mine" (the arriving change) is the engine's theirs, and the room's
"theirs" (what the file holds) is the engine's ours; the renaming happens here and nowhere else. Lane C."""


def merge_feature(base, mine, theirs, rules=None, mine_rank=99, theirs_rank=99):
    """-> (state, conflicts), exactly as team.merge.merge_feature."""
    raise NotImplementedError


def overwritten(regs, live, op, me_id):
    """-> [conflict item]; read-only; [] when nothing of mine was met."""
    raise NotImplementedError
