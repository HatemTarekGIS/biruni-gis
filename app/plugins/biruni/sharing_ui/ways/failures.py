"""Why a way did not work (lane C): the reasons and their one sentence (plan section 6.3).

choose.after_failure knows: the BLOCKING reasons of choose.py (nothing else is offered), "p2pfail" for live_view;
every other reason gives the next way of the purpose."""


def reason_of(signal):
    """-> the reason key of a signal of an old tool (an event, an error code, an exception)."""
    raise NotImplementedError


def sentence(reason):
    """-> the sentence shown for it."""
    raise NotImplementedError
