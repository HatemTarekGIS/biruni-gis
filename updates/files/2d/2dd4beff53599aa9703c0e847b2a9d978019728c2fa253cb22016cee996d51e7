"""Vehicle tracking with one press: the connection to the phones (the field photos service carries it), the signed
"these phones are in vehicles" flag, and the QR code for the drivers. The office user needs to know none of the three.

The flag and the QR code belong to this computer, not to the project: phones of a photo team that is linked to the same
computer would be asked to send as vehicles too, so the user is asked first when there are such phones."""
from qgis.core import QgsProject

from ..i18n import tr

ANYWHERE = ("bridge", "own")      # the ways of connecting that work away from the office's Wi-Fi


def flag_on(fp):
    from ..field_photos import policy

    return bool(policy.load(fp._cert_folder()).get("veh"))


def is_on(fp):
    return fp is not None and getattr(fp, "server", None) is not None and flag_on(fp)


def set_flag(fp, on):
    """Write the flag into the signed policy; hours, exceptions and jobs of the office stay as they are."""
    from ..field_photos import policy

    cur = policy.load(fp._cert_folder())
    mode = cur["mode"] if not on or cur["mode"] not in ("off", "photo") else "live"   # those two never send a position
    if bool(cur.get("veh")) != bool(on) or mode != cur["mode"]:
        policy.set_policy(fp._cert_folder(), mode=mode, hours=cur["hours"], tz=cur["tz"], per_ids=cur["per"],
                          jobs=cur["jobs"], veh=bool(on))
    if getattr(fp, "server", None) is not None:
        fp.server.refresh_policy()


def other_phones(fp):
    """How many phones are already linked to this computer (a photo team, when the vehicle flag is off)."""
    try:
        return len(fp._get_presence().rows())
    except (OSError, ValueError, AttributeError, TypeError):
        return 0


def start(fp, ask):
    """-> "" when tracking runs, else what to tell the user (None: the user said no). ``ask(text)`` -> bool."""
    running = getattr(fp, "server", None) is not None
    near = running and fp.mode.currentData() not in ANYWHERE
    if not flag_on(fp):
        n = other_phones(fp)
        if n and not ask(tr("{n} phones are already linked to this computer. They will be asked to send as vehicles "
                            "too, also those of a photo team. Go on?").format(n=n)):
            return None
    if near and not ask(tr("Phones now connect only on the office Wi-Fi. Vehicles need the connection from anywhere: "
                           "it is switched over, and phones linked before must scan the new code. Go on?")):
        return None
    if near:
        fp.toggle()
    if getattr(fp, "server", None) is None:
        if getattr(fp, "_downloading", None) is not None:
            return tr("The connection is still being prepared. Try again in a minute.")
        if fp.mode.currentData() not in ANYWHERE:
            fp.mode.setCurrentIndex(fp.mode.findData("bridge"))
        fp.toggle()
        if getattr(fp, "server", None) is None:
            return fp.state.text() or tr("The connection to the phones could not be started.")
    try:
        set_flag(fp, True)
    except (OSError, ValueError) as e:
        return tr("It could not be done: {e}").format(e=e)
    return ""


def saved_project():
    return bool(QgsProject.instance().absoluteFilePath())
