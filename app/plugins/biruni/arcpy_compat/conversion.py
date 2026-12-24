"""arcpy.conversion on GDAL/OGR."""
import os

from osgeo import gdal, ogr

from ..i18n import tr
from . import data as D
from . import ignored
from ._base import AddMessage, env, fail, missing_callable, note_output, tool, tool_warning, unsupported
from .management import _inputs


def _join(out_path, out_name):
    return D.mem_member(out_path, out_name) or os.path.join(D.full_path(out_path), str(out_name))


@tool("conversion.FeatureClassToFeatureClass")
def FeatureClassToFeatureClass(in_features, out_path, out_name, where_clause=None, field_mapping=None,  # noqa: N802
                               config_keyword=None):
    return D.copy_source(in_features, _join(out_path, out_name), where_clause or None)


@tool("conversion.ExportFeatures")
def ExportFeatures(in_features, out_features, where_clause=None, use_field_alias_as_name=None,  # noqa: N802
                   field_mapping=None, sort_field=None):
    return D.copy_source(in_features, out_features, where_clause or None, sort=sort_field)


@tool("conversion.TableToTable")
def TableToTable(in_rows, out_path, out_name, where_clause=None, field_mapping=None,  # noqa: N802
                 config_keyword=None):
    return D.copy_source(in_rows, _join(out_path, out_name), where_clause or None, want="table")


@tool("conversion.ExportTable")
def ExportTable(in_table, out_table, where_clause=None, use_field_alias_as_name=None, field_mapping=None,  # noqa
                sort_field=None):
    return D.copy_source(in_table, out_table, where_clause or None, want="table", sort=sort_field)


def _batch(inputs, out_folder, want="vector"):
    base = D.full_path(out_folder)
    plan = [(item, os.path.join(base, D.Source(item).ref.base_name)) for item in _inputs(inputs)]
    for _item, out in plan:  # all of them before the first is written
        D.refuse_input(D.parse(out, want))
    return [D.copy_source(item, out, want=want) for item, out in plan]


@tool("conversion.FeatureClassToGeodatabase")
def FeatureClassToGeodatabase(Input_Features, Output_Geodatabase):  # noqa: N802,N803
    _batch(Input_Features, Output_Geodatabase)
    return D.full_path(Output_Geodatabase)


@tool("conversion.FeatureClassToShapefile")
def FeatureClassToShapefile(Input_Features, Output_Folder):  # noqa: N802,N803
    _batch(Input_Features, Output_Folder)
    return D.full_path(Output_Folder)


@tool("conversion.TableToGeodatabase")
def TableToGeodatabase(Input_Table, Output_Geodatabase):  # noqa: N802,N803
    _batch(Input_Table, Output_Geodatabase, "table")
    return D.full_path(Output_Geodatabase)


@tool("conversion.TableToExcel")
def TableToExcel(Input_Table, Output_Excel_File, Use_field_alias_as_column_header="NAME",  # noqa: N802,N803
                 Use_domain_and_subtype_description="CODE"):  # noqa: N803
    out = D.full_path(Output_Excel_File)
    if not out.lower().endswith(".xlsx"):
        if out.lower().endswith(".xls"):
            out = out + "x"
        else:
            out += ".xlsx"
    src = D.Source(Input_Table)
    sheet = src.ref.base_name[:31] or "Sheet1"
    D.refuse_input(D.Ref("file", out))
    if os.path.exists(out):
        from ._base import env
        if not env.overwriteOutput:
            fail(725, f"Output Excel File: Dataset {out} already exists.")
        os.remove(out)
    D.copy_source(Input_Table, D.Ref("excel", out, sheet), want="table")
    return out


def _excel_from_row(path, sheet, row, out):
    """Field names on row ``row`` of the sheet; the data is what follows."""
    ds = gdal.OpenEx(path, gdal.OF_VECTOR, allowed_drivers=["XLSX", "XLS", "CSV"], open_options=["HEADERS=DISABLE"])
    lyr = ds.GetLayerByName(sheet)
    if lyr is None:
        fail(732, f"Input Excel File: Sheet {sheet} does not exist")
    width = lyr.GetLayerDefn().GetFieldCount()
    cells = [[f.GetFieldAsString(i) for i in range(width)] for f in lyr]
    if len(cells) < row:
        fail(800, f"field_names_row is {row}, but the sheet has {len(cells)} rows")
    names, body = cells[row - 1], cells[row:]
    fields, columns = [], []
    for i, name in enumerate(names):
        given = [r[i] for r in body if r[i] != ""]
        kind = ogr.OFTString
        for test, found in ((int, ogr.OFTInteger64), (float, ogr.OFTReal)):
            try:
                if given and all(test(v) is not None for v in given):
                    kind = found
                    break
            except ValueError:
                pass
        fields.append(ogr.FieldDefn(name or f"Field{i + 1}", kind))
        columns.append(i)
    w = D.Writer(out, ogr.wkbNone, None, fields, want="table")
    for r in body:
        w.add([r[i] if r[i] != "" else None for i in columns])
    return w.close()


