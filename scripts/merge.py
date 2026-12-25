"""Single centerline for overlapping traces. Disconnected areas stay separate."""

import math

import networkx as nx
import numpy as np
import shapely as sh
from PIL import Image, ImageDraw
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree
from skimage.morphology import skeletonize


def _close_gaps(edges):
    """Remove idle intervals without changing simultaneous branches or geometry."""
    cursor = 0
    skipped = 0
    for edge in sorted(edges, key=lambda item: item[0]):
        start, finish = edge[:2]
        skipped += max(0, start - cursor)
        edge[:2] = [start - skipped, finish - skipped]
        cursor = max(cursor, finish)


def centerlines(roads, radius=14):
    points = np.concatenate(roads)
    low, high = points.min(axis=0), points.max(axis=0)
    cell = max(1, min(4, int(radius / 7)), int(np.ceil(max(high - low) / 7200)))
    origin = np.floor((low - 150) / cell) * cell
    shape = np.ceil((high + 160 - origin) / cell).astype(int)
    r = max(radius, 1.5 * cell)
    # buffer all input lines into a continuous footprint
    buf = sh.unary_union(
        [sh.LineString(a).simplify(2).buffer(r, quad_segs=5) for a in roads]
    )
    im = Image.new("L", tuple(shape))
    d = ImageDraw.Draw(im)
    for poly in sorted(sh.get_parts(buf), key=lambda p: p.envelope.area, reverse=True):
        for j, line in enumerate([poly.exterior, *poly.interiors]):
            if j and (
                sh.Polygon(line).area < 4.8 * r * r
                or (
                    line.length > 32 * r
                    and sh.Polygon(line).area < line.length * 0.62 * r
                )
            ):
                continue
            d.polygon(
                [
                    tuple(a)
                    for a in ((np.array(line.coords) - origin) / cell)
                    .round()
                    .astype(int)
                ],
                fill=int(j == 0),
            )
    Y, X = np.where(skeletonize(np.array(im, dtype=bool)))
    G = nx.Graph()
    for x, y in zip(X.tolist(), Y.tolist()):
        G.add_node((x, y))
        for a, b in [(-1, 0), (0, -1), (-1, -1), (1, -1)]:
            if (x + a, y + b) not in G:
                continue
            if a * b and ((x + a, y) in G or (x, y + b) in G):
                continue
            G.add_edge((x, y), (x + a, y + b), weight=cell * math.hypot(a, b))

    def chains(stops=frozenset()):
        seen = set()
        for u in sorted(G, key=lambda n: G.degree(n) == 2 and n not in stops):
            for v in G[u]:
                if (u, v) in seen:
                    continue
                p = [u, v]
                seen.update([(u, v), (v, u)])
                while len(G[p[-1]]) == 2 and p[-1] not in stops:
                    w = next(x for x in G[p[-1]] if x != p[-2])
                    if (p[-1], w) in seen:
                        break
                    seen.update([(p[-1], w), (w, p[-1])])
                    p.append(w)
                yield p

    for j in range(3):
        for p in list(chains()):
            if (
                p[0] in G
                and p[-1] in G
                and len(p) * cell < 1.1 * r
                and len(p) > 1
                and not (G.degree(p[0]) == G.degree(p[-1]) == 1)
            ):
                if G.degree(p[0]) == 1:
                    G.remove_nodes_from(p[:-1])
                elif G.degree(p[-1]) == 1:
                    G.remove_nodes_from(p[1:])
    G.remove_nodes_from(list(nx.isolates(G)))
    parts = sorted(nx.connected_components(G), key=len, reverse=True)
    if not parts:
        raise ValueError("未提取出有效路线")
    # A wave may begin in the middle of a degree-two chain. Cut at every
    # entry point so each chain only rises to a single maximum and falls.
    source = min(G, key=lambda n: n[1])
    entries = {source}
    V = G.copy()
    connected = set(parts[0])
    for part in parts[1:]:
        left = list(connected)
        right = list(part)
        ds, js = cKDTree(left).query(right)
        k = ds.argmin()
        # Virtual links affect animation timing only. Emit only edges from G.
        entries.update((left[js[k]], right[k]))
        V.add_edge(left[js[k]], right[k], weight=ds[k] * cell)
        connected.update(part)
    dist = nx.single_source_dijkstra_path_length(V, source, weight="weight")
    out = []
    for p in chains(entries):
        a = np.array(p) * cell + origin
        if len(p) > 4:
            a[1:-1] = (
                gaussian_filter1d(a.astype(float), 2.5, axis=0, mode="nearest")[1:-1]
                .round()
                .astype(int)
            )
        idx = np.argmax([dist[v] for v in p])
        for t, l in [(a[: idx + 1], p[0]), (a[idx:][::-1], p[-1])]:
            if len(t) < 2:
                continue
            line = sh.LineString(t).simplify(1.1 * cell)
            if line.length == 0:
                continue
            out.append(
                [
                    round(dist[l]),
                    max(round(dist[l]) + 1, round(dist[p[idx]])),
                    sh.get_coordinates(line).round().astype(int).ravel().tolist(),
                ]
            )
    if not out:
        raise ValueError("没有可绘制的路段")
    _close_gaps(out)
    return out
