"""The report counts without keeping any text."""

import io
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from shade import report
from tests.test_live import LiveFixture

class ReportTest(LiveFixture):
    def show(self):
        with redirect_stdout(io.StringIO()) as out:
            report.command(SimpleNamespace(connection=self.con))
        return out.getvalue()

    def put(self, days, **counts):
        day = (datetime.now().date() - timedelta(days=days)).isoformat()
        for name, n in counts.items():
            self.con.execute("insert into state values(?,?)", (f"day:{day}:{name}", str(n)))

    def test_it_counts_a_message_and_keeps_no_text(self):
        self.assertIn("Nothing to report yet", self.show())
        self.ask_host("Build a secret page")
        self.ask_host("Build another page")
        self.assertEqual(report.weeks(self.con)[0]["messages"], 2)
        self.assertIn("Too few messages", self.show())
        rows = self.con.execute("select key || value from state where key like 'day:%'").fetchall()
        self.assertNotIn("secret", str([tuple(r) for r in rows]))

    def test_it_compares_two_full_weeks_only(self):
        self.put(1, messages=100, corrections=10, repeats=1)
        self.put(8, messages=100, corrections=30)
        self.assertIn("less than the week before", self.show())
        self.assertIn("1 time.", self.show())
        self.put(2, corrections=40)
        self.assertIn("more than the week before", self.show())

    def test_old_and_unknown_days_are_left_out(self):
        self.put(40, messages=9)
        self.put(3, other=9)
        self.assertEqual(sum(w["messages"] for w in report.weeks(self.con, date.today())), 0)
