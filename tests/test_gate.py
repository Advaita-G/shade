import tempfile
import unittest
from pathlib import Path

from shade import db, gate
from shade.model import Edit, Turn


def T(edits=True, final="Done, fixed the header."):
    return [
        Turn(
            "s",
            0,
            "2026-12-19",
            "/p",
            "claude",
            "fix header",
            [Edit("a.css", "a", "b")] if edits else [],
            [],
            final,
        )
    ]


class GateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.con = db.connect(Path(tmp.name) / "g.db")
        self.addCleanup(self.con.close)
        db.state_put(self.con, "gate_on", True)
        for i in range(30):
            self.con.execute(
                "insert into cases(id, session, idx, ts, label) values(?,?,?,?,?)",
                (f"h:{i}", "h", i, "2026-11-01", "bad"),
            )
        self.calls = 0

    def judge(self, verdict="bad", conf=0.95):
        def j(*a, **k):
            self.calls += 1
            return {
                "verdict": verdict,
                "confidence": conf,
                "because": "too plain",
                "like_case": "h:1",
                "fix_hint": "add hierarchy",
            }

        return j

    def run_gate(self, turns, judge=None, event=None):
        return gate.decide(
            event or {"transcript_path": "x"},
            self.con,
            judge=judge or self.judge(),
            parse=lambda p: turns,
        )

    def test_no_edits_or_no_claim_allows_without_model(self):
        self.assertEqual(self.run_gate(T(edits=False))[0], "allow")
        self.assertEqual(self.run_gate(T(final="What color do you want?"))[0], "allow")
        self.assertEqual(self.calls, 0)

    def test_confident_bad_blocks_with_reason(self):
        action, msg = self.run_gate(T())
        self.assertEqual(action, "block")
        self.assertIn("too plain", msg)
        self.assertIn("add hierarchy", msg)

    def test_low_confidence_allows(self):
        self.assertEqual(self.run_gate(T(), judge=self.judge(conf=0.5))[0], "allow")

    def test_cache_and_block_limit(self):
        self.assertEqual(self.run_gate(T())[0], "block")
        self.assertEqual(self.run_gate(T())[0], "block")
        self.assertEqual(self.run_gate(T())[0], "allow")  # third time: limit
        self.assertEqual(self.calls, 1)  # same diff judged once

    def test_unsure_allows(self):
        self.assertEqual(self.run_gate(T(), judge=self.judge("unsure", 0.0))[0], "allow")

    def test_gate_off_and_learning(self):
        db.state_put(self.con, "gate_on", False)
        self.assertEqual(self.run_gate(T())[0], "allow")
        db.state_put(self.con, "gate_on", True)
        self.con.execute("delete from cases")
        self.assertIn("learning", self.run_gate(T())[1])

    def test_main_fails_open_on_bad_input(self):
        self.assertEqual(gate.main("{not json"), 0)


if __name__ == "__main__":
    unittest.main()
