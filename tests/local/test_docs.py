"""The numbers a judge reads are the numbers the code and the run logs hold."""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


class TheNumbers(unittest.TestCase):

    def test_the_local_count_is_the_size_of_this_suite(self):
        size = unittest.TestLoader().discover(HERE, top_level_dir=HERE).countTestCases()
        said = re.findall(r"(\d+) checks (?:on the cap|in about|that need no|\W*the cap, the clamp)",
                          read("README.md"))
        said += re.findall(r"(\d+)(?: checks)? with no cluster", read("site", "index.html"))
        self.assertGreaterEqual(len(said), 5)
        self.assertEqual({int(n) for n in said}, {size})

    def test_the_cluster_numbers_are_in_the_run_log(self):
        log, readme = read("docs", "runs", "cluster-22-checks.txt"), read("README.md")
        before, after = re.search(r"counter (\d+) before, (\d+) after", log).groups()
        self.assertIn("counter %s before, %s after" % (before, after), readme)
        lines, end, start = re.search(r"one first line, (\d+) lines, went on to (\d+) from (\d+)", log).groups()
        self.assertIn("%s lines, one first line, counter %s to %s" % (lines, start, end), readme)

    def test_the_throttle_is_the_one_in_the_code(self):
        import demo
        self.assertEqual(demo.RATE_PER_VISITOR, 15)
        for page in (read("README.md"), read("site", "index.html"), read("demo.py")):
            self.assertIn("ifteen calls per", page)
            self.assertNotRegex(page, r"[Ff]ive calls per")

    def test_the_command_on_the_site_does_what_it_says(self):
        import subprocess
        self.assertIn("python3 proxy.py --cap 500", read("site", "index.html"))
        out = subprocess.run([sys.executable, os.path.join(ROOT, "proxy.py"), "--help"],
                             capture_output=True, text=True).stdout
        self.assertIn("--cap", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
