# Shade 0.2.0 private pilot

Do you have to correct the same problem less often when Shade helps your usual agent? A task can go well without any hint. Keep those tasks too.

## Decide before installing

This is optional. Only use an account and projects you are authorized to test. Choose a single local identity, a stable project and one or both supported interactive clients, Claude Code or Codex. Keep your normal agent instructions, tools and safety rules. Avoid shared accounts, production actions, secrets and sensitive work.

- Installing the wheel alone starts nothing. Enabling a client adds three **account-wide** hooks to that profile. They run in other projects too. A separate Shade data folder does not narrow that scope. Use a dedicated host profile if necessary. Skip the pilot if that scope is unsuitable.
- Ordinary use reads the current local transcript. It can save project paths, short correction excerpts, derived preferences, proposed lines and results in a private SQLite file. Redaction is imperfect. Importing old conversations is optional and reads across projects in the selected profile. You can skip it.
- Shade runs no model. A short hint can enter the host's context, including a project value, filename, procedure or code. A verified conflict can cost **one extra host response**. The agent retains its existing permissions. Its provider may keep its own records. Skip the pilot if suggestions must never leave the device.
- Enrolled tasks keep a local digest of the first request, project, time, host, assignment, stage, ratings and hashed identifiers. The derived guidance is shown locally for review and removed from the row on close. The pilot table does not store your conversation. Existing host transcripts remain. The export contains a random installation ID, number of reviewed UTC days and grouped counts. Small groups may be identifiable. Nothing is sent by Shade. Review the export and decide whether to share it yourself.
- You can stop at any time. See **Leave the pilot** below. Before continuing, agree with the organizer on consent, eligible work, follow-up time and how to withdraw results. Contact the organizer immediately for a privacy issue or unexpected action.

## Install once

Use Python 3.9+ and Git on macOS or Linux. From the unpacked kit, verify the supplied files and use a new, stable environment. On Linux you can use `sha256sum -c SHA256SUMS`.

```sh
shasum -a 256 -c SHA256SUMS
python3 -m venv "$HOME/.venvs/shade-pilot"
. "$HOME/.venvs/shade-pilot/bin/activate"
export SHADE_HOME="$HOME/.shade-pilot"
python -m pip install --no-index --no-deps ./shade_review-0.2.0-py3-none-any.whl
python feedback.py
shade pilot report
```

The offline demonstration uses invented conversations and deletes its temporary data. Your fresh report should show zero installations and zero enrolled tasks. A nonzero count means you have existing data. Keep it separate. In a new terminal repeat the activation and `export` lines. If you use a custom host profile, set the corresponding absolute `CLAUDE_CONFIG_DIR` or `CODEX_HOME` for both Shade and the client.

## Connect and rehearse

1. Run `shade connect claude` or `shade connect codex` to check the settings location. Use just the hosts you need. Close active clients before changing their files. Keep a private backup of your own settings. Avoid installing over another Shade setup.
2. When ready for account-wide use, run `shade connect claude --install` or `shade connect codex --install`. Review both commands and approve only the intended hooks in the client. Check `/hooks` and workspace trust, then start a fresh session. A count of 2/2 means configured. You must still verify delivery.
3. In the project, do ordinary low-risk work before the study. A direct correction, repaired output and explicit confirmation on two distinct tasks in different sessions can teach a narrow default. Alternatively, if your profile is suitable for history import, run `shade learn --agent claude` or `shade learn --agent codex`, then `shade lessons` in this project. Inspect the wording and scope before running `shade trust chat-ID` with a specific ID. Skip any unsupported or uncertain lesson.
4. Try `shade brief --live 'a related future request'` with your own example and a separate unrelated one. Expect a relevant hint on the first and silence on the other. Check a real non-study session and `shade outcomes` for delivery of a confirmed chat lesson. Some clients hide hooks. If no rule is usable, finish setup before starting. Confirm the selected lesson stays active through the measurement window. Chat approvals normally expire after 14 days.

## Enroll one task

Plan 20 consecutive eligible work items across at least three UTC days. Keep the agent version, instructions, permissions and Shade rules stable. Avoid overlapping experiments. Each unit is the first brief and all follow-ups in one fresh interactive session. Keep model retries in the same unit. Do not count a scripted run, a demo or a subagent as a person.

