import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

RETENTION_DAYS = 30


def pruneShots(dataDir: Path) -> int:
    shots = dataDir / "shots"
    if shots.is_symlink() or not shots.is_dir():
        return 0
    database = (dataDir / "candibot.db").resolve().as_uri()
    with closing(sqlite3.connect(f"{database}?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT id FROM offers WHERE status IN ('applied', 'rejected', 'external')")
        eligible = {row[0] for row in rows}

    cutoff = time.time() - RETENTION_DAYS * 86400
    removed = 0
    for shot in shots.glob("*.png"):
        offerId = re.sub(r"-(?:etape\d+(?:-avant|-apres|-code)?|form|questions|diag)$", "", shot.stem)
        if offerId in eligible and not shot.is_symlink() and shot.is_file() and shot.stat().st_mtime < cutoff:
            shot.unlink()
            removed += 1
    return removed


if __name__ == "__main__":
    print(f"Captures supprimées : {pruneShots(Path('data'))}")
