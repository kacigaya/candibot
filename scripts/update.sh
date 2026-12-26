#!/bin/sh
set -eu

candidate=$(mktemp -d ./.update.XXXXXXXX)
rollback=false
cleanup() {
    if [ "$rollback" = true ]; then
        mv "$candidate/previous.lock" uv.lock
    fi
    rm -rf "$candidate"
}
trap cleanup EXIT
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
rollback=true
mv "$candidate/uv.lock" uv.lock
uv sync --frozen
rollback=false
