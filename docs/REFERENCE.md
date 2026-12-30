# Shade in full

Everything Shade can do, how it works and what we measured. New here? Read [Start with Shade](START.md) first.

## Why not a note in Obsidian, or CLAUDE.md?

A note stores your rule. It cannot see what the agent does next.

| | Note | Shade |
| --- | --- | --- |
| Holds the rule | Yes | Yes |
| Notices your correction by itself | No | Yes, then asks you |
| Same rules in Claude Code and Codex | You copy them | Yes |
| Stops a bad edit before it is saved | No | Yes, for rules it can check |
| Shows the agent its last mistake and the fix | If you write it down | Yes |
| Tells you if a rule works | No | Counts each stop and each time you repeat yourself |

Shade also works with Obsidian. Run `shade notes link VAULT` and your rules become a normal note. Tick a box to turn a rule on. Run `shade notes import NOTE` to use a list you already have.

Shade checks rules with a clear pattern: colors, words, file types of code such as `any` and default exports, protected files, file length, commands and missing tests. Run `shade rules` to see which rules get exact checks, a second look or reminders.

## How playbooks work

1. **Read.** Shade reads the messages you typed in past Claude Code and Codex chats, at most 4,000, newest chats first. It skips folders you told it to forget, and hides the secrets it knows how to spot.
2. **Sort.** Your own agent names up to 12 kinds of work that you ask for often.
3. **Collect.** For each kind, a local word search finds up to 60 messages, and the message after each match, because that is often the correction. This step uses no model.
4. **Write.** Your agent writes at most 12 points for each kind. Shade drops a point if no real message shows it, or if it holds a link or a secret.
5. **Hand over.** When a message fits a playbook, Shade adds the points to that message, once in each chat, about 500 tokens. The match is a word match on your computer. Shade also writes each playbook as a skill. We do not rely on that alone: in our test Codex had more than 200 skills and listed none of them.

### How we tested playbooks

The study read one person's 2,462 messages from before 24 December 2026. Then one model did 7 jobs twice: a cold email, a follow-up, a reel script, page text, CSS, onboarding questions and a study card. One version had the playbook and one had nothing. Two blind judges, also models, compared them.

- Judge 1 used separate notes about this person, not the playbook. It preferred the playbook version in 6 of 7 jobs. It counted 24 mistakes with the playbook and 26 without, so the gain by this count is small.
- Judge 2 used the points in the playbook. Of 26 points that fit, the version without it broke 12, and the version with it broke 1.

This is a small test with one person. The model was given the playbook directly. In a separate check of 24 short requests, the word match was right 22 times. It missed one page repair and offered a study guide for one question about an exam time.

We also tried things that failed. A reader that guesses, after the work, what the person will reject named the real problem in 4 of 20 cases and complained about 17 of 20 good ones. One general profile of the person, tried on 4 jobs, left 16 mistakes against 18 without it. We did not ship either.

## Start from work you already like

```
shade examples add ~/sites/bakery "landing page, one large photo and clear type"
```

When you ask for something of the same kind, Shade tells your agent to open that work first. It sends the location and your own words about it, once in each chat. It copies nothing. `shade examples` shows the list, and `shade examples drop ID` removes one.

## See what you keep repeating

```
shade learn
shade learn --keep 1 3
```

After you say yes, Shade searches both agents’ histories locally for corrections and approvals. Your own Codex or Claude Code account reviews selected excerpts in the background. Run `shade learn` again to see recurring corrections and how the checks did on a small sample. Pick the ones you want by number. `shade lookback` is an alias. See [the limits and privacy details](LOOK.md) before starting.

## It hears real corrections

"WHY IS THE BUTTON PURPLE" has no clear pattern. So the agent in your chat, which reads the message anyway, ends its reply with one line:

```
Shade noted: "Use the brand color for buttons"
```

On 120 real messages from one person, Claude Sonnet marked 56 of 60 corrections and was wrong on 5 of 60 other messages. That test used the older line, which asked a question. Version 0.4.3 noticed none of the 60. An AI labeled which messages were corrections, so treat this as a guide.

