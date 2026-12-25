"""Is the agent getting better? Counts per day only, never any text."""

from datetime import datetime, timedelta

WEEKS = 4


def add(con, name):
    """One more of this today. Safe when several chats write at once."""
    key = f"day:{datetime.now().date().isoformat()}:{name}"
    with con:
        con.execute("insert into state values(?, '1') on conflict(key) do update set value = value + 1", (key,))


def weeks(con, today=None):
    """Totals for the last weeks, newest first."""
    today = today or datetime.now().date()
    out = [dict(messages=0, corrections=0, repeats=0, stops=0, looks=0, sent=0) for _ in range(WEEKS)]
    for key, value in con.execute("select key, value from state where key like 'day:%'"):
        _, day, name = key.split(":")
        age = (today - datetime.fromisoformat(day).date()).days
        if 0 <= age < WEEKS * 7 and name in out[0]:
            out[age // 7][name] += int(value)
    return out


def rate(week):
    return week["corrections"] * 100 / week["messages"] if week["messages"] else 0


def count(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def command(args):
    from shade import rules

    con = args.connection
    rows = weeks(con)
    if not rows[0]["messages"] and not rows[1]["messages"]:
        return print("Nothing to report yet. Work with your agent for a few days, then run this again.")
    today = datetime.now().date()
    print("Your corrections for each 100 messages:\n")
    for n, week in enumerate(rows):
        if not week["messages"]:
            continue
        name = "Last 7 days" if not n else f"Week to {(today - timedelta(days=7 * n)).strftime('%b %d')}"
        print(f"  {name:<16}{rate(week):>5.0f}   ({count(week['corrections'], 'correction')} in {count(week['messages'], 'message')})")
    now, before = rows[0], rows[1]
    print()
    if min(now["messages"], before["messages"]) < 50:
        print("Too few messages to say if it gets better. Shade compares two weeks with 50 or more messages each.")
    elif rate(now) < rate(before) * 0.8:
        print("You corrected your agent less than the week before. Other things changed too, so this is not proof.")
    elif rate(now) > rate(before) * 1.25:
        print("You corrected your agent more than the week before.")
    else:
        print("About the same as the week before.")
    print(f"In the last 7 days Shade stopped {count(now['stops'], 'mistake')}. You repeated a kept rule {count(now['repeats'], 'time')}.")
    if now["looks"]:
        print(f"The second look checked {count(now['looks'], 'piece')} of finished work and sent {now['sent']} back.")
    worst = max(rules.active(con, "."), key=lambda r: r["again"], default=None)
    if worst and worst["again"]:
        print(f'You repeat this rule most: "{worst["text"]}"')
    print("Your agent marks the corrections, so the numbers are close but not exact.")
