"""What changed in each version, in plain words. Shade shows these lines after it updates itself."""

PAGE = "https://github.com/Advaita-G/shade/releases"
# Newest first. At most four short lines each, and only what a person can notice.
NEWS = (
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
