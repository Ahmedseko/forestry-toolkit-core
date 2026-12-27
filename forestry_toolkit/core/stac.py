"""
Search requests for STAC APIs and reading of their answers. It sends nothing itself.

Specification: https://github.com/radiantearth/stac-api-spec (item search, paging links) and
https://github.com/stac-api-extensions/query (cloud cover).
"""
import json
from collections import namedtuple
from urllib.parse import quote, urlsplit

from osgeo import ogr

SERVICES = {
    "Earth Search (Element 84)": "https://earth-search.aws.element84.com/v1",
    "Planetary Computer (Microsoft)": "https://planetarycomputer.microsoft.com/api/stac/v1",
}
EARTH_SEARCH, PLANETARY = SERVICES.values()

Collection = namedtuple("Collection", "id dated clouds licence credit")
_SENTINEL = ("Copernicus Sentinel data: free, full and open (https://sentinels.copernicus.eu/documents/247904/690755/"
             "Sentinel_Data_Legal_Notice)", "Contains modified Copernicus Sentinel data {year}")
# The ids are the same in both services.
COLLECTIONS = {
    "Sentinel-2 L2A (optical, 10 m)": Collection("sentinel-2-l2a", True, True, *_SENTINEL),
    "Landsat Collection 2 level 2 (optical, 30 m)": Collection(
        "landsat-c2-l2", True, True, "Public domain",
        "Landsat Collection 2 Level-2 image courtesy of the U.S. Geological Survey"),
    "Sentinel-1 GRD (radar, 10 m)": Collection("sentinel-1-grd", True, False, *_SENTINEL),
    "Copernicus DEM (elevation, 30 m)": Collection(
        "cop-dem-glo-30", False, False, "Copernicus DEM licence, GLO-30 is free of charge",
        "© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European "
        "Union and ESA; all rights reserved"),
    "ESA WorldCover (land cover, 10 m)": Collection(
        "esa-worldcover", False, False, "CC BY 4.0", "© ESA WorldCover project / Contains modified Copernicus Sentinel "
        "data ({year}) processed by ESA WorldCover consortium"),
}

Item = namedtuple("Item", "id utc cloud platform wkb assets")


def search_body(collection_id, box, first=None, last=None, cloud=None, limit=100):
    """Body of a POST to <service>/search. first and last are dates, None leaves that side open; cloud is in percent."""
    body = {"collections": [collection_id], "bbox": list(box), "limit": limit}
    if first or last:
        body["datetime"] = (f"{first}T00:00:00Z" if first else "..") + "/" + (f"{last}T23:59:59Z" if last else "..")
    if cloud is not None:
        body["query"] = {"eo:cloud_cover": {"lte": cloud}}
    return body


def next_page(answer, body):
    """(address, body) of the next page, body None when it wants a GET request; None after the last page."""
    for link in answer.get("links", []):
        if link.get("rel") == "next":
            if link.get("method", "GET").upper() != "POST":
                return link["href"], None
            return link["href"], {**(body or {}), **link["body"]} if link.get("merge") else link["body"]
    return None


def read_items(answer):
    """List of Item from one answer. assets maps the name of every GeoTIFF to a path that GDAL can open."""
    if not isinstance(answer, dict) or not isinstance(answer.get("features"), list):
        raise ValueError(f"The service did not send a list of images but this: {json.dumps(answer)[:300]}")
    try:
        return [_item(feature, feature["properties"]) for feature in answer["features"]]
    except (KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"The service describes an image in a way that does not follow the STAC standard: {e}") from e


def _item(feature, properties):
    shape = ogr.CreateGeometryFromJson(json.dumps(feature["geometry"])) if feature["geometry"] else None
    return Item(feature["id"], properties.get("datetime") or properties.get("start_datetime") or "",
                properties.get("eo:cloud_cover"), properties.get("platform", ""),
                bytes(shape.ExportToWkb()) if shape else b"",
                {name: gdal_path(asset["href"]) for name, asset in feature["assets"].items()
                 if "tiff" in asset.get("type", "")})


def gdal_path(address):
    """
    Path for GDAL. Files of the Planetary Computer need a signed address that expires; GDAL asks for it on its own
    (since 3.5.2) with this form of the path: https://gdal.org/en/stable/user/virtual_file_systems.html
    """
    if address.startswith("s3://"):
        return "/vsis3/" + address[5:]
    if (urlsplit(address).hostname or "").endswith(".blob.core.windows.net"):
        return "/vsicurl?pc_url_signing=yes&url=" + quote(address, safe="")
    return "/vsicurl/" + address


def licence_of(collection):
    """(licence, credit) from the collection document of a service that is not in the lists above."""
    names = [p["name"] for p in collection.get("providers", []) if p.get("name")]
    pages = [link["href"] for link in collection.get("links", []) if link.get("rel") == "license"]
    return " ".join([collection.get("license", "not stated")] + pages[:1]), ", ".join(names)
