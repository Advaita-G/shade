import tempfile
import unittest
from pathlib import Path

from shade import cli, db, gate
from shade.model import Edit, redact
from tests.test_gate import T
from tests.test_store_label import turn


class BoundaryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / "lib.db")
        self.con = db.connect(self.path)
        self.addCleanup(self.con.close)

    def test_redaction_at_ingress(self):
        t = turn()
        t.edits = [
            Edit("config.py", "old", "API_KEY=unsaved123"),
            Edit(".env.local", "", "OTHER=unsaved123"),
        ]
        t.commands = ["export TOKEN=unsaved123"]
        db.upsert_turn(self.con, t)
        self.assertNotIn("unsaved123", str(db.cases(self.con)))
        self.assertNotIn("unsaved123", redact("+API_KEY=unsaved123"))

    def test_programmatic_edits_do_not_enter_the_personal_library(self):
        t = turn()
        t.human = False
        t.automated = True
        self.assertFalse(db.upsert_turn(self.con, t))
        self.assertFalse(db.cases(self.con))

    def test_rescan_after_forget(self):
        t = turn()
        db.upsert_turn(self.con, t)
        self.con.commit()
        cli.main(["--db", self.path, "forget", "/p"])
        db.upsert_turn(self.con, t)
        self.assertFalse(db.cases(self.con))
        t.cwd = "/project"
        db.upsert_turn(self.con, t)
        self.assertEqual(len(db.cases(self.con)), 1)

    def test_missing_test_commands(self):
        db.state_put(self.con, "gate_on", True)
        for i in range(30):
            t = turn(session=str(i))
            db.upsert_turn(self.con, t)
            db.set_label(self.con, t.case_id, "bad", "strong", "spoken", "")
        for final in ("Tests passed.", "All green."):
            result = gate.decide(
                {"transcript_path": "t"}, self.con, parse=lambda p, final=final: T(final=final)
            )
            self.assertEqual(result[0], "block")

    def test_aliases_resolve_to_one_worktree(self):
        real = Path(self.path).parent / "repo"
        real.mkdir()
        alias = real.parent / "alias"
        alias.symlink_to(real, target_is_directory=True)
        t = turn()
        t.cwd = str(alias)
        db.upsert_turn(self.con, t)
        self.assertEqual(db.cases(self.con)[0]["cwd"], str(real.resolve()))

    def test_forget_nested_edits_from_parent_session(self):
        for i, file in enumerate(("a/config", "/p/a/other", "ab/config")):
            db.upsert_turn(self.con, turn(i, files=(file,)))
        self.con.commit()
        cli.main(["--db", self.path, "forget", "/p/a"])
        self.assertEqual([r["idx"] for r in db.cases(self.con)], [2])
        db.upsert_turn(self.con, turn(0, files=("a/config",)))
        self.assertEqual(len(db.cases(self.con)), 1)
