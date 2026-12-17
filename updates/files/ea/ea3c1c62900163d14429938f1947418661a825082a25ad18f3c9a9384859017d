"""Open a dialog and let go of it afterwards."""


def run_dialog(dlg):
    """``exec()`` the dialog, then delete it once control is back in the event loop.

    A dialog with the main window as its parent lives until Biruni closes when nobody deletes it: every opening
    costs memory. The caller can still read the dialog's values right after this call. Only for a dialog that is
    made, shown once and forgotten - not for one that is returned, stored or shown again."""
    try:
        return dlg.exec()
    finally:
        dlg.deleteLater()
