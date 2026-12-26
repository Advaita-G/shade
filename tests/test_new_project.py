import json
import subprocess
from pathlib import Path

from tests.test_live import LiveFixture


class NewProjectTest(LiveFixture):
    def test_shade_still_hears_in_a_project_with_no_commit(self):
        subprocess.run(["git", "init", "-q", self.root], check=True)
        file = Path(self.root) / "save.ts"
        file.write_text('const color = "blue";\n')
        row = dict(
            type="user",
            sessionId=self.sid,
            turnOrigin="human",
            promptSource="typed",
            cwd=self.root,
            timestamp=self.t.isoformat(),
        )

        def said(text):
            return dict(type="assistant", message=dict(content=[dict(type="text", text=text)]))

        edit = dict(
            type="tool_use",
            id="e1",
            name="Edit",
            input=dict(file_path=str(file), old_string='const color = "purple";', new_string='const color = "blue";'),
        )
        done = dict(type="tool_result", tool_use_id="e1", content="ok")
        rows = [
            row | dict(message=dict(content="make the save button purple")),
            said("The button is purple."),
            row | dict(message=dict(content="use blue buttons, not purple")),
            dict(type="assistant", message=dict(content=[edit])),
            row | dict(message=dict(content=[done]), toolUseResult=dict(filePath=str(file))),
            said("The button is blue."),
        ]
        self.log.write_text("\n".join(map(json.dumps, rows)))
        from shade import integration

        event = dict(self.event, hook_event_name="Stop", last_assistant_message="The button is blue.")
        asked = integration.handle(self.con, event, "claude", track=True, live=True) or {}
        self.assertIn("Shade noted", asked.get("systemMessage", ""))
