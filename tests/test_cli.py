"""Exercise the public CLI with generated data, no tile requests."""

import gzip
import json
import math
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class MapTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.output = self.path / "out.html"
        self.archive = self.path / "library/tracks-v1.json.gz"

    def build(self, *args, fail=False):
        p = subprocess.run(
            [
                "uv",
                "run",
                "--python",
                "3.11",
                str(ROOT / "scripts/build.py"),
                "--no-basemap",
                "--library",
                "library",
                "-o",
                "out.html",
                *args,
            ],
            check=False,
            cwd=self.path,
            capture_output=True,
            text=True,
        )
        if fail:
            self.assertNotEqual(p.returncode, 0)
            return
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout.splitlines()[0])

    def payload(self):
        js = self.output.read_text(encoding="utf-8").split("plain } = ", 1)[1]
        return json.JSONDecoder().raw_decode(js)[0]

    def assert_continuous(self, roads):
        # The clock starts on a real edge and never advances over an empty gap.
        cursor = 0
        self.assertTrue(roads)
        for start, finish, line in sorted(roads):
            self.assertGreaterEqual(start, 0)
            self.assertLessEqual(start, cursor)
            self.assertGreater(finish, start)
            meters = math.fsum(
                math.hypot(line[k] - line[k - 2], line[k + 1] - line[k - 1])
                for k in range(2, len(line), 2)
            )
            self.assertLessEqual(meters, 1.25 * (finish - start) + 6)
            cursor = max(cursor, finish)

    def test_mid_edge_origin(self):
        # The northernmost point is inside the chain, away from either endpoint.
        f = self.path / "arch.gpx"
        f.write_text(
            "<gpx><trk><trkseg>"
            + "".join(
                f'<trkpt lon="{x / 1000}" lat="{(4 - abs(x)) / 1000}"/>'
                for x in range(-4, 5)
            )
            + "</trkseg></trk></gpx>"
        )
        self.build(f)
        edges = self.payload()["cities"][0]["roads"]
        self.assert_continuous(edges)
        self.assertEqual(len([e for e in edges if e[0] == 0]), 2)

    def test_incremental(self):
        source = ROOT / "examples/demo.gpx"
        other = self.path / "renamed.GPX"
        other.write_bytes(source.read_bytes())
        self.assertEqual(self.build(source, other)["duplicates"], 4)
        first = self.output.read_bytes()
        self.assertEqual(self.build(other)["added"], 0)
        self.assertEqual(first, self.output.read_bytes())
        self.assertEqual(len(json.loads(gzip.decompress(self.archive.read_bytes()))), 4)
        before = self.archive.read_bytes()
        other.write_text("<gpx/>")
        self.build(other, fail=True)
        self.assertEqual(before, self.archive.read_bytes())
        self.assertEqual(first, self.output.read_bytes())
        other.write_text(
            '<gpx><trk><trkseg><trkpt lat="48.85" lon="2.33"/><trkpt lat="48.85" lon="2.332"/></trkseg></trk></gpx>'
        )
        self.assertEqual(self.build(other, "--check")["total"], 5)
        self.assertEqual(before, self.archive.read_bytes())
        self.assertEqual(self.build(other)["total"], 5)
        self.assertNotEqual(first, self.output.read_bytes())

    def test_cities(self):
        parent = self.path / "places"
        east = parent / "East" / "nested"
        west = parent / "West"
        east.mkdir(parents=True)
        west.mkdir()
        sample = (ROOT / "examples/demo.gpx").read_text()
        (east / "a.gpx").write_text(sample)
        far = '<gpx><trk><trkseg><trkpt lat="40" lon="-70"/><trkpt lat="40" lon="-70.002"/></trkseg></trk></gpx>'
        (west / "b.gpx").write_text(far)
        self.build(parent, fail=True)
        result = self.build("--by-city", parent)
        self.assertEqual(result["cities"]["East"]["added"], 4)
        self.assertEqual(result["cities"]["West"]["added"], 1)
        maps = self.payload()["cities"]
        self.assertEqual([x["name"] for x in maps], ["East", "West"])
        self.assertNotEqual(maps[0]["roads"], maps[1]["roads"])
        for city in maps:
            self.assert_continuous(city["roads"])
        self.assertEqual(self.build("--by-city", parent)["duplicates"], 5)
        (east / "a.gpx").unlink()
        (west / "c.gpx").write_text(far.replace("-70.002", "-70.003"))
        report = self.build("--by-city", parent)
        self.assertEqual(report["total"], 6)
        self.assertEqual(report["added"], 1)
        self.assertEqual(self.payload()["cities"][0], maps[0])
        self.assertEqual(self.build("--by-city")["total"], 6)
        (parent / "loose.gpx").write_text(far)
        before = self.output.read_bytes()
        self.build("--by-city", parent, fail=True)
        self.assertEqual(before, self.output.read_bytes())

    def test_gaps_and_title(self):
        f = self.path / "trace.gpx"
        f.write_text(
            '<gpx><trk><name>DO_NOT_COPY</name><trkseg><trkpt lat="0" lon="0"/><trkpt lat="0" lon="0.002"/></trkseg><trkseg><trkpt lat="0" lon="0.010"/><trkpt lat="0" lon="0.012"/></trkseg></trk></gpx>'
        )
        title = "A & B </script><script>throw 1</script>"
        self.build(f, "--title", title)
        data = self.payload()
        self.assertEqual(data["title"], title)
        self.assertNotIn("DO_NOT_COPY", self.output.read_text())
        self.assertNotIn(title, self.output.read_text())
        self.assertGreaterEqual(len(data["cities"][0]["roads"]), 2)
        self.assert_continuous(data["cities"][0]["roads"])
        for _, _, line in data["cities"][0]["roads"]:
            self.assertTrue(min(line[::2]) > 0 or max(line[::2]) < 0)


if __name__ == "__main__":
    unittest.main()
