"""The Case Library: one local SQLite file."""

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from shade.records import SENSITIVE_PATH, redact

DEFAULT = Path(os.environ.get("SHADE_HOME", Path.home() / ".shade")) / "shade.db"
SCHEMA_VERSION = 1

SCHEMA = """
create table if not exists cases(
  id text primary key, session text, idx integer, ts text, cwd text, agent text,
  request text, diff text, files text, final text, commands text, next_user text,
  label text, strength text, signal text, reason text, tag text, feedback_ts text
);
create index if not exists cases_ts on cases(ts);
create table if not exists preferences(
  id text primary key, repo text not null, agent text not null, session text not null,
  ts text not null, topic text not null, quote text not null, accepted integer, approved text
);
create index if not exists preference_scope on preferences(repo,ts);
create table if not exists preference_observations(
  id text not null, session text not null, ts text not null, accepted integer not null, confirmed_ts text,
  example_hash text, revised integer not null default 0, measurement text,
  primary key(id,session)
);
create table if not exists preference_modes(id text primary key, mode text not null);
create table if not exists outcomes(
  id text primary key, session text not null, repo text not null, agent text not null,
  lesson text not null, ts text not null, guided integer not null,
  status text not null, reaction text not null default 'unknown', hint_hash text, rating text
);
create index if not exists outcomes_session on outcomes(session,ts);
create table if not exists pilot_tasks(
  id text primary key, repo text not null, agent text not null, started text not null,
  guided integer not null, opportunity integer not null, brief text not null,
  session text unique, attempt text, lesson text, stage text not null default 'pending',
  hint text not null default 'none', retry text not null default 'none', result text, guidance text
);
create unique index if not exists open_pilot on pilot_tasks(repo)
  where result is null and stage in ('pending','matched','retry');
create table if not exists preference_sources(
  id text not null, path_hash text not null, primary key(id,path_hash)
);
create table if not exists cache(key text primary key, value text, ts text default current_timestamp);
create table if not exists state(key text primary key, value text);
create table if not exists gate_log(ts text default current_timestamp, task text, verdict text, confidence real, action text, reason text);
"""

FIELDS = [
    "id",
    "session",
    "idx",
    "ts",
    "cwd",
    "agent",
    "request",
    "diff",
    "files",
    "final",
    "commands",
    "next_user",
    "label",
    "strength",
    "signal",
    "reason",
    "tag",
    "feedback_ts",
]


def agent_home(agent):
    name = {"codex": "CODEX_HOME", "claude": "CLAUDE_CONFIG_DIR"}[agent]
    path = Path(os.environ.get(name) or (Path.home() / ("." + agent)))
    if not path.is_absolute() or path.is_symlink():
        raise ValueError(f"Use an absolute, non-symlinked {name}.")
    return path


