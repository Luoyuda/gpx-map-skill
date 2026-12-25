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
import unicodedata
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


def map_data(args, root, name, tracks):
    projection = Projection(tracks)
    roads = samples(tracks, projection, args.gap, args.radius)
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

    return {"name": name, "BASE": base, "labels": labels, "roads": net, "view": view}


def sources(paths, by_city):
    groups = {}
    for src in paths:
        if src.is_file() and src.suffix.lower() == ".gpx" and not by_city:
            groups.setdefault("", set()).add(src.resolve())
            continue
        if not src.is_dir():
            raise ValueError(
                f"Expected a parent folder of cities for --by-city, or GPX files without it: {src}"
            )
        found = False
        for p in src.rglob("*"):
            rel = p.relative_to(src)
            if (
                not p.is_file()
                or p.suffix.lower() != ".gpx"
                or p.is_symlink()
                or any(a.startswith(".") for a in rel.parts)
            ):
                continue
            if by_city and len(rel.parts) < 2:
                raise ValueError(
                    f"Place {p.name} in a city subfolder before running --by-city."
                )
            name = unicodedata.normalize("NFC", rel.parts[0]) if by_city else ""
            groups.setdefault(name, set()).add(p.resolve())
            found = True
        if not found:
            raise ValueError(f"No GPX files in {src}")
    return groups


def build(args, root):
    incoming = sources(args.sources, args.by_city)
    archive = root / ("cities-v1.json.gz" if args.by_city else "tracks-v1.json.gz")
    if archive.exists():
        saved = json.loads(gzip.decompress(archive.read_bytes()))
        library = saved if args.by_city else {"": saved}
    else:
        library = {}
    names = sorted(set(library) | set(incoming))
    if not names:
        raise ValueError(
            "No tracks. Specify a GPX folder or existing library with matching mode."
        )
    reports = {}
    cities = []
    for name in names:
        tracks = library.setdefault(name, {})
        reports[name] = ingest(tracks, incoming.get(name, set()))
        if not tracks:
            raise ValueError(f"No usable tracks in {name}")
        cities.append(map_data(args, root, name, tracks))
    stats = {
        k: sum(report[k] for report in reports.values())
        for k in next(iter(reports.values()))
    }
    if args.by_city:
        stats["cities"] = reports
    print(compact(stats), flush=True)
    if args.check:
        return
    payload = compact(
        {
            "cities": cities,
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
        atomic(
            archive,
            gzip.compress(
                compact(library if args.by_city else library[""]).encode(), mtime=0
            ),
        )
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
    p.add_argument(
        "--by-city",
        action="store_true",
        help="Group GPX by immediate child folder. Use the same option for library rebuilds.",
    )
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
