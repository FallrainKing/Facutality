#!/usr/bin/env bash
# Usage: bash v3/deploy/build.sh DIRECTORY_WITH_TRUSTED_CLI_BINARIES
set -euo pipefail
umask 077
cli=$(realpath "${1:?Pass a directory containing codex and claude}")
cd "$(dirname "$0")/../.."
root=$(pwd)
context=$(mktemp -d)
trap 'rm -rf -- "$context"' EXIT
(cd v3/frontend && npm ci && npm run build)
mkdir -p "$context"/{base,task/cli,service/deps}
cp requirements.lock "$context/base/"
docker build -f v3/deploy/base.Dockerfile -t fac3-base:1 "$context/base"
install -m 755 "$cli"/{claude,codex} "$context/task/cli/"
cp app/session_relay.py "$context/task/relay.py"
docker build --network none -f v3/deploy/task.Dockerfile -t fac3-task:1 "$context/task"
docker run --rm --user "$(id -u):$(id -g)" -v "$root/v3/deploy/extra.lock:/requirements.txt:ro" -v "$context/service/deps:/deps" fac3-base:1 python -m pip download --no-cache-dir --only-binary=:all: --no-deps -r /requirements.txt -d /deps
tar --exclude=node_modules --exclude=private --exclude=data --exclude=runtime --exclude=__pycache__ --exclude=.env -cf - app v3 web/vendor/pdfjs | tar -xf - -C "$context/service"
docker build --network none -f v3/Dockerfile -t "fac3-service:${RELEASE:-dev}" "$context/service"
