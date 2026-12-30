#!/bin/sh
# The downloaded Shade app runs this. It prints the page's address. The first time, it also installs Shade from the
# files inside the app. It touches no agent: the person connects those with clicks.
here=$(cd "$(dirname "$0")" && pwd)
export PATH="$HOME/.local/bin:$HOME/.claude/local:$HOME/.npm-global/bin:$HOME/.bun/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export SHADE_NO_OPEN=1
cd /
show() { [ -x "$1" ] && "$1" app --link 2>/dev/null; }

show "$HOME/.local/bin/shade" && exit
show "$HOME/.shade-app/bin/shade" && exit

# Without Apple's tools, /usr/bin/git and /usr/bin/python3 only show a question from Apple.
if ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
  for tool in git python3; do
    [ "$(command -v "$tool")" = "/usr/bin/$tool" ] || [ -z "$(command -v "$tool")" ] || continue
    echo "NEEDS TOOLS"
    exit 1
  done
fi
SHADE_WHEEL=$(ls "$here"/shade_review-*.whl) /bin/sh "$here/install.sh" >&2 || exit 1
show "$HOME/.shade-app/bin/shade" && exit
echo "Shade did not start. Restart your Mac, then open Shade again."
exit 1
