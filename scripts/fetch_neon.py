"""
python fetch_neon.py FOLDER: the annotated evaluation plots of the NeonTreeEvaluation benchmark, for validate_neon.py.

Weinstein et al. (2021), https://doi.org/10.5281/zenodo.5914554, CC BY 4.0. Only the RGB image, the LiDAR canopy
height model and the crown annotations of each annotated plot are read out of the 3.9 GB archive, with HTTP range
requests. Keep FOLDER outside the repository.
"""
import io
import sys
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

ROOT = "https://zenodo.org/api/records/5914554/files/"
BLOCK = 1 << 20


class Remote(io.RawIOBase):
    """A file on a server that answers range requests, for zipfile."""

    def __init__(self, url):
        self.url, self.at, self.cache = url, 0, {}
        first = urllib.request.Request(url, headers={"Range": "bytes=0-0"})
        with urllib.request.urlopen(first, timeout=120) as answer:  # nosec B310  # fixed https address
            self.size = int(answer.headers["Content-Range"].rsplit("/", 1)[1])

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.at

    def seek(self, offset, whence=0):
        self.at = offset + (0, self.at, self.size)[whence]
        return self.at

    def _block(self, n):
        if n not in self.cache:
            end = min(self.size, (n + 1) * BLOCK) - 1
            request = urllib.request.Request(self.url, headers={"Range": f"bytes={n * BLOCK}-{end}"})
            with urllib.request.urlopen(request, timeout=300) as answer:  # nosec B310  # fixed https address
                self.cache = dict(list(self.cache.items())[-31:])
                self.cache[n] = answer.read()
        return self.cache[n]

    def read(self, size=-1):
        stop = self.size if size < 0 else min(self.size, self.at + size)
        out = bytearray()
        while self.at < stop:
            n, inside = divmod(self.at, BLOCK)
            part = self._block(n)[inside:inside + stop - self.at]
            out += part
            self.at += len(part)
        return bytes(out)


def save(archive, member, folder):
    """One member under its bare file name: names from the archive never choose the path."""
    target = folder / PurePosixPath(member).name
    if not target.exists():
        folder.mkdir(parents=True, exist_ok=True)
        target.write_bytes(archive.read(member))


def main(folder):
    notes = zipfile.ZipFile(Remote(ROOT + "annotations.zip/content"))
    boxes = {PurePosixPath(m).stem: m for m in notes.namelist()
             if m.endswith(".xml") and "__MACOSX" not in m}
    plots = zipfile.ZipFile(Remote(ROOT + "evaluation.zip/content"))
    members = {}
    for m in plots.namelist():
        path = PurePosixPath(m)
        if "__MACOSX" in path.parts:  # resource forks under the same names
            continue
        if "RGB" in path.parts and m.endswith(".tif"):
            members.setdefault(path.stem, {})["rgb"] = m
        elif "CHM" in path.parts and m.endswith(".tif"):
            members.setdefault(path.stem.removesuffix("_CHM"), {})["chm"] = m
    wanted = sorted(name for name in boxes if {"rgb", "chm"} <= members.get(name, {}).keys())
    print("annotations", len(boxes), "plots with image and height model", len(wanted))
    for n, name in enumerate(wanted):
        save(plots, members[name]["rgb"], folder / "rgb")
        save(plots, members[name]["chm"], folder / "chm")
        save(notes, boxes[name], folder / "boxes")
        if n % 40 == 0:
            print(n, flush=True)
    print("done")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