@tool("conversion.ExcelToTable")
def ExcelToTable(Input_Excel_File, Output_Table, Sheet=None, field_names_row=1, cell_range=None):  # noqa: N802,N803
    path = D.full_path(Input_Excel_File)
    ds = gdal.OpenEx(path, gdal.OF_VECTOR, allowed_drivers=["XLSX", "XLS", "CSV"],
                     open_options=["HEADERS=FORCE"] if int(field_names_row or 0) > 0 else ["HEADERS=DISABLE"])
    if ds is None:
        fail(732, f"Input Excel File: Dataset {Input_Excel_File} does not exist or is not supported")
    name = str(Sheet).rstrip("$") if Sheet else ds.GetLayer(0).GetName()
    ds = None
    if cell_range:
        unsupported("conversion.ExcelToTable with a cell range")
    if int(field_names_row or 0) > 1:
        return _excel_from_row(path, name, int(field_names_row), Output_Table)
    return D.copy_source(D.Ref("excel", path, name), Output_Table, want="table")


@tool("conversion.FeaturesToJSON")
def FeaturesToJSON(in_features, out_json_file, format_json=None, include_z_values=None, include_m_values=None,  # noqa
                   geoJSON="GEOJSON", outputToWGS84=None, use_field_alias=None):  # noqa: N803
    out = D.full_path(out_json_file)
    if str(geoJSON).upper() not in ("GEOJSON", "TRUE") and geoJSON is not True:
        unsupported("conversion.FeaturesToJSON with Esri JSON output")
    target = None
    if str(outputToWGS84).upper() in ("WGS84", "TRUE") or outputToWGS84 is True:
        from osgeo import osr
        target = osr.SpatialReference()
        target.ImportFromEPSG(4326)
    if not out.lower().endswith((".geojson", ".json")):
        out += ".geojson"
    return D.copy_source(in_features, out, target_srs=target)


@tool("conversion.JSONToFeatures")
def JSONToFeatures(in_json_file, out_features, geometry_type=None):  # noqa: N802
    return D.copy_source(D.full_path(in_json_file), out_features)


@tool("conversion.KMLToLayer")
def KMLToLayer(in_kml_file, output_folder, output_data=None, include_groundoverlay=None):  # noqa: N802
    unsupported("conversion.KMLToLayer")


@tool("conversion.RasterToPolygon")
def RasterToPolygon(in_raster, out_polygon_features, simplify="SIMPLIFY", raster_field="Value",  # noqa: N802
                    create_multipart_features="SINGLE_OUTER_PART", max_vertices_per_feature=None):
    # Pro smooths the outlines unless told not to, so even the default has to be said
    if simplify not in (False, "NO_SIMPLIFY"):
        ignored.warn("conversion.RasterToPolygon", "simplify")
    from .sa import raster_path
    src = gdal.Open(raster_path(in_raster))
    band = src.GetRasterBand(1)
    mem = (ogr.GetDriverByName("MEM") or ogr.GetDriverByName("Memory")).CreateDataSource("poly")
    srs = src.GetSpatialRef()
    lyr = mem.CreateLayer("poly", srs, ogr.wkbPolygon)
    lyr.CreateField(ogr.FieldDefn("gridcode", ogr.OFTInteger))
    gdal.Polygonize(band, band.GetMaskBand(), lyr, 0, [], callback=None)
    fields = [ogr.FieldDefn("Id", ogr.OFTInteger), ogr.FieldDefn("gridcode", ogr.OFTInteger)]
    w = D.Writer(out_polygon_features, ogr.wkbPolygon, srs, fields)
    for i, f in enumerate(lyr):
        w.add([i + 1, f.GetField(0)], f.GetGeometryRef().Clone())
    return w.close()


@tool("conversion.PolygonToRaster")
def PolygonToRaster(in_features, value_field, out_rasterdataset, cell_assignment="CELL_CENTER",  # noqa: N802
                    priority_field=None, cellsize=None, build_rat=None):
    return _rasterize(in_features, value_field, out_rasterdataset, cellsize, priority_field, build_rat)


def _cell_size(cellsize, width, height):
    """The cell size asked for, else env.cellSize, else the shorter side of the extent / 250 (as in Pro)."""
    for value in (cellsize, env.cellSize):
        if value in (None, "", "#") or str(value).upper() in ("MAXOF", "MINOF"):
            continue
        try:
            size = float(str(value).split()[0])
        except (ValueError, IndexError):
            from .sa import raster_path
            size = abs(gdal.Open(raster_path(value)).GetGeoTransform()[1])
        if size <= 0:
            fail(800, f"The cell size must be greater than zero: {value}")
        return size
    return (min(width, height) or max(width, height)) / 250.0 or 1.0


