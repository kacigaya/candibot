#!/bin/sh
set -eu

root=$(pwd -P)
if [ "${1:-}" = --service ]; then
    mkdir -p data/runtime
    cd data/runtime
    for item in pyproject.toml .python-version LICENSE src; do
        if [ -L "$item" ]; then
            ln -sfn "$root/$item" "$item"
        else
            ln -sT "$root/$item" "$item"
        fi
    done
fi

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

if [ "${1:-}" = --service ] && { [ ! -f uv.lock ] || ! uv lock --check --offline; }; then
    cp "$root/uv.lock" "$candidate/baseline.lock"
    mv "$candidate/baseline.lock" uv.lock
fi
cp pyproject.toml .python-version LICENSE uv.lock "$candidate/"
ln -s "$root/src" "$candidate/src"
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
