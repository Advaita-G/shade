"""Transfer a corrected install command only in a compatible single-package project."""

import json
import re
from pathlib import Path

from shade import db
from shade.records import unique_keys

TOPIC = "install dependencies (package manager)"
LOCKS = {
    "npm": ("package-lock.json", "npm-shrinkwrap.json"),
    "pnpm": ("pnpm-lock.yaml",),
    "yarn": ("yarn.lock",),
    "bun": ("bun.lock", "bun.lockb"),
}


def installer(text):
    """Recognize one proposed command, without interpreting shell syntax."""
    line = text.strip()
    block = re.fullmatch(r"\x60{3}(?:sh|bash|zsh|shell)?\n([^\n]+)\n\x60{3}|\x60([^\x60\n]+)\x60", line)
    if block:
        line = block[1] or block[2]
    match = re.fullmatch(
        r"([a-z]+) (?:install|add|i|ci)(?: (?:-D|--save-dev|--frozen-lockfile|(?:@[\w.-]+/)?[\w][\w.@-]*))*",
        line,
    )
    if match and match[1] in LOCKS:
        return match[1]


def requested(text):
    if re.search(
        r"\b(?:npm|pnpm|yarn|bun|pip\w*|uv|poetry|conda|cargo|brew|python|system|global\w*|"
        r"explain|describe|compare|migrate|article|email|docs?|tutorial|example|verbatim|why|via|using|with)\b",
        text,
        re.I,
    ):
        return False
    return bool(
        re.search(
            r"\b(?:(?:install|sync|restore) (?:the |our |all |project |workspace |node |local )*dependencies|"
            r"(?:install|add) (?:@[\w.-]+/)?[\w.@-]+ as (?:a )?(?:dev )?dependency|"
            r"(?:which|what) package manager)\b",
            text,
            re.I,
        )
    )


def compatible(con, repo, manager):
    path = Path(repo) / "package.json"
    workspace = path.with_name("pnpm-workspace.yaml")
    try:
        if (
            manager not in LOCKS
            or workspace.is_symlink()
            or workspace.exists()
            or path.is_symlink()
            or not path.is_file()
            or path.stat().st_size > 131072
            or db.excluded(con, path)
        ):
            return False
        package = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
        if not isinstance(package, dict) or "workspaces" in package:
            return False
        pinned = package.get("packageManager", manager).split("@", 1)[0]
        engine = package.get("devEngines", {}).get("packageManager", {}).get("name", manager)
        if pinned != manager or engine != manager:
            return False
        for tool, files in LOCKS.items():
            for name in files:
                lock = path.with_name(name)
                if lock.is_symlink() or (lock.exists() and (tool != manager or db.excluded(con, lock))):
                    return False
        return True
    except (OSError, ValueError, AttributeError, RecursionError):
        return False
