"""Biruni map status strip."""
from . import feed


def install(plugin):
    from .bar import Strip

    strip = Strip(plugin)
    try:
        strip.install()
    except Exception:
        strip.teardown()
        raise
    return strip.teardown
