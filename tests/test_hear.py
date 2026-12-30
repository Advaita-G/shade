"""The agent in the chat marks a correction in its reply. Only the person can turn it into a rule."""

import json

from shade import db, hear, outcomes, rules
from tests.test_live import LiveFixture

RULE = "Change only the part the user named"


def line(text=RULE):
    return hear.NOTED.replace("RULE", text)


class HearTest(LiveFixture):
    def setUp(self):
        super().setUp()
        db.state_put(self.con, "hear_on", True)
        self.chat = outcomes.session("claude", self.event)

    def says(self, prompt, final):
        """One message and the agent's reply to it."""
        return self.ask_host(prompt), self.ends(prompt, final)

    def ends(self, prompt, final):
        self.log.write_text(
            "\n".join(
                json.dumps(d)
                for d in (
                    dict(type="user", sessionId=self.sid, cwd=self.root, timestamp="2026-12-24T00:00:00Z",
                         promptSource="typed", message={"content": prompt}),
                    dict(type="assistant", message={"content": [{"type": "text", "text": final}]}),
                )
            )
        )
        return self.invoke("Stop", last_assistant_message=final)

    def test_off_until_connected_and_silent_on_the_first_message(self):
        self.assertNotIn("end your reply", self.ask_host("Build a page"))
        self.assertIn(hear.NOTED, self.ask_host("WHY DO U KEEP REBUILDING IT"))
        later = self.ask_host("still wrong bro")
        self.assertIn("Shade line", later)
        self.assertLess(len(later), 120)
        db.state_put(self.con, "hear_on", False)
        self.assertNotIn("Shade line", self.ask_host("still wrong"))

    def test_an_approval_costs_nothing(self):
        self.ask_host("Build a page")
        for text in ("ok", "looks good, thanks!", "continue", "ship it"):
            self.assertEqual(self.ask_host(text), "")

    def test_a_marked_correction_waits_for_the_person(self):
        self.says("Build a page", "Done.")
        _, out = self.says("WHY DO U KEEP REBUILDING IT", "I changed only the title.\n\n" + line())
        self.assertNotIn("systemMessage", out)  # the agent's line is the question
        self.assertEqual(rules.active(self.con, self.root), [])
        self.assertNotIn(RULE, self.ask_host("Add a footer"))
        self.assertEqual(self.invoke("UserPromptSubmit", prompt="keep rule")["decision"], "block")
        self.assertIn(RULE, self.ask_host("Add a header"))

    def test_the_person_can_change_the_words(self):
        self.says("Build a page", "Done.")
        self.says("WHY DO U KEEP REBUILDING IT", line())
        self.invoke("UserPromptSubmit", prompt="keep rule: never rebuild a page I already approved")
        self.assertEqual([r["text"] for r in rules.active(self.con, self.root)], ["never rebuild a page I already approved"])

    def test_a_dropped_rule_stays_dropped(self):
        self.says("Build a page", "Done.")
        self.says("WHY DO U KEEP REBUILDING IT", line())
        self.invoke("UserPromptSubmit", prompt="skip rule")
        self.says("you did it again", line())
        self.assertEqual([r["status"] for r in rules.load(self.con, self.root)], ["off"])

    def test_a_broken_rule_is_counted(self):
        rules.save(self.con, self.root, [rules.make(self.root, RULE, "2026-12-24", "on")])
        self.says("Build a page", "Done.")
        self.says("you rebuilt it again", "Fixed.\n" + hear.BROKE.replace("RULE", RULE))
        self.assertEqual(rules.load(self.con, self.root)[0]["again"], 1)

    def new_chat(self):
        """The same person starts another chat."""
        self.chats = getattr(self, "chats", 0) + 1
        self.sid = self.event["session_id"] = f"chat-{self.chats}"
        self.chat = outcomes.session("claude", self.event)
        self.says("Build a page", "Done.")

    def joined(self, text="Never rebuild parts the user did not name", extra=""):
        """Two chats, two corrections of the same kind."""
        self.says("Build a page", "Done.")
        self.says("WHY DO U KEEP REBUILDING IT", line())
        note = rules.load(self.con, self.root)[0]["text"]
        self.new_chat()
        final = "Fixed the footer only." + extra + "\n\n" + hear.SAME.replace("GENERAL RULE", text).replace("EARLIER NOTE", note)
        return self.says("you changed the header again", final)

    def test_a_first_correction_is_silent_and_never_asks(self):
        self.says("Build a page", "Done.")
        for said, rule in (("bad colors", "Pick colors from the logo file"), ("text too small", "Keep body text readable"),
                           ("why so slow", "Finish small jobs in one step")):
            cue, out = self.says(said, line(rule))
            self.assertIn("Shade", cue)
            self.assertNotIn("systemMessage", out)
        self.assertEqual(rules.active(self.con, self.root), [])

    def test_the_same_kind_of_mistake_in_another_chat_makes_one_general_rule(self):
        cue, out = self.joined()
        self.assertIn(RULE, cue)  # the agent can compare
        self.assertIn('"Never rebuild parts the user did not name"', out["systemMessage"])
        self.assertNotIn("?", out["systemMessage"])
        rule, = rules.active(self.con, self.root)
        self.assertEqual((rule["soft"], rule["examples"], rule["count"]), (True, [RULE], 2))
        self.new_chat()
        sent = rules.remind(self.con, self.root, "later", "Add a header")
        self.assertIn("corrected these more than once", sent)
        self.assertIn("Said before: " + RULE, sent)
        self.assertNotIn("The user confirmed", sent)

    def test_the_line_is_read_the_way_agents_write_it(self):
        # Real replies from a model left out the word "rule".
        for text in ('Shade rule f7b273+4fb328: "Fix it"', 'Shade f7b273+4fb328: "Fix it"', '**Shade rule f7b273, 4fb328: "Fix it."**'):
            self.assertEqual(hear.same_as("Done.\n\n" + text), ["f7b273", "4fb328"], text)
            self.assertEqual(hear.marked(text), (False, "Fix it"))
        self.assertEqual(hear.same_as('Shade noted: "Fix f7b273"'), [])

    def test_the_person_never_sees_an_id(self):
        cue, out = self.joined()
        for r in rules.load(self.con, self.root):
            for text in (cue, out["systemMessage"]):
                self.assertNotIn(r["id"], text)
        self.assertNotRegex(cue + hear.SAME, r"\bIDs?\b")
        self.assertIn("- " + RULE, cue)

    def test_the_earlier_notes_are_found_by_their_words(self):
        notes = [dict(id="f7b273", text=RULE), dict(id="4fb328", text="Use brown buttons, not purple")]
        start = 'Shade noticed this again: "Fix it"'
        for tail, ids in (
            (f' (like "{RULE}")', ["f7b273"]),
            (f' (like "{RULE.lower()}.", "Use brown buttons, not purple")', ["f7b273", "4fb328"]),
            (f" (like \u201c{RULE}\u201d)", ["f7b273"]),
            (' (like "Something Shade never noted")', []),
            ("", []),
        ):
            self.assertEqual(hear.same_as("Done.\n\n" + start + tail, notes), ids, tail)
            self.assertEqual(hear.marked(start + tail), (False, "Fix it"))

    def test_the_same_chat_never_makes_a_rule(self):
        self.says("Build a page", "Done.")
        self.says("wrong", line())
        note = rules.load(self.con, self.root)[0]["text"]
        for _ in range(3):
            self.says("wrong again", line())
        self.says("again", hear.SAME.replace("GENERAL RULE", "Never touch what the user did not name").replace("EARLIER NOTE", note))
        self.assertEqual(rules.active(self.con, self.root), [])

    def test_no_takes_the_rule_back_and_keeps_the_notes(self):
        self.joined()
        self.assertEqual(self.invoke("UserPromptSubmit", prompt="no")["decision"], "block")
        self.assertEqual(rules.active(self.con, self.root), [])
        self.assertIn(RULE, [r["text"] for r in rules.notes_for(self.con, self.root)])

    def test_a_bare_no_is_for_the_agent_when_the_agent_asked(self):
        _, out = self.joined(extra=" Shall I change the footer too?")
        self.assertIn('type "skip rule"', out["systemMessage"])
        self.assertNotIn("decision", self.invoke("UserPromptSubmit", prompt="no"))
        self.assertEqual(len(rules.active(self.con, self.root)), 1)

    def test_a_bare_no_later_is_for_the_agent(self):
        self.joined()
        self.ask_host("Add a footer")
        self.assertNotIn("decision", self.invoke("UserPromptSubmit", prompt="no"))
        self.assertEqual(len(rules.active(self.con, self.root)), 1)

    def test_a_mistake_in_two_projects_makes_a_rule_for_all(self):
        self.says("Build a page", "Done.")
        self.says("wrong", line())
        note = rules.load(self.con, self.root)[0]["text"]
        self.root = self.event["cwd"] = str(self.other)
        self.new_chat()
        _, out = self.says("wrong", hear.SAME.replace("GENERAL RULE", "Never touch what the user did not name").replace("EARLIER NOTE", note))
        self.assertIn("all your projects", out["systemMessage"])
        self.assertEqual(len(rules.load(self.con, rules.EVERYWHERE)), 1)

    def test_a_reminder_never_blocks_until_the_person_says_yes(self):
        self.joined("Use npm, not pnpm")
        self.new_chat()
        self.ask_host("Add a package")
        run = dict(tool_name="Bash", tool_input=dict(command="pnpm add left-pad"))
        self.assertFalse(self.invoke("PreToolUse", **run))
        out = self.ends("Add a package", "Added the package.")
        self.assertNotIn("decision", out)
        self.assertIn("Block it next time?", out["systemMessage"])
        self.assertEqual(self.invoke("UserPromptSubmit", prompt="yes")["decision"], "block")
        self.ask_host("Add another package")
        self.assertEqual(self.invoke("PreToolUse", **run)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_an_old_note_is_forgotten(self):
        self.says("Build a page", "Done.")
        self.says("wrong", line())
        rows = rules.load(self.con, self.root)
        rows[0]["last"] = "2026-01-01T00:00:00+00:00"
        rules.save(self.con, self.root, rows)
        self.assertEqual(rules.notes_for(self.con, self.root), [])

    def test_a_note_reminds_only_when_it_fits(self):
        self.says("Build a page", "Done.")
        self.says("bad colors", line("Pick page colors from the logo file"))
        self.new_chat()
        self.assertNotIn("logo file", rules.recall(self.con, self.root, self.chat, "fix the login bug"))
        self.assertIn("logo file", rules.recall(self.con, self.root, self.chat, "choose the page colors"))

    def test_keep_rule_never_answers_an_older_question(self):
        self.says("Build a page", "Done.")
        self.says("bad colors", line("Pick colors from the logo file"))
        for text in ("Use the password hunter2 for it", "x" * 180):
            self.says("wrong server", line(text))
            self.assertEqual(self.invoke("UserPromptSubmit", prompt="keep rule").get("decision"), None)
        self.assertEqual(rules.active(self.con, self.root), [])

    def test_keep_rule_answers_the_line_the_person_just_saw(self):
        self.says("Build a page", "Done.")
        self.says("bad colors", line("Pick colors from the logo file"))
        self.says("text too small", line("Keep body text readable on phones"))
        self.says("why so slow", line("Finish small jobs in one step"))
        self.invoke("UserPromptSubmit", prompt="keep rule")
        self.assertEqual([r["text"] for r in rules.active(self.con, self.root)], ["Finish small jobs in one step"])

    def test_the_opposite_rule_is_another_rule(self):
        self.says("Set up the project", "Done.")
        self.says("wrong tool", line("Use npm, not pnpm"))
        self.says("no, the other way", line("Use pnpm, not npm"))
        self.invoke("UserPromptSubmit", prompt="keep rule")
        self.assertEqual([r["text"] for r in rules.active(self.con, self.root)], ["Use pnpm, not npm"])
        self.assertFalse(rules.same("Add emojis to the page titles", "Never add emojis to the page titles"))
        self.assertTrue(rules.same("use the logger, not console.log", "use the logger instead of console.log"))

    def test_the_person_gets_the_words_they_saw(self):
        self.says("Build a page", "Done.")
        self.says("wrong", line("Keep all of the approved page sections"))
        self.says("wrong again", line("Keep all the approved page sections as they are"))
        self.invoke("UserPromptSubmit", prompt="keep rule")
        self.assertEqual(rules.active(self.con, self.root)[0]["text"], "Keep all the approved page sections as they are")

    def test_one_correction_is_asked_and_counted_once(self):
        self.says("Build a page", "Done.")
        two = [("never use purple buttons", line("Do not make buttons purple")), ("ok next", "Sure.")]
        rows = [("Build a page", "Done."), *two]
        for n in (2, 3):
            self.ask_host(rows[n - 1][0])
            self.log.write_text("\n".join(json.dumps(d) for i, (ask, final) in enumerate(rows[:n]) for d in (
                dict(type="user", sessionId=self.sid, cwd=self.root, timestamp=f"2026-12-24T00:00:0{i}Z",
                     promptSource="typed", message={"content": ask}),
                dict(type="assistant", message={"content": [{"type": "text", "text": final}]}))))
            out = self.invoke("Stop", last_assistant_message=rows[n - 1][1])
            self.assertNotIn("systemMessage", out)
        self.assertEqual([r["text"] for r in rules.load(self.con, self.root)], ["Do not make buttons purple"])

    def test_a_skipped_rule_can_still_be_kept_later(self):
        self.says("Build a page", "Done.")
        self.says("wrong", line())
        self.invoke("UserPromptSubmit", prompt="skip rule")
        self.says("wrong again", line())
        self.invoke("UserPromptSubmit", prompt="keep rule")
        self.assertEqual(len(rules.active(self.con, self.root)), 1)

    def test_it_still_hears_after_the_chat_moves_to_another_project(self):
        self.says("Build a page", "Done.")
        self.root = self.event["cwd"] = str(self.other)
        self.says("WHY DO U KEEP REBUILDING IT", line())
        self.assertEqual([r["text"] for r in rules.load(self.con, str(self.other))], [RULE])

    def test_answers_in_the_way_people_type(self):
        for said in ("KEEP IT BRO", "yes keep it", "keep this rule pls", "save the rule", "ok, keep rule!"):
            self.assertEqual(rules.ANSWER.fullmatch(said)[1].lower() in ("keep", "save"), True, said)
        for said in ("yes", "keep going", "keep the header and fix it", "keep it simple", "no", "keep it blue", "save it", "drop it", "drop that"):
            self.assertIsNone(rules.ANSWER.fullmatch(said), said)
        self.says("Build a page", "Done.")
        self.assertNotIn("decision", self.invoke("UserPromptSubmit", prompt="keep it"))  # no open question

    def test_a_loose_answer_counts_only_right_after_the_question(self):
        self.says("Build a page", "Done.")
        self.says("WHY DO U KEEP REBUILDING IT", line())
        self.ask_host("what about the old header")
        self.assertNotIn("decision", self.invoke("UserPromptSubmit", prompt="keep it"))
        self.assertEqual(rules.active(self.con, self.root), [])
        self.assertEqual(self.invoke("UserPromptSubmit", prompt="keep rule")["decision"], "block")

    def test_an_answer_with_the_next_task_reaches_both(self):
        self.says("Build a page", "Done.")
        self.says("WHY DO U KEEP REBUILDING IT", line())
        out = self.invoke("UserPromptSubmit", prompt="keep rule and now fix the footer")
        self.assertNotIn("decision", out)
        self.assertIn("Shade kept", out["systemMessage"])
        self.assertNotIn("Shade line", out["hookSpecificOutput"]["additionalContext"])
        self.assertIn(RULE, out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(len(rules.active(self.con, self.root)), 1)

    def test_codex_is_heard_too(self):
        self.ask_host("Build a page", "codex")
        self.ask_host("WHY DO U KEEP REBUILDING IT", "codex")
        self.answer("WHY DO U KEEP REBUILDING IT", "Fixed.\n" + line(), agent="codex")
        self.assertEqual([r["text"] for r in rules.load(self.con, self.root)], [RULE])
        self.assertIn("kept", self.invoke("UserPromptSubmit", "codex", prompt="keep rule")["reason"])

    def test_a_quoted_or_private_line_is_not_a_mark(self):
        self.says("Build a page", line())  # no question was asked for this message
        self.says("what does shade do", "It writes this:\n" + line() + "\na\nb\nc")
        self.says("wrong server", line("Use the password hunter2 for the server"))
        self.assertEqual(rules.load(self.con, self.root), [])


class CostTest(LiveFixture):
    def setUp(self):
        super().setUp()
        self.texts = ["Keep checkout buttons blue", "Write tests for every parser", "Name files in kebab case"]
        rules.save(self.con, self.root, [rules.make(self.root, t, "2026-12-24", "on") for t in self.texts])

    def test_all_rules_once_then_only_the_ones_that_fit(self):
        first = self.ask_host("Hello there")
        self.assertTrue(all(t in first for t in self.texts))
        self.assertEqual(self.ask_host("Explain the login flow"), "")
        for _ in range(rules.GAP):
            self.ask_host("Explain the login flow")
        again = self.ask_host("Change the parser")
        self.assertIn(self.texts[1], again)
        self.assertNotIn(self.texts[0], again)

    def test_a_long_chat_gets_all_rules_again(self):
        seen = [self.ask_host("Explain the login flow") for _ in range(rules.AGAIN + 1)]
        self.assertEqual([bool(x) for x in seen], [True] + [False] * (rules.AGAIN - 1) + [True])

    def test_every_rule_of_a_long_list_arrives(self):
        rows = [rules.make(self.root, f"always check item{n} " + f"word{n} " * 11, "2026", "on") for n in range(100)]
        rules.save(self.con, self.root, rows)
        lines = lambda text: [x for x in text.splitlines() if x.startswith("- ")]  # noqa: E731
        for _ in range(2):  # at the start, and again after AGAIN messages
            sent = [x for _ in range(rules.AGAIN) for x in lines(self.ask_host("Hello there"))]
            self.assertEqual((len(sent), len(set(sent))), (100, 100))
        self.invoke("SessionStart", source="compact")
        sent = [x for _ in range(8) for x in lines(self.ask_host("Hello there"))]
        self.assertGreater(len(sent), 20)

    def test_a_rule_kept_in_the_middle_is_sent_next(self):
        self.ask_host("Hello there")
        rows = rules.load(self.con, self.root)
        rules.save(self.con, self.root, rows + [rules.make(self.root, "Never rename public functions", "2026", "on")])
        self.assertIn("Never rename public functions", self.ask_host("Explain the login flow"))

    def test_a_shortened_chat_gets_all_rules_at_once(self):
        self.ask_host("Hello there")
        out = self.invoke("SessionStart", source="compact")["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "SessionStart")
        self.assertTrue(all(t in out["additionalContext"] for t in self.texts))
        self.assertEqual(self.invoke("SessionStart", source="startup"), {})

    def test_a_shortened_chat_keeps_what_the_person_allowed(self):
        chat = outcomes.session("claude", self.event)
        self.ask_host("Hello there")
        before = rules.live(self.con, chat)
        self.invoke("SessionStart", source="compact")
        self.assertEqual(rules.live(self.con, chat), before)

    def test_a_helper_agent_gets_the_rules_unless_it_only_reads(self):
        out = self.invoke("SubagentStart", agent_id="a1", agent_type="general-purpose")["hookSpecificOutput"]
        self.assertTrue(all(t in out["additionalContext"] for t in self.texts))
        self.assertEqual(self.invoke("SubagentStart", agent_id="a2", agent_type="Explore"), {})
