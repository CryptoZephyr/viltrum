#!/usr/bin/env python3
"""The demo's throttle, without a vendor or a cluster.

The demo spends real tokens, so the endpoint that spends them has to be
rate limited. These checks fire at the limiter directly.
"""

import importlib.util
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
spec = importlib.util.spec_from_file_location(
    "demo", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "demo.py"))
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


class Visitor:
    """Stands in for a request: the limiter reads the forwarded header, then the socket."""

    def __init__(self, ip, forwarded=None):
        self.client_address = (ip, 1234)
        self.headers = {"x-forwarded-for": forwarded} if forwarded else {}


class Throttle(unittest.TestCase):
    def setUp(self):
        demo.RATE.clear()
        demo.RATE["_all"] = []

    def test_fifteen_calls_then_refused(self):
        v = Visitor("10.0.0.1")
        allowed = [demo.Handler._throttled(v) for _ in range(17)]
        self.assertEqual(allowed, [False] * 15 + [True, True])

    def test_one_visitor_does_not_block_another(self):
        a, b = Visitor("10.0.0.1"), Visitor("10.0.0.2")
        for _ in range(15):
            demo.Handler._throttled(a)
        self.assertFalse(demo.Handler._throttled(b))

    def test_the_hour_ceiling_stops_everyone(self):
        demo.RATE_PER_HOUR = 3
        try:
            visitors = [Visitor(f"10.0.1.{i}") for i in range(5)]
            allowed = [demo.Handler._throttled(v) for v in visitors]
            self.assertEqual(allowed, [False, False, False, True, True])
        finally:
            demo.RATE_PER_HOUR = 240

    def test_the_forwarded_visitor_is_counted_not_the_ingress(self):
        # behind the ingress every request arrives from the proxy address
        a = Visitor("127.0.0.1", forwarded="203.0.113.7")
        b = Visitor("127.0.0.1", forwarded="203.0.113.8, 10.0.0.1")
        for _ in range(15):
            demo.Handler._throttled(a)
        self.assertTrue(demo.Handler._throttled(a))
        self.assertFalse(demo.Handler._throttled(b))

    def test_old_hits_age_out(self):
        v = Visitor("10.0.0.9")
        for _ in range(15):
            demo.Handler._throttled(v)
        self.assertTrue(demo.Handler._throttled(v))
        # pretend the window has passed
        demo.RATE[v.client_address[0]] = [t - demo.RATE_WINDOW - 1 for t in demo.RATE[v.client_address[0]]]
        self.assertFalse(demo.Handler._throttled(v))


if __name__ == "__main__":
    unittest.main(verbosity=2)