There is no extra model, tool call or permission prompt. `shade rules hear off` turns it off.

### From a note to a rule

1. A first correction is a note. Shade shows it to the agent later only if it shares at least two words with your message. It is gone after 30 days.
2. In each chat the agent sees up to 60 newest notes, from all projects that are not excluded. When a correction is the same kind of mistake, it writes one rule that covers both. The old words stay with the rule as examples.
3. Two corrections in the same chat never make a rule, because they are often one stuck task.
4. Notes from two projects make a rule for all projects.
5. A rule made this way reminds and never blocks. When the agent breaks it and Shade can check it, Shade asks once for a yes.

A bare `yes` or `no` counts only right after Shade spoke, and only when the agent asked nothing itself. The list of notes costs up to about 1,700 tokens, once in a chat.

## What it costs

Shade sends your rules at the start of a chat and again when a long chat is shortened. One message holds up to 6,000 characters, or about 65 rules. If you have more, the rest follow in the next messages. In between it sends only a rule that fits the message. With 29 rules, 20 messages cost about 1,500 tokens. Version 0.4.3 used about 10,300. Each check takes about 50 ms on a 2026 MacBook.

Sending less did not make the agent forget in our small test. Two rules were set, then came six other messages, then a request that shared no words with the rules. Claude Haiku followed both rules in 4 of 4 chats. Without Shade it followed the date rule in 1 of 4 and the price rule in 0 of 4.

## Let Shade look at your pages

```sh
shade look on
```

When the agent changes a page and you have a rule about design, pages or phones, Shade opens the page in a hidden Chrome at desktop and phone size. It sends the agent back once if the page is broken, too wide, or scores 6 of 10 or less. Your own Codex or Claude Code gives the score. Choose one with `--with codex` or `--with claude`.

- In a test on real screens from one person, the cut-off was chosen on 100 screens and then tried once on 34 new ones. On the new ones it sent back 10 of 11 screens the person had rejected, and 2 of 23 good screens from known products. That is a small test with one person's taste.
- `shade look on --text` also checks replies and code. The reader gets the whole chat, the steps, the pictures and your earlier complaints. On new work from one person it named 35 of 98 real problems before the person did. It also gave 12 of 54 good turns an extra round that they did not need. [How we measured it](LOOK.md)
- It uses your account for up to 60 looks a day. Pictures may hold private data and are not redacted. `shade look off` stops it. [How it works](LOOK.md).

## Do reminders work?

In a small test on 2026-12-24, Claude Haiku built a bakery page with 30 rules on. Three of them set exact limits for words. Without Shade the pages broke those limits 20 times each. With Shade, 5 of 6 pages broke none, and one page broke one. This compares Shade with no rules. It does not compare Shade with `CLAUDE.md`.

## Is it getting better?

`shade report` compares your corrections for each 100 messages, week by week. It stores counts per day and no text.

## Is it working?

`shade doctor` starts the real hook and says when each agent last used Shade.

## Compare it with a note

`examples/compare.py` gives real agents the same rules and the same tasks in one long chat, with an Obsidian note, with `CLAUDE.md`, and with Shade. It uses your own Claude Code plan.

Result on 2026-12-21 with Shade 0.4 and Claude Haiku, 100 rules and chats of 12 tasks:

| Where the rules are | Tasks with a repeated mistake |
| --- | --- |
| Only stored in Obsidian | 35 of 36 |
| Obsidian, and `CLAUDE.md` tells the agent to read the note | 1 of 36 |
| `CLAUDE.md` | 0 of 36 |
| Shade | 0 of 72 |

So a note that the agent is told to read also works well in a test this size. This test does not show that Shade follows rules better than `CLAUDE.md`. The differences are that Shade finds the rule from your correction, sends it to both agents and can refuse the edit. An earlier build of Shade missed 1 of 36, which led to the last two fixes. The test covers one model, one small project and eight rules that a script can grade.

## Try it in a minute

