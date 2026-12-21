"""Commandes manuelles sur la base : statut, relecture, nouvel essai, réponse du recruteur."""

import os
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from candibot.core.store import Store
from candibot.reports.dashboard import STALE_DAYS

REVIEW_REJECTED = "lettre refusée à la relecture"


def editText(text: str) -> str:
    """Ouvre `text` dans l'éditeur de $EDITOR (nano par défaut) et renvoie le texte enregistré."""
    with tempfile.NamedTemporaryFile("w", suffix=".txt", encoding="utf-8", delete=False) as file:
        file.write(text)
    path = Path(file.name)
    try:
        subprocess.run([os.environ.get("EDITOR", "nano"), str(path)], check=True)
        return path.read_text(encoding="utf-8").strip()
    finally:
        path.unlink(missing_ok=True)


def review(store: Store, ask=input, edit=editText) -> None:
    """Relit les lettres prêtes une par une, avant `run --send`."""
    rows = store.byStatus("drafted")
    if not rows:
        print("aucune lettre prête")
        return
    for n, row in enumerate(rows, 1):
        print(f"\n[{n}/{len(rows)}] {row['score']}/10 {row['title']} · {row['company']} ({row['location']})")
        print(f"{row['url']}\n{row['reason']}\n\n{row['letter']}\n")
        while True:
            choice = ask("[g]arder, [m]odifier, [r]efuser, [q]uitter ? ").strip().lower()[:1]
            if choice == "m":
                letter = edit(row["letter"])
                if letter:
                    store.setLetter(row["id"], letter)
                    print("lettre modifiée")
                    break
                print("lettre vide : modification ignorée")
            elif choice == "r":
                store.setStatus(row["id"], "rejected", REVIEW_REJECTED)
                print("offre écartée")
                break
            elif choice == "g":
                break
            elif choice == "q":
                return


def retry(store: Store, ids: list[str]) -> None:
    for offerId in ids:
        status = store.retry(offerId)
        print(f"{offerId} : {status}" if status else f"{offerId} : introuvable, ou ni failed ni needs_review")
    # « Mes candidatures » (HelloWork) et l'historique du navigateur (La bonne alternance) sont relus
    # avant chaque envoi : une offre déjà partie n'est pas renvoyée.
    print(
        "Avant `run --send`, vérifiez les offres needs_review : espace HelloWork,"
        " ou emails de confirmation de La bonne alternance."
    )


def outcome(store: Store, offerId: str, value: str) -> None:
    if store.setOutcome(offerId, value):
        print(f"{offerId} : {value}")
    else:
        print(f"{offerId} : introuvable, ou candidature pas envoyée (statut autre que applied)")


def lastRunLine(started: str | None, now: datetime) -> str:
    """Date du dernier passage, avec un avertissement s'il est trop ancien (dashboard.STALE_DAYS)."""
    if started is None:
        return "dernier passage : aucun enregistré"
    days = (now - datetime.fromisoformat(started)).days
    line = f"dernier passage : {started} (il y a {days} j)"
    if days >= STALE_DAYS:
        line += " -- vérifiez le timer : systemctl list-timers candibot.timer"
    return line


def status(store: Store) -> None:
    for name, count in sorted(store.counts().items()):
        print(f"{name:13} {count}")
    print(lastRunLine(store.lastRun(), datetime.now(UTC)))
