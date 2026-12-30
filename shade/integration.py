"""Opt-in adapters. Never launch a model on the agent's critical path."""

import json
import os
import re
import sys
from contextlib import closing
from pathlib import Path

from shade import db, edits, examples, hear, look, notes, outcomes, pilot, playbooks, preferences, report, rules, screen, update
from shade.collect import TAIL, live_turn
from shade.records import SENSITIVE_PATH


def suggest(con, event, *, derived=False):
    cwd = event.get("cwd") or "."
    if db.excluded(con, cwd):
        return ""
    return prepare(con, preferences.scope(cwd), event.get("prompt", ""), derived=derived)[1]


def prepare(con, repo, request, *, derived):
    try:
        edits.settle_pending(con, repo)
    except (ValueError, OSError):
        row, pair = preferences.selection(con, repo, request, derived=derived)
        return row, preferences.render(con, row, pair, derived=derived)
    return preferences.advice(con, repo, request, derived=derived)


def capture_turn(con, cwd, last):
    repo = Path(preferences.scope(cwd))
    if not (repo / ".git").exists() or not last.cwd or preferences.scope(last.cwd) != str(repo):
        return
    files = {}
    for edit in last.edits:
        path = (Path(last.cwd) / edit.path).resolve()
        if not path.is_relative_to(repo) or SENSITIVE_PATH.search(str(path)) or db.excluded(con, path):
            return
        if not edit.old or not edit.new or not path.is_file() or path.stat().st_size > 131072:
            continue
        old, new = edit.old.splitlines(), edit.new.splitlines()
        if len(old) != 1 or len(new) != 1:
            continue
        line = new[0].removeprefix("+") if last.agent == "codex" else new[0]
        files.setdefault(str(path.relative_to(repo)), set()).add((old[0].strip(), line.strip()))
        if len(files) > 8:
            return
    if files:
        edits.capture(con, repo, last.request, files)


def inspect(con, repo, last, live):
    issues = []
    active = None
    if live:
        active, _ = preferences.selection(con, repo, last.request, derived=True)
        issue = outcomes.violation(active, last.final, last.request)
        if issue:
            issues.append(issue)
    if not last.edits:
        return active, issues
    from shade import evidence

    gap = evidence.gap(last, verified_only=live)
    if gap:
        issues.append(gap + " Verify the current revision if permitted, or correct the claim.")
    if last.cwd and (Path(repo) / ".git").exists():
        from shade import coach

        issues.extend(coach.findings(con, repo, last))
    return active, issues


def intervention(con, event, last, live=False):
    cwd = Path(event.get("cwd") or ".").resolve()
    if (
        (not last.edits and not live)
        or not (last.human or (live and last.automated))
        or os.environ.get("SHADE_INNER")
        or db.excluded(con, cwd)
        or last.request.strip().lower().rstrip(".!") == "ship it"
        or (last.cwd and preferences.scope(last.cwd) != preferences.scope(cwd))
    ):
        return
    if any(db.excluded(con, cwd / e.path) for e in last.edits):
        return
    repo = preferences.scope(cwd)
    key = "coach:" + preferences.digest(
        "\0".join((str(cwd), last.agent, last.session, last.ts, last.request))
    )
    prior = db.state_get(con, key)
    # A repeated original Stop must never overwrite the result of its repair.
    if prior and not event.get("stop_hook_active"):
        return
    # Another check sent the work back. The new version is the one the person gets, so only the second look reads it.
    again = bool(event.get("stop_hook_active")) and not prior
    if again and not live:
        return
    active, issues = (None, []) if again else inspect(con, repo, last, live)
    told = []
    if live and not again:
        chat = outcomes.session(last.agent, event)
        found, told = rules.review(con, repo, last, chat)
        issues.extend(found)
        rules.settle(con, repo, chat, last)
        if last.human:
            issues.extend(screen.dead(last))
    if live:
        if (not issues and not prior and (last.human or db.state_get(con, "look_on") == "all")
                and event.get("permission_mode") != "plan"):
            # Slow, so it runs only when the exact checks found nothing. A plan is not finished work.
            issues.extend(look.review(con, repo, last, event.get("transcript_path")))
    if issues and not prior:
        with con:
            claimed = con.execute(
                "insert or ignore into state values(?,?)",
                (key, json.dumps({"repo": repo, "status": "pending"})),
            )
            if not claimed.rowcount:
                return
    if live and not again:
        outcomes.record(con, last.agent, event, last, repo, bool(issues), active)
    if prior:
        status = "still flagged" if issues else "no flag"
        db.state_put(con, key, {"repo": repo, "status": status})
    if issues and not prior:
        return {"decision": "block", "reason": "Shade: " + " ".join(issues[:look.MANY + 3])}
    if told:
        return {"systemMessage": " ".join(told[:3])}


