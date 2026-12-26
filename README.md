<p align="center">
  <a href="https://tryshade.vercel.app"><img src="assets/banner.jpg" alt="Shade. Correct your agent once." width="100%"></a>
</p>

<p align="center">
  <b>You tell your coding agent "use blue buttons, not purple". Next week, in a new chat, it writes purple again.</b><br>
  Shade keeps the correction as a rule and stops the same mistake before the file is saved.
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
  <img src="assets/demo.svg" alt="Monday: you type, use blue buttons, not purple. Shade asks to keep it as a rule. Thursday, in a new chat, the agent writes a purple color code. Shade stops it and the agent writes blue." width="100%">
</picture>

The pink lines are the real words of Shade. See it run on your computer, with nothing to install and no account:

```sh
git clone https://github.com/Advaita-G/shade && python3 shade/examples/demo.py
```

## Install

For Claude Code, Codex or both, on macOS or Linux with Git and Python 3.9 or newer:

```sh
curl -fsSL https://tryshade.vercel.app/install.sh | sh
```

Or send this to your agent:

```
Set up Shade for me. Follow https://tryshade.vercel.app/install.md
```

Then restart your agent and allow the Shade hooks if it asks. You can [read the installer](scripts/install.sh) first. It does not use sudo.

**Already have Shade?** From version 0.11, Shade updates itself and tells you in the chat what changed. On 0.10, type `update shade` one last time. On 0.9 or older, run the install line once more. Your rules stay.

## How it works

**1. You correct your agent, in your own words.** "WHY IS THE BUTTON PURPLE" is enough. Shade notes it and asks nothing. When the same kind of mistake comes back in another chat, your agent writes one general rule from both. That rule can only remind. Type `no` right after it to undo it, or `keep rule` at any time to make a note a full rule.

**2. Both agents know it from then on.** Shade gives your rules to Claude Code and Codex at the start of a chat, and again when a long chat is shortened.

**3. The same mistake is stopped.** Before an edit or a command runs, Shade checks it against the rules you said yes to. A rule never blocks anything before that yes. It knows that `#7c3aed` is purple. If the edit breaks a rule, Shade refuses it and tells the agent why.

Some rules have no exact check, such as "keep it friendly". For those, Shade reminds your agent. You can also turn on a **second look**, where your own Claude Code or Codex reads the finished work before you do:

```sh
shade look on          # checks finished web pages
shade look on --text   # also checks replies and code
```

## Does it work?

We tested on real chats and pages from one person, and we show the bad numbers too.

| Question | Result |
| --- | --- |
| Does it notice a correction? | 56 of 60. It also marked 5 of 60 messages that were not corrections. Measured on 0.5, with an older question. |
| Does the second look catch bad pages? | 10 of 11. It also sent back 2 of 23 good pages. |
| Does the second look catch problems in replies and code? | 35 of 98. It also gave 12 of 54 good replies an extra round. |
| How slow is a rule check? | About 50 ms for each edit, on a 2026 MacBook. |
| What do reminders cost? | About 1,500 tokens for 20 messages with 29 rules. |

Is `CLAUDE.md` enough for you? It may be. In our small test, rules in `CLAUDE.md` worked as well as rules in Shade. The difference is that Shade writes the rule for you, shares it between both agents, and can refuse the edit. [How we measured everything](docs/REFERENCE.md)

## Your code stays yours

- Your rules are in one file on your computer, in `~/.shade`. No server of ours gets your code, chats or rules.
- Your rules go to the agent you already use, as part of the chat.
- `shade learn` and `shade look` send parts of your work to **your own** Claude Code or Codex account. Both are off until you turn them on.
- Once a day Shade looks for a new version and installs it. The file must match on both our website and GitHub. It sends nothing about you. `shade update ask` makes it ask first, and `shade update off` stops it.

## Commands you will use

| Type this | To do this |
| --- | --- |
| `keep rule` or `skip rule` | Turn the last note or rule on or off |
| `keep rule everywhere` | Use the rule in all your projects |
| `shade rules` | See your rules and how often each one stopped a mistake |
| `shade learn` | Find what you corrected again and again in old chats |
| `shade report` | See if you correct your agent less each week |
| `shade doctor` | Check that Shade works |
| `shade update` | Get the newest version now |
| `shade update news` | See what changed |

[Everything else Shade can do](docs/REFERENCE.md), including Obsidian notes, examples of work you like, and the Python API.

## Help make it better

Shade is young, and it still misses things. If it missed something it should have caught, [tell us](https://github.com/Advaita-G/shade/issues/new/choose). To change the code, start with [CONTRIBUTING.md](CONTRIBUTING.md).

Shade has an [MIT license](LICENSE). It is not made by Anthropic or OpenAI. The demo uses the [Geist](https://github.com/vercel/geist-font) typeface, which has the SIL Open Font License.
