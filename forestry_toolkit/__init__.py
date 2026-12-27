"""Forestry Toolkit for QGIS."""


def classFactory(iface):  # noqa: N802 - name required by QGIS
    from .plugin import ForestryToolkitPlugin
    return ForestryToolkitPlugin(iface)