def _rasterize(in_features, value_field, out, cellsize, priority_field=None, build_rat=None, points=False):
    """Burns one number per feature: the field's value, the row's own number for OID/FID, or a code per text."""
    from .management import _out_raster
    data = D.read_all(in_features)
    names = [fd.GetName() for fd in data["fields"]]
    lower = {n.lower(): i for i, n in enumerate(names)}
    wanted = "" if value_field in (None, "#") else str(value_field)
    oid_names = {"", "oid", "fid", "objectid", str(data["oid"]).lower()}
    column = lower.get(wanted.lower())
    if column is None and wanted.lower() not in oid_names:
        fail(728, tr("Field {field} does not exist. Nothing was changed.").format(field=wanted))
    rows = [(fid, g, vals) for fid, g, vals in data["rows"] if g is not None and not g.IsEmpty()]
    if not rows:
        fail(999999, "The input has no features to convert")
    if priority_field not in (None, "", "#"):
        D.require_fields([priority_field], names)
        p = lower[str(priority_field).lower()]
        # the last one burnt wins, so the larger priority goes last
        rows.sort(key=lambda r: (r[2][p] is not None, r[2][p] if r[2][p] is not None else 0))
    values = [fid if column is None else vals[column] for fid, _g, vals in rows]
    codes = {}
    ftype = ogr.OFTInteger64 if column is None else data["fields"][column].GetType()
    if ftype not in (ogr.OFTInteger, ogr.OFTInteger64, ogr.OFTReal):
        codes = {t: n for n, t in enumerate(sorted({str(v) for v in values if v is not None}), 1)}
        values = [None if v is None else codes[str(v)] for v in values]
    given = [v for v in values if v is not None]
    whole = all(float(v).is_integer() and abs(v) < 2 ** 31 - 1 for v in given)
    if ftype == ogr.OFTInteger64 and not whole:
        fail(999999, f"Field {wanted} holds numbers too large for an integer raster")
    nodata = -2147483648 if whole else -3.4028234663852886e38

    mem = (gdal.GetDriverByName("MEM") or gdal.GetDriverByName("Memory")).Create("", 0, 0, 0, gdal.GDT_Unknown)
    lyr = mem.CreateLayer("burn", data["srs"], ogr.wkbUnknown)
    lyr.CreateField(ogr.FieldDefn("burn", ogr.OFTReal))
    for value, (_fid, g, _vals) in zip(values, rows):
        if value is None:  # a NULL value leaves its cells empty
            continue
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField(0, float(value))
        f.SetGeometry(g)
        lyr.CreateFeature(f)
    envelopes = [g.GetEnvelope() for _fid, g, _vals in rows]
    x0, x1 = min(e[0] for e in envelopes), max(e[1] for e in envelopes)
    y0, y1 = min(e[2] for e in envelopes), max(e[3] for e in envelopes)
    size = _cell_size(cellsize, x1 - x0, y1 - y0)
    target = _out_raster(out)
    opts = gdal.RasterizeOptions(format="GTiff", xRes=size, yRes=size, outputBounds=(x0, y0, x1, y1),
                                 attribute="burn", noData=nodata, initValues=nodata,
                                 outputType=gdal.GDT_Int32 if whole else gdal.GDT_Float32, layers=["burn"])
    res = gdal.Rasterize(target, mem, options=opts)
    if points:
        cells = {}
        for value, (_fid, g, _vals) in zip(values, rows):
            key = (int((g.GetX() - x0) / size), int((y1 - g.GetY()) / size))
            if value is not None and cells.setdefault(key, value) != value:
                tool_warning(tr("PointToRaster: several points with different values fall in one cell. The cell "
                                "holds one of them: cell_assignment is not applied."))
                break
    if codes and str(build_rat).upper() not in ("DO_NOT_BUILD", "FALSE"):
        _text_table(res, wanted, codes)
    res = None
    if codes:
        shown = ", ".join(f"{n} = {t}" for t, n in list(codes.items())[:20])
        AddMessage(f"{wanted}: {shown}" + (" ..." if len(codes) > 20 else ""))
    note_output(target)
    return target


def _text_table(ds, field, codes):
    """The raster attribute table: which text each cell value stands for."""
    rat = gdal.RasterAttributeTable()
    rat.CreateColumn("Value", gdal.GFT_Integer, gdal.GFU_MinMax)
    rat.CreateColumn(field, gdal.GFT_String, gdal.GFU_Name)
    for row, (text, code) in enumerate(codes.items()):
        rat.SetValueAsInt(row, 0, code)
        rat.SetValueAsString(row, 1, text)
    ds.GetRasterBand(1).SetDefaultRAT(rat)


@tool("conversion.FeatureToRaster")
def _feature_to_raster(in_features, field, out_raster, cell_size=None):
    return _rasterize(in_features, field, out_raster, cell_size)


@tool("conversion.PointToRaster")
def _point_to_raster(in_features, value_field, out_rasterdataset, cell_assignment="MOST_FREQUENT",
                     priority_field=None, cellsize=None, build_rat=None):
    return _rasterize(in_features, value_field, out_rasterdataset, cellsize, priority_field, build_rat,
                      points=ogr.GT_Flatten(D.Source(in_features).info()["geom_type"]) == ogr.wkbPoint)


FeatureToRaster = _feature_to_raster
PointToRaster = _point_to_raster


def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    return missing_callable(f"conversion.{name}")
