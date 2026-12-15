"""Tests for Survey Field Book parsers (Leica GSI 8/16, Trimble JobXML, Topcon GTS-7, Sokkia SDR33,
and CSV/TXT with column picker), skipped-line counting, XXE safety, and the Processing algorithm.

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_survey_fieldbook.py
"""
import math
import os
import shutil
import sys
import tempfile

from qgis.core import (QgsApplication, QgsProcessingContext, QgsProcessingException, QgsProcessingFeedback,
                       QgsProcessingProvider, QgsProject)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni import safe_files  # noqa: E402
from biruni.algorithms.survey_fieldbook import ImportSurveyFieldbook  # noqa: E402
from biruni.survey import fieldbook as fb  # noqa: E402


class _TestProvider(QgsProcessingProvider):
    def id(self):
        return "biruni_test_fb"

    def name(self):
        return "Biruni Test Fieldbook"

    def loadAlgorithms(self):  # noqa: N802
        self.addAlgorithm(ImportSurveyFieldbook())


prov = _TestProvider()
QgsApplication.processingRegistry().addProvider(prov)
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_fieldbook_test_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


try:
    # ---- 1. Leica GSI-8 ------------------------------------------------------------------------------
    gsi8_text = "\n".join([
        # Line 1: Station record (84/85/86 in mm -> E=500000.000, N=2700000.000, Z=100.500)
        "110001+0000STN1 84..10+50000000 85..10+27000000 86..10+00100500",
        # Line 2: Code block (41 + 42 attribute) applied to next point
        "410002+0000TREE 42....+0000PALM",
        # Line 3: Target point (81/82/83 in mm -> E=500123.456, N=2700456.789, Z=102.345)
        "110003+00000101 81..10+50012346 82..10+27004568 83..10+00102345",
        # Line 4: Target point with inline code 71 and remark 72, unit 6 (0.1 mm -> /10000)
        "110004+00000102 81..16+12345678 82..16+23456789 83..16-00050000 71....+0000POLE 72....+0000LAMP",
        # Line 5: Polar-only observation without coordinates (must be counted as skipped!)
        "110005+00000103 21.024+09000000 22.024+09000000 31..00+00050000",
        # Line 6: Corrupt line (must be counted as skipped!)
        "THIS IS A BROKEN LINE",
    ])
    r8 = fb.parse_text(gsi8_text, filename="survey.gsi")
    check(r8.format_name == "Leica GSI-8" and len(r8.points) == 3 and r8.skipped_count == 2,
          f"GSI-8 parsed 3 points and counted 2 skipped lines (fmt={r8.format_name}, sk={r8.skipped_count})")
    p_stn, p1, p2 = r8.points
    check(p_stn.point_id == "STN1" and abs(p_stn.easting - 50000.0) < 1e-6 and abs(p_stn.elevation - 100.5) < 1e-6
          and p_stn.source_type == "station", f"GSI-8 station coords exact ({p_stn})")
    check(p1.point_id == "101" and p1.code == "TREE" and p1.description == "PALM"
          and abs(p1.elevation - 102.345) < 1e-6, f"GSI-8 code block applied ({p1})")
    check(p2.point_id == "102" and abs(p2.easting - 1234.5678) < 1e-6 and abs(p2.elevation - (-5.0)) < 1e-6
          and p2.code == "POLE" and p2.description == "LAMP", f"GSI-8 0.1 mm unit & negative Z exact ({p2})")
    check([s.line_no for s in r8.skipped] == [5, 6], f"GSI-8 skipped line numbers exact ({[s.line_no for s in r8.skipped]})")

    # ---- 2. Leica GSI-16 -----------------------------------------------------------------------------
    gsi16_text = "\n".join([
        "*110001+000000000000BM01 81..10+0000000500123456 82..10+0000002700654321 83..10+0000000000115250 71....+00000000000000BM 72....+00000000000BENCH",
        "BAD GSI16 LINE",
    ])
    r16 = fb.parse_text(gsi16_text, filename="site16.gsi")
    check(r16.format_name == "Leica GSI-16" and len(r16.points) == 1 and r16.skipped_count == 1,
          f"GSI-16 parsed 1 point and 1 skipped ({r16.format_name})")
    g16 = r16.points[0]
    check(g16.point_id == "BM01" and abs(g16.easting - 500123.456) < 1e-6 and abs(g16.northing - 2700654.321) < 1e-6
          and abs(g16.elevation - 115.25) < 1e-6 and g16.code == "BM" and g16.description == "BENCH",
          f"GSI-16 exact coordinates, code and description ({g16})")

    # ---- 3. Trimble JobXML (.jxl) --------------------------------------------------------------------
    jxl_text = """<?xml version="1.0" encoding="UTF-8"?>
<JOBFile jobName="CairoSite" version="5.6">
  <Environment>
    <CoordinateSystem>
      <SystemName>UTM</SystemName>
      <ZoneName>36 North</ZoneName>
    </CoordinateSystem>
  </Environment>
  <FieldBook>
    <PointRecord ID="1">
      <Name>P1</Name>
      <Code>MH</Code>
      <Notes>Manhole cover</Notes>
      <Grid><North>3320100.50</North><East>330500.25</East><Elevation>28.40</Elevation></Grid>
    </PointRecord>
    <PointRecord ID="2">
      <Name>P_DEL</Name>
      <Deleted>true</Deleted>
      <Grid><North>1</North><East>2</East></Grid>
    </PointRecord>
    <PointRecord ID="3">
      <Name>P_BAD</Name>
      <Code>X</Code>
      <Grid><North>not_a_number</North><East>330510</East></Grid>
    </PointRecord>
  </FieldBook>
  <Reductions>
    <Point ID="10">
      <Name>P1</Name>
      <Code>MH</Code>
      <Grid><North>3320100.55</North><East>330500.30</East><Elevation>28.42</Elevation></Grid>
    </Point>
    <Point ID="11">
      <Name>P2</Name>
      <Code>CURB</Code>
      <Description1>Edge of road</Description1>
      <Grid><North>3320120.00</North><East>330520.00</East><Elevation>29.10</Elevation></Grid>
    </Point>
  </Reductions>
</JOBFile>"""
    jxl_path = os.path.join(TMP, "site.jxl")
    with open(jxl_path, "w", encoding="utf-8") as fh:
        fh.write(jxl_text)
    rjxl = fb.parse_file(jxl_path)
    check(rjxl.format_name == "Trimble JobXML" and len(rjxl.points) == 2 and rjxl.skipped_count == 1
          and "UTM" in rjxl.crs_hint,
          f"JobXML parsed 2 reduced points, skipped 1 bad, ignored deleted (crs={rjxl.crs_hint})")
    jp1 = rjxl.points[0]
    check(jp1.point_id == "P1" and abs(jp1.easting - 330500.30) < 1e-6 and jp1.description == "Manhole cover",
          f"JobXML preferred <Reductions> coords and merged FieldBook note ({jp1})")

    # XXE attack file refused via safe_files
    xxe_path = os.path.join(TMP, "xxe.jxl")
    with open(xxe_path, "w", encoding="utf-8") as fh:
        fh.write('<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "boom">]><JOBFile/>')
    try:
        fb.parse_file(xxe_path)
        check(False, "XXE JobXML must be refused")
    except safe_files.UnsafeFile:
        check(True, "JobXML with <!DOCTYPE/ENTITY refused by safe_files")

    # ---- 4. Topcon GTS-7 -----------------------------------------------------------------------------
    gts_text = "\n".join([
        "JOB,ROAD_01",
        "NOTE,Cairo East Ring Survey",
        "OC,STN1,2000.000,1000.000,100.000,1.500,STN",
        "BK,BS1,0.0000,0.0000",
        # Polar sideshot: due East (90 deg), zenith 60 deg (30 deg uphill), SD=50.0 m, hr=1.500 (=ih):
        #   hd = 50*sin(60) = 43.30127 m -> E = 1043.30127, N = 2000.0
        #   dz = 50*cos(60) = 25.0 m     -> Z = 125.0
        "SS,P10,1.500,90.0000,60.0000,50.000,WALL,Concrete wall",
        "NEZ,P11,2050.250,1020.750,101.200,GATE,Main gate",
        "UNKNOWN_TAG,1,2,3",
        "SS,P_BAD,1.5,999.9999,60.0000,50.0",   # invalid minutes (99 >= 60)
    ])
    rgts = fb.parse_text(gts_text, filename="road.gt7")
    check(rgts.format_name == "Topcon GTS-7" and len(rgts.points) == 3 and rgts.skipped_count == 2,
          f"Topcon GTS-7 parsed 3 points (STN + SS + NEZ) and counted 2 skipped ({rgts.skipped_count})")
    ss_pt = rgts.points[1]
    exp_e = 1000.0 + 50.0 * math.sin(math.radians(60.0))
    check(ss_pt.point_id == "P10" and abs(ss_pt.easting - exp_e) < 1e-4 and abs(ss_pt.northing - 2000.0) < 1e-4
          and abs(ss_pt.elevation - 125.0) < 1e-4 and ss_pt.code == "WALL" and ss_pt.description == "Concrete wall",
          f"GTS-7 polar sideshot reduced accurately ({ss_pt.easting:.4f}, {ss_pt.northing:.4f}, {ss_pt.elevation:.4f})")

    # ---- 5. Sokkia SDR33 -----------------------------------------------------------------------------
    def sdr16(*cols):
        return "".join(f"{c:<16}" for c in cols)

    sdr_text = "\n".join([
        "00NMSDR33 V04-04.02    01-Jan-26 10:00",
        "03NM" + f"{'1.500':<16}",
        "02TP" + sdr16("ST1", "2000.000", "1000.000", "50.000", "1.500", "STN"),
        "07TP" + sdr16("ST1", "BS1", "0.0000", "0.0000"),
        "08KI" + sdr16("PT100", "2010.500", "1025.250", "51.750", "TREE/Olive"),
        "08KI" + sdr16("PT101", "2020.000", "1030.000", "52.000", "MH"),
        "13NMStorm drain manhole",
        # Polar observation due North (HA=0), horizontal (VA=90), SD=20 m -> N=2020, E=1000, Z=50
        "09F1" + sdr16("ST1", "PT102", "20.000", "90.0000", "0.0000", "LAMP"),
        "99XX CORRUPT RECORD",
    ])
    rsdr = fb.parse_text(sdr_text, filename="field.sdr")
    check(rsdr.format_name == "Sokkia SDR33" and len(rsdr.points) == 4 and rsdr.skipped_count == 1,
          f"Sokkia SDR33 parsed 4 points and counted 1 skipped ({rsdr.skipped_count})")
    sp1, sp2, sp3 = rsdr.points[1], rsdr.points[2], rsdr.points[3]
    check(sp1.point_id == "PT100" and abs(sp1.easting - 1025.25) < 1e-6 and abs(sp1.northing - 2010.5) < 1e-6
          and sp1.code == "TREE" and sp1.description == "Olive", f"SDR33 08KI exact ({sp1})")
    check(sp2.point_id == "PT101" and sp2.description == "Storm drain manhole", f"SDR33 13NM note attached ({sp2})")
    check(sp3.point_id == "PT102" and abs(sp3.easting - 1000.0) < 1e-4 and abs(sp3.northing - 2020.0) < 1e-4
          and abs(sp3.elevation - 50.0) < 1e-4, f"SDR33 09F1 polar shot reduced accurately ({sp3})")

    # feet and gons, as the header says
    rft = fb.parse_text("\n".join([
        "00NMSDR33 V04-04.02    01-Jan-26 10:00 223111",
        "02TP" + sdr16("ST1", "1000.000", "1000.000", "100.000", "0.000", "STN"),
        "07TP" + sdr16("ST1", "BS1", "0.0000", "0.0000"),
        "08KI" + sdr16("A", "2000.000", "3000.000", "10.000", "X"),
        "09F1" + sdr16("ST1", "B", "100.000", "100.0000", "100.0000", "Y")]), filename="feet.sdr")
    fa, fbp = rft.points[1], rft.points[2]
    check(abs(fa.easting - 914.4) < 1e-6 and abs(fa.northing - 609.6) < 1e-6 and abs(fa.elevation - 3.048) < 1e-6
          and rft.warnings, f"SDR33 in feet is converted to metres and says so ({fa})")
    check(abs(fbp.easting - (304.8 + 30.48)) < 1e-6 and abs(fbp.northing - 304.8) < 1e-6,
          f"SDR33 angles in gons are read as gons ({fbp})")

    # importing never replaces a layer that is already there
    import sqlite3

    from biruni import free_names

    gp = os.path.join(TMP, "مشروع 1#.gpkg")
    con = sqlite3.connect(gp)
    con.execute("create table Parcels (a)")
    con.commit()
    con.close()
    check(free_names.free_table(gp, "parcels") == "parcels_2" and free_names.free_table(gp, "new") == "new",
          "a taken table name gets a number")
    check(free_names.free_path(gp).endswith("_2.gpkg") and free_names.free_path(gp + "x") == gp + "x",
          "a taken file name gets a number")
    with open(os.path.join(TMP, "broken.gpkg"), "wb") as fh:
        fh.write(b"not a database at all" * 100)
    try:
        free_names.free_table(os.path.join(TMP, "broken.gpkg"), "a")
        check(False, "an unreadable file must not be written to")
    except OSError:
        check(True, "an unreadable file is refused")

    # ---- 6. Plain CSV / TXT with custom column picker & Arabic headers/digits ------------------------
    csv_text = "\n".join([
        "الكود;الشماليات;الشرقيات;المنسوب;النقطة;الوصف",
        "BM;2700100.5;٥٠٠١٠٠.٢٥;45.2;P-1;نقطة روبير",
        "POLE;2700120.0;500110.0;46.0;P-2;عمود إنارة",
        "BAD;notnum;500120.0;46.0;P-3;bad north",
        "SHORT;123",
    ])
    csv_path = os.path.join(TMP, "arabic_points.csv")
    with open(csv_path, "w", encoding="utf-8") as fh:
        fh.write(csv_text)
    rcsv = fb.parse_file(csv_path)
    check(rcsv.format_name == "CSV / TXT" and len(rcsv.points) == 2 and rcsv.skipped_count == 2,
          f"CSV with Arabic headers & digits parsed 2 points and skipped 2 ({rcsv.skipped_count})")
    cp1 = rcsv.points[0]
    check(cp1.point_id == "P-1" and abs(cp1.easting - 500100.25) < 1e-6 and abs(cp1.northing - 2700100.5) < 1e-6
          and cp1.code == "BM" and cp1.description == "نقطة روبير", f"CSV Arabic columns exact ({cp1})")

    # ---- 7. Processing algorithm end-to-end (plus empty/broken input check) --------------------------
    ctx = QgsProcessingContext()
    ctx.setProject(QgsProject.instance())
    pfb = QgsProcessingFeedback()
    alg_res = processing.run("biruni_test_fb:importfieldbook", {
        "INPUT": csv_path, "FORMAT": 5, "CRS": "EPSG:32637", "CSV_DELIMITER": 2, "CSV_HAS_HEADER": True,
        "COL_ID": "5", "COL_E": "3", "COL_N": "2", "COL_Z": "4", "COL_CODE": "1", "COL_DESC": "6",
        "OUTPUT": "memory:"}, context=ctx, feedback=pfb)
    out_lyr = alg_res["OUTPUT"] if not isinstance(alg_res["OUTPUT"], str) else ctx.getMapLayer(alg_res["OUTPUT"])
    feats = list(out_lyr.getFeatures())
    check(alg_res["POINT_COUNT"] == 2 and alg_res["SKIPPED_COUNT"] == 2 and len(feats) == 2,
          f"algorithm output 2 PointZ features and reported 2 skipped ({alg_res})")
    check(feats[0]["code"] == "BM" and feats[0]["description"] == "نقطة روبير"
          and abs(feats[0].geometry().constGet().z() - 45.2) < 1e-6,
          "algorithm preserved code, description, and 3D Z coordinate")

    # Broken/empty survey file -> honest error
    broken_path = os.path.join(TMP, "broken.gsi")
    with open(broken_path, "w", encoding="utf-8") as fh:
        fh.write("nonsense line 1\nnonsense line 2\n")
    try:
        processing.run("biruni_test_fb:importfieldbook", {
            "INPUT": broken_path, "FORMAT": 1, "CRS": "EPSG:32637", "OUTPUT": "memory:"}, context=ctx, feedback=pfb)
        check(False, "broken survey file must fail")
    except QgsProcessingException as e:
        check("2" in str(e) and "no valid" in str(e).lower(), f"broken survey file -> honest error with count ({e})")

finally:
    shutil.rmtree(TMP, ignore_errors=True)
    app.exitQgis()

print("ALL PASS" if not failures else f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
