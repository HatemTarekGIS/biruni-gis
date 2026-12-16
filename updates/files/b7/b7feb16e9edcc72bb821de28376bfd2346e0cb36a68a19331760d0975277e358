"""Priorities for actions already available in this menu."""


def next_keys(available, *, modified=False, selected=False, memory=False, broken=False):
    order = []
    if broken:
        order.append("repair")
    if modified:
        order.extend(("save", "review"))
    if selected:
        order.extend(("selection", "export"))
    if memory:
        order.append("permanent")
    order.extend(("table", "zoom", "editing"))
    return [key for key in order if key in available][:3]