From the clone, in a new virtual environment on macOS or Linux, run

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
python examples/checkout.py
```

The demo makes a temporary Git repo and library. An agent alternates between whole dollars and cents. The developer always commits cents. Shade learns from four changes, replays the next two, then handles a new request for $42. The expected line is `city_limit = 4200`. Both adapters receive the hint. An unrelated task gets silence. The demo deletes its temporary directory and never reads your sessions.

## Catch a repeat in a different file

Run `python examples/transfer.py` from the installed checkout. Two sample commits add `block=False` to different queue calls. An agent working in a new file omits the option on an unfamiliar input. Shade points out the convention once. The example simulates the correction, checks that the warning clears, then commits an exception and verifies retirement. This uses Git, Python and a throwaway account. It never starts a model.

In your own repository run `shade check` to inspect conventions and compare tracked one-line replacements. It settles a pending capture first and exits with status 1 for a finding or an error. The optional Stop hook can also examine new Python files. It cross-checks the agent's introduced lines against the file on disk. It can catch a conflicting module name from a trusted chat replacement, a missing keyword argument learned from commits, or a test claim unsupported by the recorded commands.

- The keyword check needs two different input expressions in two captured commits. The only permitted change is adding the same boolean or small integer keyword argument to the same named call. It checks matching positional argument counts, leaves explicit values and unpacked arguments alone, and stops suggesting the convention after a later contradictory commit. It uses at most 250 recent examples in the same worktree from the last 14 days.
- Learning uses one-line examples. The live check parses direct calls, including assignments, returns and awaited calls up to 240 characters, with up to 16 line breaks. It requires the introduced statement to be present on disk. It skips files over 128 KiB, obvious rebindings and unpacked arguments. A shared name cannot prove identical behavior.
- Shade tracks recognized test commands by tool ID and edit order. Live hooks only challenge a passing claim after a recorded failure on the current edit. The optional stricter check also flags missing results and stale runs. Wrappers and background commands can escape detection. No tool output is executed. A successful command alone cannot establish coverage.

## Learn from conversations

Run these commands from a project where you use Claude Code or Codex.

```sh
shade learn --agent claude
shade lessons
shade lessons 'ledger export'
```

`learn --agent claude` scans local conversation files across projects. Use `--agent all` to include Codex too. It skips unchanged files on later runs. The importer uses no models. It looks for English corrections after an answer or edit, even if the agent never touched a file. For example, suppose a user asks for the default weekly ledger export format. The agent says CSV, the user replies “No, use NDJSON instead of CSV,” the agent changes the answer to NDJSON and the user confirms. Shade can infer a preferred replacement. It also surfaces direct statements such as “Always include net revenue in the sales report.”

`lessons` lists up to 20 matches in the current Git worktree, or the exact working folder outside Git. A positive follow-up is a clue. Read the quote and task terms before trusting anything. Conversations can contain copied instructions and one-off requests.

- To approve one correction directly, use `shade trust chat-ID` with the ID printed by `lessons`. This skips model testing.
- To require proof before approval, use `shade trust chat-ID --test examples/ledger.json --model qwen3.5:9b`. Adapt the [sample](../examples/ledger.json) to your preference. Use the same task format as practice below. Shade compares the guidance currently returned for each task with what the proposed change would return. The same local model must fix at least one error in each set without losing any existing pass. Unchanged prompts reuse one answer. Failed tests leave the preference off.
- Try `shade brief 'Prepare the weekly ledger export for shipping'`. Use `shade revoke chat-ID` to disable it. Approval lasts 14 days. Newer feedback on the same topic can suspend a hint. A repeat in live mode updates an earned lesson or personal reminder without extending its expiry. Manually approved project lessons still require a new decision after a repeat.

Use `shade trust chat-ID --personal` to apply a recognized constraint across worktrees. Fixed reminders cover punctuation, checking video and audio, or including an existing path or preview. That last reminder needs two independent conversations where the user asked to see the work and the agent supplied a missing location. A recurring complaint can also qualify if two projects provide independent examples on the same common subject. Copied exchanges, arbitrary subject names, named procedures and measured values cannot travel this way. These reminders never include the source conversation. Revoke a personal reminder from any directory.

Matching uses task words. It can miss paraphrases, infer the wrong topic, or miss an exception. Shade returns at most one suggestion. Tested project rules take priority. A current instruction always takes precedence over a suggestion.

### When the user says “maybe”

Run `python examples/feedback.py` in the installed checkout. Two synthetic Claude conversations report that library filters reset. A new Codex task gets a reminder to leave, return and reload. The proposed popup stays out of the hint. An unrelated request and a deliberate reset get silence.

“The sidebar labels are too small. Maybe try violet.” identifies a readability problem. The color is tentative. Two independent complaints on the same subject can earn a reminder to check those labels at actual size. Two matching single-setting edits can also show the agent how font size changed in that project. Those numbers describe past changes. They do not establish an approved size.

The same process handles corrections about lost choices, broken actions, repeated permission requests, missed procedures, writing length and tone. It can connect a short follow-up to the work just delivered. Ambiguous comments, ideas and quoted examples can be skipped. The importer stages candidates for inspection. Live mode can activate a narrow reminder from two independent sessions within 14 days. It never blocks on a subjective judgment. Shade does not evaluate pixels or listen to recordings.

## Learn from commits

1. After an agent makes a change, run `shade capture 'Set west shipping limit to $50'` with your actual request. Use single quotes in a shell for literal dollar amounts.
2. Correct or keep the change and commit it yourself. Run `shade settle`. Shade compares the proposed and committed lines. A commit is a weak signal because a different person or tool may have changed the work.
3. Repeat on real work. After five related commits Shade automatically tries a local pattern. It can learn copied values, letter case, fixed conventions and exact scaling of whole or decimal inputs to integers across similar requests. It saves a candidate only after an improvement in practice. Run `shade status` to see the scores, regressions and candidate name.
4. Inspect the example before running `shade adopt NAME`. Try `shade brief 'Set city shipping limit to $42'`. Run `shade revoke NAME` to withdraw it. Suggestions expire after 14 days. Git rules apply only to that worktree. Keep project-specific instructions out of shared packs.
5. Run `shade recent` and use `shade feedback CASE_ID good 'The original change was right'` or `bad` to correct an inference. Correcting a Git example clears that repo's tested rules so they can be reevaluated.

The automatic path handles isolated one-line replacements in tracked files with a unique prior line in the patch. It skips ambiguous changes, new files, deletions, secret-like paths, and lines longer than 240 characters. Capture only work that belongs together. If the next commit is not a direct child, use `shade discard` to clear a manual snapshot. An automatic snapshot skips that ambiguous comparison and allows new captures. A suggestion is a hypothesis. Check it against the current task.

A successful draft counts too. If later drafts already follow an approved rule, the automatic check keeps the earlier proof until expiration. A contradictory saved line withdraws the rule. Ambiguous transformations, extra conditions, unused variables and fractional results from an integer conversion get no hint.

## Optional local model comparison

With Ollama serving `qwen3.5:2b`, run `python examples/benchmark.py` in the installed checkout. It creates a temporary repository, learns three conventions from six example commits each, then asks the model for the same 12 new lines with and without the hook context. This makes 24 loopback calls. It never executes model output. It grades exact matches, including punctuation, and prints each missed guided line.

This checks a narrow capability. The baseline gets a short request without project history. The guided model gets a proposed line inferred from the sample commits. It measures whether those hints help with matching tasks, not overall coding skill or improvement over another configured agent.

## Optional local model practice

Start an existing local Ollama service with `qwen3.5:2b` available. Use `--model qwen3.5:9b` for a larger local model. Shade does not download models. Run

```sh
shade practice examples/releases.json --learn --model qwen3.5:2b
shade status
```

The example tests whether a release is local, deployed to preview, or verified live. Replace the example with your own **baseline** instructions, a representative **request**, and separate **train** and **holdout** tasks. A task uses `ask` with either `want` for a normalized exact answer or `include` and optional `exclude` lists for substring checks. Use `exact: true` for case-sensitive matches. Optionally provide a `guidance` map of named alternatives. For a catalog, use `--domain NAME`. Use `--baseline '...'` to supply a current instruction directly.

Shade runs the same local model with and without each candidate. With `--learn`, it proposes a rule from training results and can revise an overbroad rule once. It chooses on training alone, then checks the winner against the baseline on held-out tasks. A tie, any lost pass, or a missing response cannot qualify. Keep new tasks aside for future claims. A repeated holdout is a regression test. Standalone packs with `--learn` also report the baseline on the holdout when no training candidate wins.

For captured edits, `shade practice --edits 'shipping limit'` groups up to eight commits by shared request words. It reserves the last two commits. When a simple transformation fits, the baseline is the original proposed lines. If the pattern does not fit, Shade stops. For a model comparison, including `--baseline`, specify `--model` explicitly. An adopted instruction from a standalone pack is shared across matching projects. Review its wording and avoid private content.

## Connect an agent

Run the installed `shade` from a persistent virtual environment. These commands inspect the current profile without changing it.

```sh
shade connect claude
shade connect codex
```

To opt in, run `shade connect claude --install` or `shade connect codex --install`. Each adds five account-wide command hooks in that profile. One of them runs before each edit or shell command and can refuse it. Existing hook entries are preserved. Inspect the commands, complete the host's own trust review and start a fresh session. A configuration count alone cannot prove delivery. For project-only setup, see the [Claude Code](../integrations/claude.json) and [Codex](../integrations/codex.json) examples. Use absolute executable and database paths. See the [Claude Code hook reference](https://code.claude.com/docs/en/hooks) and [Codex hook reference](https://learn.chatgpt.com/docs/hooks).

- Set `CLAUDE_CONFIG_DIR` or `CODEX_HOME` for a custom profile. Use a separate `SHADE_HOME` per identity. Installed hooks pin the current Python and database paths. Before moving either, run `shade connect claude --remove` or `shade connect codex --remove` from the same environment to remove that exact pair.
- Preview the filtered hint with `shade brief --live 'Choose a format for the weekly ledger export'`. Empty output means silence. This reads existing lessons without recording a task. Plain `shade brief` can show manually trusted text and standalone packs that the automatic path excludes.
- On submission Shade can settle a pending Git comparison. It selects at most one relevant hint. On Stop it matches session, project and request. It reads a header and a bounded tail of large logs, ignores incomplete evidence and can track one-line edits across up to eight files with `--track`.
- Two distinct recent tasks in different human sessions can establish a project default. Each must show a request to make a choice or do the work, the old value, a direct correction, a change and explicit confirmation. A terse “No, use NDJSON” can work for unambiguous single-value exchanges. Automated runs cannot earn lessons or human ratings.
- A default can answer “Which format should we use for shipments?” Asking about a previous choice or which format to avoid should stay quiet. Shade looks for a current decision on the learned subject and recognizes a limited set of modifiers and output instructions. Unfamiliar wording can cost a useful hint. A repeated subjective complaint can earn a reminder. Taste alone cannot force a retry.
- For corrected Node install commands, Shade checks a local single-package `package.json` and known lockfiles for conflicts. It can flag a proposed command that names the old installer. It never executes installation commands. Missing manifests, conflicting declarations and workspace ambiguity can suppress help.
- A verified conflict can trigger one revision. Examples include a missing keyword, a known old value in a named field, prohibited punctuation in original prose, a promised link with no destination and a passing claim contradicted by recorded tests. The agent can finish even if the recheck still fails.
- `shade outcomes` separates automated runs and shows retry results and follow-ups. Add `--history` for an observational comparison for personal reminders. Missing feedback stays unknown. For a current project hint, use `shade rate ID useful`, `shade rate ID unnecessary` to mute the same request, or `shade rate ID wrong` to withdraw the lesson until reapproved. Use the displayed 12-character ID. `shade off` pauses the live path. `shade on` resumes it.

For manual approval only, omit `--live` and use `--learn-chat` on Stop. The separate `--coach` option on Stop checks edits with stricter evidence requirements. Without either coaching option, the legacy evidence gate defaults off. `shade on` enables the legacy gate for those hooks with at least 30 labeled cases. The legacy gate can request two revisions.

## Use the Python API

In a local application that already calls a GPT model, wrap each original request once. Your application owns both calls, the conversation history and the spending policy.

```python
from shade.agent import Task

