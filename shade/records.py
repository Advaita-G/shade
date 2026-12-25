"""Time and privacy checks shared by prompt lookup and transcript processing."""

import re
from datetime import datetime, timezone


def unique_keys(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Duplicate JSON key. No changes made.")
    return result


def instant(text):
    try:
        t = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()
    except (ValueError, TypeError, AttributeError, OSError, OverflowError):
        return None


def observed_before(row, cutoff, session=None):
    """A reply may arrive long after the task in an overlapping session."""
    if session is not None and row.get("session") == session:
        return False
    start, reaction = instant(row.get("ts")), instant(row.get("feedback_ts"))
    return None not in (start, reaction, cutoff) and start <= reaction < cutoff


SENSITIVE_PATH = re.compile(r"(^|/)(\.env|\.ssh|\.npmrc)|secret|credential|\.pem$|\.key$", re.IGNORECASE)


SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|npm_[A-Za-z0-9]{20,}"),
    re.compile(r"(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{10,}|whsec_[A-Za-z0-9]{10,}"),
    re.compile(r"AIza[A-Za-z0-9_\-]{30,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"),
    re.compile(r"(?i)(\b[a-z][a-z0-9+.\-]*://[^\s:/@]+:)[^\s@]+(?=@)"),
    re.compile(r"(?i)(\bpassword(?: is|:)[ \t]+)\S+"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
    re.compile(
        r"""(?im)(\b[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASS)[A-Z0-9_]*["']?[ \t]*[=:][ \t]*).+$"""
    ),
    re.compile(r"(?i)(\bBearer[ \t]+)\S+"),
]


def redact(text: str) -> str:
    if not text:
        return text
    for p in SECRET_PATTERNS:
        if p.groups:
            text = p.sub(lambda m: m.group(1) + "[REDACTED]", text)
        else:
            text = p.sub("[REDACTED]", text)
    return text
