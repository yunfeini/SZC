"""Fault-injection tests plus a real SimGrid build. No model or queue submission required."""

import json
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np
import scipy.sparse as sp

from agents import choice
from measure import compile_plan, execute
from protocol import CELLS, Ledger, Offer, authorized, schedule
from replay import run_simgrid

HERE = Path(__file__).resolve().parent
CFG = json.loads((HERE / "config.json").read_text())


class ProtocolTest(unittest.TestCase):
    def setUp(self):
        self.offers = {
            (c, l, m): Offer(c, l, m, c + l + m, "offered", 0.1)
            for c in ("a", "b")
            for l in ("cpu", "gpu")
            for m in ("published", "rule")
        }
        self.prior = {"a": {"cpu": 2, "gpu": 5}, "b": {"cpu": 2, "gpu": 1}}

    def run_cell(self, arm, opening=1, menu="cpu"):
        return schedule(
            "a",
            "b",
            arm,
            menu,
            opening,
            2,
            self.offers,
            self.prior,
            "rule",
            "rule",
            {},
            CFG,
        )

    def test_four_cells_same_a_and_conditional_gain(self):
        results = [self.run_cell(c) for c in CELLS]
        self.assertEqual(len({str(r[1]["events"][0]) for r in results}), 1)
        self.assertEqual([r[1]["used_new_b"] for r in results], [0, 0, 0, 1])
        self.assertEqual(self.run_cell("anticipate_gpu")[0], results[-1][0])
        self.assertEqual(self.run_cell("all_known")[1]["attempts"], 0)
        self.assertEqual(self.run_cell("11", menu="both")[1]["used_new_b"], 0)

    def test_reply_changes_direction_without_reading_future_execution(self):
        self.prior["a"]["gpu"] = 1
        self.assertEqual(self.run_cell("11")[1]["direction"], "cpu")
        k = "a", "gpu", "rule"
        self.offers[k] = replace(self.offers[k], status="declined")
        _, r = self.run_cell("11")
        self.assertEqual(r["direction"], "gpu")
        self.assertEqual(r["refused"], 1)
        _, masked = self.run_cell("masked")
        self.assertEqual(masked["direction"], "cpu")
        self.assertEqual(masked["events"][1]["start"], r["events"][1]["start"])

    def test_no_peeking_or_free_timeout(self):
        k = "b", "gpu", "rule"
        before = self.run_cell("01")
        del self.offers[k]
        self.assertEqual(before, self.run_cell("01"))
        _, r = self.run_cell("11", 0.05)
        self.assertEqual(r["attempts"], 1)
        self.assertEqual(r["expired"], 1)
        self.assertEqual(r["planning_s"], 0.1)
        self.assertEqual(self.run_cell("guarded", 0.001)[1]["attempts"], 0)

    def test_expiry_and_decline_restore_queue(self):
        k = "b", "gpu", "rule"
        self.offers[k] = replace(self.offers[k], status="declined")
        self.assertEqual(self.run_cell("11")[0], self.run_cell("original")[0])
        self.offers[k] = replace(self.offers[k], status="offered", cost=5)
        self.assertEqual(self.run_cell("11")[0], self.run_cell("original")[0])

    def test_three_deadlines(self):
        p = self.offers["a", "gpu", "rule"]
        for variables, status in [
            ((1, 1, 2, 2, 1), "accepted"),
            ((2, 1, 3, 3, 1), "reply_expired"),
            ((1, 2, 1, 2, 1), "confirmation_expired"),
            ((1, 2, 2, 1, 1), "started"),
        ]:
            self.assertEqual(authorized(p, *variables), status)

    def test_atomic_stale_partial_duplicate(self):
        l = Ledger({"a": (1, 8, {"x"}), "b": (2, 3, {"y"})})
        a = ("a", 1, 8, "x", True, 9)
        b = ("b", 2, 3, "y", True, 9)
        for invalid in (
            [a],
            [a, a],
            [a, ("b", 1, 3, "y", True, 9)],
            [a, ("b", 2, 4, "y", True, 9)],
            [a, ("b", 2, 3, "z", True, 9)],
            [a, ("b", 2, 3, "y", False, 9)],
        ):
            self.assertFalse(l.commit("k", invalid, 2))
            self.assertFalse(l.started)
        self.assertFalse(l.commit("k", [a, b], 10))
        self.assertTrue(l.commit("k", [a, b], 9))
        self.assertTrue(l.commit("k", [a, b], 10))
        self.assertFalse(l.commit("again", [a, b], 9))
        self.assertFalse(l.commit("k", [b, a], 9))

    def test_ollama_unavailable_and_bad_response(self):
        for effect in (
            TimeoutError("offline"),
            [
                {
                    "done_reason": "stop",
                    "prompt_eval_count": 1,
                    "eval_count": 1,
                    "message": {"content": '{"lane":"other"}'},
                }
            ],
        ):
            with patch("agents.request", side_effect=effect):
                response, record = choice(
                    1, CFG, "cluster", {}, {"lane": ["cpu"]}, "ask"
                )
                self.assertIsNone(response)
                self.assertIn("error", record)


class ToolTest(unittest.TestCase):
    def test_residual_after_inverse_permutation(self):
        a = sp.csr_matrix([[1.0, 2.0, 0.0], [0.0, 3.0, 1.0], [1.0, 0.0, 4.0]])
        b = np.array([1.0, 4.0, 2.0])
        raw = a.copy()
        for method in ("lu", "ilu"):
            plan = {"method": method, "scaling": "row_max", "permutation": "rcm"}
            self.assertTrue(execute(a, b, plan, "cpu", CFG)["pass"])
            with self.assertRaises(ValueError):
                compile_plan(a, b, plan, "gpu")
            with self.assertRaises(ValueError):
                compile_plan(a, b, {**plan, "tolerance": 1}, "cpu")
        self.assertEqual((raw != a).nnz, 0)
        with patch("measure.public.run", return_value=(np.zeros_like(b), 0)):
            self.assertFalse(
                execute(a, b, {**plan, "method": "lu"}, "cpu", CFG)["pass"]
            )

    def test_full_manifest_and_snapshot_isolation(self):
        from lab import steps

        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            full = dict(steps(out, "full"))
            tiny = dict(steps(out, "smoke"))
            self.assertEqual(full["reference"][-1], "full")
            self.assertEqual(tiny["reference"][-1], "audit")
            self.assertIn("suite", full)
            self.assertNotIn("archived_suite", full)
            self.assertNotIn("prefix", full)
            self.assertEqual(full["loop"][-1], "full")
            self.assertEqual(full["report"][-1], str(out))

    def test_real_simgrid(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "engine"
            subprocess.run([str(HERE / "build.sh"), str(exe)], check=True)
            jobs = [(1, 0, 2, 0, 3, 0), (1, 1, 2, 1, 3, 1), (1, 0, 2, 1, 3, 0)]
            self.assertEqual(
                list(run_simgrid(exe, jobs).values()),
                [(1, 3, 3, 6), (4, 6, 1, 4), (1, 3, 1, 4)],
            )


if __name__ == "__main__":
    unittest.main()
