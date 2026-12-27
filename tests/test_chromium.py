import shutil
import subprocess

from webskrap.browser.install import executable_in, platform_key

from candibot.cli.chromium import pruneBrowsers


def makeBrowser(root, version):
    folder = root / f"chrome-{version}-{platform_key()}"
    browser = executable_in(folder, platform_key())
    browser.parent.mkdir(parents=True)
    browser.touch()
    (folder / ".webskrap-complete").write_text(version)
    return browser


def testPruneKeepsNewestAndUnrelatedFiles(tmp_path):
    old = makeBrowser(tmp_path, "99.0.0.1")
    latest = makeBrowser(tmp_path, "100.0.0.1")
    partial = makeBrowser(tmp_path, "98.0.0.1")
    (partial.parent.parent / ".webskrap-complete").unlink()
    unrelated = makeBrowser(tmp_path, "backup")
    pruneBrowsers(tmp_path, old)
    assert old.exists() and latest.exists()
    pruneBrowsers(tmp_path, latest)
    assert not old.parent.parent.exists()
    assert latest.exists() and partial.exists() and unrelated.exists()


def testPruneDefersRunningBrowser(tmp_path):
    old = makeBrowser(tmp_path, "99.0.0.1")
    latest = makeBrowser(tmp_path, "100.0.0.1")
    sleeper = shutil.copy("/bin/sleep", old.parent)
    with subprocess.Popen([sleeper, "30"]) as process:
        try:
            pruneBrowsers(tmp_path, latest)
            assert process.poll() is None
            assert old.exists()
        finally:
            process.terminate()
    pruneBrowsers(tmp_path, latest)
    assert not old.exists()
