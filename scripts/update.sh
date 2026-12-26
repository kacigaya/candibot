#!/bin/sh
set -eu

candidate=$(mktemp -d ./.update.XXXXXXXX)
trap 'rm -rf "$candidate"' EXIT
trap 'exit 1' HUP INT TERM
cp pyproject.toml .python-version LICENSE uv.lock "$candidate/"
ln -s "$PWD/src" "$candidate/src"
(
    cd "$candidate"
    uv lock --upgrade --no-build
    uv audit --frozen
    uv run --isolated --frozen python -c 'from candibot.cli import chromium, main'
)

cp uv.lock "$candidate/previous.lock"
mv "$candidate/uv.lock" uv.lock
uv sync --frozen || {
    mv "$candidate/previous.lock" uv.lock
    exit 1
}