1. Before assignment, decide whether a **specific previously corrected issue** could recur. Record a short private note of the issue and what would count as a repeat. Use `opportunity` for that case. Otherwise use `other`. Include ordinary work that should receive no guidance.
2. From the exact worktree, copy your intended first message, up to 32,000 characters. On macOS use one of the following, choosing the client and label for this task. On other systems run the same command without `pbpaste |`, paste the brief and press Ctrl-D. Do not type sensitive material into the shell command itself.

```sh
pbpaste | shade pilot start codex opportunity
```

For an ordinary task in Claude Code the command would be `pbpaste | shade pilot start claude other`. Save the returned ID privately with your note.

3. Start a **new** interactive session of that client in the same project. Send the identical plain text as the first message. Do the work normally. Each task has a 50% chance of receiving Shade help. The comparison arm withholds Shade assistance, keeping the client's other checks. Only the guided first answer can receive a hint and a single retry. Matched sessions stay out of later Shade learning while the record is retained.
4. Run `shade pilot status` in the project after the reply. Review the original answer and changed files before deciding whether the work needed a correction. The local status shows what Shade offered, including context the host may have hidden. An offer alone does not prove the model used it.

| Stage | Meaning |
| --- | --- |
| pending | The exact prompt has not matched. Check the profile, hooks, project and first message. |
| matched | Prompt matched. The first response is still unverified. |
| retry | A repair was requested. Wait for the second Stop. |
| answered | A matching interactive response was seen. |
| rechecked | The check no longer flagged an issue after a retry. Verify the actual result. |
| unresolved | The second check still found a problem. There is no second retry. |

You can enroll another task while a completed one awaits a verdict. If the run never reached a completed stage, close it as `unknown` or `abandoned`. Do not reenroll it to change the assignment.

## Rate it once

Use the same **48-hour follow-up window** from enrollment for every completed task. Judge the answer, files and follow-ups against the initial brief. These are explicit human decisions. An empty chat after delivery gives no verdict by itself. Close in the same project with the actual 12-character ID. Closing is final.

```sh
shade pilot close ID clean --hint useful --retry valid
```

- Use `clean` when you verified the work and needed no correction. Use `repeat` only if you had to correct the **same** preidentified issue on an opportunity task. Use `other` for a different correction. Use `unknown` for insufficient or disputed evidence and `abandoned` for canceled work.
- Supply `--hint` only for an offered hint. Choose `useful`, `unnecessary`, `wrong` or `unknown`. Redundant counts as unnecessary. Supply `--retry` only for a requested retry. Choose `valid`, `unnecessary`, `wrong` or `unknown`. Judge the **original defect** independently of whether the second attempt worked. Omitted ratings on offers remain unknown.
- A silent task might be `shade pilot close ID repeat` or `shade pilot close ID clean`. For incomplete delivery use `shade pilot close ID unknown`. Keep uncertain cases. The report includes missing outcomes and a worst-case comparison.

## Share only if you choose

Run `shade pilot report` locally. Check all projects for open tasks, then export in a private folder outside source control.

```sh
umask 077
shade pilot export > "$SHADE_HOME/results.json"
shade pilot report "$SHADE_HOME/results.json"
```

Inspect the JSON before sending it manually. Share only the aggregate file by an agreed private route. Never share your database, terminal capture or original conversations as part of this pilot. Each cell contains host, guided flag, opportunity flag, stage, hint verdict, retry verdict, task verdict and count. Open outcomes export as unknown. Replace an earlier export with the latest one.

## Leave the pilot

Run `shade off` to pause. Remove each installed pair from the same environment and profile with `shade connect claude --remove` or `shade connect codex --remove`. Check for 0/2 and restart the client. Only then remove the test environment if desired.

To delete a project's local Shade records and exclude its tree, run `shade forget "/absolute/project/path"` from the correct environment. This affects ordinary Shade data too. Use `shade include "/absolute/project/path"` to allow future import. Original host transcripts, existing exports and backups remain. You can delete your separate pilot folder after uninstalling and verifying its path. Ask the organizer to discard any export you previously shared.
