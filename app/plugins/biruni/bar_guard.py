"""Keeps the buttons of the message bar alive for as long as they are on the screen.

A button in a message (``bar.createMessage`` + ``clicked.connect(lambda: ... bar.popWidget(item))``) is held by the
message, the message by the bar's Python wrapper, and that wrapper only by the button's own handler: a closed circle.
The bar itself is made by the engine (C++), so nothing else in Python refers to its wrapper, and when Python's cycle
collector runs, it clears the handler although the button is still on the screen. The next click then runs a function
that is already empty: an access violation in "<lambda>, line ???", the whole program gone. Deferring or queueing the
handler does not help (the handler itself is what was cleared); it takes minutes to hours, until a collection.

One lasting reference to the wrapper opens the circle for every message, Biruni's and other plugins' alike.
"""
_held = []


def hold(iface):
    """Refer to the main window's message bar until the process ends (never dropped: a plugin reload does not put a
    message still on the screen at risk)."""
    bar = iface.messageBar()
    if bar is not None and not any(b is bar for b in _held):
        _held.append(bar)
    return bar