def connect(path=None, timeout: float = 5):
    path = Path(path or DEFAULT)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        path.touch(mode=0o600, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=timeout)
    con.row_factory = sqlite3.Row
    try:
        version = con.execute("pragma user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise sqlite3.NotSupportedError("This database needs a newer version of Shade.")
        if version < SCHEMA_VERSION:
            with con:
                migrate(con)
    except Exception:
        con.close()
        raise
    return con


def migrate(con):
    # Only the first opener needs a write lock. Publish the version with the complete migration.
    con.executescript("begin immediate;\n" + SCHEMA)
    if "feedback_ts" not in {r[1] for r in con.execute("pragma table_info(cases)")}:
        con.execute("alter table cases add column feedback_ts text")
    fields = {r[1] for r in con.execute("pragma table_info(preference_observations)")}
    for name, kind in (
        ("confirmed_ts", "text"),
        ("example_hash", "text"),
        ("revised", "integer not null default 0"),
        ("measurement", "text"),
    ):
        if name not in fields:
            con.execute(f"alter table preference_observations add column {name} {kind}")
    fields = {r[1] for r in con.execute("pragma table_info(outcomes)")}
    for name in ("hint_hash", "rating"):
        if name not in fields:
            con.execute(f"alter table outcomes add column {name} text")
    con.execute(
        "create index if not exists rated_hints on outcomes(hint_hash, lesson) where rating='unnecessary'"
    )
    con.execute(f"pragma user_version={SCHEMA_VERSION}")


def exclusion(path):
    return "exclude:" + hashlib.sha256(str(Path(path).resolve()).encode()).hexdigest()


def excluded(con, path):
    if not con.execute("select 1 from state where key glob 'exclude:*' limit 1").fetchone():
        return False
    base = Path(path).resolve()
    keys = [exclusion(p) for p in (base, *base.parents)]
    return bool(
        con.execute(
            "select 1 from state where key in (" + ",".join("?" * len(keys)) + ")", keys
        ).fetchone()
    )


def upsert_turn(con, t):
    """Insert a turn as a case. Keeps existing labels if the case is already stored."""
    if not t.human:
        return False
    if excluded(con, t.cwd) or any(excluded(con, Path(t.cwd) / e.path) for e in t.edits):
        return False
    from dataclasses import replace

    t = replace(t, edits=[e for e in t.edits if not SENSITIVE_PATH.search(e.path)])
    if not t.edits:
        return False
    files = sorted({e.path for e in t.edits})
    cursor = con.execute(
        """insert into cases(id, session, idx, ts, cwd, agent, request, diff, files, final, commands, next_user, feedback_ts)
           values(?,?,?,?,?,?,?,?,?,?,?,?,?)
           on conflict(id) do update set cwd=excluded.cwd, request=excluded.request, next_user=excluded.next_user, diff=excluded.diff,
             feedback_ts=case when cases.signal='manual' then cases.feedback_ts else excluded.feedback_ts end,
             final=excluded.final, files=excluded.files, commands=excluded.commands
             where cases.ts=excluded.ts and cases.agent=excluded.agent and cases.request=excluded.request""",
        (
            t.case_id,
            t.session,
            t.index,
            t.ts,
            str(Path(t.cwd).resolve()) if t.cwd else "",
            t.agent,
            redact(t.request),
            redact(t.diff_text()),
            json.dumps(files),
            redact(t.final)[:4000],
            json.dumps([redact(cmd) for cmd in t.commands[-30:]]),
            redact(t.next_user)[:4000],
            t.feedback_ts,
        ),
    )

    return bool(cursor.rowcount)


def backfill(con, turns):
    """Recover a legacy label's time without changing its text, rating or case set."""
    for t in turns:
        if t.human and t.edits and t.next_user and t.feedback_ts:
            con.execute(
                """update cases set feedback_ts=? where id=? and agent=? and ts=?
                and request=? and next_user=? and coalesce(feedback_ts,'')=''
                and coalesce(signal,'')!='manual'""",
                (t.feedback_ts, t.case_id, t.agent, t.ts, redact(t.request), redact(t.next_user)[:4000]),
            )


def set_label(con, case_id, label, strength, signal, reason):
    if signal == "manual":
        con.execute(
            "update cases set feedback_ts=? where id=?",
            (datetime.now(timezone.utc).isoformat(), case_id),
        )
    con.execute(
        "update cases set label=?, strength=?, signal=?, reason=? where id=?",
        (label, strength, signal, redact(reason), case_id),
    )


def set_tag(con, case_id, tag):
    con.execute("update cases set tag=? where id=?", (tag, case_id))


def cases(con, where="1=1", args=()):
    return [dict(r) for r in con.execute(f"select * from cases where {where} order by ts, idx", args)]


def cache_get(con, key):
    r = con.execute("select value from cache where key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else None


def cache_put(con, key, value):
    con.execute("insert or replace into cache(key, value) values(?,?)", (key, json.dumps(value)))
    con.commit()


def state_get(con, key, default=None):
    r = con.execute("select value from state where key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else default


def state_put(con, key, value):
    con.execute("insert or replace into state(key, value) values(?,?)", (key, json.dumps(value)))
    con.commit()
