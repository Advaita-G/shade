# Set up Shade

These steps are for a coding agent that sets up Shade for a person. A person can follow them too.

Shade turns a correction into a rule. After that it reminds Claude Code and Codex, and it can stop the same mistake before a file is saved. It runs on this computer. No server gets the person's code or rules.

It needs macOS or Linux, Git, and Python 3.9 or newer.

## 1. Install

```sh
curl -fsSL https://tryshade.vercel.app/install.sh | sh
```

You can read the script first at https://tryshade.vercel.app/install.sh. It does not use sudo. It puts the program in `~/.shade-app`, links it at `~/.local/bin/shade`, and adds its hooks to Claude Code, Codex, or both. It keeps every other setting. 

Does the person already have Shade? Run `~/.shade-app/bin/shade update`. For version 0.9 or older, run the install line above again. Both ways keep every rule. After that, Shade updates itself once a day and shows what changed. `shade update ask` makes it ask first.

## 2. Check it

```sh
~/.shade-app/bin/shade doctor
```

It says what works and how to fix the rest. "No chat has used it yet" is normal before the restart.

## 3. Offer to learn from past chats

Shade can find the corrections the person typed again and again in past chats. Ask them first, in these words:

> Shade can look through your past Claude Code and Codex chats for things you corrected more than once. It sends short pieces of them to your own Codex or Claude Code account and hides the secrets it recognizes. It uses up to about 120k tokens. Do you want that?

If they say yes, run this. It works in the background and takes up to ten minutes.

```sh
~/.shade-app/bin/shade learn --yes
```

Then run `~/.shade-app/bin/shade learn` to see the list. Show them the whole numbered list. Ask which ones they want. Turn on only the numbers they pick.

```sh
~/.shade-app/bin/shade learn --keep 1 3 5
```

If they say no, go on. Never choose a rule for the person.

## 4. Tell the person

- Restart Claude Code or Codex. If it asks about the Shade hooks, review and allow them. The agent cannot do this step.
- Then work as usual. When you correct the agent, in any words, its reply ends with one line that shows what Shade noted. You do not have to answer. Type `keep rule` to make it a rule now, or `skip rule` to drop it.
- `shade rules` shows every rule. `shade report` shows if you correct your agent less each week. `shade notes import CLAUDE.md` finds rules you already wrote.

The full guide is at https://tryshade.vercel.app/guide.md.

## Remove it

```sh
~/.shade-app/bin/shade connect claude --remove
~/.shade-app/bin/shade connect codex --remove
```

Then delete `~/.shade-app`, `~/.local/bin/shade` and `~/.shade`. The last folder holds the person's rules, so ask before you delete it.
