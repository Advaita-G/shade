import tempfile
import unittest
from pathlib import Path

from shade import db, practice


def example(q):
    return {"ask": q, "want": "RIGHT"}


def pack():
    return {
        "request": "Fix duplicate payment retries",
        "baseline": "Current setup",
        "guidance": {"retry": "Check the persisted payment count after retry."},
        "train": [example("retry a payment"), example("normal purchase")],
        "holdout": [example("resubmit order"), example("buy a ticket")],
    }


class PracticeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.con = db.connect(Path(tmp.name) / "test.db")
        self.addCleanup(self.con.close)

    def test_transfer_without_leaking_the_answers(self):
        calls = []

        def agent(prompt):
            calls.append(prompt)
            self.assertNotIn("RIGHT", prompt)
            self.assertIn("Current setup", prompt)
            return (
                "RIGHT" if "persisted" in prompt or "normal" in prompt or "ticket" in prompt else "WRONG"
            )

        r = practice.experiment(self.con, "payments", pack(), run=agent)
        self.assertTrue(r["eligible"])
        self.assertEqual(r["holdout"]["before"], 1)
        self.assertEqual(r["holdout"]["after"], 2)
        self.assertEqual(len(calls), 8)
        practice.adopt(self.con, "payments")
        self.assertIn("persisted", practice.brief(self.con, "Prevent duplicate payment retries"))
        self.assertFalse(practice.brief(self.con, "Improve calendar navigation"))
        practice.experiment(self.con, "payments", pack(), run=agent)
        self.assertEqual(len(calls), 8)

    def test_regression_rejects_even_if_total_improves(self):
        p = pack()
        p["holdout"].append(example("retry after timeout"))

        def agent(prompt):
            return "RIGHT" if ("ticket" in prompt) != ("persisted" in prompt) else "WRONG"

        r = practice.experiment(self.con, "payments", p, run=agent)
        self.assertFalse(r["eligible"])
        with self.assertRaises(ValueError):
            practice.adopt(self.con, "payments")

    def test_no_overlapping_prompts_or_missing_outputs(self):
        p = pack()
        p["holdout"][0] = example(" Retry  a PAYMENT ")
        with self.assertRaises(ValueError):
            practice.experiment(self.con, "orders", p, run=lambda _: "RIGHT")
        with self.assertRaises(RuntimeError):
            practice.experiment(self.con, "orders", pack(), run=lambda _: None)
        self.assertFalse(practice.brief(self.con, "duplicate payment retries"))

    def test_refinement_uses_harmed_examples_before_fresh_tasks(self):
        p = pack()
        p["guidance"] = {}

        def agent(prompt):
            if prompt.startswith("Write one"):
                return "Always change it"
            if prompt.startswith("Revise"):
                self.assertIn("normal purchase", prompt)
                self.assertNotIn("resubmit order", prompt)
                return "Only retry when needed"
            if "Always change" in prompt:
                return "WRONG" if "normal" in prompt else "RIGHT"
            return "RIGHT" if any(s in prompt for s in ("Only retry", "normal", "ticket")) else "WRONG"

        r = practice.experiment(self.con, "pay", p, run=agent, learn=True)
        self.assertTrue(r["eligible"])
        self.assertEqual(r["trials"][0]["broken"], [2])

    def test_old_evidence_cannot_reactivate_an_expired_hint(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from types import SimpleNamespace

        from shade import cli

        report = practice.experiment(
            self.con, "orders", pack(), run=lambda p: "RIGHT" if "persisted" in p else "WRONG"
        )
        practice.adopt(self.con, "orders")
        for key in ("trial:orders", "active:orders"):
            row = db.state_get(self.con, key)
            row["date"] = "2000-01-01T00:00:00+00:00"
            db.state_put(self.con, key, row)
        self.assertFalse(practice.brief(self.con, report["request"]))
        with self.assertRaisesRegex(ValueError, "expired"):
            practice.adopt(self.con, "orders")
        with redirect_stdout(StringIO()) as output:
            cli.cmd_status(SimpleNamespace(connection=self.con))
        self.assertIn("orders expired", output.getvalue())

    def test_already_correct_training_still_measures_later_work(self):
        from shade import local

        def run(text):
            return "WRONG" if "ticket" in text else "RIGHT"

        for model in (local.MODEL, local.LARGE):
            report = practice.experiment(self.con, "all", pack(), run=run, learn=True, model=model)
            self.assertEqual(report["calls"], 4)
            self.assertEqual(report["holdout"]["after"], 1)
            self.assertEqual(report["holdout"]["before"], 1)
            self.assertFalse(report["eligible"])
