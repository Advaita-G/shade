import unittest
from unittest.mock import patch

from shade import local
from tests.test_score import c


class LocalTest(unittest.TestCase):
    def setUp(self):
        self.task = c(0, "current", "2026-12-20", "good")
        self.task.update(request="Fix pricing bug", final="Tests pass", next_user="HIDDEN")
        self.past = dict(
            c(0, "past", "2026-12-10", "bad"), request="Pricing bug", reason="Missing tests"
        )

    def test_earlier_examples_only(self):
        prior = [
            self.past,
            dict(self.past, feedback_ts="2026-12-21", reason="HIDDEN"),
            dict(self.past, session="current", reason="HIDDEN"),
            dict(self.past, ts="2026-12-21", reason="HIDDEN"),
        ]
        p = local.prompt(self.task, prior, "", "shade")
        self.assertIn("Missing tests", p)
        self.assertNotIn("HIDDEN", p)
        self.assertNotIn("Missing tests", local.prompt(self.task, prior, "", "none"))

    @patch("urllib.request.urlopen", side_effect=AssertionError("network call"))
    def test_scripted_review(self, _):
        result = local.review(self.task, [self.past])
        self.assertEqual(result["verdict"], "bad")
        self.assertIn("test", result["fix_hint"].lower())
        self.assertEqual(result["like_case"], self.past["id"])
        self.task["commands"] = '["npm test"]'
        self.assertEqual(local.review(self.task, [self.past])["verdict"], "unsure")
        self.task["final"] = "Verified the logo visually"
        self.task["commands"] = "[]"
        self.assertEqual(local.review(self.task, [])["verdict"], "unsure")

    def test_memory_uses_only_older_independent_strong_evidence(self):
        keep = dict(
            self.past, session="other", id="keep", label="good", request="Add graph", final="Chart"
        )
        hidden = dict(self.task, id="hidden")
        future = dict(hidden, session="later", ts="2026-12-21")
        weak = dict(self.past, id="weak", strength="weak", label="good")
        self.assertEqual(
            local.memory_predictor([self.past, hidden, future, weak])(self.task)["verdict"], "unsure"
        )
        predict = local.memory_predictor([self.past, keep, hidden, future, weak])
        verdict = predict(self.task)
        self.assertEqual(verdict["verdict"], "bad")
        self.assertNotIn("hidden", verdict["examples"].values())
        self.assertEqual(
            verdict, predict(dict(self.task, label="bad", tag="changed", next_user="", reason="other"))
        )
        self.assertEqual(predict(dict(self.task, request="Add graph", final="Chart"))["verdict"], "good")

    def test_contrast_examples_cannot_see_current_or_future_feedback(self):
        from shade import score

        good = dict(self.past, session="keep", label="good", reason="Matched customer rules")
        later = dict(self.past, ts="2027", reason="SECRET FUTURE")
        same = dict(self.past, session=self.task["session"], reason="SECRET CURRENT")
        weak = dict(self.past, strength="weak", reason="SECRET WEAK")
        result = local.contrast_prompt(self.task, [self.past, good, later, same, weak])
        self.assertNotIn("SECRET", result)
        self.assertNotIn("HIDDEN", result)
        self.assertIn(good["reason"], result)
        self.assertIn(self.past["reason"], result)
        calls = []

        def predict(text):
            calls.append(text)
            return {"confidence": None, "verdict": "good"}

        r = score.run_score(
            [good, self.past, self.task],
            want_good=1,
            want_bad=0,
            model=local.LARGE,
            run=predict,
            log=lambda _: None,
        )
        self.assertEqual(r["test_cases"], 1)
        self.assertEqual(calls, [result])
