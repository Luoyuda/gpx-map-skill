"""Project local GPX coordinates and embed vector map features from OpenFreeMap."""

import json
import math
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import shapely as sh
from mapbox_vector_tile import decode

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def mercator(a):
    return (
        np.column_stack(
            (
                (a[:, 0] + 180) / 360,
                (1 - np.arcsinh(np.tan(np.radians(a[:, 1]))) / np.pi) / 2,
            )
        )
        * 8192
    )


class Projection:
    def __init__(self, tracks):
        pts = np.concatenate(
            [np.asarray(seg) for track in tracks.values() for seg in track]
        )
        # Center the longitude interval across the date line when necessary.
        self.offset = 360 if np.ptp(pts[:, 0]) > 180 else 0
        xy = self.tiles(pts)
        self.origin = (xy.min(axis=0) + xy.max(axis=0)) / 2
        self.unit = (
            40075016.68
            * math.cos(math.radians((pts[:, 1].min() + pts[:, 1].max()) / 2))
            / 8192
        )
        if np.ptp(xy, axis=0).max() * self.unit > 400000:
            raise ValueError(
                "Use separate collections for regions more than 400 km across."
            )

    def tiles(self, p):
        xy = mercator(p)
        if self.offset:
            xy[p[:, 0] < 0, 0] += 8192
        return xy

    def coords(self, pts):
        return (self.tiles(np.asarray(pts)) - self.origin) * self.unit


def get(url):
    return subprocess.check_output(
        ["curl", "-fsSL", "--compressed", "--retry", "2", "--max-time", "30", url]
    )


def background(view, root, projection, plain=False):
    x, y, w, h = view
    ORIGIN, UNIT = projection.origin, projection.unit
    layers = {
        k: [] for k in ["wood", "water", "sea", "block", "river", "low", "med", "high"]
    }
    if plain:
        layers.update({f"coast{i}": [] for i in range(7)})
        return layers, []
    radius = max(w * 0.72, h * 1.04, 750)
    lo = ORIGIN + np.array([x - radius, y - radius * 0.90]) / UNIT
    hi = ORIGIN + np.array([x + radius, y + radius * 0.90]) / UNIT
    z = 14
    while z > 4 and (2 * radius / UNIT) * 2 ** (z - 13) > 6:
        z -= 1
    factor = 2 ** (13 - z)
    ix, iy = np.floor(lo / factor).astype(int)
    ex, ey = np.ceil(hi / factor).astype(int)
    keys = [(i, j) for i in range(ix, ex) for j in range(max(iy, 0), min(ey, 2**z))]
    cache = root / "tiles"
    cache.mkdir(exist_ok=True)

    def tile(i, j):
        return cache / f"{z}_{i}_{j}.pbf"

    missing = [k for k in keys if not tile(*k).is_file()]
    if missing:
        print("正在获取扩展区域底图瓦片", len(missing), flush=True)
        url = json.loads(get("https://tiles.openfreemap.org/planet"))["tiles"][0]
        if not url.startswith("https://tiles.openfreemap.org/"):
            raise ValueError("请检查 OpenFreeMap 地图源")

        def fetch(ij):
            i, j = ij
            data = get(url.format(z=z, x=i % (2**z), y=j))
            p = tile(i, j)
            p.with_suffix(".tmp").write_bytes(data)
            os.replace(p.with_suffix(".tmp"), p)

        with ThreadPoolExecutor(4) as pool:
            list(pool.map(fetch, missing))

    labels = {}
    seas = []
    classes = {
        k: layer
        for layer, ks in [
            ("high", "primary trunk motorway"),
            ("med", "tertiary secondary"),
            ("low", "minor service path track pier"),
        ]
        for k in ks.split()
    }
    for i, j in keys:
        data = decode(tile(i, j).read_bytes(), default_options={"y_coord_down": True})
        if "place" in data:
            obj = data["place"]
            for feat in obj["features"]:
                props = feat["properties"]
                label = props.get("name")
                if not label or len(label) > 42 or feat["geometry"]["type"] != "Point":
                    continue
                xy = (
                    (np.array(feat["geometry"]["coordinates"]) / obj["extent"] + [i, j])
                    * factor
                    - ORIGIN
                ) * UNIT
                priority = {
                    "city": 0,
                    "town": 1,
                    "suburb": 2,
                    "village": 3,
                    "neighbourhood": 4,
                }.get(props.get("class"), 5)
                if priority < 5:
                    labels.setdefault(
                        label,
                        [
                            priority,
                            *xy.round().astype(int).tolist(),
                            label,
                            1 if priority <= 1 else 0,
                        ],
                    )
        for name in [
            "transportation",
            "water",
            "waterway",
            "landcover",
            "landuse",
            "park",
        ]:
            if name not in data:
                continue
            obj = data[name]
            for feat in obj["features"]:
                props = feat["properties"]
                cat = props.get("class")
                kind = None
                if name == "transportation" and props.get("brunnel") != "tunnel":
                    kind = classes.get(cat)
                if name == "water":
                    kind = "sea" if cat == "ocean" else "water"
                if name == "waterway" and cat in ["canal", "river", "stream"]:
                    kind = "river"
                if name == "landcover" or name == "park" and cat != "nature_reserve":
                    kind = "wood"
                if name == "landuse":
                    kind = "block"
                if not kind:
                    continue
                for part in sh.get_parts(sh.geometry.shape(feat["geometry"])):
                    if part.geom_type == "Polygon":
                        lines = [part.exterior, *part.interiors]
                    elif part.geom_type == "LineString":
                        lines = [part]
                    else:
                        continue
                    curves = [
                        (
                            (
                                (sh.get_coordinates(a) / obj["extent"] + [i, j])
                                * factor
                                - ORIGIN
                            )
                            * UNIT
                        )
                        .round()
                        .astype(int)
                        for a in lines
                    ]
                    layers[kind].extend(
                        a.ravel().tolist() for a in curves if len(a) > 1
                    )
                    if kind == "sea":
                        seas.append(sh.make_valid(sh.Polygon(curves[0], curves[1:])))
    ocean = sh.unary_union(seas)
    for i, r in enumerate([0, 60, 145, 255, 400, 580, 810]):
        layers["coast" + str(i)] = (
            [
                sh.get_coordinates(p).round().astype(int).ravel().tolist()
                for p in sh.get_parts(ocean.buffer(-r).simplify(7).boundary)
            ]
            if seas
            else []
        )
    return layers, [entry[1:] for entry in sorted(labels.values())[:420]]
