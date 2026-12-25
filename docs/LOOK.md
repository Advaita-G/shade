# The second look

## Design decision

The first text reader got the last reply, two older messages and a list of
rules. On new work it was barely better than luck. We looked for the cause
in the cases it got wrong, and found two:

* **It was half blind.** The reason for a complaint was usually an earlier
  message, a failed step or a picture, and the reader got none of them.
* **The measure was wrong.** A turn without a correction was counted as good
  work. About a third of those turns were followed by "please finish" or
  "open it", which means that the work was not done.

So the reader now gets what a careful colleague would look at: the whole
chat, each step with its result, the pictures, the changes, and what the same
person complained about in earlier work. It must name the missing part, quote
where the person asked for it and quote the work that shows the problem.
Shade checks both quotes and drops a point that has none.

What did not help: scoring every rule, a second model with a veto, asking
twice, and more careful wording of the same half-blind question.

## What we measured on 2026-12-24

All numbers come from one person's real work, read by Codex with a fresh call each time.
The cut-offs were chosen on practice cases. The new cases were read once.

| Pages, sent back at 6 of 10 or less | Practice | New work |
|---|---|---|
| Rejected screens sent back | 61 of 72 | 10 of 11 |
| Good screens from known products sent back | 3 of 28 | 2 of 23 |

| Replies and code, sent back at 90 of 100 or more | Practice | New work |
|---|---|---|
| Turns the person was unhappy with | 114 | 98 |
| Sent back | 74 | 47 |
| Named the problem the person then typed | 46, and 12 in part | 29, and 6 in part |
| Turns the person accepted | 39 | 54 |
| Sent back | 15 | 20 |
| Of those, the point would have saved the person a message | 7 | 8 |

* So on new work it names about one in three real problems before the person
  does, and gives about one in five good turns an extra round that they did not need.
* "Unhappy" is 78 corrections and 20 pushes such as "please finish".
* As a test for luck, we compared each finding on an unhappy turn with
  another turn's complaint. 3 of 47 matched and 6 matched in part.
* A second model call decided what matches. A person did not check each one.
* The chance number hardly separates good turns from bad ones: 0.54 on new
  work, where 0.5 is luck. The value is in the findings, not in the number.
* The old reader, on other new work and with a looser count, caught 7 of 64.
* Many corrections are about taste, sound, motion or a new wish. No reader can
  know those from the chat.
## Turn on review

```sh
shade look on
shade look on --with codex
shade look on --with claude
shade look on --text
shade look
shade doctor
shade look off
```

Use one of the first three commands. Automatic selection tries Claude Code
first and then Codex on PATH. Either reader can review either agent's work.
Choose a reader explicitly if both are installed. The choice is saved.
Use `shade look all --with codex` to include scripted chats. Normal review
is for human chats. Learning from old chats is a separate choice.

The stop hook runs exact checks first. When they have no finding, Shade
looks at a changed page. With `--text` it also reads the finished turn. It
skips plan mode and a short thank-you with no work. It allows 60 looks per
local day across chats. The reader gets up to ten active rules that need judgment. When there are too many rules, shared words with
the task and reply, repetition and recency determine which fit.

### What the reader sees

* The request and the final reply, clipped at about 5,000 and 9,000 characters.
* Up to 16 earlier requests in the same chat, with the end of each reply.
* The steps of this turn in order: what the agent said, what it ran or opened,
  and a short part of each result. A long job keeps its first 15 and last 55.
* The last picture the person sent and the last two pictures the agent saw in
  this turn. **Pictures are not redacted.**
* About 16,000 characters of changes. The reader cannot open the project.
* Up to nine earlier complaints about similar work from other chats, in the
  person's words. They come from `shade learn`, and later from corrections in
  live chats once you have started learning.

Steps that name a private file or an excluded folder are left out with their
results. Shade removes recognized secrets from the rest.

The reader predicts what the person will type next and gives a chance from 0
to 100 that it is a complaint. Below 90 Shade stays quiet. It passes on
at most three problems, and only those the agent can fix now, without the person.
A real quote can still be misinterpreted. The agent gets one chance to fix the
work or explain why a point is wrong. A retry cannot trigger another send-back
for that turn.

### Pages

When a visual rule applies and the agent edited a web file, Shade looks
for a loopback URL in the reply or an edited HTML file inside the project.
It uses a fresh hidden Chrome or Chromium profile, measures overflow and
checks load and runtime errors. If those checks pass, a separate reader
call can see the desktop and phone screenshots and, on longer pages, one
lower desktop view. It gives the page one overall score. A score of 1 to 6
out of 10 needs a visible reason to send work back. The score is a general
design judgment. It is not trained on the person's taste.