def answer(prompt, project, ask, revise):
    task = Task(prompt, project=project)
    draft = ask(task.input)
    reason = task.check(draft)
    return revise(task.input, draft, reason) if reason else draft
```

`ask` and `revise` are your callbacks. They accept strings and return text. With no hint, `task.input` is the original prompt. Inspect `task.hint` before sending, especially for private work. `task.check` can return one reason about a supported text conflict. It rechecks the active lesson. It cannot inspect remote tool activity or learn from model output. The adapter supplies no model, transport or automatic integration with ordinary cloud ChatGPT.

## Optional history and evaluation

- `shade init` scans local Claude Code and Codex histories for edits and preference candidates, applies weak labels and summarizes recurring signals. It can import multiple projects. Use a separate `SHADE_HOME` for each identity.
- `shade review 'Fix checkout' --final 'Tests passed' --command 'npm test'` reads the tracked diff and finds related project feedback. It never executes the supplied command. Add `--predict` to request a local prediction.
- `shade score` defaults to `--model memory` and makes zero model calls. It compares similarity to previously accepted and rejected work, weighting each group equally. It uses only strong labels with known feedback times before the earliest test session, excludes the current session, and abstains on ties or missing groups. Check missed approvals, missed rejections and common tags on missed rejections. Tags are read only after scoring. Use `shade review 'Fix checkout' --memory` for the closest examples in this project. Feedback changes the next comparison. Treat this as experimental and advisory.
- `shade score --model qwen3.5:9b --cached-only` replays a saved comparison without starting a model. Any missing answer stops the replay. Use this option with any score model when resources are limited.
- `shade score --model local` measures how well the local model predicts strong historical verdicts. It compares no context, relevant older notes, and retrieved examples on identical whole sessions. It hides the current reaction, treats unsure as wrong, and reports balanced accuracy only with at least 30 tasks and 15 approvals. Missing answers stop the run. Rerun to reuse completed judgments. This is a prediction benchmark. Only paired performance on new work can demonstrate improvement.
- `shade score --model qwen3.5:9b` uses one local judgment per task with up to two earlier strong examples from each class. This is a separate prediction experiment. The larger model and different context make its scores unsuitable for attributing a gain to Shade alone.
- Explicit cloud options `label --haiku`, `habits --haiku` and `score --model sonnet` send redacted excerpts through your signed-in Claude CLI and consume plan usage. A full comparison can require three judgments per task. Avoid these options for sensitive data.

## Local state

Live outcome records contain hashed session and task identifiers, project path, lesson ID, time, agent and result categories. They omit prompt and reply text. Git capture stores a redacted task excerpt and the proposed lines. The optional [learning profile](LOOK.md) keeps examples, replay excerpts and counts. The local importer (`shade learn --agent all`) stores selected feedback excerpts, task keywords, project paths, source hashes, dates, observed changes to a few numeric settings or word counts, agent names and approval state. It does not save full transcripts. `shade scan` and `shade init` can also save requests, code, commands and responses from edited tasks. The database and reports live under `~/.shade` unless you choose `SHADE_HOME` or `--db`. They can contain private code and feedback. Pattern-based redaction is incomplete. Do not publish this directory. Hook suggestions become part of your agent's context and can include a project value, procedure, filename, expected code or measured change. Review the [pilot data policy](PILOT.md) before enrolling work. Local practice sends excerpts to loopback Ollama. Practice caches use prompt text and the model tag, so replace the cache when changing the model behind a tag.

`shade forget PATH` removes matching cases, chat preferences, pending changes, pilot rows, outcomes and project rules, invalidates derived caches and excludes that tree from subsequent scans. Original transcripts and exported reports remain. `shade include PATH` removes an exclusion.

Run the regression suite with `python -m unittest discover -s tests`. No hosted credentials or running model are required.
