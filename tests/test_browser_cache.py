from candibot.cli.browser_cache import clearBrowserCaches


def testClearOnlyPageAndCodeCachesOfClosedProfiles(tmp_path):
    for name in ("browser", "browser-indeed"):
        default = tmp_path / name / "Default"
        for folder in ("Cache", "Code Cache", "Local Storage", "Session Storage"):
            (default / folder).mkdir(parents=True)
            (default / folder / "entry").touch()
        (default / "Cookies").touch()
    lock = tmp_path / "browser-indeed" / "SingletonLock"
    lock.symlink_to("host-12345")
    clearBrowserCaches(tmp_path)
    assert not (tmp_path / "browser" / "Default" / "Cache").exists()
    assert (tmp_path / "browser-indeed" / "Default" / "Cache" / "entry").exists()
    assert (tmp_path / "browser-indeed" / "Default" / "Code Cache" / "entry").exists()
    lock.unlink()
    clearBrowserCaches(tmp_path)
    clearBrowserCaches(tmp_path)
    for name in ("browser", "browser-indeed"):
        default = tmp_path / name / "Default"
        assert {path.name for path in default.iterdir()} == {"Cookies", "Local Storage", "Session Storage"}


def testClearSkipsLinkedProfilesAndCaches(tmp_path):
    other = tmp_path / "other"
    (other / "Default" / "Cache").mkdir(parents=True)
    (tmp_path / "browser").symlink_to(other)
    default = tmp_path / "browser-indeed" / "Default"
    default.mkdir(parents=True)
    (default / "Code Cache").symlink_to(other)
    clearBrowserCaches(tmp_path)
    assert (other / "Default" / "Cache").is_dir()
    assert (default / "Code Cache").is_symlink()


def testClearFollowsLinkedDataButSkipsLinkedDefault(tmp_path):
    storage = tmp_path / "storage"
    cache = storage / "browser" / "Default" / "Cache"
    cache.mkdir(parents=True)
    other = tmp_path / "other"
    (other / "Cache").mkdir(parents=True)
    (storage / "browser-indeed").mkdir()
    (storage / "browser-indeed" / "Default").symlink_to(other)
    data = tmp_path / "data"
    data.symlink_to(storage)

    clearBrowserCaches(data)

    assert not cache.exists()
    assert (other / "Cache").is_dir()
