"""QField packages. Lane B."""


def after_package(project, folder, manifest):
    """-> ticket id"""
    raise NotImplementedError


def plan_return(project, returned, spool_dir, feedback=None):
    """-> [(layer id, plan.Plan)]"""
    raise NotImplementedError


def apply_return(project, plans, feedback=None):
    """-> counts"""
    raise NotImplementedError
