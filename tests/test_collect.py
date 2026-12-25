import json
import tempfile
import unittest

from shade.collect import claude, codex


def _write(lines):
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
    for l in lines:
        f.write(l if isinstance(l, str) else json.dumps(l))
        f.write("\n")
    f.close()
    return f.name


def user(text, **kw):
    d = {
        "type": "user",
        "sessionId": "s1",
        "timestamp": "2026-12-01T00:00:00Z",
        "cwd": "/p",
        "message": {"content": text},
    }
    d.update(kw)
    return d


def asst(blocks, **kw):
    d = {"type": "assistant", "sessionId": "s1", "message": {"content": blocks}}
    d.update(kw)
    return d


class ClaudeCollectorTest(unittest.TestCase):
    def test_lightweight_hook_turns_preserve_the_full_field_set_and_keep_history_separate(self):
        from shade.collect import live_turn

        for host, rows in (
            (claude, [user("one"), user("two")]),
            (
                codex,
                [
                    dict(type="response_item", payload=dict(type="message", role="user", content=t))
                    for t in ("one", "two")
                ],
            ),
        ):
            path = _write(rows)
            full = host.parse_session(path, recent=True)
            live = host.parse_session(path, recent=True, make_turn=live_turn)
            self.assertEqual(len(full), 2)
            self.assertEqual([vars(r) for r in live], [vars(r) for r in full])
            for key in ("commands", "edits", "runs"):
                self.assertIsNot(getattr(live[0], key), getattr(live[1], key))

    def test_background_start_is_not_a_passing_test(self):
        turns = claude.parse_session(
            _write(
                [
                    user("run tests"),
                    asst(
                        [
                            dict(
                                type="tool_use",
                                name="Bash",
                                id="run",
                                input=dict(command="npm test", run_in_background=True),
                            )
                        ]
                    ),
                    user(
                        [dict(type="tool_result", tool_use_id="run", is_error=False)],
                        toolUseResult={"backgroundTaskId": "id"},
                    ),
                ]
            )
        )
        self.assertEqual(turns[0].runs["run"][1], "unconfirmed")

    def test_both_record_feedback_time_only_on_the_answer_it_rates(self):
        rows = [user("generate export"), user("wrong", timestamp="2026-12-05")]
        for parser, path in (
            (claude, _write(rows)),
            (
                codex,
                _write(
                    [
                        dict(
                            type="response_item",
                            timestamp=r["timestamp"],
                            payload=dict(type="message", role="user", content=r["message"]["content"]),
                        )
                        for r in rows
                    ]
                ),
            ),
        ):
            a, b = parser.parse_session(path)
            self.assertEqual(a.feedback_ts, "2026-12-05")
            self.assertFalse(b.feedback_ts)

    def test_parse_claude(self):
        p = _write(
            [
                user("<local-command-caveat>x</local-command-caveat>", isMeta=True),
                user("fix the header", turnOrigin="human", promptSource="typed"),
                "{not json",
                asst(
                    [
                        {
                            "type": "tool_use",
                            "name": "Edit",
                            "input": {"file_path": "/p/a.css", "old_string": "a", "new_string": "b"},
                        }
                    ]
                ),
                asst(
                    [
                        {
                            "type": "tool_use",
                            "name": "Write",
                            "input": {"file_path": "/p/b.js", "content": "x"},
                        }
                    ]
                ),
                asst(
                    [
                        {
                            "type": "tool_use",
                            "name": "Write",
                            "input": {"file_path": "/p/side.js", "content": "y"},
                        }
                    ],
                    isSidechain=True,
                ),
                asst([{"type": "text", "text": "side text"}], isSidechain=True),
                user([{"type": "tool_result", "content": "ok"}]),
                asst([{"type": "text", "text": "Done. Header fixed."}]),
                user("this is trash, again", turnOrigin="human", promptSource="typed"),
                {"type": "file-history-snapshot"},
            ]
        )
        turns = claude.parse_session(p)
        self.assertEqual(len(turns), 2)
        t = turns[0]
        self.assertEqual(t.request, "fix the header")
        self.assertEqual(len(t.edits), 3)  # sidechain edits roll up
        self.assertEqual(t.final, "Done. Header fixed.")
        self.assertEqual(t.next_user, "this is trash, again")
        self.assertEqual(turns[1].next_user, "")

    def test_tool_result_and_notifications_are_not_prompts(self):
        p = _write(
            [
                user("go", turnOrigin="human"),
                user(
                    "<task-notification>x</task-notification>",
                    promptSource="system",
                    turnOrigin="task_notification",
                ),
                user([{"type": "tool_result", "content": "ok"}]),
            ]
        )
        self.assertEqual(len(claude.parse_session(p)), 1)

    def test_sdk_reply_cannot_confirm_chat_learning_or_shift_case_ids(self):
        turns = claude.parse_session(
            _write([user("sales report"), user("Perfect!", promptSource="sdk"), user("continue")])
        )
        self.assertFalse(turns[1].human)
        self.assertEqual(turns[0].next_user, "")
        self.assertEqual(turns[2].case_id, "s1:2")

    def test_missing_file(self):
        self.assertEqual(claude.parse_session("/nope/x.jsonl"), [])


