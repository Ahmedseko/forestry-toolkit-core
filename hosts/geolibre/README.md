# Forestry Toolkit for GeoLibre

Experimental. One panel with three tools: **Tree biomass and carbon** (from the DBH or the stem volume), **Tree volume
and basal area** and **Log volume**. It calculates in the app and sends nothing. English and Indonesian, following the language of GeoLibre.

## Install

GeoLibre Desktop 3.16.0 was checked; the web app was not.

1. Build the package: `python scripts/package_geolibre.py` writes `dist/forestry-toolkit-geolibre-<version>.zip`.
2. **Settings > Manage plugins > Settings > Choose .zip…**
3. **Plugins > Installed > Forestry Toolkit** opens the panel.

External plugins are trusted code: they run with the rights of the app. This one is one file
([index.mjs](index.mjs)) that imports nothing and makes no network request.

## Use

Load a layer of trees or logs (one feature each), choose the tool and the layer in the panel, then the method and the
fields, then **Calculate**. **Read the layers again** lists layers added after the panel opened.

The new layer *Trees with biomass* keeps the fields of the trees and adds `agb_kg`, `bgb_kg`, `carbon_kg`, `co2e_kg`,
`bio_method`, `rho_source` and `in_range`, as the QGIS tool does. The equations and their sources are described in the
[user guide](../../docs/USER_GUIDE.md) under *Tree biomass and carbon from DBH* and *Biomass and carbon from volume*.

From stem volume: above-ground biomass = volume (m³) x wood density x 1000 x BEF, as the QGIS tool. The layer has no
`in_range` field then. Read the limits of the expansion factor in the user guide before using the default 1.74.

A tree without a DBH (or without a height when the equation needs it) gets no result and is counted. A tree outside the
sizes the equation was made from is calculated and marked `in_range: false`. The result is a screening estimate, not a
carbon certification.

## Tree volume and log volume

As the QGIS tools *Tree volume and basal area* and *Log volume*; formulas and their limits are in the
[user guide](../../docs/USER_GUIDE.md). Tree volume adds `ba_m2`, `vol_est_m3`, `vol_method` (basal area x height x form
factor, or a x DBH^b x height^c) to a new layer *Trees with volume*; the form factor 0.7 belongs to the height up to the
first main branch. Run *From stem volume* on that layer for biomass. Log volume (Smalian, Huber, Newton, Brereton
metric) adds `log_vol_m3` and `log_method` to *Logs with volume*; diameters in cm, length in m. No official scaling
rules and no defect deduction.

## Messages

| Message | What to do |
| --- | --- |
| Choose a layer with features. | load a layer, then **Read the layers again** |
| Choose the DBH field. | pick the field with the diameter in cm |
| Choose the volume field. | pick the field with the stem volume in m³ |
| The biomass expansion factor must be from 1 to 20. | enter the BEF of your stand |
| This equation needs the tree height. | pick the height field or an equation without height |
| This equation needs the environmental stress E | enter E for your site |
| The wood density field has the value … | the field must be in g/cm³, not kg/m³ |
| Could not install the plugin. | the ZIP is not a complete plugin package; build it again |

## Disable, reload, remove

Choose **Plugins > Installed > Forestry Toolkit** again to switch it off. **Settings > Manage plugins > Settings** has
**Reload** and **Uninstall**. After a reload the panel is closed: open it from the menu again.

## Publishing (not done)

The registry [opengeos/geolibre-plugins](https://github.com/opengeos/geolibre-plugins), from the plugin documentation
read on 29 December 2026:

* An entry needs `id`, `name`, `version` and `manifestUrl`: the `plugin.json` and `index.mjs` must be published at a
  public `https` address that allows cross-origin requests.
* Optional: `pluginApiVersion` (`^1.0.0`), `minGeoLibreVersion`, `bundleSha256`.
* The maintainers of the registry can block a plugin or one build of it.

Publishing the files and submitting the entry need the maintainer's approval.
