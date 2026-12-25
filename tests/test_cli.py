"""Exercise the public CLI with generated data, no tile requests."""

import gzip
import json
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
        self.assertGreaterEqual(len(data["roads"]), 2)
        for _, _, line in data["roads"]:
            self.assertTrue(min(line[::2]) > 0 or max(line[::2]) < 0)


if __name__ == "__main__":
    unittest.main()
