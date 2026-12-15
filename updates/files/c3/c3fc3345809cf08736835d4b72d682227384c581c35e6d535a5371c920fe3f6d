"""Import path of the capture template library (the old schema dialog is gone).

Capture templates are designed in `capture_editor` (opened from the Templates tab of the jobs window) and picked in
`capture_gallery`; a new job is made by `capture_wizard`. What is left here is the set of names other code and the
scripts still import from `capture_dialog`:

- `library_folder`, `load_office_schemas`, `save_office_schema`: the office template library (`capture_library`);
- `resolve_job_schema`: the frozen schema of a job, or the best match for an unknown one (`capture_jobs`);
- `schema_display_name`: the name a template is shown with."""
from .capture_jobs import resolve_job_schema  # noqa: F401 - re-exported
from .capture_library import library_folder, load_office_schemas, save_office_schema  # noqa: F401 - re-exported

__all__ = ["library_folder", "load_office_schemas", "resolve_job_schema", "save_office_schema", "schema_display_name"]


def schema_display_name(schema):
    """The name of a template in a list: its title (the internal id and revision stay out of the way)."""
    return str((schema or {}).get("title") or (schema or {}).get("id") or "")
