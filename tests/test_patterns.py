import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shade import db, outcomes, preferences
from shade.model import Edit, Turn


class RecurringFeedback(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = str(Path(temp.name).resolve())
        self.con = db.connect(Path(self.repo) / "local.db")
        self.addCleanup(self.con.close)
        self.now = datetime.now(timezone.utc) - timedelta(days=3)

    def repair(
        self,
        sid,
        task,
        issue,
        before="Old text",
        after="Changed text",
        file="view.tsx",
        good="",
        automatic=True,
    ):
        self.now += timedelta(minutes=1)
        a = Turn(sid, 0, self.now.isoformat(), self.repo, "codex", task, final=before)
        b = Turn(
            sid,
            1,
            (self.now + timedelta(seconds=3)).isoformat(),
            self.repo,
            "codex",
            issue,
            final=after,
            next_user=good,
            feedback_ts=(self.now + timedelta(seconds=8)).isoformat(),
        )
        if file:
            a.edits = [Edit(file, "", before)]
            b.edits = [Edit(file, before, after)]
        preferences.learn(self.con, [a, b], automatic=automatic)
        self.con.commit()

    def hint(self, ask):
        return preferences.guidance(self.con, self.repo, ask)

    def test_repeated_tentative_suggestion_is_not_a_default(self):
        for sid in ("a", "b"):
            self.repair(
                sid,
                "Choose format for ledger exports",
                "No, maybe use JSONL instead of CSV.",
                before=sid + " CSV",
                after="JSONL",
                good="Perfect!",
            )
            self.repair(
                sid,
                "Restyle the sidebar labels",
                "Maybe the sidebar labels are too small.",
                before=sid + " font-size: 11px",
                after="font-size: 14px",
            )
        self.assertFalse(self.hint("Revise the sidebar labels"))
        self.assertFalse(self.hint("Choose a format for ledger exports"))
        self.assertFalse(
            self.con.execute("select 1 from preferences where approved is not null").fetchone()
        )

    def test_concrete_complaint_and_tentative_solution_stay_separate(self):
        task = "Redesign the billing sidebar labels"
        for i in (1, 2):
            self.assertFalse(self.hint(task))
            self.repair(
                str(i),
                task,
                "The sidebar labels are too small. Maybe use violet for them."
                if i == 1
                else "Maybe try violet, but the sidebar labels are too small.",
                before=f"font-size: 1{i}px",
                after="font-size: 16px",
            )
        cue = self.hint("Update the sidebar labels for the new plan")
        self.assertIn("read", cue.lower())
        self.assertNotIn("violet", cue.lower())
        for screen in ("smaller screens", "tiny devices", "smaller phone viewports"):
            self.assertIn("read", self.hint("Refresh the sidebar labels on " + screen).lower())
        for query in [
            "Update the print labels",
            "Explain how the sidebar labels work",
            "Write a Python assignment counting the sidebar labels.",
            "Create an export of the sidebar labels.",
            "Write SQL to count the sidebar labels.",
            "Add a spreadsheet column for the sidebar labels.",
            "Make the sidebar labels smaller this time",
            "Use smaller text when you update the sidebar labels",
            "Make the sidebar labels smaller",
            "Copy sidebar labels verbatim",
        ]:
            self.assertFalse(self.hint(query), query)
        row, _ = preferences.selection(self.con, self.repo, task)
        self.assertFalse(outcomes.violation(row, "The sidebar labels are small."))
        self.assertEqual(outcomes.reaction(row, "I still can't read the sidebar labels."), "repeat")
        self.assertEqual(outcomes.reaction(row, "I can't read the invoice totals."), "other")
        self.assertFalse(preferences.guidance(self.con, self.repo + "/different", task))

    def test_workflow_rework_and_writing_revisions_are_not_design_rules(self):
        for i in (1, 2):
            self.repair(
                str(i),
                "Fix the checkout selection",
                "The checkout selection still resets after I refresh.",
                before=f"reset({i})",
                after="restore(selected)",
                file="store.py",
            )
            self.repair(
                str(i),
                "Draft the invoice email",
                "The invoice email is way too long.",
                before=("long draft " * 45) + str(i),
                after="Your invoice is attached. Thank you.",
                file=None,
            )
        self.assertIn("reload", self.hint("Update the checkout selection for another account").lower())
        for task in (
            "Make the checkout selection reset after every show.",
            "Change the checkout selection to reset on every visit.",
            "Set the checkout selection to clear when signing out.",
            "Add a reset button for the checkout selection.",
            "Implement a clear action on the checkout selection.",
            "Create a control to discard the checkout selection.",
            "Write a blog post about the checkout selection.",
            "Draft a newsletter about the checkout selection.",
        ):
            self.assertFalse(self.hint(task), task)
        self.assertTrue(self.hint("Fix the checkout selection that resets on refresh"))
        self.assertTrue(self.hint("Fix the checkout selection that resets before I click a button"))
        self.assertTrue(self.hint("Write a regression test for the checkout selection"))
        self.assertIn("short", self.hint("Write the invoice email for April").lower())
        self.assertFalse(self.hint("Design an invoice icon"))
        self.assertFalse(self.hint("Write a long and detailed invoice email"))
        self.assertFalse(self.hint("Fix the search selection"))

    def test_wrong_evidence_no_revision_duplicates_and_task_specificity(self):
        for sid in ("a", "b"):
            self.repair(sid, "Design the product cards", "The product cards look generic.", file=None)
            self.repair(
                sid,
                "Edit the invoice email",
                "The invoice email is too long.",
                before="Short.",
                after="Longer reply.",
                file=None,
            )
            self.repair(
                sid,
                "Improve account filters",
                "The account filters still reset.",
                before="drop()",
                after="retain()",
            )
            self.repair(
                sid,
                "Update the billing page",
                "I don't want the billing page to look generic.",
                before=sid + " unedited",
                after="changed",
            )
        self.assertFalse(self.hint("Update the product cards"))
        self.assertFalse(self.hint("Edit the invoice email"))
        self.assertFalse(self.hint("Improve account filters"))
        self.assertFalse(self.hint("Update the billing page"))

    def test_direct_verdict_can_precede_rework_but_is_not_an_approval(self):
        for i in (1, 2):
            self.repair(
                str(i),
                "Finish the website for my product",
                "This website looks like a template.",
                before=f"Here is your website, version {i}. The page is ready to open.",
                after="I'll think about it.",
                file=None,
            )
        q = "Design my new landing page"
        row, _ = preferences.selection(self.con, self.repo, q)
        self.assertIsNotNone(row)
        self.assertEqual((row["sources"], row["revisions"], row["confirmations"]), (2, 0, 0))
        self.assertIn("reference", self.hint(q).lower())
        self.assertFalse(self.hint("Fix a website database connection"))
        self.assertFalse(self.hint("Explain how to design a landing page"))
        self.assertFalse(self.hint("Fix the website login endpoint"))
        self.assertFalse(self.hint("Create a website backup only"))
        self.assertFalse(self.hint("Create an archive of the website"))
        for q in (
            "Plan a website redesign",
            "Please plan the landing page redesign",
            "Let's plan how to build the website",
            "Write a plan for a website redesign",
        ):
            self.assertFalse(self.hint(q), q)

    def test_short_followups_can_refer_to_the_work_just_delivered(self):
        for i in (1, 2):
            self.repair(
                "render" + str(i),
                "Finish it",
                "This looks genuinely so bad, maybe simplify it.",
                before=f"I updated the dashboard and checked the result on version {i}.",
                file=None,
            )
            self.repair(
                "restore" + str(i),
                "Repair the invoice filters",
                "It still resets after I leave, can you fix it?",
                before=f"reset({i})",
                after="restore()",
                file="filters.py",
            )
            self.repair(
                "writing" + str(i),
                "Write the renewal notice",
                "This is way too long.",
                before=("Please take a moment to review the details. " * 6) + str(i),
                after="The renewal date is Tuesday.",
                file=None,
            )
        self.assertIn("reference", self.hint("Refresh the dashboard"))
        self.assertFalse(self.hint("Fix my dashboard server"))
        self.assertIn("reload", self.hint("Fix the invoice filters"))
        self.assertFalse(self.hint("Fix the receipt filters"))
        self.assertIn("short", self.hint("Draft another renewal notice"))
        self.assertFalse(self.hint("Draft a project notice"))
        row, _ = preferences.selection(self.con, self.repo, "Fix invoice filters")
        self.assertEqual(outcomes.reaction(row, "It still resets when I go back."), "repeat")
        self.assertEqual(
            outcomes.reaction(row, "It works. The cart still resets when I go back."), "other"
        )

    def test_no_guess_from_a_plan_negation_unrelated_or_ambiguous_work(self):
        for i in (1, 2):
            for n, (task, issue, before) in enumerate(
                (
                    (
                        "Discuss the website",
                        "This looks bad.",
                        "I will update the website after you approve the draft.",
                    ),
                    (
                        "Redesign the sidebar",
                        "I don't think the sidebar looks bad.",
                        "I updated the sidebar for the two cases here.",
                    ),
                    (
                        "Create a dashboard",
                        "The old dashboard looks bad.",
                        "I updated the dashboard for your team as planned.",
                    ),
                    (
                        "Finish it",
                        "This looks bad.",
                        "I updated the dashboard and the website and sent both.",
                    ),
                    (
                        "Fix invoice filters",
                        "The cart still resets after reload.",
                        "I updated the invoice filters in the account.",
                    ),
                    ("Write a new paragraph", "Maybe this is still too long.", "word " * 80),
                )
            ):
                self.repair(f"{n}-{i}", task, issue, before=before + str(i), file=None)
        self.assertFalse(preferences.matching(self.con, self.repo))

    def test_general_workflow_friction_does_not_grant_permissions(self):
        for i in (1, 2):
            self.repair(
                str(i),
                "Finish the local build",
                "Why are you asking me again? I already said yes.",
                before=f"Should I run build {i}?",
                after="I finished the run.",
                file=None,
            )
        cue = self.hint("Run the local build")
        self.assertIn("authorization", cue)
        self.assertIn("required", cue)
        self.assertFalse(self.hint("Run a production deployment"))
        self.assertFalse(self.hint("Ask me before the local build"))

    def test_advice_about_someone_elses_work_cannot_create_a_rule(self):
        for i in (1, 2):
            self.repair(
                str(i),
                "Review a competitor website",
                "Their website looks generic.",
                before=f"I reviewed the new website at stage {i}. They use defaults.",
                after="Yes.",
                file=None,
            )
        self.assertFalse(self.hint("Rework my website"))

    def test_certain_rejections_survive_a_question_or_a_speculative_fix(self):
        for i in (1, 2):
            self.repair(
                f"ui-{i}",
                "Refresh the dashboard UI",
                "What happened? This UI is very very bad maybe try gold."
                if i == 1
                else "The UI is so bad and maybe you could try gold.",
                before=f"view {i}",
            )
            self.repair(
                f"bug-{i}",
                "Fix invoice export",
                "Did you try it? It is still not fixed maybe use a cache."
                if i == 1
                else "The invoice export still fails and maybe needs a cache.",
                before=f"export {i}",
                file="flow.py",
            )
        cue = self.hint("Improve the UI")
        self.assertIn("reference", cue)
        self.assertNotIn("gold", cue)
        check = self.hint("Repair invoice export")
        self.assertIn("normal entry point", check)
        self.assertNotIn("cache", check)
        self.assertFalse(self.hint("Update the invoice logo"))
        self.assertFalse(self.hint("Fix the API that serves the UI"))

    def test_uncertain_questions_and_examples_cannot_supply_a_rejection(self):
        for i in (1, 2):
            for j, issue in enumerate(
                (
                    "Maybe the UI is really bad.",
                    "Is the UI very bad? Should I try gold?",
                    "The UI is very bad at preserving scroll position.",
                    "The score is really bad.",
                    'Use the sample "Feedback begins. The UI looks ugly. Feedback ends."',
                    "What if it is still not fixed?",
                    "The UI looks bad? I disagree.",
                    "The UI doesn't look bad.",
                )
            ):
                self.repair(f"ignore-{i}-{j}", "Update the UI", issue, before=f"view {i}")
        self.assertFalse(preferences.matching(self.con, self.repo))

    def test_a_complaint_about_captions_does_not_follow_the_surrounding_screen(self):
        for i in (1, 2):
            self.repair(
                f"caption-{i}",
                f"Fix search captions for screen {i}",
                "The search captions are too small. Maybe use a glow.",
                before=f"I revised the search captions for screen {i} in the build.",
                file=None,
            )
        self.assertIn("read", self.hint("Revise the search captions"))
        self.assertFalse(self.hint("Revise the settings screen"))
        self.assertFalse(self.hint("Change the captions on a movie"))

    def test_no_inference_from_quotes_or_negated_feedback(self):
        for issue in (
            "The sidebar labels are not too small.",
            "Maybe the sidebar labels look tiny.",
            'Copy the quote "the sidebar labels are too small".',
            "If the sidebar labels are too small, make a note.",
        ):
            for i in (1, 2):
                self.repair(str(i), "Update sidebar labels", issue, before=str(i), after="larger")
        self.assertFalse(self.hint("Update sidebar labels"))

    def test_a_named_method_can_be_learned_in_different_domains(self):
        for method in ("Design Studio", "Plumecheck", "Archive Verification"):
            for i in (1, 2):
                self.repair(
                    method + str(i),
                    "Finish release " + str(i) + " using " + method,
                    "You didn't even use " + method + " like I asked.",
                    before=f"The release {i} is ready. I made the requested changes.",
                    file=None,
                )
            cue = self.hint("Prepare the next version with " + method)
            self.assertIn(method.lower(), cue.lower())
            self.assertIn("steps", cue.lower())
            self.assertFalse(self.hint("Explain " + method))
            self.assertFalse(self.hint("Update the tool without " + method))
        self.assertFalse(self.hint("Update the release notes"))

    def test_verdict_matches_the_delivered_work_not_complaint_words(self):
        for i in (1, 2):
            self.repair(
                str(i),
                "Make this product look good, avoid slop",
                "This product UI looks like AI slop. Please fix the entire thing.",
                before=f"The new UI is ready. Here is how to use version {i}.",
                after="I understand.",
                file=None,
            )
        self.assertIn("reference", self.hint("Redesign the UI"))
        self.assertFalse(self.hint("Improve product quality and avoid slop"))
        self.assertFalse(self.hint("Create a CLI package"))

    def test_named_methods_need_both_a_prior_request_and_a_correction(self):
        for i in (1, 2):
            self.repair(
                str(i),
                "Update the source file",
                "You didn't use Plumecheck.",
                before=f"file {i}",
                after=f"finished {i}",
            )
        self.assertFalse(self.hint("Update the release with Plumecheck"))

    def test_subjective_history_needs_review_and_never_exports_a_private_subject(self):
        for i in (1, 2):
            self.repair(
                str(i),
                "Design the kestrel dashboard",
                "The kestrel dashboard looks like AI slop.",
                before="tile " + str(i),
                after="table " + str(i),
                automatic=False,
            )
        q = "Rework the kestrel dashboard"
        self.assertFalse(self.hint(q))
        rows = preferences.matching(self.con, self.repo)
        self.assertEqual(len(rows), 1)
        with self.assertRaises(ValueError):
            preferences.approve(self.con, rows[0]["id"], self.repo, personal=True)
        preferences.approve(self.con, rows[0]["id"], self.repo)
        self.assertIn("reference", self.hint(q).lower())
        self.assertNotIn("kestrel", self.hint(q))
        self.assertFalse(self.hint("Update another dashboard"))

    def test_matching_evidence_in_two_projects_can_enable_a_redacted_reminder(self):
        from shade import cli

        base = self.repo
        for index in (1, 2):
            self.repo = str(Path(base) / str(index))
            self.repair(
                str(index),
                "Build a background animation",
                "The background animation looks bland.",
                before=f"Version {index}",
                after="Reworked",
                automatic=False,
            )
        row = preferences.matching(self.con, self.repo)[0]
        self.assertFalse(self.hint("Create an animated background"))
        preferences.approve(self.con, row["id"], self.repo, personal=True)
        self.repo = str(Path(base) / "third")
        cue = self.hint("Create an animated background")
        self.assertIn("motion", cue)
        self.assertNotIn("Version", cue)
        self.assertFalse(self.hint("Start a background worker"))
        self.assertFalse(self.hint("Animate a button"))
        self.assertFalse(self.hint("Make a static background"))
        cli.main(["--db", str(Path(base) / "local.db"), "forget", str(Path(base) / "1")])
        self.assertFalse(self.hint("Create an animated background"))

    def test_two_projects_with_a_copied_complaint_cannot_cross_the_boundary(self):
        for scope in ("a", "b"):
            self.repo = str(Path(self.repo) / scope)
            self.repair(scope, "Design the dashboard", "The dashboard looks generic.", automatic=False)
        row = preferences.matching(self.con, self.repo)[0]
        with self.assertRaises(ValueError):
            preferences.approve(self.con, row["id"], self.repo, personal=True)

    def test_public_subjects_across_projects_preserve_specific_components(self):
        root = self.repo
        for suffix, names, issue, task in (
            ("view", ("website interface", "website"), "looks bland", "Redesign the landing page"),
            ("store", ("checkout workflow", "checkout"), "still resets after reload", "Fix checkout"),
        ):
            for i, name in enumerate(names):
                self.repo = str(Path(root) / (suffix + str(i)))
                self.repair(
                    str(i),
                    "Fix the " + name,
                    "The " + name + " " + issue + ".",
                    before="Version " + str(i),
                    automatic=False,
                )
            row = preferences.matching(self.con, self.repo)[0]
            preferences.approve(self.con, row["id"], self.repo, personal=True)
            self.repo = str(Path(root) / "third")
            self.assertIn("Shade:", self.hint(task))
            self.assertNotIn("Version", self.hint(task))
        for ask in (
            "Fix website login endpoint",
            "Explain the website design",
            "Change the account selection",
            "Fix invoice workflow",
        ):
            self.assertFalse(self.hint(ask), ask)
        self.repo = str(Path(root) / "private")
        self.repair(
            "private",
            "Build the website sidebar",
            "This website sidebar looks bland.",
            before="Local module",
            automatic=False,
        )
        with self.assertRaises(ValueError):
            preferences.approve(
                self.con, preferences.matching(self.con, self.repo)[0]["id"], self.repo, personal=True
            )

    def test_a_copy_in_another_project_does_not_make_local_feedback_portable(self):
        base = self.repo
        for i, repo in enumerate(("project", "project", "copy")):
            self.repo = str(Path(base) / repo)
            self.repair(
                "branch" if i != 1 else "other",
                "Design a dashboard",
                "The dashboard looks generic.",
                before="Card" if i != 1 else "Tile",
                automatic=False,
            )
        self.repo = str(Path(base) / "project")
        row = preferences.matching(self.con, self.repo)[0]
        with self.assertRaises(ValueError):
            preferences.approve(self.con, row["id"], self.repo, personal=True)

    def test_same_rejection_with_different_revisions_is_one_piece_of_evidence(self):
        for sid in ("first", "copy"):
            self.repair(
                sid,
                "Update the account dashboard",
                "The account dashboard looks generic.",
                before="I created the new account dashboard.",
                after="New version " + sid,
            )
        self.assertFalse(self.hint("Edit the account dashboard"))
        row = preferences.matching(self.con, self.repo)[0]
        with self.assertRaises(ValueError):
            preferences.approve(self.con, row["id"], self.repo)

    def test_observed_changes_are_descriptive_and_must_agree(self):
        for a, b in ((11, 15), (12, 16)):
            self.repair(
                str(a),
                "Update sidebar labels",
                "The sidebar labels are too small.",
                before=f"font-size: {a}px;",
                after=f"font-size: {b}px;",
            )
            self.repair(
                str(a),
                "Fix the queue worker",
                "The queue worker still fails.",
                before=f"timeout = {a}",
                after=f"timeout = {b}",
                file="worker.py",
            )
            self.repair(
                str(a),
                "Refresh account labels",
                "The account labels are too small.",
                before=f"font-size: {a}px;",
                after=f"font-size: {b if a == 11 else 9}px;",
            )
        cue = self.hint("Update the sidebar labels on mobile")
        self.assertIn("font size", cue)
        self.assertIn("11px to 15px, 12px to 16px", cue)
        self.assertIn("11", cue)
        self.assertIn("16", cue)
        self.assertIn("timeout", self.hint("Update queue worker scheduling"))
        self.assertNotIn("font size", self.hint("Update account labels"))
        self.assertFalse(self.hint("Update print labels on mobile"))

    def test_later_repair_updates_the_evidence_without_renewing_the_lesson(self):
        task = "Update the sidebar labels"
        for n in (10, 11, 12):
            if n == 12:
                self.now = datetime.now(timezone.utc) - timedelta(hours=1)
                first = self.now.isoformat()
                self.con.execute(
                    "update preferences set approved=? where approved is not null", (first,)
                )
                self.assertIn("10px to 14px", self.hint(task))
            self.repair(
                str(n),
                task,
                "The sidebar labels are still too small. Maybe change the color.",
                before=f"font-size: {n}px;",
                after=f"font-size: {n + 4}px;",
            )
        self.assertIn("11px to 15px, 12px to 16px", self.hint(task))
        self.assertEqual(first, self.con.execute("select approved from preferences").fetchone()[0])

    def test_no_values_exported_from_unrelated_edits_or_private_properties(self):
        for i in (1, 2):
            self.repair(
                str(i),
                "Fix the receipt export",
                "The receipt export still fails.",
                before=f"accountNumber = {i}412",
                after=f"accountNumber = {i}653",
                file="core.py",
            )
        cue = self.hint("Update receipt export")
        self.assertIn("original action", cue)
        self.assertNotIn("653", cue)

    def test_isolate_one_real_setting_from_surrounding_source(self):
        from shade.patterns import READ, measure

        for old, new in (
            (
                ".label { color: red; font-size: 11px; padding: 6px; }",
                ".label { color: red; font-size: 16px; padding: 6px; }",
            ),
            ('fontSize: "11px",', 'fontSize: "16px",'),
            ("timeout=11, retries=2", "timeout=16, retries=2"),
        ):
            prior = Turn(
                "a",
                0,
                "now",
                self.repo,
                "codex",
                "",
                edits=[Edit("module", "", "+start\n+" + old + "\n+end")],
            )
            reply = Turn("a", 1, "now", self.repo, "codex", "", edits=[Edit("module", old, "+" + new)])
            detail = measure(prior, reply, READ)
            self.assertIn("11", detail)
            self.assertIn("16", detail)
            self.assertNotIn("red", detail)
            reply.edits[0].new += " extra"
            self.assertFalse(measure(prior, reply, READ))
        prior.edits[0].new = "+user_timeout=11"
        reply.edits = [Edit("module", "user_timeout=11", "+user_timeout=16")]
        self.assertFalse(measure(prior, reply, READ))
