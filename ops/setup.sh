#!/bin/bash
# Run in a new ~/facutality checkout on the deployment host, as the login user.
set -eu
umask 077
cd "$(dirname "$0")/.."
test "$PWD" = "$HOME/facutality" || { echo 'Adjust unit paths before changing the deployment directory.'; exit 1; }
command -v bwrap >/dev/null
command -v prlimit >/dev/null
if [ -z "${FAC_CLI_DIR:-}" ]; then bash ops/install-executors.sh; fi
commit=f54a6113006f7578bd8e66910e4c45d8c3cfa109
dir=skills/ai-gengtongxue
if [ ! -e "$dir" ]; then
  git clone --quiet https://github.com/DEAlden/ai-gengtongxue.git "$dir"
  git -C "$dir" checkout -q --detach "$commit"
fi
test "$(git -C "$dir" rev-parse HEAD)" = "$commit"
test -z "$(git -C "$dir" status --porcelain --untracked-files=no)"
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m app.db
mkdir -p "$HOME/.config/systemd/user"
install -m 600 ops/*.service "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now facutality-runner facutality-web

