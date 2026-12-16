"""Offscreen inspection without traversing engine-owned menus."""
import gc
from time import perf_counter


def rows(menu):
    for action in menu.actions():
        if hasattr(action, "menu_row"):
            yield action
            if action.menu_row.children:
                yield from rows(action.menu())


def trigger(action):
    for _ in range(3):
        gc.collect()
    action.trigger()


def timings(menu, count=50):
    samples = []
    for _ in range(count):
        start = perf_counter()
        menu.aboutToShow.emit()
        samples.append((perf_counter() - start) * 1000)
    return samples
