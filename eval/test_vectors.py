"""The vectors cache: rows a device made are read on another machine by the same photo list.

    python3 -m unittest discover -s eval -p 'test_*.py'
"""

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path, PureWindowsPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import real_faces as rf  # noqa: E402

# Prints one row a listed photo, the way `openworld-eval vectors` does, with the unit asked for.
STUB = """#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
unit = args[args.index("--unit") + 1]
provider = "StubGpu" if unit == "fast" else "StubCpu"
if args[0] == "check":
    print(json.dumps({"provider": provider, "family": "stub-os", "check": {"detector": [0.5], "embedder": [[1.0, 0.0]]}}))
    sys.exit()
for line in open(args[args.index("--list") + 1]).read().splitlines():
    path = line.split("\\t")[0]
    print(json.dumps({"path": path, "provider": provider, "faces": []}))
"""


class VectorsAcrossMachines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.stub = root / "openworld-eval"
        self.stub.write_text(STUB)
        self.stub.chmod(self.stub.stat().st_mode | stat.S_IEXEC)
        self.bundles = root / "bundles"
        (self.bundles / "fast").mkdir(parents=True)
        (self.bundles / "fast" / "manifest.toml").write_text('sha256 = "' + "0" * 64 + '"\n')
        self.root = root

    def tearDown(self):
        self.tmp.cleanup()

    def photos(self, data):
        return [str(data / "lfw" / name) for name in ("a.jpg", "b.jpg")]

    def test_a_devices_rows_are_read_by_another_machines_paths(self):
        device_data, linux_data = self.root / "mac" / "data", self.root / "linux" / "data"
        made = self.root / "made"
        device = rf.Vectors(str(self.stub), str(self.bundles), "fast", made, 2, device_data, "fast")
        factors = {p: 0.5 for p in self.photos(device_data)}
        device.rows(self.photos(device_data), factors=factors, canvas=(1280, 720))
        cached = (made / next(made.glob("vectors-*.jsonl")).name).read_text()
        self.assertNotIn(str(device_data), cached)
        described = device.describe()
        self.assertEqual(described["check"], {"detector": [0.5], "embedder": [[1.0, 0.0]]})
        (made / rf.DEVICE_FILE).write_text(json.dumps(described))

        os.chmod(self.stub, 0)  # Linux never runs the tool for a device's rows.
        linux = rf.Vectors(str(self.stub), str(self.bundles), "fast", self.root / "cache", 2, linux_data, made_on=made)
        rows = linux.rows(self.photos(linux_data), factors={p: 0.5 for p in self.photos(linux_data)}, canvas=(1280, 720))
        self.assertEqual(sorted(rows), self.photos(linux_data))
        self.assertEqual(linux.providers, {"StubGpu"})
        with self.assertRaises(SystemExit):
            linux.rows(self.photos(linux_data))

    def test_the_unit_is_part_of_the_key(self):
        data = self.root / "data"
        cpu = rf.Vectors(str(self.stub), str(self.bundles), "fast", self.root / "cache", 1, data)
        fast = rf.Vectors(str(self.stub), str(self.bundles), "fast", self.root / "cache", 1, data, "fast")
        self.assertNotEqual(cpu.key, fast.key)
        self.assertEqual(cpu.rows(self.photos(data))[self.photos(data)[0]]["provider"], "StubCpu")
        self.assertEqual(fast.rows(self.photos(data))[self.photos(data)[0]]["provider"], "StubGpu")


class LinuxOrder(unittest.TestCase):
    def test_paths_sort_as_on_linux_whatever_the_system(self):
        # Windows sorts its paths without case; the order a list is hashed in must not move.
        windows = [PureWindowsPath(p) for p in ("C:/d/aa.jpg", "C:/d/Ab.jpg", "C:/d/a-b/x.jpg", "C:/d/a/x.jpg")]
        self.assertEqual([p.name for p in rf.linux_order(windows)], ["Ab.jpg", "x.jpg", "x.jpg", "aa.jpg"])
        self.assertEqual([p.parent.name for p in rf.linux_order(windows)][1:3], ["a", "a-b"])
        posix = [Path("/d/aa.jpg"), Path("/d/Ab.jpg"), Path("/d/a-b/x.jpg"), Path("/d/a/x.jpg")]
        self.assertEqual(rf.linux_order(posix), sorted(posix))


if __name__ == "__main__":
    unittest.main()
