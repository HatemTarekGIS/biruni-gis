"""Raster cards: grey, colours by value, hillshade and true colours, with brightness, contrast and transparency."""
import math

from qgis.core import (Qgis, QgsColorRampShader, QgsContrastEnhancement, QgsHillshadeRenderer, QgsMultiBandColorRenderer,
                       QgsRasterLayer, QgsRasterShader, QgsRectangle, QgsSingleBandGrayRenderer,
                       QgsSingleBandPseudoColorRenderer)

from ..algorithms.dem_derivatives import declared_height_unit, ground_units
from ..i18n import tr
from . import sets

MODES = ("gray", "color", "shade", "rgb")
RENDERER_MODE = {"singlebandgray": "gray", "singlebandpseudocolor": "color", "hillshade": "shade",
                 "multibandcolor": "rgb"}
SAMPLE = 250000


def bands(layer):
    return layer.bandCount() if isinstance(layer, QgsRasterLayer) else 0


def mode_of(layer):
    r = layer.renderer() if isinstance(layer, QgsRasterLayer) else None
    return RENDERER_MODE.get(r.type(), "") if r is not None else ""


def reasons(layer):
    """{mode: why it cannot be used} for the modes this raster does not suit; absent means usable."""
    n = bands(layer)
    out = {}
    if n != 1:
        out["shade"] = tr("For rasters with one band")
    if n < 3:
        out["rgb"] = tr("For rasters with three or more bands")
    return out


def value_range(layer, band=1):
    """(low, high) of a band from a sample, so no whole file is read; (0, 255) when it cannot be told."""
    p = layer.dataProvider()
    if p is None or layer.providerType() != "gdal":
        return 0.0, 255.0
    try:
        st = p.bandStatistics(band, Qgis.RasterBandStatistic.Min | Qgis.RasterBandStatistic.Max, QgsRectangle(), SAMPLE)
        lo, hi = float(st.minimumValue), float(st.maximumValue)
    except (RuntimeError, TypeError):
        return 0.0, 255.0
    return (lo, hi) if hi > lo else (lo, lo + 1.0)


def _enhancement(layer, band, lo, hi):
    ce = QgsContrastEnhancement(layer.dataProvider().dataType(band))
    ce.setMinimumValue(lo)
    ce.setMaximumValue(hi)
    ce.setContrastEnhancementAlgorithm(QgsContrastEnhancement.ContrastEnhancementAlgorithm.StretchToMinimumMaximum)
    return ce


def z_factor(layer):
    """Map units per height unit, for the hillshade card: a DEM in degrees would otherwise be shaded as if one degree
    were one metre. The renderer takes one factor, so the two axes of degrees get their geometric mean."""
    centre = layer.extent().center()
    gx, gy = ground_units(layer.crs(), centre.x(), centre.y())
    height = None
    if layer.providerType() == "gdal":
        from osgeo import gdal

        with gdal.ExceptionMgr(useExceptions=True):
            try:
                height = declared_height_unit(gdal.Open(layer.source()))
            except RuntimeError:  # a source only the provider can open
                pass
    return (height or 1.0) / math.sqrt(gx * gy)


def apply(layer, mode, set_key=sets.SAFE):
    """Give the raster the renderer of ``mode``; opacity, brightness and contrast stay as they were."""
    if not isinstance(layer, QgsRasterLayer) or mode not in MODES:
        raise ValueError(mode)
    why = reasons(layer).get(mode)
    if why:
        raise ValueError(why)
    p = layer.dataProvider()
    old = layer.renderer()
    opacity = old.opacity() if old is not None else 1.0
    if mode == "gray":
        lo, hi = value_range(layer)
        r = QgsSingleBandGrayRenderer(p, 1)
        r.setContrastEnhancement(_enhancement(layer, 1, lo, hi))
    elif mode == "color":
        lo, hi = value_range(layer)
        fn = QgsColorRampShader(lo, hi, sets.ramp("number", set_key), QgsColorRampShader.Type.Interpolated,
                                QgsColorRampShader.ClassificationMode.Continuous)
        fn.classifyColorRamp(5, 1, QgsRectangle(), p)
        shader = QgsRasterShader()
        shader.setRasterShaderFunction(fn)
        r = QgsSingleBandPseudoColorRenderer(p, 1, shader)
        r.setClassificationMin(lo)
        r.setClassificationMax(hi)
    elif mode == "shade":
        r = QgsHillshadeRenderer(p, 1, 315.0, 45.0)
        r.setZFactor(z_factor(layer))
    else:
        r = QgsMultiBandColorRenderer(p, 1, 2, 3)
        if p.dataType(1) != Qgis.DataType.Byte:
            for band, setter in ((1, r.setRedContrastEnhancement), (2, r.setGreenContrastEnhancement),
                                 (3, r.setBlueContrastEnhancement)):
                lo, hi = value_range(layer, band)
                setter(_enhancement(layer, band, lo, hi))
    r.setOpacity(opacity)
    layer.setRenderer(r)


def recolor(layer, set_key):
    """A new colour set for colours by value; False when the raster is not in that mode."""
    if mode_of(layer) != "color":
        return False
    r = layer.renderer()
    lo, hi = r.classificationMin(), r.classificationMax()
    fn = QgsColorRampShader(lo, hi, sets.ramp("number", set_key), QgsColorRampShader.Type.Interpolated,
                            QgsColorRampShader.ClassificationMode.Continuous)
    fn.classifyColorRamp(5, 1, QgsRectangle(), layer.dataProvider())
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(fn)
    r.setShader(shader)
    return True


def set_transparency(layer, percent):
    r = layer.renderer()
    if r is not None:
        r.setOpacity(1.0 - max(0, min(100, percent)) / 100.0)


def transparency(layer):
    r = layer.renderer()
    return round((1.0 - r.opacity()) * 100) if r is not None else 0


def set_brightness(layer, value):
    f = layer.brightnessFilter()
    if f is not None:
        f.setBrightness(int(value))


def set_contrast(layer, value):
    f = layer.brightnessFilter()
    if f is not None:
        f.setContrast(int(value))


def brightness(layer):
    f = layer.brightnessFilter()
    return f.brightness() if f is not None else 0


def contrast(layer):
    f = layer.brightnessFilter()
    return f.contrast() if f is not None else 0
