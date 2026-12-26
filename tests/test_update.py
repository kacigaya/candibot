import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("failure", ["lock", "audit", "run", "sync", "interrupt", ""])
def testUpdatePublishesOnlyCheckedVersions(tmp_path, failure):
    for name in ("pyproject.toml", ".python-version", "LICENSE"):
        (tmp_path / name).touch()
    (tmp_path / "src").mkdir()
    lock = tmp_path / "uv.lock"
    lock.write_text("original")
    uv = tmp_path / "uv"
    uv.write_text("""#!/bin/sh
set -eu
echo "$1" >> "$PROJECT/calls"
if [ "$1" = lock ]; then
    echo candidate > uv.lock
fi
if [ "$1" = sync ]; then
    test "$(cat "$PROJECT/uv.lock")" = candidate
    if [ "$FAIL" = interrupt ]; then
        kill -TERM "$PPID"
    fi
else
    test "$(cat "$PROJECT/uv.lock")" = original
fi
test "$1" != "$FAIL"
""")
    uv.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", PROJECT=str(tmp_path), FAIL=failure)
    result = subprocess.run([ROOT / "scripts/update.sh"], cwd=tmp_path, env=env, check=False)

    steps = ["lock", "audit", "run", "sync"]
    expected = steps[: steps.index(failure) + 1] if failure in steps else steps
    assert (tmp_path / "calls").read_text().splitlines() == expected
    assert (result.returncode != 0) == bool(failure)
    assert lock.read_text() == ("original" if failure else "candidate\n")
    assert not list(tmp_path.glob(".update.*"))
