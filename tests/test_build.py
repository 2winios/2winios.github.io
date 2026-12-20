import sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build

CFG = {"prefix": "x", "maintainer": "m <m@m>", "meta_version": "1", "revision": "+aio1",
       "upstreams": ["http://u/"],
       "stages": [{"id": "base", "name": "b", "system": ["ldid"], "mirror": []},
                  {"id": "all", "name": "a", "system": [], "mirror": ["p"]}]}


def deb(ver, script=b"#!/bin/sh\nkillall -9 SpringBoard backboardd || true\nkillall -9 other\n"):
    return build.ar_write([("debian-binary", b"2.0\n"), ("control.tar.gz", build.control_tar({
        "control": f"Package: p\nVersion: {ver}\nArchitecture: iphoneos-arm\n".encode(),
        "postinst": script})), ("data.tar.gz", b"DATA")])


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        build.OUT = Path(self.tmp.name)
        (build.OUT / "debs").mkdir()
        self.state, self.warn = {}, []

    def tearDown(self):
        self.tmp.cleanup()

    def run_sync(self, ver, raw=None, size=None, index=None):
        import hashlib
        raw = raw or deb(ver)
        idx = index or (f"Package: p\nVersion: {ver}\nFilename: ./debs/p.deb\n"
                        f"Size: {size or len(raw)}\nMD5Sum: {hashlib.md5(raw).hexdigest()}\n").encode()
        with mock.patch.object(build, "fetch", lambda u: idx if u.endswith("Packages") else raw):
            build.sync(CFG, self.state, self.warn.append)

    def test_update_and_repack(self):
        self.run_sync("1.0")
        self.run_sync("1.1")
        self.assertEqual(self.state["p"]["version"], "1.1")
        build.index(CFG, self.state)
        files = build.control_files((build.OUT / self.state["p"]["file"]).read_bytes())
        self.assertIn(b"Version: 1.1+aio1", files["control"])
        self.assertIn(b"Pre-Depends: x.base", files["control"])
        self.assertNotIn(b"SpringBoard", files["postinst"])
        self.assertIn(b"killall -9 other", files["postinst"])
        self.assertEqual(len(list((build.OUT / "debs").glob("p_*"))), 1)

    def test_failures_keep_previous(self):
        self.run_sync("1.0")
        before = dict(self.state["p"])
        self.run_sync("0.9")                                  # downgrade
        self.run_sync("1.0", raw=deb("1.0", b"#!/bin/sh\n"))  # silently changed
        self.run_sync("1.2", size=5)                          # truncated
        self.run_sync("1.3", index=b"<html>error</html>")     # broken index
        self.assertEqual(self.state["p"], before)
        self.assertGreaterEqual(len(self.warn), 4)

    def test_repo_is_self_contained(self):
        # Zebra only sees this repo, not the default palera1n sources.
        root = Path(build.__file__).parent
        cfg = build.json.loads((root / "packages.json").read_text())
        stanzas = list(build.parse((root / "docs/Packages").read_text()))
        self.assertEqual(build.unresolved(stanzas, cfg["bootstrap"]), [])
        self.assertTrue(build.unresolved(stanzas, []))

    def test_vendor_is_all_or_nothing(self):
        import hashlib
        cfg = dict(CFG, bootstrap=[], vendor=[
            {"index": "http://v/Packages", "base": "http://v/", "packages": ["a", "b"]}])

        def vdeb(name, ver, extra="", arch="iphoneos-arm"):
            return build.ar_write([("debian-binary", b"2.0\n"), ("control.tar.gz", build.control_tar({
                "control": f"Package: {name}\nVersion: {ver}\nArchitecture: {arch}\n{extra}".encode()})),
                ("data.tar.gz", b"DATA")])

        def run(index_ver, corrupt=False, **b):
            """Publish index_ver of a and b; keyword arguments alter b's file."""
            debs = {"a": vdeb("a", index_ver), "b": vdeb(**{"name": "b", "ver": index_ver, **b})}
            idx = "\n".join(f"Package: {n}\nVersion: {index_ver}\nFilename: {n}.deb\n"
                            f"SHA256: {hashlib.sha256(d).hexdigest()}\n" for n, d in debs.items()).encode()
            if corrupt:
                debs["b"] += b"x"
            with mock.patch.object(build, "fetch", lambda u: idx if u.endswith("Packages") else debs[u[-5]]):
                build.sync_vendor(cfg, self.state, self.warn.append)
            return {self.state[n]["version"] for n in "ab"}
        self.assertEqual(run("1"), {"1"})
        self.assertEqual(run("2", corrupt=True), {"1"})
        self.assertEqual(run("3", extra="Depends: newlib\n"), {"1"})
        self.assertEqual(run("4", name="evil"), {"1"})
        self.assertEqual(run("5", ver="4.9"), {"1"})
        self.assertEqual(run("6", arch="iphoneos-arm64"), {"1"})
        self.assertEqual(len(self.warn), 5)
        self.assertEqual(run("7"), {"7"})

    def test_never_publish_incomplete(self):
        with self.assertRaises(SystemExit):
            build.index(CFG, {})


if __name__ == "__main__":
    unittest.main()
