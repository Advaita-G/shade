# Set up Shade

These steps are for a coding agent that sets up Shade for a person. A person can follow them too.

Shade studies past chats and writes a playbook for each kind of work. It also turns a correction into a rule, reminds the agents the person uses, and can stop the same mistake before a file is saved. It runs on this computer. No server gets the person's code or rules.

It needs macOS or Linux, Git, and Python 3.9 or newer.

## 1. Install

```sh
curl -fsSL https://tryshade.vercel.app/install.sh | sh
```

You can read the script first at https://tryshade.vercel.app/install.sh. It does not use sudo. It puts the program in `~/.shade-app`, links it at `~/.local/bin/shade`, makes a Shade icon (`~/Applications/Shade.app` on a Mac), and adds its hooks to Claude Code, Codex, or both. It keeps every other setting. 

Does the person already have Shade? Run `~/.shade-app/bin/shade update`. For version 0.9 or older, run the install line above again. Both ways keep every rule. After that, Shade updates itself once a day and shows what changed. `shade update ask` makes it ask first.

## 2. Check it

```sh
~/.shade-app/bin/shade doctor
```

It says what works and how to fix the rest. "No chat has used it yet" is normal before the restart.

## 3. Offer to study past chats

Shade can write a playbook for each kind of work the person does often. Ask them first, in these words:

> Shade can study your past Claude Code and Codex chats and write a playbook for each kind of work you do often. Parts of your messages go to your own Claude Code or Codex account, in at most 13 calls. It hides the secrets it knows how to spot. You can read, change or delete every playbook. Do you want that?

If they name a project to keep out, run `~/.shade-app/bin/shade forget FOLDER` for it first. If they say yes, run this. It works in the background and takes a few minutes.

```sh
~/.shade-app/bin/shade study --yes
```

If they say no, go on. They can start it later in the app with one click.

## 4. Tell the person

- Type `open shade` in a chat, or click the Shade icon, to see the app. There they can keep or drop what Shade noted, change rules and playbooks, turn page checks on or off, and connect or pause Shade. The app runs on this computer only.
- Restart Claude Code or Codex. If it asks about the Shade hooks, review and allow them. The agent cannot do this step.
- Then work as usual. When you correct the agent, in any words, its reply ends with one line that shows what Shade noted. You do not have to answer. Type `keep rule` to make it a rule now, or `skip rule` to drop it.
- `shade rules` shows every rule. `shade report` shows if you correct your agent less each week. `shade notes import CLAUDE.md` finds rules you already wrote.

The full guide is at https://tryshade.vercel.app/guide.md.

## Remove it

```sh
~/.shade-app/bin/shade connect all --remove
```

Then delete `~/.shade-app`, `~/.local/bin/shade`, the icon (`~/Applications/Shade.app`, or `/Applications/Shade.app` for the downloaded app, or on Linux `~/.local/share/applications/shade.desktop` and `~/.local/share/icons/shade.png`) and `~/.shade`. The last folder holds the person's rules, so ask before you delete it.
