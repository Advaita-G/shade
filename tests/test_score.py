import unittest

from shade import score


def c(i, session, ts, label, strength="strong"):
    return {
        "id": f"{session}:{i}",
        "session": session,
        "ts": ts,
        "feedback_ts": ts,
        "label": label,
        "strength": strength,
        "request": "r",
        "diff": "d",
        "files": "[]",
        "final": "f",
        "commands": "[]",
        "next_user": "n",
        "reason": "",
    }


class SplitTest(unittest.TestCase):
    def test_followup_must_have_arrived_before_the_whole_test_period(self):
        times = {
            "past": "2026-11-04",
            "overlap": "2026-11-14",
            "same": "2026-11-11T16:00:00-08:00",
            "unknown": None,
            "invalid": "2026-10-01",
        }
        rows = [dict(c(0, key, "2026-11-01", "bad"), feedback_ts=t) for key, t in times.items()]
        rows += [c(0, "new", "2026-11-12", "good"), c(1, "new", "2026-11-13", "bad")]
        train, test = score.split(rows, 1, 1)
        self.assertEqual([x["session"] for x in train], ["past"])
        self.assertEqual(len(test), 2)

    def test_whole_newest_sessions_go_to_test(self):
        cases = [
            c(0, "old", "2026-11-01", "bad"),
            c(1, "old", "2026-11-01", "good"),
            c(0, "mid", "2026-11-10", "bad"),
            c(0, "new", "2026-12-01", "bad"),
            c(1, "new", "2026-12-01", "good"),
        ]
        train, test = score.split(cases, want_bad=1, want_good=1)
        self.assertEqual({x["session"] for x in test}, {"new"})
        self.assertEqual({x["session"] for x in train}, {"old", "mid"})

    def test_memory_scores_every_task_without_a_model_and_audits_misses_afterwards(self):
        train = [
            dict(c(0, "a", "2026-01-01", "good"), request="Show draft"),
            dict(c(0, "b", "2026-01-02", "bad"), request="Delete work"),
        ]
        test = [
            dict(c(0, "test", "2026-01-03", "bad"), request="Show draft", tag="ignored reference"),
            dict(c(1, "test", "2026-01-03", "good"), request="Show draft"),
        ]

        def run():
            return score.run_score(
                train + test,
                model="memory",
                run=lambda *_: self.fail("model call"),
                log=lambda *_: None,
                want_bad=1,
                want_good=1,
            )

        report = run()
        self.assertEqual(report["test_cases"], 2)
        results = report["modes"]["memory"]
        self.assertEqual(results["missed_tags"], {"ignored reference": 1})
        self.assertEqual(results["missed_rejections"], 1)
        self.assertEqual(results["missed_approvals"], 0)
        test[0].update(tag="unrelated", reason="new", next_user="never do this")
        self.assertEqual(run()["detail"], report["detail"])

    def test_weak_labels_never_tested(self):
        cases = [c(0, "a", "2026-12-01", "good", "weak"), c(1, "a", "2026-12-01", "bad")]
        _, test = score.split(cases, 5, 5)
        self.assertEqual([x["label"] for x in test], ["bad"])


class MetricsTest(unittest.TestCase):
    def test_balanced_accuracy_and_unsure_is_wrong(self):
        P = lambda v, conf=0.9: {"verdict": v, "confidence": conf}
        rows = (
            [("bad", P("bad"))] * 6
            + [("bad", P("unsure"))] * 2
            + [("good", P("good"))]
            + [("good", P("bad"))]
        )
        m = score.metrics(rows)
        self.assertEqual(m["right_on_bad"], 0.75)
        self.assertEqual(m["right_on_good"], 0.5)
        self.assertEqual(m["balanced_accuracy"], 0.625)
        self.assertEqual(m["false_block_rate"], 0.5)
        self.assertFalse(m["enough_data"])

    def test_always_bad_scores_fifty(self):
        rows = [("bad", {"verdict": "bad", "confidence": 1})] * 75 + [
            ("good", {"verdict": "bad", "confidence": 1})
        ] * 25
        self.assertEqual(score.metrics(rows)["balanced_accuracy"], 0.5)

    def test_wilson(self):
        lo, hi = score.wilson(1, 20)
        self.assertLess(lo, 0.05)
        self.assertGreater(hi, 0.2)
        self.assertEqual(score.wilson(0, 0), (0.0, 0.0))


class CacheBoundary(unittest.TestCase):
    def test_cache_miss_does_not_start_model(self):
        with self.assertRaisesRegex(score.Incomplete, "No model was called"):
            score.run_score(
                [c(1, "test", "2026-01-01", "good")],
                model="local",
                run=lambda _: self.fail("model call"),
                cached_only=True,
                log=lambda _: None,
            )


if __name__ == "__main__":
    unittest.main()
