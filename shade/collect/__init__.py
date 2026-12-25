"""Bound transcript reads on the agent's synchronous path."""

from types import SimpleNamespace


def live_turn(**fields):
    # Hooks need the fields, but never serialize a case or rebuild its diff.
    return SimpleNamespace(
        **fields, edits=[], commands=[], final="", next_user="", runs={}, feedback_ts=""
    )


TAIL = 2097152


def lines(path, recent=False):
    """The whole file, or only its end: the last TAIL bytes, or as many as a number says."""
    size = TAIL if recent is True else recent
    try:
        if recent and (path.is_symlink() or not path.is_file()):
            return
        with open(path, "rb") as raw:
            if recent and raw.seek(0, 2) > size:
                raw.seek(0)
                header = raw.readline(1048576)
                if header.endswith(b"\n") and b'"session_meta"' in header:
                    yield header.decode("utf-8", "replace")
                raw.seek(-size, 2)
                raw.readline()  # discard any partial record
            else:
                raw.seek(0)
            for line in raw:
                yield line.decode("utf-8", "replace")
    except FileNotFoundError:
        return