Shade does not click controls, start a server or reconstruct video or audio.
It cannot inspect a different interaction state, compare with a missing
reference, or know what someone will like. Chrome can load a page's external
resources. **Screenshots are not redacted.** Keep review off for private
pages. A missing browser skips the page check.

### Accounts and failures

Both readers use the person's signed-in CLI. Prompts go on stdin from a
temporary directory with `SHADE_INNER=1` so Shade hooks ignore those calls.
Codex uses ephemeral read-only execution, no approvals, ignores user
configuration and rules, and disables shell, search, hooks and other tools.
Image files are temporary. The options were checked against the help and
features list for Codex 0.180.0. Claude Code uses print mode with no tools
or session persistence. These calls use account quota. Provider retention
and billing policies still apply. Shade runs no hosted service.

The text reader has 75 seconds and usually needs 10 to 30. The page check runs
at the same time, with 40 seconds for the browser and 45 for the score. A
timeout, invalid response, missing login or usage failure cannot itself
send work back. A separate successful check can still find an issue.
Check `shade doctor` for reader failures. The hook lets work finish if
Shade encounters an error, including contention on the local database.

## Learn from earlier work

The shell installer offers learning once. The offer reads no conversations.
Run `shade learn` and type `yes`, or give consent directly with the first
command below. `shade lookback` is an alias.

```sh
shade learn --with codex --yes
shade learn
shade learn --keep 1 3 5
shade learn --stop
shade learn --yes
shade learn --forget
```

* Shade looks locally in Claude Code project logs and Codex session logs.
  Use `--days 30` to limit the period. With no initial limit it looks across
  available history. Existing project exclusions apply. `shade forget PATH`
  excludes a folder, deletes existing matching Shade data, stops learning
  and drops profile groups that share evidence with the folder. The reader
  defaults to the previous learning choice or the
  configured second look, then automatic selection.
* Local code searches for pushback, repeated requests, undone edits and
  explicit approvals. It sends short candidate exchanges in batches of
  up to 36 and asks the reader to group corrections from at least two
  chats. Silence and a new request do not establish approval. The filters
  recognize mainly English. Brief, indirect or unusual corrections can be
  missed before the reader sees them.
* A background run takes up to 10 minutes and saves results as it goes. Run
  `shade learn` to see them. Each reader call may take 60 seconds. One failed
  answer is asked again. A second failure pauses the run, and the next
  `--yes` goes on from there. A run sends at most 480,000 bytes of prompt
  text, about 120,000 tokens of English. CLI instructions, provider overhead
  and generated output are extra.
  This is a limit on Shade's input, not a cap on the provider's bill.
* Stop prevents further calls. An in-flight call may finish. Another
  `--yes` grants a fresh budget and resumes from saved progress. Unchanged
  logs are skipped. Updated logs are streamed again locally and previously
  processed moments are deduplicated. Failed batches can be retried.
  Use `--with` to change the account or `--days` to change the window.
* Shade lists up to ten repeated corrections, most frequent first. Nothing
  in the list turns on until you select it. A rule from a single project
  stays there. Rules across projects or from the home folder apply
  everywhere. Review the wording before keeping one. Kept rules can also
  appear in linked notes. Profile examples stay separate.

The older `shade learn --agent claude`, `--agent codex` and `--agent all`
commands still import preferences locally without a reader. A plain
`shade learn` repeats that local import until you start a profile with
`--yes`. The local importer is independent of profile learning.

### What Shade remembers

The local profile keeps each rule, its frequency, projects, chat identifiers
as hashes and up to three example pairs. A broken example includes the earlier
reply and a short addition when available. A paired accepted example needs an
explicit approval after the revision. It also keeps up to 1,000 complaints of
at most 300 characters each, with the rule each one led to. The text reader
gets the few that fit the work at hand.

For selected profile rules, Shade temporarily remembers the last reviewed
reply in up to 20 chats. A matching correction after a miss can supply a
broken example. A direct dispute of one finding, or an agent's explicit
dispute without further edits followed by a human turn without pushback,
can supply a fine example. Ambiguous matches are skipped. After two such
false stops Shade switches the rule to reminders and gives one notice.
The reaction filter can misunderstand agreement or disagreement.

### Privacy and deletion

The profile, pending excerpts, project paths, progress and feedback are
in Shade's local database under `~/.shade` by default. The database is
created with owner-only access and background learning refuses a database
with group or other permissions. Excluded projects and sensitive paths
are skipped. Shade removes recognized text secrets before clipping.
Unrecognized credentials, pasted private content and other sensitive facts
can survive. Use a separate private database per identity.

`shade learn --forget` stops learning and deletes the profile, examples,
pending work and progress. Separately kept rules, original chat files and
the local preference importer have their own lifetimes. Use `shade rules`
and `shade rules drop ID` for kept rules. Deleting local data cannot recall
a request already sent to an account.
