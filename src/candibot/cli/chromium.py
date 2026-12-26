import re
import shutil
import subprocess
from contextlib import suppress
from pathlib import Path

from webskrap.browser.install import browsers_dir, install, installed_executables, platform_key


def pruneBrowsers(root: Path, current: Path) -> None:
    browsers = installed_executables(root)
    if not browsers or browsers[0] != current or not current.resolve().is_relative_to(root):
        return

    active = {current.resolve()}
    for link in Path("/proc").glob("[0-9]*/exe"):
        with suppress(FileNotFoundError, PermissionError, ProcessLookupError):
            active.add(link.readlink())

    for browser in browsers[1:]:
        folder = browser.parent.parent
        if folder.parent != root or folder.is_symlink():
            continue
        if not re.fullmatch(rf"chrome-\d+\.\d+\.\d+\.\d+-{platform_key()}", folder.name):
            continue
        if any(path.is_relative_to(folder) for path in active):
            continue
        shutil.rmtree(folder)
        print(f"Version supprimée : {folder.name}")


if __name__ == "__main__":
    root = browsers_dir().resolve()
    current = Path(install(root=root)["executable"])
    subprocess.run([current, "--version"], check=True)
    pruneBrowsers(root, current)
