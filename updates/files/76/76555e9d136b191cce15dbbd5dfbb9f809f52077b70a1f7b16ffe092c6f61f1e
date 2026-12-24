"""Arguments a script may give that Biruni does not carry out. Where ArcGIS Pro's result would differ, the script is
told, once per tool and argument (review 12-24, L19-17).

For each function: the arguments, and the values that ask for nothing (besides None, "", "#" and the default of the
signature)."""
import functools
import inspect

from ..i18n import tr
from . import _base

_FM = ("field_mapping",)
_CT = ("cluster_tolerance",)


def _plain(*names):
    return {n: () for n in names}


RULES = {
    "analysis.Clip": _plain(*_CT),
    "analysis.Erase": _plain(*_CT),
    "analysis.Intersect": _plain(*_CT),
    "analysis.Union": {"cluster_tolerance": (), "gaps": ("GAPS", True)},
    "analysis.Identity": {"cluster_tolerance": (), "relationship": ("NO_RELATIONSHIPS", False)},
    "analysis.SpatialJoin": _plain("field_mapping", "match_fields"),
    "analysis.Near": {"method": ("PLANAR",)},
    "conversion.FeatureClassToFeatureClass": _plain(*_FM),
    "conversion.ExportFeatures": {"field_mapping": (), "use_field_alias_as_name": ("NOT_USE_ALIAS", False)},
    "conversion.TableToTable": _plain(*_FM),
    "conversion.ExportTable": {"field_mapping": (), "use_field_alias_as_name": ("NOT_USE_ALIAS", False)},
    "conversion.TableToExcel": {"Use_field_alias_as_column_header": ("NAME", False),
                                "Use_domain_and_subtype_description": ("CODE", False)},
    "conversion.FeaturesToJSON": {"use_field_alias": ("NO_USE_FIELD_ALIAS", False),
                                  "include_m_values": ("NO_M_VALUES", False)},
    "conversion.JSONToFeatures": _plain("geometry_type"),
    "conversion.RasterToPolygon": {"raster_field": ("Value",),
                                   "create_multipart_features": ("SINGLE_OUTER_PART", False),
                                   "max_vertices_per_feature": ()},
    "conversion.PolygonToRaster": {"cell_assignment": ("CELL_CENTER",)},
    "management.MakeFeatureLayer": _plain("field_info"),
    "management.MakeTableView": _plain("field_info"),
    "management.ExportTable": {"field_mapping": (), "use_field_alias_as_name": ("NOT_USE_ALIAS", False)},
    "management.CreateFeatureclass": {"has_m": ("DISABLED", False)},
    "management.AddField": {"field_is_required": ("NON_REQUIRED", False), "field_domain": ()},
    "management.AddFields": _plain("template"),
    "management.AlterField": {"field_is_nullable": ("NULLABLE", True)},
    "management.CalculateField": {"enforce_domains": ("NO_ENFORCE_DOMAINS", False)},
    "management.CalculateFields": {"enforce_domains": ("NO_ENFORCE_DOMAINS", False)},
    "management.CalculateGeometryAttributes": {"coordinate_format": ("SAME_AS_INPUT",)},
    "management.JoinField": {"fm_option": ("NOT_USE_FM",), "field_mapping": ()},
    "management.Merge": _plain("field_mappings"),
    "management.Append": _plain("field_mapping", "subtype", "match_fields", "update_geometry", "enforce_domains"),
    "management.Dissolve": {"unsplit_lines": ("DISSOLVE_LINES", False)},
    "management.Project": {"transform_method": (), "preserve_shape": ("NO_PRESERVE_SHAPE", False),
                           "max_deviation": (), "vertical": ("NO_VERTICAL", False)},
    "management.RepairGeometry": {"validation_method": ("ESRI",)},
    "management.CheckGeometry": {"validation_method": ("ESRI",)},
    "management.FeatureToPolygon": {"cluster_tolerance": (), "label_features": ()},
    "management.MinimumBoundingGeometry": {"mbg_fields_option": ("NO_MBG_FIELDS", False)},
    "management.Sort": {"spatial_sort_method": ("UR",)},
    "management.Clip": {"maintain_clipping_extent": ("NO_MAINTAIN_EXTENT", False)},
    "management.CopyRaster": _plain("background_value", "onebit_to_eightbit", "colormap_to_RGB", "scale_pixel_value",
                                    "RGB_to_Colormap", "format", "transform"),
    "management.ProjectRaster": _plain("geographic_transform", "Registration_Point", "in_coor_system", "vertical"),
    "management.MosaicToNewRaster": {"mosaic_colormap_mode": ("FIRST",), "number_of_bands": (1, "1")},
    "management.GetRasterProperties": _plain("band_index"),
    "sa.Reclassify": {"reclass_field": ("VALUE",)},
    "ddd.Slope": {"method": ("PLANAR",), "z_unit": ("METER",)},
    "ddd.Aspect": {"method": ("PLANAR",), "z_unit": ("METER",), "project_geodesic_azimuths": (False,)},
    "sa.Slope": {"method": ("PLANAR",), "z_unit": ("METER",)},
    "sa.Aspect": {"method": ("PLANAR",), "z_unit": ("METER",), "project_geodesic_azimuths": (False,)},
    "sa.Hillshade": {"model_shadows": ("NO_SHADOWS", False)},
    "sa.ExtractByMask": _plain("analysis_extent"),
    "sa.CellStatistics": _plain("process_as_multiband", "percentile_value", "percentile_interpolation_type"),
    "sa.NumPyArrayToRaster": _plain("nodata_to_value"),
    "da.SearchCursor": _plain("datum_transformation"),
    "da.UpdateCursor": _plain("datum_transformation"),
    "da.InsertCursor": _plain("datum_transformation"),
    "Geometry.densify": {"method": ("DISTANCE",), "deviation": ()},
    "Geometry.projectAs": _plain("transformation_name"),
    "mp.Map.addLayer": {"add_position": ("AUTO_ARRANGE",)},
}


def _asks_nothing(value, neutral):
    if value is None:
        return True
    for n in ("", "#", *neutral):
        if type(value) is type(n) and (value.upper() == n.upper() if isinstance(n, str) else value == n):
            return True
    return False


def check(name, fn, args, kwargs):
    rules = RULES.get(name)
    if not rules:
        return
    signature = inspect.signature(fn)
    try:
        given = signature.bind_partial(*args, **kwargs).arguments
    except TypeError:
        return  # the call itself will say what is wrong
    for arg, neutral in rules.items():
        if arg not in given or (name, arg) in _base.WARNED:
            continue
        default = signature.parameters[arg].default
        extra = () if default is inspect.Parameter.empty else (default,)
        if not _asks_nothing(given[arg], (*neutral, *extra)):
            warn(name, arg)


def warn(name, arg):
    if (name, arg) not in _base.WARNED:
        _base.WARNED.add((name, arg))
        _base.tool_warning(tr("{tool}: the argument {argument} is not applied by Biruni. The result can differ from "
                              "ArcGIS Pro.").format(tool=name, argument=arg))


def carried(name):
    """For a function that is not a @tool."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            check(name, fn, args, kwargs)
            return fn(*args, **kwargs)
        return wrapper
    return deco


_base.CHECK = check
