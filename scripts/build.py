# /// script
# requires-python = ">=3.11,<3.14"
# dependencies = [
#   "defusedxml>=0.7,<1", "filelock>=3.16,<4", "numpy>=2,<3", "scipy>=1.13,<2",
#   "networkx>=3.3,<4", "shapely>=2.0,<3", "Pillow>=10,<14",
#   "scikit-image>=0.24,<0.27", "mapbox-vector-tile>=2.2,<3"
# ]
# ///
"""Build one self-contained, animated GPX map. Only retain source geometry on opt-in."""

import argparse
import contextlib
import gzip
import hashlib
import json
import os
import tempfile
from pathlib import Path

import numpy as np
from basemap import ASSETS, Projection, background
from defusedxml import ElementTree as ET
from filelock import FileLock
from merge import centerlines
from scipy.ndimage import gaussian_filter1d


def compact(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def parse(source):
    root = ET.parse(source).getroot()
    if root.tag.split("}")[-1] != "gpx":
        raise ValueError(f"Invalid GPX: {source.name}")

    def points(node, tag):
        result = []
        for item in node.findall("{*}" + tag):
            x, y = float(item.attrib["lon"]), float(item.attrib["lat"])
            if not (-180 <= x <= 180 and -85 < y < 85):
                raise ValueError("Invalid or polar coordinates")
            if not result or result[-1] != [x, y]:
                result.append([x, y])
        return result

    tracks = []
    for trk in root.findall("{*}trk"):
        segs = [points(n, "trkpt") for n in trk.findall("{*}trkseg")]
        segs = [s for s in segs if len(s) > 1]
        if segs:
            tracks.append(segs)
    if not tracks:
        raise ValueError(f"{source.name}: no recorded GPX tracks (trk/trkseg/trkpt)")
    return tracks


def samples(tracks, projection, gap, radius):
    roads = []
    for segments in tracks.values():
        n = len(roads)
        for seg in segments:
            p = projection.coords(seg)
            cuts = np.where(np.linalg.norm(np.diff(p, axis=0), axis=1) > gap)[0] + 1
            for part in np.split(p, cuts):
                dist = np.r_[0, np.linalg.norm(np.diff(part, axis=0), axis=1).cumsum()]
                if dist[-1] < 5:
                    continue
                steps = np.linspace(
                    0, dist[-1], max(3, round(dist[-1] / min(5, radius / 2)) + 1)
                )
                a = np.column_stack([np.interp(steps, dist, col) for col in part.T])
                smooth = gaussian_filter1d(a, 1.1, axis=0, mode="nearest")
                smooth[[0, -1]] = a[[0, -1]]
                roads.append(smooth)
        if len(roads) == n:
            raise ValueError(
                "Track has no usable segment. Check --gap and sampling density."
            )
    return roads


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(data)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def ingest(tracks, files):
    previous = len(tracks)
    dup = 0
    for file in sorted(files):
        for segments in parse(file):
            rounded = [np.round(seg, 7).tolist() for seg in segments]
            key = hashlib.sha256(compact(rounded).encode()).hexdigest()
            if key in tracks:
                dup += 1
            else:
                tracks[key] = segments
    return {
        "files": len(files),
        "previous": previous,
        "added": len(tracks) - previous,
        "duplicates": dup,
        "total": len(tracks),
    }


def build(args, root):
    files = set()
    for src in args.sources:
        if src.is_file() and src.suffix.lower() == ".gpx":
            files.add(src.resolve())
        elif src.is_dir():
            found = {
                p.resolve()
                for p in src.rglob("*")
                if p.is_file()
                and p.suffix.lower() == ".gpx"
                and not p.is_symlink()
                and not p.name.startswith(".")
            }
            if not found:
                raise ValueError(f"No GPX files in {src}")
            files.update(found)
        else:
            raise ValueError(f"Expected GPX file or folder: {src}")
    archive = root / "tracks-v1.json.gz"
    tracks = (
        json.loads(gzip.decompress(archive.read_bytes())) if archive.exists() else {}
    )
    stats = ingest(tracks, files)
    if not tracks:
        raise ValueError("No tracks. Specify a GPX file, folder or existing --library.")
    projection = Projection(tracks)
    roads = samples(tracks, projection, args.gap, args.radius)
    print(compact(stats), flush=True)
    if args.check:
        return
    cloud = np.concatenate(roads)
    lo, hi = cloud.min(axis=0), cloud.max(axis=0)
    view = [
        *((lo + hi) / 2).tolist(),
        *np.maximum(hi - lo + args.radius * 3, 150).tolist(),
    ]
    net = centerlines(roads, args.radius)
    base, labels = background(view, root, projection, args.no_basemap)
    payload = compact(
        {
            "BASE": base,
            "labels": labels,
            "roads": net,
            "view": view,
            "title": args.title,
            "subtitle": args.subtitle,
            "plain": args.no_basemap,
        }
    )
    page = (
        (ASSETS / "map.html")
        .read_text(encoding="utf-8")
        .replace(
            "__PAYLOAD__",
            payload.replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026"),
        )
    )
    atomic(args.output, page.encode("utf-8"))
    if args.library and stats["added"]:
        atomic(archive, gzip.compress(compact(tracks).encode(), mtime=0))
    print(args.output.resolve())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "sources",
        nargs="*",
        type=Path,
        help="GPX files or folders, searched recursively",
    )
    p.add_argument(
        "--library",
        type=Path,
        help="Store and reuse this collection locally (optional)",
    )
    p.add_argument("--output", "-o", type=Path, default=Path("outputs/map.html"))
    p.add_argument("--title", default="我的足迹")
    p.add_argument("--subtitle", default="G P X   /   M A P")
    p.add_argument(
        "--radius",
        type=float,
        default=14,
        help="Merge buffer in metres per side (3–80)",
    )
    p.add_argument(
        "--gap",
        type=float,
        default=350,
        help="Break segments at jumps over this many metres",
    )
    p.add_argument(
        "--no-basemap", action="store_true", help="Skip all map tile requests"
    )
    p.add_argument(
        "--check",
        action="store_true",
        help="Validate sources and print counts without updating the archive",
    )
    args = p.parse_args()
    if not 3 <= args.radius <= 80 or not 0 < args.gap <= 400000:
        p.error("Check --radius or --gap")
    if args.output.suffix.lower() != ".html":
        p.error("Output must be an HTML file")
    os.umask(0o077)
    with contextlib.ExitStack() as stack:
        if args.library:
            root = args.library.expanduser()
            root.mkdir(parents=True, exist_ok=True)
            stack.enter_context(FileLock(str(root / ".lock"), timeout=60))
        else:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        build(args, root)


if __name__ == "__main__":
    main()
