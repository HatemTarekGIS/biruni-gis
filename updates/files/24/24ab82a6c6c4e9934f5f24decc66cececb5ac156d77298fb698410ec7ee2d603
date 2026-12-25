"""What the check and the result know of single tools. Only tools whose behaviour was looked at are listed: a tool that
is in no list gets the general rules, never a guess."""

# tools that change their own input (in an edit session the user can undo): the parameter that says so
CHANGES_INPUT = {"biruni:cleantable": "IN_PLACE", "biruni:spellvalues": "APPLY"}

# the providers whose tools read a layer's file, not the layer: unsaved edits are not seen, no system is converted
FILE_PROVIDERS = ("gdal", "grass", "sagang", "saga")
# ... of them, those that convert the second input themselves
REPROJECTS_ANYWAY = ("gdal:cliprasterbymasklayer", "gdal:warpreproject")

# numbers that are lengths in the layer's own units although the engine does not call them a distance
PLAIN_DISTANCES = {
    "biruni:linestoplots": ("TOLERANCE", "EXTEND"),
    "biruni:numberfeatures": ("TOLERANCE",),
    "biruni:topologycheck": ("TOLERANCE",),
}

# a main input without features is no fault here: the result is a copy of the structure, or one of many layers
EMPTY_OK = ("native:savefeatures", "native:refactorfields", "native:fieldcalculator", "native:reprojectlayer",
            "native:package", "gdal:convertformat", "native:mergevectorlayers", "biruni:exportlayers",
            "biruni:exportgdb", "native:assignprojection")

# a main input without a coordinate system is normal: the tool gives or guesses one, takes local numbers, or works
# on the table only
NO_CRS_OK = ("native:assignprojection", "gdal:assignprojection", "native:definecurrentprojection",
             "qgis:definecurrentprojection", "gdal:extractprojection", "biruni:guesscrs", "biruni:wrongplace",
             "biruni:similaritytransform", "biruni:localization", "biruni:groundgrid", "biruni:linestoplots",
             "biruni:cleantable", "biruni:fixtextencoding", "biruni:arabictextdoctor", "biruni:convertdates",
             "biruni:hijridates", "biruni:spellvalues", "biruni:multijoin", "biruni:arabicjoin",
             "native:joinattributestable", "native:fieldcalculator", "native:refactorfields", "native:retainfields",
             "native:renametablefield", "native:addautoincrementalfield", "native:exporttospreadsheet",
             "native:extractbyattribute", "native:savefeatures", "qgis:basicstatisticsforfields",
             "qgis:statisticsbycategories", "gdal:convertformat", "gdal:gdalinfo", "gdal:ogrinfo",
             "gdal:buildvirtualraster", "gdal:translate")

# tools proved to stop at an invalid shape (run with one; the engine's Buffer, Reproject and Extract by attribute, for
# one, run through it). A tool that is not here gets no warning.
STOPS_ON_INVALID = (
    "native:centroids", "native:clip", "native:convexhull", "native:countpointsinpolygon", "native:dbscanclustering",
    "native:densifygeometriesgivenaninterval", "native:difference", "native:dissolve", "native:extractbyexpression",
    "native:extractbylocation", "native:heatmapkerneldensityestimation", "native:intersection",
    "native:joinattributesbylocation", "native:joinbylocationsummary", "native:joinbynearest",
    "native:kmeansclustering", "native:minimumboundinggeometry", "native:nearestneighbouranalysis",
    "native:pointonsurface", "native:polygonstolines", "native:rotatefeatures", "native:shortestline",
    "native:snapgeometries", "native:splitwithlines", "native:subdivide", "native:sumlinelengths",
    "native:symmetricaldifference", "native:translategeometry", "native:union", "native:zonalstatisticsfb",
    "qgis:distancematrix")

# these look at invalid shapes themselves and never stop on them
VALIDITY_TOOLS = ("native:fixgeometries", "native:checkvalidity", "qgis:checkvalidity", "biruni:topologycheck",
                  "biruni:overlapsgaps")

# with inputs that do not meet, the result is certainly empty
EMPTY_IF_APART = ("native:clip", "native:intersection", "native:extractbylocation", "native:joinattributesbylocation",
                  "gdal:cliprasterbymasklayer")
# inputs far apart are the normal use of these: say nothing
APART_IS_NORMAL = ("native:mergevectorlayers", "native:union", "native:difference", "native:symmetricaldifference",
                   "native:joinbynearest", "native:shortestline", "qgis:distancematrix", "native:hublines",
                   "biruni:comparelayers", "biruni:similaritytransform", "gdal:merge", "native:snapgeometries")

# the work grows with the features of the one input times those of the other
PAIRWISE = ("native:clip", "native:intersection", "native:difference", "native:union", "native:symmetricaldifference",
            "native:joinattributesbylocation", "native:joinbylocationsummary", "native:extractbylocation",
            "native:countpointsinpolygon", "qgis:distancematrix", "native:joinbynearest", "native:shortestline",
            "native:sumlinelengths", "native:hublines", "native:lineintersections", "native:splitwithlines",
            "native:snapgeometries")

# join keys that must be of one kind (proved for this tool only: Biruni's own joins compare text with numbers)
FIELD_PAIRS = {"native:joinattributestable": (("INPUT", "FIELD", "INPUT_2", "FIELD_2"),)}

# one feature (or row) out for each one in
ONE_TO_ONE = ("native:buffer", "native:reprojectlayer", "native:centroids", "native:pointonsurface",
              "native:simplifygeometries", "native:smoothgeometry", "native:offsetline", "native:fieldcalculator",
              "native:refactorfields", "native:retainfields", "native:renametablefield",
              "native:addautoincrementalfield", "biruni:numberfeatures", "biruni:geometryattributes",
              "native:translategeometry", "native:rotatefeatures", "native:densifygeometriesgivenaninterval",
              "native:extendlines", "native:removeduplicatevertices", "native:zonalstatisticsfb",
              "native:rastersampling", "native:savefeatures")
# ... except when this switch is on
ONE_TO_ONE_UNLESS = {"native:buffer": "DISSOLVE"}

# a raster in, a raster of the same number of cells out: (bytes a cell)
SAME_SIZE_RASTER = {"native:slope": 4, "native:aspect": 4, "native:hillshade": 4, "gdal:fillnodata": 4,
                    "native:reclassifybytable": 4, "sagang:fillsinkswangliu": 4, "gdal:merge": 4}
