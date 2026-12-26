# Start with Shade

Your agent makes a mistake. You correct it. Shade notes it. If the same kind of mistake comes back, it becomes a reminder for Claude Code and Codex. After your yes, Shade also stops it before it is saved.

## Set up

You need Python 3.9 or newer, Git, and macOS or Linux.

```sh
curl -fsSL https://tryshade.vercel.app/install.sh | sh
```

Or tell Claude Code or Codex: `Set up Shade for me. Follow https://tryshade.vercel.app/install.md`

It connects Claude Code, Codex, or both. Restart the agent and allow the Shade hooks. They run in every project for that account.

## Update

Shade updates itself. It looks for a new version once a day, installs it after your agent finishes a reply, and then shows what changed in the chat. It keeps your rules and saves a copy of them first in `~/.shade/backups`.

Before it changes anything, the new file must match on both the Shade website and GitHub, and it must start on your computer. If not, your old version stays.

- `shade update ask`: Shade asks first. You type `update shade` in the chat to say yes.
- `shade update off`: Shade never looks.
- `shade update on`: back to normal.
- `shade update`: get the newest version now.
- `shade update news`: see what changed.

**Do you have version 0.10?** Type `update shade` in a chat one last time. **Version 0.9 or older?** Run the install line once more. Your rules stay, and from then on Shade updates itself.

The daily look reads one small file from the Shade website. It sends nothing about you or your work.

## Use it

1. See what you repeat. `shade learn` reads your past Claude Code and Codex chats in the background, after you say yes. It lists the corrections you typed again and again. Type `shade learn --keep 1 3` to turn on the ones you want.
2. Work as usual. When you correct your agent, in any words, its reply ends with one line, such as `Shade noted: "Use the brand color for buttons"`. You do not have to answer. A note that does not come back in 30 days is forgotten.
3. The same kind of mistake in another chat makes one general rule. It only reminds. Type `no` to undo it. If your agent breaks it, Shade asks once if it may block that next time.
   In a hurry? Type `keep rule` or `skip rule` right after a note. You can add your next task after it, such as `keep rule, now fix the footer`. An answer by itself does not use an agent turn. Type `keep rule everywhere` to use it in all your projects, or `keep rule: your own words` to change it first.
4. `shade rules` shows every rule, how often Shade stopped the mistake, and how often you had to say it again.
5. `shade rules add "money is always integer cents"` adds one yourself.
6. `shade report` shows if you correct your agent less each week. It keeps counts only, never your words.
7. `shade doctor` tells you if Shade is working. Nothing turns on until you say yes.

## What Shade can stop

When you keep a rule, Shade says if it can check it. It can check rules such as these.

- `use blue buttons, not purple` also finds `violet-600` and color codes such as `#7c3aed`.
- `no emojis`, `never use em dashes`, `never use the any type`, `use named exports, not default exports`.
- ``never run `terraform apply` ``, or another command you name in code marks.
- `never edit src/generated`, `don't touch old migrations`.
- `use pnpm, not npm`, `never force push`.
- `keep files under 300 lines`, `every new function needs a test`, `always run the tests before you finish`.

Shade refuses the edit and tells the agent your rule. If the agent repeats exactly the same edit, Shade lets it through and tells you. It refuses at most three times for each rule and message, so the agent cannot get stuck. If you ask for the thing yourself, Shade stays quiet.

Other rules, such as `do not make up facts on a page`, are reminders only.

Shade also checks one thing without a rule. If your agent says a page is ready at a `localhost` link and nothing answers there, Shade sends it back to start the server.

After a mistake is fixed, Shade keeps the wrong line and the right line. The agent sees both next time.

## Let Shade look at your pages

A rule such as `never show a page that looks generic` has no exact words to look for. It is a reminder until you turn on the second look:

```sh
shade look on
```

When your agent changes a page, Shade opens it in a hidden Chrome at desktop and phone size. If the page is broken, too wide for a phone, or your own Codex or Claude Code gives it 6 of 10 or less, your agent gets the reason and one chance to fix it.

- You need one rule about design, pages or phones. You also need Google Chrome or Chromium.
- To choose the reader, type `shade look on --with codex` or `shade look on --with claude`. One of the two is enough.
- It uses your plan, at most 60 looks a day. A page takes about 10 to 15 seconds, and a reply 10 to 30.
- The pictures are not hidden or cleaned. Turn it off for private pages with `shade look off`.
- In a test on real screens from one person, the cut-off was chosen on 100 screens and then tried once on 34 new ones. On the new ones it sent back 10 of 11 screens the person had rejected, and 2 of 23 good screens from known products. That is a small test with one person's taste.
- `shade look on --text` also checks replies and code. The reader gets the whole chat, the steps, the pictures and your earlier complaints. On new work from one person it named 35 of 98 real problems before the person did. It also gave 12 of 54 good turns an extra round that they did not need. It works best after `shade learn`

## Use it with Obsidian

You do not need Obsidian. If you use it, link your vault.

```sh
shade notes link ~/path/to/your/vault
```

Your rules are now a note in the `Shade` folder. Tick a box to turn a rule on. Add a line to add a rule. Delete a line to drop it. The note also shows each mistake Shade stopped and how it was fixed.

Do you already have a list of mistakes, or a `CLAUDE.md`? Shade can find the rules in it.

```sh
shade notes import ~/path/to/Mistakes.md
shade rules keep all
```

A rule can point to a longer note, such as `follow our API style [[API style]]`. Shade sends the first 600 characters of that note with the rule. Any folder works, so a team can also keep the note in Git.

## Privacy

- Shade has no server that gets your data, and no model of its own. Once a day it reads the newest version number from its website. Its file stays in `~/.shade` on your computer.
- The rules you keep are sent to Claude Code or Codex at the start of a chat, and again if a long chat is shortened. One message holds about 65 rules, and the rest follow in the next messages. In between, only a rule that fits your message is sent. Helper agents get the rules too, except the ones that only read. The last wrong line and its fix go with a rule. So does the start of a note you link with `[[ ]]`.
- `shade learn` sends short pieces of your past chats to your own Codex or Claude Code. It asks first. Shade hides the secrets it recognizes.
- Your agent marks a correction in its own reply. To stop that, run `shade rules hear off`.
- It skips text that looks like a secret, link, email or file path. That filter can miss things, so read a rule before you keep it.
- If you link a vault, the note holds your rules, file names and those two code lines. A synced vault copies them too.

## Limits

- Shade checks edits and shell commands that Claude Code and Codex make. A script that rewrites files can get past it.
- It can miss mistakes. A page score is a general opinion about design, not your taste.
- Your agent decides what counts as a correction, so it can miss one or ask when it should not. It stops asking after two questions without an answer.

## Stop

`shade off` pauses it. `shade notes off` unlinks the vault and leaves your notes there. `shade connect claude --remove` and `shade connect codex --remove` take the hooks out. Delete `~/.shade-app` to remove the program, and `~/.shade` to erase its data.

## Tell us

After a week, send three things: the rules you kept, any wrong stop, and one mistake you still had to correct.
