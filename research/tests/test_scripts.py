"""R-01 Part D: the old scripts are portable. Temp folders only; no network."""
import glob, os, re, shutil, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
RESEARCH = os.path.dirname(HERE)
sys.path.insert(0, RESEARCH)
import gdelt_fetch  # noqa: E402


class NoHiddenDependencies(unittest.TestCase):
    def test_no_cloud_paths_and_no_exec(self):
        files = glob.glob(os.path.join(RESEARCH, "*.py")) + glob.glob(os.path.join(RESEARCH, "lib", "*.py"))
        for f in files:
            src = open(f, encoding="utf-8").read()
            self.assertNotIn("/home/claude", src, f)
            self.assertIsNone(re.search(r"\bexec\s*\(", src), f)


class GdeltFailuresAreLogged(unittest.TestCase):
    def test_a_failed_coin_is_written_to_the_csv_and_an_existing_one_is_reported(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "AAA.json"), "w") as f:
            f.write("x" * 2000)
        boom = mock.Mock(side_effect=OSError("timed out"))
        with mock.patch.object(gdelt_fetch, "OUT", d), \
                mock.patch.object(gdelt_fetch, "FAILURES", os.path.join(d, "gdelt_failures.csv")), \
                mock.patch.object(gdelt_fetch, "Q", {"AAA": "Aaa", "BBB": "Bbb"}), \
                mock.patch.object(gdelt_fetch.urllib.request, "urlopen", boom), mock.patch("builtins.print"):
            counts = gdelt_fetch.main(retries=2, wait=lambda s: None)
        self.assertEqual(counts, {"ok": 0, "skipped": 1, "failed": 1})
        rows = open(os.path.join(d, "gdelt_failures.csv"), encoding="utf-8").read().splitlines()
        self.assertEqual(rows[0], "coin,query,attempts,last_error,utc")
        self.assertTrue(rows[1].startswith("BBB,Bbb,2,OSError: timed out"))


if __name__ == "__main__":
    unittest.main()
