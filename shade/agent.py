"""Local advice for an application that already makes its own model requests."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from shade import db, outcomes, preferences
from shade.records import SENSITIVE_PATH


class Task:
    """Create once per original request. The caller decides whether to ask for a repair."""

    def __init__(self, prompt, *, project, db_path=None):
        self.prompt = prompt
        self.project = Path(project).resolve()
        self.db_path = db_path
        self._lesson, self.hint = self._advice()
        self.input = prompt + "\n" + self.hint if self.hint else prompt

    def _advice(self):
        if os.environ.get("SHADE_INNER") or SENSITIVE_PATH.search(str(self.project)):
            return None, ""
        try:
            with closing(db.connect(self.db_path, timeout=0.1)) as con:
                if not db.state_get(con, "gate_on", True) or db.excluded(con, self.project):
                    return None, ""
                return preferences.advice(
                    con, preferences.scope(self.project), self.prompt, derived=True
                )
        except (OSError, sqlite3.Error):
            return None, ""

    def check(self, answer):
        """Return one verified reason for revision, or an empty string. Never call the model."""
        lesson, self._lesson = self._lesson, None
        if not lesson:
            return ""
        current, hint = self._advice()
        if not current or lesson["id"] != current["id"] or self.hint != hint:
            return ""
        return outcomes.violation(current, answer, self.prompt)
