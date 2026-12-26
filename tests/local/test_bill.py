"""The bill reads the ledger correctly, and notices when it should not.

Runs with no cluster: a proxy on a local port, a real ledger on disk, then the
bill command over that file.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

import bill  # noqa: E402
from test_proxy import Proxy  # noqa: E402


class TheBill(unittest.TestCase):

    def setUp(self):
        self.p = Proxy(cap=200)
        self.addCleanup(self.p.stop)

    def test_it_counts_what_was_spent_and_what_was_refused(self):
        for _ in range(8):
            self.p.post({"prompt": "x", "max_tokens": 50})
        s = bill.summarise(self.p.ledger)
        self.assertEqual(s["lines"], 8)
        self.assertGreater(s["allowed"], 0)
        self.assertGreater(s["refused"], 0)
        self.assertEqual(s["lines"], s["allowed"] + s["refused"] + s["upstream_error"])

    def test_the_cap_shows_as_held(self):
        for _ in range(8):
            self.p.post({"prompt": "x", "max_tokens": 50})
        s = bill.summarise(self.p.ledger)
        self.assertFalse(s["over_cap"])
        self.assertLessEqual(s["worst_spent"], 200)

    def test_an_overrun_is_reported_as_one(self):
        self.p.post({"prompt": "x", "max_tokens": 50})
        s = bill.summarise(self.p.ledger)
        self.assertEqual(s["cap"], 200, "the ledger should carry its cap")
        s["worst_spent"] = 600          # what the parallel bug looked like
        text, ok = bill.render(s, self.p.ledger)
        self.assertFalse(ok)
        self.assertIn("OVERRUN", text)

    def test_it_prints_a_table_a_person_can_read(self):
        self.p.post({"prompt": "x", "max_tokens": 50})
        s = bill.summarise(self.p.ledger)
        text, ok = bill.render(s, self.p.ledger)
        self.assertIn("total", text)
        self.assertIn("cap", text)
        self.assertTrue(ok)

    def test_the_command_runs_on_a_file(self):
        self.p.post({"prompt": "x", "max_tokens": 50})
        r = subprocess.run([sys.executable, os.path.join(ROOT, "bill.py"), self.p.ledger],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("consistent", r.stdout)

    def test_a_missing_ledger_fails_loudly(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "bill.py"),
                            "/tmp/definitely-not-a-ledger.jsonl"],
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no ledger", (r.stdout + r.stderr))


if __name__ == "__main__":
    unittest.main(verbosity=2)
