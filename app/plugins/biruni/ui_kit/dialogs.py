"""Open a dialog and let go of it afterwards."""


def run_dialog(dlg):
    """``exec()`` the dialog, then let it go when the caller lets go of it.

    A dialog with the main window as its parent lives until Biruni closes when nobody deletes it: every opening
    costs memory. After exec() the dialog loses its parent, so it belongs to Python and is deleted as soon as the
    caller's last reference to it goes. Not deleteLater(): any later event loop before the caller has read the
    values (a "save the current project?" question, another message box) would delete the dialog under the caller
    ("wrapped C/C++ object ... has been deleted"). Only for a dialog that is made, shown once and forgotten - not for
    one that is returned, stored or shown again."""
    try:
        return dlg.exec()
    finally:
        try:
            dlg.setParent(None)
        except RuntimeError:     # already deleted by something else: nothing left to let go of
            pass
