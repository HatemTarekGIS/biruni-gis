"""Project doctor window: overview, broken data paths, where data is used, renaming the project.

The windows live in project_ui.doctor (and project_ui.rename); the names other modules and the tests import stay here."""


def __getattr__(name):
    if name in ("FolderList", "ProjectDoctorDialog", "PackageHealthDialog", "open_dialog", "_fill_travel_tree",
                "_travel_summary", "_default_folders"):
        from .project_ui import doctor

        return getattr(doctor, name)
    raise AttributeError(name)
