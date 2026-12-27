"""
Tools of QGIS and GDAL that belong next to ours, by topic. They are only listed, never copied.

An id that the running QGIS does not have is left out, so a tool that moved between versions can be listed twice.
"""
from qgis.core import QgsApplication

SHORTCUTS = {
    "inventory": ("native:createpointslayerfromtable", "native:countpointsinpolygon", "native:joinattributesbylocation",
                  "qgis:statisticsbycategories", "native:statisticsbycategories", "native:exporttospreadsheet",
                  "native:creategrid", "native:randompointsinpolygons", "qgis:regularpoints", "native:regularpoints",
                  "native:basicstatisticsforfields", "qgis:basicstatisticsforfields", "native:joinbylocationsummary",
                  "qgis:joinbylocationsummary"),
    "trees": ("qgis:heatmapkerneldensityestimation", "native:heatmapkerneldensityestimation", "native:voronoipolygons",
              "native:nearestneighbouranalysis", "native:zonalstatisticsfb"),
    "monitoring": ("native:cellstatistics", "native:zonalhistogram", "native:detectvectorchanges",
                   "native:symmetricaldifference"),
    "remote": ("gdal:warpreproject", "gdal:cliprasterbymasklayer", "gdal:merge", "gdal:buildvirtualraster",
               "gdal:pansharp", "gdal:rastercalculator", "native:reclassifybytable", "gdal:fillnodata",
               "native:zonalstatisticsfb", "gdal:cliprasterbyextent", "native:rastersampling", "gdal:sieve",
               "gdal:polygonize", "native:rasterlayeruniquevaluesreport", "gdal:translate", "gdal:createcog",
               "native:filedownloader"),
    "fire": ("native:stdbscanclustering", "native:dbscanclustering", "qgis:heatmapkerneldensityestimation",
             "native:heatmapkerneldensityestimation"),
    "terrain": ("native:slope", "native:aspect", "native:hillshade", "gdal:contour", "native:ruggednessindex",
                "gdal:tpitopographicpositionindex", "gdal:viewshed", "native:upslopeareafrompoint",
                "native:strahlerorderfromdem"),
    "drone": ("native:importphotos",),
    "roads": ("native:shortestpathpointtopoint", "native:serviceareafrompoint", "native:buffer",
              "qgis:distancetonearesthublinetohub", "native:distancetonearesthub", "native:joinbynearest"),
    "biomass": ("native:rasterlayerzonalstats", "native:zonalstatisticsfb", "native:intersection",
                "native:extractbylocation"),
    "field": ("native:importphotos", "native:reprojectlayer", "native:package"),
    "quality": ("qgis:checkvalidity", "native:checkvalidity", "native:fixgeometries", "native:deleteduplicategeometries",
                "native:removeduplicatevertices", "native:snapgeometries", "native:checkgeometrygap",
                "native:checkgeometryoverlap", "native:checkgeometrydangle"),
    "automation": ("native:package", "gdal:convertformat", "native:printlayouttopdf", "native:atlaslayouttopdf"),
}


def shortcuts(group):
    """Algorithms of a topic that come with QGIS, in the order above."""
    registry = QgsApplication.processingRegistry()
    found = (registry.algorithmById(i) for i in SHORTCUTS.get(group, ()))
    return list({a.id(): a for a in found if a is not None}.values())  # QGIS also answers to the old id of a tool
