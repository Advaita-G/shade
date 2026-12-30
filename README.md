<p align="center">
  <a href="https://tryshade.vercel.app"><img src="assets/banner.jpg" alt="Shade. Correct your agent once." width="100%"></a>
</p>

<p align="center">
  <b>Your coding agent forgets you every day. Shade gives it what you already said.</b><br>
  It studies your past Claude Code and Codex chats and writes a playbook for each kind of work you do. When you correct your agent, it remembers that too.
</p>

<p align="center">
  <a href="#install">Install</a> &nbsp;·&nbsp;
  <a href="#how-it-works">How it works</a> &nbsp;·&nbsp;
  <a href="#does-it-work">Does it work?</a> &nbsp;·&nbsp;
  <a href="docs/START.md">Guide</a> &nbsp;·&nbsp;
  <a href="https://tryshade.vercel.app">Website</a>
</p>

<picture>
  <source media="(max-width: 640px)" srcset="assets/demo-phone.svg">
  <img src="assets/demo.svg" alt="Monday: you type, use blue buttons, not purple. Shade notes it and you keep it as a rule. Thursday, in a new chat, the agent writes a purple color code. Shade stops it and the agent writes blue." width="100%">
</picture>

The pink lines are the real words of Shade. See it run on your computer, with nothing to install and no account:

```sh
git clone https://github.com/Advaita-G/shade && python3 shade/examples/demo.py
```

## Install

For Claude Code, Codex and other agents, on macOS or Linux with Git and Python 3.9 or newer:

```sh
curl -fsSL https://tryshade.vercel.app/install.sh | sh
```

Or send this to your agent:

```
Set up Shade for me. Follow https://tryshade.vercel.app/install.md
```

On a Mac you can also [download the app](https://tryshade.vercel.app/Shade.dmg). Drag Shade into Applications and open it. Shade has no paid Apple account yet, so your Mac says it cannot check it: click Done, open System Settings, Privacy & Security, and click Open Anyway. The line above has no such step.

Then restart your agent and allow the Shade hooks if it asks. The Shade app asks three short questions, and then you see everything Shade knows. You can [read the installer](scripts/install.sh) first. It does not use sudo.

**Already have Shade?** From version 0.11, Shade updates itself and tells you in the chat what changed. On 0.10, type `update shade` one last time. On 0.9 or older, run the install line once more. Your rules stay.

## How it works

**1. It studies your past chats, once.** Click **Allow** in the app, or run `shade study`. Your own Claude Code or Codex reads your old messages in the background. Shade writes one playbook for each kind of work you do often, such as cold emails, dashboards or database migrations. Each point links to the messages where you said it.

**2. The right playbook arrives by itself.** Ask for a cold email, and Shade gives Claude Code or Codex your cold email playbook before it starts. The match runs on your computer and uses no AI. The playbooks are also normal skills, so you can open one by name. You can read, change, test or delete each one in the app.

**3. It keeps learning from corrections.** "WHY IS THE BUTTON PURPLE" is enough. Shade notes it and asks nothing. When the same kind of mistake comes back in another chat, your agent writes one general rule from both. That rule can only remind. Type `no` right after it to undo it, or `keep rule` at any time to make a note a full rule.

**4. Every agent you use knows the rule from then on.** Shade gives your rules to Claude Code and Codex at the start of a chat, and again when a long chat is shortened. For Cursor, Gemini CLI, OpenCode, Copilot CLI, Amp, Factory Droid, Pi, Goose, Qwen Code, Hermes, Windsurf, Kiro, Cline and Roo Code, it keeps the rules for every project in the agent's own settings. Any other agent gets one line to paste. Only Claude Code and Codex also let Shade read past chats, note corrections and stop a mistake.

**5. The same mistake is stopped.** Before an edit or a command runs, Shade checks it against the rules you said yes to. A rule never blocks anything before that yes. It knows that `#7c3aed` is purple. If the edit breaks a rule, Shade refuses it and tells the agent why.

Some rules have no exact check, such as "keep it friendly". For those, Shade reminds your agent. You can also turn on a **second look**, where your own Claude Code or Codex reads the finished work before you do:

```sh
shade look on          # checks finished web pages
shade look on --text   # also checks replies and code
```

## Does it work?

We tested on real chats and pages from one person, and we show the bad numbers too.

| Question | Result |
| --- | --- |
| Is work with a playbook better? | A blind AI judge preferred it in 6 of 7 jobs. The judge used separate notes about the person, not the playbook. |
| Do agents repeat fewer old mistakes? | Without a playbook the work broke 12 of 26 points the person had already made. With it, 1 of 26. |
| What does a study cost? | 11 calls and about 75,000 tokens of your messages, plus what your agent adds to each call. 2,462 messages took under 3 minutes. |
| Does it notice a correction? | 56 of 60. It also marked 5 of 60 messages that were not corrections. Measured on 0.5, with an older question. |
| Does the second look catch bad pages? | 10 of 11. It also sent back 2 of 23 good pages. |
| Does the second look catch problems in replies and code? | 35 of 98. It also gave 12 of 54 good replies an extra round. |
| How slow is a rule check? | About 50 ms for each edit, on a 2026 MacBook. |
| What do reminders cost? | About 1,500 tokens for 20 messages with 29 rules. |

These are small tests: 7 jobs, one person, and AI judges. Your result can differ, so test your own with `shade playbooks prove`.

Is `CLAUDE.md` enough for you? It may be. In our small test, rules in `CLAUDE.md` worked as well as rules in Shade. The difference is that Shade writes them for you from what you already said, gives each job only the playbook it needs, shares them between both agents, and can refuse a bad edit. [How we measured everything](docs/REFERENCE.md)

## Your code stays yours

- Your rules are in one file on your computer, in `~/.shade`. No server of ours gets your code, chats or rules.
- Your rules go to the agent you already use, as part of the chat.
- `shade study`, `shade learn` and `shade look` send parts of your work to **your own** Claude Code or Codex account. All are off until you say yes.
- Playbooks are plain files in your skills folders. A playbook advises. It never gives an agent permission to send, publish or delete.
- Once a day Shade looks for a new version and installs it. The file must match on both our website and GitHub. It sends nothing about you. `shade update ask` makes it ask first, and `shade update off` stops it.

## Commands you will use

| Type this | To do this |
| --- | --- |
| `open shade` (in a chat) or `shade app` | See Shade: your rules, playbooks, page checks and settings |
| `shade study` | Learn from your past chats and write the playbooks |
| `shade playbooks` | Read, change or turn off a playbook |
| `shade playbooks prove` | Test your playbooks on sample jobs. One that makes work worse is turned off |
| `keep rule` or `skip rule` | Turn the last note or rule on or off |
| `keep rule everywhere` | Use the rule in all your projects |
| `shade rules` | See your rules and how often each one stopped a mistake |
| `shade report` | See if you correct your agent less each week |
| `shade doctor` | Check that Shade works |
| `shade update` | Get the newest version now |
| `shade update news` | See what changed |

[Everything else Shade can do](docs/REFERENCE.md), including Obsidian notes, examples of work you like, and the Python API.

## Help make it better

Shade is young, and it still misses things. If it missed something it should have caught, [tell us](https://github.com/Advaita-G/shade/issues/new/choose). To change the code, start with [CONTRIBUTING.md](CONTRIBUTING.md).

Shade has an [MIT license](LICENSE). It is not made by Anthropic or OpenAI. The demo uses the [Geist](https://github.com/vercel/geist-font) typeface, which has the SIL Open Font License.
