import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("service", [False, True])
@pytest.mark.parametrize("failure", ["lock", "audit", "run", "sync", "interrupt", ""])
def testUpdatePublishesOnlyCheckedVersions(tmp_path, failure, service):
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
    project = tmp_path / "data/runtime" if service else tmp_path
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", PROJECT=str(project), FAIL=failure)
    command = [ROOT / "scripts/update.sh"]
    if service:
        command.append("--service")
    result = subprocess.run(command, cwd=tmp_path, env=env, check=False)

    steps = ["lock", "audit", "run", "sync"]
    expected = steps[: steps.index(failure) + 1] if failure in steps else steps
    assert (project / "calls").read_text().splitlines() == expected
    assert (result.returncode != 0) == bool(failure)
    if service:
        assert lock.read_text() == "original"
    assert (project / "uv.lock").read_text() == ("original" if failure else "candidate\n")
    assert not list(project.glob(".update.*"))


@pytest.mark.parametrize("stale", [False, True])
def testOfflineServiceKeepsOnlyCompatibleRuntimeLock(tmp_path, stale):
    for name in ("pyproject.toml", ".python-version", "LICENSE", "uv.lock"):
        (tmp_path / name).write_bytes((ROOT / name).read_bytes())
    (tmp_path / "src").mkdir()
    storage = tmp_path / "external disk" / "storage"
    storage.mkdir(parents=True)
    (tmp_path / "data").symlink_to(storage)
    runtime = storage / "runtime"
    runtime.mkdir()
    (runtime / "src").symlink_to("../../src")
    original = (tmp_path / "uv.lock").read_text()
    previous = "# previous service run\n" + original
    if stale:
        previous = re.sub(r'(name = "webskrap", specifier = ")[^"]+', r"\g<1>==0", previous)
    lock = runtime / "uv.lock"
    lock.write_text(previous)
    os.utime(lock, (2000000000, 2000000000))
    env = dict(os.environ, UV_OFFLINE="1", UV_CACHE_DIR=str(tmp_path / "cache"), UV_PYTHON=sys.executable)
    result = subprocess.run([ROOT / "scripts/update.sh", "--service"], cwd=tmp_path, env=env, check=False)

    assert result.returncode != 0
    for name in ("pyproject.toml", ".python-version", "LICENSE", "src"):
        assert (runtime / name).samefile(tmp_path / name)
    assert lock.read_text() == (original if stale else previous)
    assert (tmp_path / "uv.lock").read_text() == original
