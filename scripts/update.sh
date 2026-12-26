#!/bin/sh
set -eu

uv lock --no-build
uv audit --frozen
uv run --isolated --frozen python -c 'from candibot.cli import chromium, main'
uv sync --frozen
