import unittest

from shade import judge
from shade.retrieve import BM25


def case(i, label=None, request="fix header layout", next_user="SECRET_REACTION", final="done"):
    return {
        "id": f"s:{i}",
        "session": str(i),
        "ts": f"2026-12-0{i}",
        "feedback_ts": f"2026-12-0{i}",
        "request": request,
        "diff": "css grid header",
        "files": "[]",
        "final": final,
        "commands": "[]",
        "next_user": next_user,
        "label": label,
        "reason": "too plain",
    }


class RetrieveTest(unittest.TestCase):
    def test_bm25_ranks_match_first(self):
        docs = ["portfolio hero star field", "python unit tests for parser", "header layout css grid"]
        self.assertEqual(BM25(docs).top("css header", 2)[0], 2)
        self.assertEqual(BM25(docs).top("zzz", 2), [])


class JudgeTest(unittest.TestCase):
    def test_no_later_or_same_session_feedback(self):
        history = [dict(case(1, "bad"), feedback_ts="2026-12-10"), dict(case(2, "bad"), session="9")]
        self.assertNotIn("SECRET_REACTION", judge.build_prompt(case(9), history))

    def test_prompt_never_contains_reaction_to_new_work(self):
        new = case(9, next_user="NEW_WORK_REACTION")
        hist = [case(1, "bad"), case(2, "good")]
        p = judge.build_prompt(new, hist, mode="shade")
        self.assertNotIn("NEW_WORK_REACTION", p)
        self.assertIn("SECRET_REACTION", p)  # past reactions are allowed history
        self.assertIn("VERDICT: bad", p)

    def test_none_mode_has_no_history(self):
        p = judge.build_prompt(case(9), [case(1, "bad")], mode="none")
        self.assertNotIn("SECRET_REACTION", p)

    def test_parse_and_junk(self):
        ok = judge.judge(case(9), run=lambda p, **k: '{"verdict":"bad","confidence":1.7,"because":"x"}')
        self.assertEqual((ok["verdict"], ok["confidence"]), ("bad", 1.0))
        junk = judge.judge(case(9), run=lambda p, **k: "I think it's fine")
        self.assertEqual(junk["verdict"], "unsure")
        none = judge.judge(case(9), run=lambda p, **k: None)
        self.assertEqual(none["verdict"], "unsure")

    def test_untested_claim_fact(self):
        c = case(9, final="All tests pass, done.")
        self.assertTrue(judge.process_facts(c))
        c["commands"] = '["python3 -m pytest -q"]'
        self.assertFalse(judge.process_facts(c))


class HabitsTest(unittest.TestCase):
    def test_group_sorts_by_count(self):
        from shade.habits import group

        g = group({"a": "too plain", "b": "too plain", "c": "untested", "d": ""})
        self.assertEqual([(h["name"], h["count"]) for h in g], [("too plain", 2), ("untested", 1)])


if __name__ == "__main__":
    unittest.main()