HEREDOC = re.compile(
    r"(?:cat|tee)\b[^\n]*?(?:>{1,2}\s*|tee\s+(?:-a\s+)?)[\"']?([\w@./+-]+\.\w+)[\"']?[^\n]*?<<-?\s*[\"']?(\w+)[\"']?[^\n]*\n"
    r"(.*?)\n\s*\2\b"
    r"|(?:cat|tee)\b[^\n]*?<<-?\s*[\"']?(\w+)[\"']?\s*>{1,2}\s*[\"']?([\w@./+-]+\.\w+)[\"']?[^\n]*\n(.*?)\n\s*\4\b",
    re.S,
)


def tool_edits(event, agent):
    """The files a tool call is about to write, and the command it is about to run."""
    from shade.collect.claude import _edits_from
    from shade.collect.codex import _patch_edits
    from shade.model import Edit

    data = event.get("tool_input")
    if not isinstance(data, dict):
        return [], ""
    found = [e for e in _edits_from({"name": event.get("tool_name"), "input": data}) if e.path]
    command = data.get("command")
    command = "\n".join(map(str, command)) if isinstance(command, list) else command
    if not isinstance(command, str):
        return found, ""
    if "*** " in command and (patch := _patch_edits(command)):
        return patch, ""
    for m in HEREDOC.finditer(command):
        # Only a new file is certain here, so the text counts as added lines.
        found.append(Edit(m[1] or m[5], "", m[3] or m[6] or ""))
    return found, HEREDOC.sub("", command)


def before_tool(con, event, agent, repo):
    edits_, command = tool_edits(event, agent)
    if not edits_ and not command:
        return
    reason = rules.before_tool(
        con, repo, event["cwd"], outcomes.session(agent, event), agent, edits_, command
    )
    if reason:
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }


WORDS = "words_on"


def words(args):
    """Rules as text in every chat cost room. Off keeps the learning, the exact checks and the second look."""
    if args.action:
        db.state_put(args.connection, WORDS, args.action == "on")
    on = db.state_get(args.connection, WORDS, True)
    print("Shade adds your rules to each chat as text." if on else
          "Shade adds no rule text to chats. It still learns, checks edits and takes a second look.")


def refresh(con, event, agent, repo):
    """A shortened chat and a helper agent both start without the rules."""
    kind, chat = event["hook_event_name"], outcomes.session(agent, event)
    if kind == "SessionStart":
        if event.get("source") != "compact":
            return
        hear.restart(con, chat)
        playbooks.restart(con, chat)
        text = rules.remind(con, repo, chat, "", restart=True)
    elif event.get("agent_type") in ("Explore", "Plan"):
        return  # These only read.
    else:
        text = rules.remind(con, repo, "", "")
    if text and db.state_get(con, WORDS, True):
        return {"hookSpecificOutput": {"hookEventName": kind, "additionalContext": text}}


