"""Exercise the routing decisions separately from Kestrel and real clocks."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from rollback import route


class Revision:
    def __init__(self, name, statuses, ready=(True,)):
        self.name = name
        self.statuses = iter(statuses)
        self.ready = iter(ready)
        self.calls = []

    def probe(self):
        if not next(self.ready):
            raise RuntimeError("unready")
        return self.name

    def read(self, delay):
        self.calls.append(delay)
        return next(self.statuses), self.name + str(len(self.calls))


def run(first, second, inject=False):
    return route({"v1": (first.probe, first.read), "v2": (second.probe, second.read)}, inject)


class Rollback(unittest.TestCase):
    def test_healthy_stays_on_candidate(self):
        result = run(Revision("A", [200]*2), Revision("B", [200]*4))
        self.assertEqual(["v1"]*2 + ["v2"]*4, [r["revision"] for r in result["requests"]])
        self.assertEqual("v2", result["finalRevision"])

    def test_timeout_routes_next_read_to_rechecked_baseline(self):
        first = Revision("A", [200]*4, [True, True])
        second = Revision("B", [200, 504])
        result = run(first, second, True)
        self.assertEqual([1, 3, 5], [p["beforeRequest"] for p in result["probes"]])
        self.assertEqual([0, 1000], second.calls)
        self.assertEqual([0]*4, first.calls)
        self.assertEqual(["A1", "A2", "B1", "B2", "A3", "A4"],
                         [r["correlationId"] for r in result["requests"]])

    def test_actual_status_triggers_rollback_even_without_injection(self):
        result = run(Revision("A", [200]*5, [True, True]), Revision("B", [504]))
        self.assertEqual("v1", result["finalRevision"])
        self.assertEqual(4, result["probes"][-1]["beforeRequest"])

    def test_unready_fallback_blocks_further_traffic(self):
        first = Revision("A", [200]*2, [True, False])
        second = Revision("B", [504])
        with self.assertRaisesRegex(RuntimeError, "unready"):
            run(first, second)
        self.assertEqual(([0, 0], [0]), (first.calls, second.calls))

    def test_candidate_fails_probe(self):
        second = Revision("B", [], [False])
        with self.assertRaisesRegex(RuntimeError, "unready"):
            run(Revision("A", [200]*2), second)
        self.assertEqual([], second.calls)

    def test_baseline_failure_stops_drill(self):
        with self.assertRaisesRegex(RuntimeError, "504"):
            run(Revision("A", [504]), Revision("B", []))


if __name__ == "__main__":
    unittest.main()
