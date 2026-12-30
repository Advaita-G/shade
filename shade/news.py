"""What changed in each version, in plain words. Shade shows these lines after it updates itself."""

PAGE = "https://github.com/Advaita-G/shade/releases"
# Newest first. At most four short lines each, and only what a person can notice.
NEWS = (
    ("0.16.3", (
        "Plain rules now stop more: \"use uv, never pip\" works without code marks.",
        "A rule about a secret file, such as .env, now stops the edit.",
        "Rules about deploys, deleted files and dropped tables now stop the command.",
        "A narrow rule no longer blocks every use of the word.",
    )),
    ("0.16.2", (
        "The second look also reads the corrected version of an answer.",
    )),
    ("0.16.1", (
        "A rule about emails no longer stops code files.",
    )),
    ("0.16.0", (
        "Shade now works with more agents: Cursor, Gemini CLI, OpenCode, Copilot CLI, Windsurf and others.",
        "It finds the agents on your computer and connects them with one click. You can also type a name.",
        "Shade asks once before it reads your chats. Then you say yes or no to what it learned.",
    )),
    ("0.15.0", (
        "The Shade app is new. It has five places: Home, Rules, Playbooks, Page checks and Settings.",
        "Home shows one correction at a time. Keep it as a rule, or not, with one click.",
        "Connect Claude Code and Codex, pause Shade and turn page checks on or off, all in the app.",
    )),
    ("0.14.0", (
        "On a Mac, Shade is now a real app with its own window. It no longer opens in your browser.",
    )),
    ("0.13.2", (
        "Side by side now says what you see: examples of what your rules changed.",
        "To open Shade from a terminal, type: shade",
    )),
    ("0.13.1", (
        "A long list of playbooks in the app no longer cuts a name in half.",
    )),
    ("0.13.0", (
        "New: Shade is now an app you can see. Type \"open shade\" in a chat, or click the Shade icon.",
        "Read your chats, change your rules and turn playbooks on or off, all with clicks.",
        "Side by side: one small job done without your rules and with them.",
        "Rules you edit stay when Shade reads your chats again.",
    )),
    ("0.12.1", (
        "When a mistake comes back, Shade shows your earlier words, not a code.",
    )),
    ("0.12.0", (
        "New: Shade can study your past chats and write a playbook for each kind of work you do often.",
        "Claude Code and Codex get the right playbook when a job fits, so you repeat yourself less.",
        "Nothing is read until you say yes. To start: shade study",
        "Read, change or test them: shade playbooks",
    )),
    ("0.11.0", (
        "Shade no longer asks about each correction. It notes the first one and keeps quiet.",
        "The same kind of mistake in another chat becomes one general rule. Type \"no\" to undo it.",
        "A rule made this way only reminds. Shade asks you once before it may block an edit.",
        "Shade now updates itself and shows what changed. To be asked first: shade update ask",
    )),
    ("0.10.0", (
        "Shade tells you when a new version is ready.",
        "When a page has no phone setting, Shade names that as the cause.",
    )),
)


def number(version):
    return tuple(map(int, version.split(".")))


def since(old=None):
    """The lines a person has not seen. Without an old version, only the newest."""
    new = [lines for version, lines in NEWS if old and number(version) > number(old)] or [NEWS[0][1]]
    rows = [line for lines in new for line in lines]
    return rows[:6]


def text(old=None):
    return "What is new:\n" + "\n".join("- " + row for row in since(old)) + f"\nAll changes: {PAGE}"
