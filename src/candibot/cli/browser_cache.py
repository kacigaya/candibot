import os
import shutil
from pathlib import Path


def clearBrowserCaches(dataDir: Path) -> None:
    if dataDir.is_symlink():
        return
    for name in ("browser", "browser-indeed"):
        profile = dataDir / name
        default = profile / "Default"
        if profile.is_symlink() or default.is_symlink() or os.path.lexists(profile / "SingletonLock"):
            continue
        for folder in ("Cache", "Code Cache"):
            cache = default / folder
            if not cache.is_symlink() and cache.is_dir():
                shutil.rmtree(cache)
                print(f"Cache supprimé : {cache}")


if __name__ == "__main__":
    clearBrowserCaches(Path("data"))
