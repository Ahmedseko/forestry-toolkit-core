"""Local preflight for HEAD, the Git index and a plugin ZIP. Never echo a matching value or path."""
import collections
import re
import subprocess
import sys
import zipfile
from io import BytesIO
from pathlib import Path

from package import DOCS, PACKAGE, ROOT

BLOCKED = re.compile(
    rb"(?i)(?:^|/)(?:testing_assets|\.git|\.env|__pycache__|\.venv|dist|node_modules)(?:/|$)|"
    rb"\.(?:pth|dll|so|exe|bin|zip|pem|key|onnx|pt|safetensors|tiff?|shp|gpkg|qgz|sqlite|log|csv|jpe?g)$")
CHECKS = {
    "credential": re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:sk-|ftk_|gh[pousr]_|github_pat_|AIza)"
                             rb"[\w-]{30,}|(?:AKIA|ASIA)[A-Z0-9]{16}|https?://[^/\s:@]+:[^/\s@]+@"),
    "literal": re.compile(rb"""(?i)(?:token|password|api[_-]?key|secret)\s*[:=]\s*['"][\w./+=-]{24,}['"]"""),
    "profile": re.compile(rb"(?i)[a-z]:[\\/]+(?:users|documents and settings)[\\/]+|/(?:home|Users)/[\w.-]+/"),
}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def inspect(data, counts, findings):
    for kind, pattern in CHECKS.items():
        for match in pattern.finditer(data):
            # The URL rejection test uses a deliberately invalid address on the reserved example domain.
            if match.group() == b"https://" + b"user:pass@" and data[match.end():].startswith(b"example.org/v1"):
                counts["synthetic URL"] += 1
                continue
            findings[kind] += 1
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        counts["images"] += 1
        if any(tag in data for tag in (b"eXIf", b"iTXt", b"tEXt", b"zTXt")):
            findings["image metadata"] += 1
    else:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            findings["non-text"] += 1
        if b"\0" in data:
            findings["binary"] += 1


def audit(archive):
    counts, findings = collections.Counter(), collections.Counter()
    if git("rev-parse", "--is-shallow-repository").strip() != b"false":
        raise ValueError("Full Git history required")
    objects = set(git("rev-list", "--objects", "--no-object-names", "HEAD").splitlines())
    index = {}
    for row in git("ls-files", "-s", "-z").split(b"\0"):
        if row:
            info, path = row.split(b"\t", 1)
            mode, oid, stage = info.split()
            if mode not in (b"100644", b"100755") or stage != b"0" or BLOCKED.search(path):
                findings["index path or mode"] += 1
            objects.add(oid)
            index[path.decode()] = oid
    if git("ls-files", "-ci", "--exclude-standard"):
        findings["tracked ignored"] += 1
    batch = subprocess.run(["git", "cat-file", "--batch"], cwd=ROOT, check=True,
                           input=b"\n".join(sorted(objects)) + b"\n", stdout=subprocess.PIPE)
    stream = BytesIO(batch.stdout)
    blobs = {}
    for oid in sorted(objects):
        actual, kind, size = stream.readline().split()
        data = stream.read(int(size))
        if actual != oid or stream.read(1) != b"\n":
            raise ValueError("Unreadable object")
        counts[kind.decode()] += 1
        if kind == b"tree":
            while data:
                entry, data = data.split(b"\0", 1)
                mode, name = entry.split(b" ", 1)
                if mode not in (b"40000", b"100644", b"100755") or BLOCKED.search(name):
                    findings["history path or mode"] += 1
                data = data[20:]
        else:
            inspect(data, counts, findings)
            if kind == b"blob":
                blobs[oid] = data
    prefix = PACKAGE.name + "/"
    expected = {p: blobs[oid] for p, oid in index.items() if p.startswith(prefix)}
    expected.update({prefix + p: blobs[index[p]] for p in DOCS})
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            data = z.read(info)
            counts["members"] += 1
            inspect(data, counts, findings)
            if data != expected.pop(info.filename, None) or info.external_attr >> 16 != 0o100644:
                findings["archive mismatch"] += 1
    findings["missing"] += len(expected)
    print(dict(counts), "flags", dict(+findings))
    return int(bool(+findings))


if __name__ == "__main__":
    sys.exit(audit(Path(sys.argv[1])))