class CodexCollectorTest(unittest.TestCase):
    def test_wrapped_command_requires_direct_result_and_call_id(self):
        for raw, code, expected in [
            (
                'text(await tools.exec_command({cmd:"nice -n 15 python3 -m unittest discover"}))',
                0,
                "success",
            ),
            ('text(await tools.exec_command({cmd:"npm test",workdir:"/test"}))', 1, "failed"),
            ('text(await tools.exec_command({cmd:"pytest"}))', None, "unconfirmed"),
            ('text((await tools.exec_command({cmd:"pytest"})).output)', 0, None),
            ('text(await tools.exec_command({cmd:"pytest || true"}))', 0, None),
            ('text(await tools.exec_command({cmd:"pytest"})); text({exit_code:0})', 0, None),
        ]:
            output = [
                dict(type="input_text", text="Script completed\nWall time: 0.2 seconds\nOutput:\n"),
                dict(
                    type="input_text",
                    text=json.dumps(dict(exit_code=code, output="untrusted", wall_time_seconds=0.12)),
                ),
            ]
            payloads = [
                dict(type="message", role="user", content="try"),
                dict(type="custom_tool_call", name="exec", call_id="a", input=raw),
                dict(type="custom_tool_call_output", call_id="unrelated", output=output),
                dict(type="custom_tool_call_output", call_id="a", output=output),
            ]
            task = codex.parse_session(
                _write([dict(type="response_item", payload=x) for x in payloads])
            )[0]
            self.assertEqual(task.runs.get("a", (None, None))[1], expected, raw)

    def test_recent_tail_honors_original_metadata_and_skips_partial_records(self):
        meta = dict(type="session_meta", payload={"id": "parent", "cwd": "/p"})

        def row(s):
            return dict(type="response_item", payload=dict(type="message", role="user", content=s))

        path = _write([meta, row("early"), row("a" * 2500000), row("later")])
        tail = codex.parse_session(path, recent=True)
        self.assertEqual([(t.request, t.session, t.cwd) for t in tail], [("later", "parent", "/p")])
        self.assertEqual(len(codex.parse_session(path)), 3)

    def test_inherited_or_generated_prompts_are_not_human_feedback(self):
        for source in ({"subagent": {"thread_spawn": {}}}, "exec"):
            meta = dict(type="session_meta", payload=dict(id="child", cwd="/p", source=source))
            turns = codex.parse_session(
                _write(
                    [
                        meta,
                        dict(
                            type="response_item",
                            payload=dict(type="message", role="user", content="Never use tables."),
                        ),
                    ]
                )
            )
            self.assertFalse(turns[0].human)

    def test_parse_codex(self):
        patch = "*** Begin Patch\n*** Update File: src/a.py\n@@\n-old\n+new\n*** End Patch"
        p = _write(
            [
                {
                    "type": "session_meta",
                    "payload": {"id": "c1", "cwd": "/p", "timestamp": "2026-12-02T00:00:00Z"},
                },
                {
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "user",
                        "content": [{"type": "input_text", "text": "add a test"}],
                    },
                },
                {
                    "type": "response_item",
                    "payload": {"type": "custom_tool_call", "name": "apply_patch", "input": patch},
                },
                {
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": "Added."}],
                    },
                },
            ]
        )
        turns = codex.parse_session(p)
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0].request, "add a test")
        self.assertEqual(len(turns[0].edits), 1)
        self.assertEqual(turns[0].edits[0].path, "src/a.py")
        self.assertIn("+new", turns[0].edits[0].new)
        self.assertEqual(turns[0].final, "Added.")


if __name__ == "__main__":
    unittest.main()
