"""The Taste Score: an honest test of how well the Judge predicts the user.

Rules (spec section 7):
- test cases are the newest whole sessions; history is only older, non-test cases
- strong labels only in the test set; "unsure" counts as wrong
- main number is balanced accuracy; sample sizes are always shown
"""

import hashlib
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from shade import db, local
from shade import judge as judge_mod
from shade.model import instant, observed_before, redact, run_model

MIN_TEST, MIN_GOOD = 30, 15


def split(cases, want_bad=30, want_good=15):
    """Pick the newest whole sessions until the test set has enough strong bad and good cases."""
    strong = [c for c in cases if c.get("strength") == "strong" and c.get("label") in ("good", "bad")]
    first_ts = {}
    for c in cases:
        s = c["session"]
        start = instant(c["ts"])
        first_ts[s] = min(first_ts.get(s, math.inf), start if start is not None else -math.inf)
    by_session = {}
    for c in strong:
        by_session.setdefault(c["session"], []).append(c)
    test, bad, good = [], 0, 0
    for s in sorted(by_session, key=lambda s: first_ts[s], reverse=True):
        if bad >= want_bad and good >= want_good:
            break
        test.extend(by_session[s])
        bad += sum(c["label"] == "bad" for c in by_session[s])
        good += sum(c["label"] == "good" for c in by_session[s])
    test_sessions = {c["session"] for c in test}
    cut = min((first_ts[s] for s in test_sessions), default=None)
    train = [c for c in cases if c["session"] not in test_sessions and observed_before(c, cut)]
    return train, test


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - m) / d), min(1.0, (c + m) / d))


def metrics(rows, block_at=0.7):
    """rows: list of (true_label, prediction dict)."""
    bad = [(t, p) for t, p in rows if t == "bad"]
    good = [(t, p) for t, p in rows if t == "good"]
    hit_bad = sum(p["verdict"] == "bad" for _, p in bad)
    hit_good = sum(p["verdict"] == "good" for _, p in good)
    blocks = sum(p["verdict"] == "bad" and (p["confidence"] or 0) >= block_at for _, p in good)
    caught = sum(p["verdict"] == "bad" and (p["confidence"] or 0) >= block_at for _, p in bad)
    rb = hit_bad / len(bad) if bad else 0.0
    rg = hit_good / len(good) if good else 0.0
    return {
        "n_bad": len(bad),
        "n_good": len(good),
        "missed_rejections": len(bad) - hit_bad,
        "missed_approvals": len(good) - hit_good,
        "balanced_accuracy": round((rb + rg) / 2, 3),
        "right_on_bad": round(rb, 3),
        "right_on_good": round(rg, 3),
        "plain_accuracy": round((hit_bad + hit_good) / len(rows), 3) if rows else 0.0,
        "unsure": sum(p["verdict"] == "unsure" for _, p in rows),
        f"blocks_on_good_at_{block_at}": blocks,
        "false_block_rate": round(blocks / len(good), 3) if good else 0.0,
        "false_block_range": [round(x, 3) for x in wilson(blocks, len(good))],
        "catch_rate_at_threshold": round(caught / len(bad), 3) if bad else 0.0,
        "enough_data": len(rows) >= MIN_TEST and len(good) >= MIN_GOOD,
    }


NOTE_DIRS = [Path("projects") / str(Path.home()).replace("/", "-") / "memory"]
NOTE_FILES = [Path("CLAUDE.md"), Path("TASTE.md")]


def notes_before(ts, budget=30000):
    """Treat later edits as unavailable. The original contents cannot be reconstructed."""
    try:
        when = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return ""
    try:
        root = db.agent_home("claude").resolve()
    except ValueError as error:
        raise Incomplete(str(error)) from error

    def eligible(path):
        return (
            path.is_file()
            and not path.is_symlink()
            and path.resolve().is_relative_to(root)
            and path.stat().st_mtime < when
        )

    files = [root / p for p in NOTE_FILES if eligible(root / p)]
    for name in NOTE_DIRS:
        d = root / name
        if d.is_dir() and d.resolve().is_relative_to(root):
            files += sorted(
                (p for p in d.glob("*.md") if eligible(p)),
                key=lambda p: (p.stat().st_mtime, p.name),
                reverse=True,
            )
    out, used = [], 0
    for p in files:
        try:
            t = p.read_text(errors="replace")
        except OSError:
            continue
        if used + len(t) > budget:
            t = t[: max(0, budget - used)]
        out.append(f"\n# {p.name}\n{t}")
        used += len(t)
        if used >= budget:
            break
    return "".join(out)


class Incomplete(Exception):
    pass


