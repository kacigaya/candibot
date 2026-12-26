import os
import sqlite3
import time
from contextlib import closing

from candibot.cli.shots import pruneShots


def testPruneOnlyOldScreenshotsForProcessedOffers(tmp_path):
    with closing(sqlite3.connect(tmp_path / "candibot.db")) as db:
        db.execute("CREATE TABLE offers (id TEXT, status TEXT)")
        db.executemany(
            "INSERT INTO offers VALUES (?, ?)",
            [
                ("1", "applied"),
                ("indeed-abc", "rejected"),
                ("lba-123", "external"),
                ("2", "needs_review"),
                ("3", "failed"),
            ],
        )
        db.commit()

    shots = tmp_path / "shots"
    shots.mkdir()
    expired = {"1.png", "1-etape2-avant.png", "indeed-abc-etape1.png", "lba-123-form.png"}
    kept = {"2.png", "2-etape1-code.png", "3.png", "1.html", "unknown.png"}
    old = time.time() - 31 * 86400
    for name in expired | kept:
        path = shots / name
        path.touch()
        os.utime(path, (old, old))
    (shots / "1-etape2-apres.png").touch()
    (shots / "1-diag.png").symlink_to(shots / "2.png")

    assert pruneShots(tmp_path) == len(expired)
    assert {path.name for path in shots.iterdir()} == kept | {"1-etape2-apres.png", "1-diag.png"}
    assert pruneShots(tmp_path) == 0
