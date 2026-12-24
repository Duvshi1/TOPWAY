"""python -B tools/test_shop_core.py  - runs on a throwaway copy; uploads and pushes are faked."""
import json, os, subprocess, sys, tempfile, unittest, zipfile
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shop_core as s
from PIL import Image
APKS = "C:/Topway/shop-uzeb/apk/"
SIM, OPENER = APKS + "00.apk", APKS + "17.apk"

class T(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); d = self.t.name
        self.run_ = lambda *a: subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@t"] + list(a), cwd=d, check=True, capture_output=True)
        os.mkdir(d + "/icons"); self.run_("init", "-q", "-b", "main")
        with open(d + "/manifest.json", "w") as F: json.dump({"apps": [{"name": "Tools", "package": s.SELF, "url": "u"}, {"name": "Shop", "package": "a.b", "store": True, "category": "x"}]}, F)
        self.run_("add", "."); self.run_("commit", "-qm", "i")
        real = s.engine.run; self.pushed = []
        def fake(cmd, **k):
            if "push" in cmd: self.pushed.append(cmd); return ""
            return real(cmd, **k)
        self.up = mock.Mock(return_value="https://x/app.apk")
        for p in (mock.patch.object(s.engine, "REPO", d), mock.patch.object(s.engine, "MANIFEST", d + "/manifest.json"), mock.patch.object(s.engine, "run", fake),
                  mock.patch.object(s.engine, "upload_asset", self.up), mock.patch.object(s, "pull"), mock.patch.object(s.engine, "token", lambda: "s3cr3t"), mock.patch.object(s.urllib.request, "urlopen", side_effect=OSError("offline"))):
            p.start(); self.addCleanup(p.stop)
        self.addCleanup(self.t.cleanup); self.d = d
    def add(self, *a, **k): return s.add_or_update(*a, log=lambda x: None, **k)
    def test_add_from_file(self):
        e = self.add("בדיקה", SIM, category="כלים"); got = s.load()["apps"][-1]
        self.assertEqual((got["name"], got["package"], got["versionCode"], got["category"]), ("בדיקה", "com.sim.targetsim", 1, "כלים"))
        self.assertEqual(got["size"], os.path.getsize(SIM)); self.assertEqual(Image.open(os.path.join(self.d, e["icon"])).size, (192, 192))
        self.assertEqual(len(self.pushed), 1); self.assertNotIn("s3cr3t", " ".join(self.pushed[0]))
    def test_edit_without_file_keeps_app(self):
        self.add("A", SIM); self.up.reset_mock(); before = s.load()["apps"][-1]
        self.add("B", category="z", package="com.sim.targetsim"); after = s.load()["apps"][-1]
        self.assertEqual((after["name"], after["sha256"], after["icon"]), ("B", before["sha256"], before["icon"])); self.up.assert_not_called()
    def test_older_version_needs_yes(self):
        self.add("A", SIM); m = s.load(); m["apps"][-1]["versionCode"] = 9; s.save(m)
        with self.assertRaisesRegex(s.ShopError, "Cancelled"): self.add("A", SIM, confirm=lambda q: False)
    def test_wrong_file_for_app(self):
        self.add("A", SIM)
        with self.assertRaisesRegex(s.ShopError, "different app"): self.add("A", OPENER, package="com.sim.targetsim")
    def test_bad_inputs_change_nothing(self):
        before = s.load(); junk = self.d + "/j.apk"; __import__("pathlib").Path(junk).write_text("<html>")
        x = self.d + "/x.xapk"; zipfile.ZipFile(x, "w").writestr("base.apk", "x")
        for src, why in ((junk, "web page"), (x, "bundle"), ("https://play.google.com/store/apps/details?id=a", "Google account"), ("abc", "not a web link"), ("", "Paste a link")):
            with self.assertRaisesRegex(s.ShopError, why): self.add("A", src)
        with self.assertRaisesRegex(s.ShopError, "picture"): self.add("A", SIM, icon=junk)
        self.assertEqual(s.load(), before); self.assertEqual(self.pushed, [])
    def test_failed_upload_changes_nothing(self):
        before = s.load(); self.up.side_effect = s.ShopError("no net")
        with self.assertRaises(s.ShopError): self.add("A", SIM)
        self.assertEqual(s.load(), before)
    def test_remove_and_protect(self):
        s.remove("a.b", log=lambda x: None); self.assertEqual([a["package"] for a in s.load()["apps"]], [s.SELF])
        with self.assertRaises(s.ShopError): s.remove(s.SELF)
    def test_retry_after_failed_push(self):
        with mock.patch.object(s, "push_changes", side_effect=s.ShopError("push")):
            with self.assertRaises(s.ShopError): self.add("A", SIM)
        self.add("A", SIM); self.assertEqual(len(self.pushed), 1)
    def test_drive_links(self):
        i = "1dBeWbB_jQ-w06IUJiHwWRrF7T2CMli50"
        for u in ("https://drive.google.com/file/d/%s/view?usp=sharing", "https://drive.google.com/open?id=%s", "https://drive.google.com/uc?export=download&id=%s&confirm=t"): self.assertEqual(s.drive_id(u % i), i)
        self.assertIsNone(s.drive_id("https://evil.com/?id=" + i))
unittest.main()