def run_score(
    cases,
    modes=("none", "notes", "shade"),
    model="memory",
    run=None,
    log=print,
    want_bad=30,
    want_good=15,
    con=None,
    cached_only=False,
):
    train, test = split(cases, want_bad, want_good)
    if not test:
        raise Incomplete("No strong test cases yet")
    if model == "local":
        model = local.MODEL
    offline = model in (local.MODEL, local.LARGE)
    if model == local.LARGE:
        modes = ("contrast",)
    if model == "memory":
        modes = ("memory",)
        predict_case = local.memory_predictor(train)

    total = len(test) * len(modes)
    log(f"{len(train)} history, {len(test)} test, {total} judgments with {model}")
    results = {m: [] for m in modes}
    detail = []
    reused = 0
    for mode in modes:
        for c in test:
            if model == "memory":
                pred = predict_case(c)
                results[mode].append((c["label"], pred))
                detail.append({"mode": mode, "id": c["id"], "true": c["label"], **pred})
                continue
            notes = notes_before(c["ts"]) if mode == "notes" else ""
            if mode == "contrast":
                prompt = local.contrast_prompt(c, train)
            elif offline:
                prompt = local.prompt(c, train, notes, mode)
            else:
                prompt = redact(judge_mod.build_prompt(c, train, notes, mode))
            key = "score:" + hashlib.sha256((model + "\0" + prompt).encode()).hexdigest()
            pred = db.cache_get(con, key) if con is not None else None
            if pred:
                reused += 1
            elif cached_only:
                raise Incomplete(
                    f"Missing cached judgment after {len(detail)}/{total}. No model was called."
                )
            else:
                if offline:
                    pred = run(prompt) if run else local.predict(prompt, model=model)
                else:
                    pred = judge_mod.parse_prediction((run or run_model)(prompt, model=model))
                if not pred:
                    raise Incomplete(
                        f"{len(detail)}/{total} completed. No valid answer from {model}. "
                        "Check model availability and resume with the same command."
                    )
                if con is not None:
                    db.cache_put(con, key, pred)
            results[mode].append((c["label"], pred))
            detail.append({"mode": mode, "id": c["id"], "true": c["label"], **pred})
            if len(detail) % 25 == 0:
                log(f"judged {len(detail)}/{total}, {reused} cached")
    log(f"{total} complete, {reused} cached")
    report = {
        "date": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        "model": model,
        "train_cases": len(train),
        "test_cases": len(test),
        "test_sessions": len({c["session"] for c in test}),
        "modes": {m: metrics(r) for m, r in results.items()},
        "detail": detail,
    }
    if offline or model == "memory":
        for values in report["modes"].values():
            for key in list(values):
                if "block" in key or key == "catch_rate_at_threshold":
                    del values[key]
    # Only inspect human/model feedback tags after all predictions are frozen.
    tags = {c["id"]: c.get("tag") for c in test if c.get("tag")}
    for mode in modes:
        missed = Counter(
            tags[r["id"]]
            for r in detail
            if r["id"] in tags and r["mode"] == mode and r["true"] == "bad" and r["verdict"] != "bad"
        )
        report["modes"][mode]["missed_tags"] = dict(missed.most_common(5))
    report["complete"] = True
    return report


def summary(report):
    lines = [
        f"Taste Score test, {report['date']}, model {report['model']}",
        f"history cases {report['train_cases']}, test cases {report['test_cases']} in {report['test_sessions']} sessions",
    ]
    for m, r in report["modes"].items():
        sizes = f"{r['n_bad']} rejected, {r['n_good']} accepted"
        if not r["enough_data"]:
            lines.append(f"  {m:6} not enough data yet ({sizes})")
            continue
        lines.append(
            f"  {m:6} balanced {r['balanced_accuracy']:.1%} ({sizes}), "
            f"right on rejected {r['right_on_bad']:.1%}, right on accepted {r['right_on_good']:.1%}, "
            f"unsure {r['unsure']}"
        )
        if "missed_rejections" in r:
            lines.append(
                f"         missed {r['missed_rejections']} rejections and {r['missed_approvals']} approvals"
            )
        for tag, count in r.get("missed_tags", {}).items():
            lines.append(f"           {count} missed: {' '.join(redact(tag).split())[:70]}")
        if "false_block_rate" in r:
            lo, hi = r["false_block_range"]
            lines.append(f"         false blocks {r['false_block_rate']:.1%} ({lo:.1%} to {hi:.1%})")
    s, n = report["modes"].get("shade"), report["modes"].get("notes")
    if s and n and s["enough_data"] and n["enough_data"]:
        gap = (s["balanced_accuracy"] - n["balanced_accuracy"]) * 100
        ok = s["balanced_accuracy"] >= 0.70 and gap >= 15
        lines.append(
            f"Kill test: Shade {s['balanced_accuracy']:.0%}, {gap:+.0f} points vs notes. {'PASS' if ok else 'FAIL'}"
        )
    return "\n".join(lines)
