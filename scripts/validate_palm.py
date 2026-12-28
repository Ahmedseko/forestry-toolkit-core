"""
python-qgis validate_palm.py FOLDER [MODEL.onnx]: oil palm detection on independent labelled tiles.

Data: the geographically held-out test split of "UAV RGB Image Dataset for Object Detection of Ganoderma-Affected Oil
Palm Trees", version 2, Mendeley Data, doi:10.17632/s23jvbpnr3.2, CC BY 4.0: 118 tiles of 640 x 640 pixels at
0.0408 m, 640 crown boxes. Only that split is downloaded into FOLDER (outside the repository).

The protocol was fixed before the first run: a detection is right within 2 m of a box centre, one to one; all palms,
and only those 3 m or more from the tile edge (crowns cut by the edge may lack a box); the tools' default settings, and
for the model also the 40 m window that was chosen on other data. No setting is tuned on these tiles.
"""
import json
import sys
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests import env  # noqa: E402
from fetch_neon import Remote, save  # noqa: E402
from osgeo import gdal  # noqa: E402
from scipy.optimize import linear_sum_assignment  # noqa: E402

RECORD = "https://data.mendeley.com/public-api/datasets/s23jvbpnr3"
PIXEL, LEFT, TOP = 0.0408, 500000.0, 200000.0  # metres; the origin is made up, the tiles carry none
MATCH_M, EDGE_M = 2.0, 3.0


def fetch(folder):
    if (folder / "instances_test.json").exists():
        return
    opener = urllib.request.build_opener()
    opener.addheaders = [("User-Agent", "forestry-toolkit-benchmark")]  # the service refuses the default one
    urllib.request.install_opener(opener)
    with urllib.request.urlopen(RECORD, timeout=60) as answer:  # nosec B310  # fixed https address
        files = json.load(answer)["files"]
    (url,) = [f["content_details"]["download_url"] for f in files if f["filename"].endswith("FINAL.zip")]
    archive = zipfile.ZipFile(Remote(url))
    for member in archive.namelist():
        path = PurePosixPath(member)
        if path.parts[-2:] == ("annotations", "instances_test.json"):
            save(archive, member, folder)
        elif path.parent.name == "test":
            save(archive, member, folder / "images")


def tif(source, target):
    gdal.Translate(str(target), str(source), bandList=[1, 2, 3], outputSRS="EPSG:32647",
                   outputBounds=[LEFT, TOP, LEFT + 640 * PIXEL, TOP - 640 * PIXEL])
    return str(target)


def matched(truth, found):
    """Pairs within MATCH_M, one to one."""
    if not len(truth) or not len(found):
        return 0
    distance = np.hypot(*(truth[:, None] - found[None]).transpose(2, 0, 1))
    rows, columns = linear_sum_assignment(np.where(distance <= MATCH_M, distance, 1e6))
    return int((distance[rows, columns] <= MATCH_M).sum())


def inner(points):
    size = 640 * PIXEL
    return points[((points >= EDGE_M) & (points <= size - EDGE_M)).all(axis=1)] if len(points) else points


def main(folder, model=None):
    fetch(folder)
    data = json.loads((folder / "instances_test.json").read_text(encoding="utf-8"))
    boxes = {}
    for a in data["annotations"]:
        x, y, w, h = a["bbox"]
        boxes.setdefault(a["image_id"], []).append(((x + w / 2) * PIXEL, (y + h / 2) * PIXEL))
    runs = [("colour, palm profile (default 6.5 m)", "treedetection", {"PROFILE": 1})]
    if model:
        runs += [(f"model, window {window} m", "treedetectiononnx", {"MODEL": model, "WINDOW": window})
                 for window in (55, 40)]
    work = folder / "tif"
    work.mkdir(exist_ok=True)
    counts = {label: np.zeros((2, 4), int) for label, _, _ in runs}  # (all, inner) x (hit, truth, right, found)
    for image in data["images"]:
        name = Path(image["file_name"]).name
        path = tif(folder / "images" / name, work / (Path(name).stem + ".tif"))
        truth = np.array(boxes.get(image["id"], []), float).reshape(-1, 2)
        for label, algorithm, parameters in runs:
            layer = env.run(algorithm, INPUT=path, **parameters)[0]["OUTPUT"]
            points = [f.geometry().asPoint() for f in layer.getFeatures()]
            found = np.array([(p.x() - LEFT, TOP - p.y()) for p in points], float).reshape(-1, 2)
            # recall asks for each true palm, precision for each detection; a partner outside the inner area counts
            for row, (palms, detections) in enumerate(((truth, found), (inner(truth), inner(found)))):
                counts[label][row] += (matched(palms, found), len(palms), matched(truth, detections), len(detections))
    print("tiles", len(data["images"]))
    for label, table in counts.items():
        for area, (hit, truth, right, found) in zip(("all", "inner"), table):
            precision, recall = right / max(found, 1), hit / max(truth, 1)
            f1 = 2 * precision * recall / max(precision + recall, 1e-9)
            print(f"{label:<38} {area:<6} truth={truth:4d} found={found:4d} P={precision:.3f} R={recall:.3f} "
                  f"F1={f1:.3f}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), *sys.argv[2:3])
