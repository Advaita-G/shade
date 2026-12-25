#!/bin/sh
# Installs Shade for the person who runs it. No sudo. It touches four places:
#   ~/.shade-app           the program, in its own Python environment
#   ~/.local/bin/shade     a link to it
#   ~/.claude/settings.json and ~/.codex/hooks.json   three Shade hooks each
# Run it again to update. Remove it with the steps in install.md.
set -eu

BASE="${SHADE_BASE:-https://tryshade.vercel.app}"
WHEEL="@WHEEL@"
SHA256="@SHA256@"
APP="$HOME/.shade-app"
BIN="$HOME/.local/bin"

say() { printf '%s\n' "$*"; }
stop() {
  say "Shade was not installed. $*" >&2
  exit 1
}

find_python() {
  for name in python3 python3.14 python3.13 python3.12 python3.11 python3.10 python3.9; do
    if command -v "$name" >/dev/null 2>&1 &&
      "$name" -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1; then
      command -v "$name"
      return
    fi
  done
}

connect() {
  if [ -d "$2" ] || command -v "$1" >/dev/null 2>&1; then
    if out=$("$APP/bin/shade" connect "$1" --install 2>&1); then
      say "Connected to $3."
      CONNECTED="$CONNECTED $1"
    else
      say "Could not connect to $3. $out"
    fi
  fi
}

main() {
  case "$(uname -s)" in
    Darwin | Linux) ;;
    *) stop "It needs macOS or Linux." ;;
  esac
  command -v git >/dev/null 2>&1 || stop "Install Git first."

  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  curl -fsSL "$BASE/$WHEEL" -o "$tmp/$WHEEL" || stop "The download failed. Try again."

  old=""
  [ -x "$APP/bin/python" ] && old=$("$APP/bin/python" -I -c 'import importlib.metadata as m; print(m.version("shade-review"))' 2>/dev/null || true)

  if [ ! -x "$APP/bin/python" ]; then
    python=$(find_python)
    if [ -n "$python" ]; then
      "$python" -m venv "$APP" || stop "Python could not make $APP."
    elif command -v uv >/dev/null 2>&1; then
      uv venv -q --seed --python 3.12 "$APP" || stop "uv could not make $APP."
    else
      stop "Install Python 3.9 or newer first. On Ubuntu or Debian, also install python3-venv."
    fi
  fi

  "$APP/bin/python" -I -c 'import hashlib, sys
sys.exit(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest() != sys.argv[2])' \
    "$tmp/$WHEEL" "$SHA256" || stop "The download does not match its checksum."
  "$APP/bin/python" -m pip install -q --disable-pip-version-check --no-deps --force-reinstall \
    "$tmp/$WHEEL" || stop "pip could not install it."

  mkdir -p "$BIN"
  if [ -L "$BIN/shade" ] || [ ! -e "$BIN/shade" ]; then
    ln -sf "$APP/bin/shade" "$BIN/shade"
  else
    say "$BIN/shade is another program, so I left it. Use $APP/bin/shade."
  fi

  if [ -n "$old" ]; then
    say "Updated Shade from $old to @VERSION@. Your rules are still here."
  else
    say "Installed Shade @VERSION@."
  fi
  CONNECTED=""
  connect claude "$HOME/.claude" "Claude Code"
  connect codex "$HOME/.codex" "Codex"
  if [ -z "$CONNECTED" ]; then
    say "No agent is connected yet. Run: $APP/bin/shade connect claude --install (or codex)"
    exit 1
  fi
  case ":$PATH:" in
    *":$BIN:"*) ;;
    *) say "To type shade in a terminal, add $BIN to your PATH, or use $APP/bin/shade." ;;
  esac
  say ""
  say "Now restart your agent. If it asks about the Shade hooks, allow them."
  say "Then correct it as you always do, such as: use blue buttons, not purple"
  "$APP/bin/shade" learn --offer
}

main "$@"