def handle(con, event, agent, track=False, learn_chat=False, coaching=False, live=False):
    kind = event.get("hook_event_name")
    if os.environ.get("SHADE_INNER"):
        return
    cwd = event.get("cwd")
    if live:
        if (
            not cwd
            or not Path(cwd).is_absolute()
            or db.excluded(con, cwd)
            or SENSITIVE_PATH.search(cwd)
            # A helper agent gets the rules once, and its edits are checked.
            or (event.get("agent_id") and kind not in ("PreToolUse", "SubagentStart"))
            or not db.state_get(con, "gate_on", True)
        ):
            return
        learn_chat = coaching = True
        if kind == "PreToolUse":
            return before_tool(con, event, agent, preferences.scope(cwd))
        if kind != "PreToolUse":
            db.state_put(con, "seen:" + agent, {"when": rules._stamp()})
        if kind in ("SessionStart", "SubagentStart"):
            return refresh(con, event, agent, preferences.scope(cwd))
        if kind in ("UserPromptSubmit", "Stop"):
            notes.pull(con, preferences.scope(cwd))
    if kind == "UserPromptSubmit":
        answer = ""
        if live:
            prompt = event.get("prompt", "").strip()
            if (
                event.get("stop_hook_active")
                or not prompt
                or prompt.startswith(("<", "Stop hook feedback", "Shade:", "# AGENTS.md"))
            ):
                return
            if len(prompt) < 30 and prompt.lower().startswith("open "):
                from shade import app  # Slow to load, so only when someone may want it.

                if told := app.reply(con, prompt):
                    return {"decision": "block", "reason": told}
            if told := update.reply(con, prompt):
                return {"decision": "block", "reason": told}
            update.daily(con)
            identity = outcomes.attempt(agent, event)
            if identity and identity == db.state_get(
                con, "offer:" + outcomes.session(agent, event), {}
            ).get("attempt"):
                return
            repo = preferences.scope(cwd)
            report.add(con, "messages")
            said, rest = rules.split(prompt)
            answer = rules.reply(con, repo, outcomes.session(agent, event), said)
            if answer and not rest:
                # The answer is for Shade, so it does not use an agent turn.
                return {"decision": "block", "reason": answer}
            item = pilot.lookup(con, repo, agent, event, prompt)
            if item:
                cue = pilot.submit(con, item, event, prompt)
            else:
                lesson, cue = prepare(con, repo, prompt, derived=True)
                outcomes.prompt(con, agent, event, repo, lesson)
                kept = rules.remind(con, repo, outcomes.session(agent, event), prompt)
                start = examples.cue(con, repo, outcomes.session(agent, event), prompt)
                # An answer to Shade is not a new complaint.
                listen = hear.cue(con, repo, outcomes.session(agent, event), "ok" if answer else prompt)
                noted = rules.recall(con, repo, outcomes.session(agent, event), prompt)
                book = playbooks.cue(con, outcomes.session(agent, event), prompt)
                cue = "\n".join(filter(None, (cue, kept, book, noted, start, listen)))
                if not db.state_get(con, WORDS, True):
                    cue = ""
        else:
            cue = suggest(con, event)
        if live and answer:
            cue = answer + " That part of the message was for Shade.\n" + cue
        if cue:
            return {
                "hookSpecificOutput": {
                    "hookEventName": kind,
                    "additionalContext": cue,
                },
                **({"systemMessage": answer} if live and answer else {}),
            }
    if kind != "Stop" or not event.get("transcript_path"):
        return
    if agent == "codex":
        from shade.collect.codex import parse_session
    else:
        from shade.collect.claude import parse_session
    if live:
        # One long task can fill the end of the file, so look further back until its start and the turn before appear.
        path, size = Path(event["transcript_path"]), TAIL
        turns = parse_session(path, recent=size, make_turn=live_turn)
        while len(turns) < 2 and path.is_file() and size < path.stat().st_size:
            size *= 8
            turns = parse_session(path, recent=size, make_turn=live_turn)
    else:
        turns = parse_session(event["transcript_path"])
    repo = ""
    if live:
        if turns and turns[-1].cwd and preferences.scope(turns[-1].cwd) != preferences.scope(cwd):
            # The agent moved to another folder during the work. The request belongs to the folder where it started.
            cwd = turns[-1].cwd
            if not Path(cwd).is_absolute() or db.excluded(con, cwd) or SENSITIVE_PATH.search(cwd):
                return
            event = dict(event, cwd=cwd)
        if (
            not turns
            or not (turns[-1].human or turns[-1].automated)
            or turns[-1].session != event.get("session_id")
            or not turns[-1].cwd
        ):
            return
        turns = turns[-3:]
        offer = db.state_get(con, "offer:" + outcomes.session(agent, event))
        identity = outcomes.attempt(agent, event)
        if offer and (
            offer["repo"] != preferences.scope(cwd)
            or (offer.get("attempt") and identity and offer["attempt"] != identity)
            or offer["ask"] != preferences.digest(turns[-1].request.strip())
        ):
            return
        if isinstance(event.get("last_assistant_message"), str):
            turns[-1].final = event["last_assistant_message"]
        repo = preferences.scope(cwd)
        item = pilot.lookup(con, repo, agent, event, turns[-1].request)
        if item:
            return pilot.observe(con, item, event, turns, repo, inspect)
    note = ""
    if learn_chat:
        preferences.learn(con, turns, automatic=live)
        con.commit()
        if live:
            chat = outcomes.session(agent, event)
            from shade import learn

            notice = learn.feedback(con, turns, event.get("stop_hook_active"))
            # The person sees the agent's own line, so Shade does not ask twice.
            asked = hear.take(con, repo, chat, turns[-1].final, turns[-1].ts)
            if asked is not None:
                learn.note(con, turns, hear.marked(turns[-1].final)[1])
            fresh = rules.learn(con, turns, hear.heard(con, chat), chat)
            fresh = asked if asked is not None else rules.ask(con, repo, chat, fresh)
            note = " ".join(filter(None, (notice, fresh, update.notice(con) or playbooks.notice(con) if turns[-1].human else "")))
    if coaching and turns and db.state_get(con, "gate_on", True):
        result = intervention(con, event, turns[-1], live)
        if live and not note and not (result or {}).get("decision"):
            note = rules.permit(con, repo, outcomes.session(agent, event), not hear.question(turns[-1].final))
        if result:
            said = " ".join(filter(None, (result.get("systemMessage"), note)))
            return result | ({"systemMessage": said} if said else {})
    if not coaching:
        from shade import gate

        action, message = gate.decide(event, con, parse=lambda _: turns)
        if action == "block":
            return {"decision": "block", "reason": message}
    if track and turns and turns[-1].human and turns[-1].edits:
        try:
            capture_turn(con, event.get("cwd") or ".", turns[-1])
        except (ValueError, OSError):
            # A new project has no commit to compare with. Still show the question below.
            pass
    if note:
        return {"systemMessage": note}


def hook(agent, db_path, *, track=False, learn_chat=False, coaching=False, live=False):
    try:
        with closing(db.connect(db_path, timeout=0.2)) as con:
            result = handle(con, json.load(sys.stdin), agent, track, learn_chat, coaching, live)
        if result:
            print(json.dumps(result))
    except Exception as exc:
        # The hook cannot trap the agent or print the user's source on errors.
        print("Shade skipped this event:", type(exc).__name__, file=sys.stderr)
