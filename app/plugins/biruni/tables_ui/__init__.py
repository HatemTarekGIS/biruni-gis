"""Attribute table styling, installed by surfaces."""


def install(plugin):
    from .watch import Watch
    return Watch(plugin).teardown
