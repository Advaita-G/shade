import json
import tempfile
import unittest
from pathlib import Path

from shade import db, score
from tests.test_score import c


class ResumeTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.con = db.connect(Path(d.name) / "db")
        self.addCleanup(self.con.close)
        self.cases = [c(i, "s", "2026-11-01", v) for i, v in enumerate(("good", "bad"))]
        self.count = 0

    def evaluate(self, answers, model="sonnet"):
        def call(prompt, **kwargs):
            self.count += 1
            v = answers.pop(0)
            return json.dumps({"verdict": v, "confidence": 0.8}) if v else None

        return score.run_score(
            self.cases, modes=("none",), run=call, con=self.con, model=model, log=lambda *_: None
        )

    def test_interrupt_resume_and_invalidate(self):
        self.cases[0]["request"] = "first"
        with self.assertRaises(score.Incomplete):
            self.evaluate(["unsure", None])
        result = self.evaluate(["bad"])
        self.assertEqual(self.count, 3)
        self.assertEqual(result["modes"]["none"]["unsure"], 1)
        self.assertNotIn("%", score.summary(result))
        self.cases[0]["final"] = "changed"
        self.evaluate(["good"])
        self.evaluate(["good", "bad"], "other")
        self.assertEqual(self.count, 6)

    def test_no_score_on_empty(self):
        self.cases = []
        with self.assertRaises(score.Incomplete):
            self.evaluate([])

    def test_defaults_cannot_start_inference(self):
        from unittest.mock import patch

        from shade import cli, practice
        from tests.test_store_label import turn

        path = self.con.execute("pragma database_list").fetchone()[2]
        task = turn()
        db.upsert_turn(self.con, task)
        db.set_label(self.con, task.case_id, "bad", "strong", "manual", "fix")
        self.con.commit()
        with (
            patch("shade.local.chat", side_effect=AssertionError("inference")),
            patch("shade.score.run_model", side_effect=AssertionError("cloud")),
        ):
            cli.main(["--db", path, "score"])
            self.assertIn("memory", db.state_get(self.con, "last_score")["modes"])
            with (
                patch("shade.edits.replay", return_value={"repo": "unused", "train": []}),
                patch.object(practice, "validate"),
                patch("shade.edits.infer", return_value=None),
            ):
                with self.assertRaisesRegex(SystemExit, "--model"):
                    cli.main(["--db", path, "practice", "--edits", "price"])
            with self.assertRaisesRegex(SystemExit, "--model"):
                cli.main(["--db", path, "practice", "fixture.json"])
            with self.assertRaisesRegex(SystemExit, "--model"):
                cli.main(["--db", path, "trust", "chat-0", "--test", "fixture.json"])

    def test_notes_exclude_later_edits(self):
        import os
        from unittest.mock import patch

        note = Path(self.con.execute("pragma database_list").fetchone()[2]).parent / "rules.md"
        note.write_text("later answer")
        os.utime(note, (1800000000, 1800000000))
        with (
            patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(note.parent)),
            patch.object(score, "NOTE_DIRS", []),
            patch.object(score, "NOTE_FILES", [note]),
        ):
            self.assertEqual(score.notes_before("2026-01-01T00:00:00Z"), "")
            self.assertIn("later answer", score.notes_before("2099-01-01T00:00:00Z"))

    def test_notes_only_come_from_the_selected_profile(self):
        import os
        from unittest.mock import patch

        root = Path(self.con.execute("pragma database_list").fetchone()[2]).parent
        profile = root / "profile"
        profile.mkdir()
        note = profile / "CLAUDE.md"
        note.write_text("Selected profile only")
        unrelated = root / "other.md"
        unrelated.write_text("Unrelated private marker")
        (profile / "TASTE.md").symlink_to(unrelated)
        with patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(profile)):
            text = score.notes_before("2099-01-01T00:00:00Z")
            self.assertIn("Selected profile", text)
            self.assertNotIn("Unrelated", text)
