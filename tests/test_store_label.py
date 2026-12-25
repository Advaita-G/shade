import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from shade import db, label
from shade.model import Edit, Turn, extract_json, redact


def turn(i=0, session="s1", next_user="", files=("a.py",)):
    return Turn(
        session=session,
        index=i,
        ts=f"2026-12-0{i + 1}T00:00:00Z",
        cwd="/p",
        agent="claude",
        request=f"req {i}",
        edits=[Edit(f, "x", "y") for f in files],
        final="done",
        next_user=next_user,
    )


class RedactTest(unittest.TestCase):
    def test_redact(self):
        text = "key sk-abcdefghijklmnopqrstuv and ghp_abcdefghijklmnopqrstuvwxyz12\nAPI_KEY=hunter2\nAKIAABCDEFGHIJKLMNOP"
        out = redact(text)
        for secret in (
            "sk-abcdefghijklmnopqrstuv",
            "ghp_abcdefghijklmnopqrstuvwxyz12",
            "hunter2",
            "AKIAABCDEFGHIJKLMNOP",
        ):
            self.assertNotIn(secret, out)
        self.assertIn("API_KEY=[REDACTED]", out)

    def test_extract_json(self):
        self.assertEqual(extract_json('sure: [{"i": 0}] thanks'), [{"i": 0}])
        self.assertIsNone(extract_json("no json here"))
        self.assertIsNone(extract_json(None))


class StoreTest(unittest.TestCase):
    def test_current_library_does_not_recheck_the_whole_schema_on_every_hook(self):
        path = self.con.execute("pragma database_list").fetchone()[2]
        db.state_put(self.con, db.exclusion("/ignore"), True)
        with patch.object(db, "SCHEMA", "Invalid if executed"), closing(db.connect(path)) as live:
            self.assertTrue(db.excluded(live, "/ignore/a"))
            self.assertFalse(db.excluded(live, "/include/b"))

    def test_upgrade_preserves_history_and_never_marks_a_partial_migration_complete(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "old.db"
            with closing(sqlite3.connect(path)) as old:
                old.executescript(
                    "create table outcomes(id text primary key, session text, ts text, lesson text);"
                    "insert into outcomes values ('old','session','today','test');"
                )
            with patch.object(db, "SCHEMA", db.SCHEMA + " broken"), self.assertRaises(sqlite3.Error):
                db.connect(path)
            with closing(sqlite3.connect(path)) as old:
                self.assertEqual(old.execute("pragma user_version").fetchone()[0], 0)
                self.assertFalse(old.execute("pragma table_info(pilot_tasks)").fetchall())
            with closing(db.connect(path)) as upgraded:
                row = upgraded.execute("select id, rating from outcomes").fetchone()
                self.assertEqual(tuple(row), ("old", None))
                upgraded.execute("pragma user_version=9999")
            with self.assertRaises(sqlite3.NotSupportedError):
                db.connect(path)

    def test_backfill_requires_the_same_historical_question_and_reply(self):
        t = turn(next_user="wrong")
        db.upsert_turn(self.con, t)
        t.feedback_ts = "2026-12-03"
        t.next_user = "changed"
        db.backfill(self.con, [t])
        self.assertFalse(db.cases(self.con)[0]["feedback_ts"])
        t.next_user = "wrong"
        db.backfill(self.con, [t])
        self.assertEqual(db.cases(self.con)[0]["feedback_ts"], t.feedback_ts)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.con = db.connect(Path(tmp.name) / "t.db")
        self.addCleanup(self.con.close)

    def test_upsert_idempotent_keeps_label(self):
        t = turn(next_user="bad")
        db.upsert_turn(self.con, t)
        db.set_label(self.con, t.case_id, "bad", "strong", "spoken", "r")
        db.upsert_turn(self.con, t)
        rows = db.cases(self.con)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["label"], "bad")

    def test_rescan_cannot_give_a_different_task_an_older_verdict(self):
        t = turn(next_user="bad")
        db.upsert_turn(self.con, t)
        db.set_label(self.con, t.case_id, "bad", "strong", "spoken", "r")
        t.request = "A different question"
        self.assertFalse(db.upsert_turn(self.con, t))
        self.assertEqual(db.cases(self.con)[0]["request"], "req 0")

    def test_huge_diff_is_cut(self):
        t = turn()
        t.edits = [Edit("big.txt", "", "x" * 50000)]
        self.assertLess(len(t.diff_text()), 6200)

    def test_manual_feedback_time_survives_rescan(self):
        t = turn(next_user="next")
        t.feedback_ts = "2026-12-02"
        db.upsert_turn(self.con, t)
        self.assertEqual(db.cases(self.con)[0]["feedback_ts"], t.feedback_ts)
        db.set_label(self.con, t.case_id, "bad", "strong", "manual", "no")
        db.upsert_turn(self.con, t)
        self.assertNotEqual(db.cases(self.con)[0]["feedback_ts"], t.feedback_ts)


class LabelTest(unittest.TestCase):
    def test_heuristic(self):
        for msg in ("this is trash", "still broken", "do it again", "revert that"):
            self.assertEqual(label.heuristic_label(msg)[0], "bad", msg)
        for msg in ("perfect", "this is better", "love it"):
            self.assertEqual(label.heuristic_label(msg)[0], "good", msg)
        self.assertEqual(label.heuristic_label("now write the README")[0], "none")
        self.assertEqual(label.heuristic_label("revert it")[2], "undo")

    def test_model_label_parses_and_tolerates_junk(self):
        batch = [
            {"id": "a", "request": "r", "final": "f", "next_user": "trash"},
            {"id": "b", "request": "r", "final": "f", "next_user": "nice"},
        ]
        fake = lambda prompt, **kw: (
            'ok [{"i":0,"verdict":"bad","signal":"spoken","reason":"too plain"},{"i":9},{"i":1,"verdict":"maybe"}]'
        )
        got = label.model_label(batch, run=fake)
        self.assertEqual(got, {"a": ("bad", "strong", "spoken", "too plain")})
        self.assertEqual(label.model_label(batch, run=lambda p, **k: None), {})

    def test_label_all_falls_back_and_marks_move_on(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        con = db.connect(Path(tmp.name) / "t.db")
        self.addCleanup(con.close)
        db.upsert_turn(con, turn(0, next_user="now add tests"))
        db.upsert_turn(con, turn(1, next_user="this is trash"))
        db.upsert_turn(con, turn(2, next_user="", files=("b.py",)))
        label.label_all(con, run=lambda p, **k: None, log=lambda *a: None)
        rows = {r["idx"]: r for r in db.cases(con)}
        self.assertEqual(rows[1]["label"], "bad")
        self.assertEqual(rows[1]["strength"], "weak")  # word list alone is never strong
        self.assertEqual(rows[0]["label"], "none")  # next case is bad, so no move-on credit


if __name__ == "__main__":
    unittest.main()
