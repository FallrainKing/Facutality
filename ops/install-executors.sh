#!/bin/bash
# Install the two pinned Linux CLI packages without running package scripts.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
[[ $(uname -sm) == "Linux x86_64" ]] || { echo "Supply native CLI binaries using FAC_CLI_DIR on other platforms" >&2; exit 1; }
dest=${FAC_CLI_DIR:-"$PWD/var/cli"}
mkdir -p "$dest"
tmp=$(mktemp -d "$dest/.install.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
fetch_binary() {
    local name=$1 file=$2 expected=$3 member=$4
    curl -fsS --proto '=https' --max-time 360 --retry 2 "https://registry.npmjs.org/$file" -o "$tmp/archive"
    [[ $(openssl dgst -sha512 -binary "$tmp/archive" | openssl base64 -A) == "$expected" ]] || { echo "Checksum mismatch for $name" >&2; exit 1; }
    tar -xOzf "$tmp/archive" "$member" > "$tmp/$name"
    chmod 755 "$tmp/$name"
    "$tmp/$name" --version
}
fetch_binary codex '@openai/codex/-/codex-0.180.0-linux-x64.tgz' \
    'J4NDVus5omTCK+onN+a8KFUcXmP2ddc3FB/FPikrGQfIU5eJyMZ/5gu5bvp49+9pbbvx2YwO6VDMqmT+arcyQg==' \
    'package/vendor/x86_64-unknown-linux-musl/bin/codex'
fetch_binary claude '@anthropic-ai/claude-code-linux-x64/-/claude-code-linux-x64-2.1.358.tgz' \
    'hJzq7K+oWwLZAe6VlpCAvk2WE3ZQKybzSveBE3a+9VD5ICQHkoc+J5wu1aiabJuTafMImHES9i9CQYI6LfF1KA==' \
    'package/claude'
for name in codex claude; do
    mv -f -- "$tmp/$name" "$dest/$name"
done
