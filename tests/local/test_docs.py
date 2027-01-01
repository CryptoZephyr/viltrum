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
        site = read("site", "index.html")
        spent, cap, yes, no = re.search(r"spent (\d+) of (\d+), (\d+) allowed, (\d+) refused", log).groups()
        self.assertIn("%s of %s spent, %s allowed, %s refused" % (spent, cap, yes, no), readme)
        self.assertRegex(site, r"%s<span[^>]*>/</span>%s</b>" % (spent, cap))
        spent, cap, yes, _ = re.search(r"overrun the cap  spent (\d+) of (\d+), (\d+) allowed of (\d+)", log).groups()
        self.assertIn("against %s tokens: %s spent, %s allowed" % (cap, spent, yes), readme)
        walled = read("docs", "runs", "claude-code-walled.txt")
        self.assertIn("8 of 8 passed", walled)
        spent, cap = map(int, re.search(r"the cap held  spent (\d+) of (\d+)", walled).groups())
        for page in (readme, site):
            self.assertIn("declined at {:,} of {:,}".format(spent, cap), page)
        self.assertIn("{:,} tokens unspent".format(cap - spent), readme)
        self.the_races(readme, site)

    def the_races(self, readme, site):
        table, clean = read("docs", "runs", "races", "README.md"), 0
        for n in range(1, 8):
            log = read("docs", "runs", "races", "race-%d.txt" % n)
            most, spent, cap = map(int, re.search(r"(\d+) at the most, (\d+) spent, cap (\d+)", log).groups())
            self.assertLessEqual(most, cap)
            ok = "7 of 7 held. A CLEAN RACE" in log
            clean += ok
            row = re.search(r"race %d</a>.*" % n, site).group(0)
            said = re.findall(r"[\d,]{6,}", row)
            self.assertEqual(said, ["{:,}".format(x) for x in (cap, spent, most)])
            self.assertEqual("not clean" not in row, ok)
            winner = re.search(r"winner: copy-(\d)", log).group(1)
            self.assertIn("copy %s</td>" % winner, row)
            line = re.search(r"\[%d\]\(race.*" % n, table).group(0)
            for x in (cap, spent, most):
                self.assertIn("{:,}".format(x), line)
            if n == 4:
                refused = len(re.findall(r"  refused in ", log))
                for page in (readme, site):
                    self.assertIn("%d calls" % refused, page)
                    for who, paid in re.findall(r"\] (reader|copy-\d) +spent +(\d+)", log):
                        self.assertIn("{:,}".format(int(paid)), page)
        self.assertEqual(clean, 6)
        self.assertIn("7 races, 6 clean", site)
        self.assertIn("Six races were clean", readme)

    def test_the_docs_page_says_what_the_run_logs_say(self):
        page, log = read("site", "docs.html"), read("docs", "runs", "cluster-22-checks.txt")
        said = re.search(r"spent (\d+) of (\d+), (\d+) allowed, (\d+) refused", log).groups()
        self.assertIn("cap %s</td><td>%s spent, %s allowed, %s declined" % (
            said[1], said[0], said[2], said[3]), page)
        ask, spent, left = re.search(r"asked (\d+) a call, spent (\d+) of (\d+)", log).groups()
        self.assertIn("one ask of %s with %s left</td><td>%s spent" % (ask, left, spent), page)
        spent, cap, yes, of = re.search(r"overrun the cap  spent (\d+) of (\d+), (\d+) allowed of (\d+)", log).groups()
        self.assertIn("cap %s, after the fix</td><td>%s spent, %s allowed, %d declined" % (
            cap, spent, yes, int(of) - int(yes)), page)
        yes, no, spent = re.search(r"100 calls, cap 400: (\d+) allowed, (\d+) refused, (\d+) spent",
                                   read("docs", "runs", "local-checks.txt")).groups()
        self.assertIn("cap 400</td><td>%s spent, %s allowed, %s declined" % (spent, yes, no), page)
        self.assertIn("%s allowed, %s refused, %s spent" % (yes, no, spent), read("README.md"))

    def test_the_local_log_is_of_this_suite(self):
        size = unittest.TestLoader().discover(HERE, top_level_dir=HERE).countTestCases()
        log = read("docs", "runs", "local-checks.txt")
        self.assertEqual(re.findall(r"^Ran (\d+) tests", log, re.M), [str(size)])
        self.assertRegex(log, r"\nOK\s*$")

    def test_a_machine_from_a_point_is_always_told_its_egress(self):
        for path in (("README.md",), ("test_all.py",), ("race.py",), ("docs", "RUNBOOK.md")):
            for line in read(*path).splitlines():
                if "machine create" in line and "--point" in line:
                    self.assertIn("--egress eth0=none", line, path)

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
