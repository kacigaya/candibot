"""Bot de candidature sur HelloWork, Indeed et La bonne alternance (CDI, CDD, alternance, stage…).

candibot run            cherche, note et rédige, sans rien envoyer
candibot run --send     envoie aussi les candidatures prêtes
candibot status         compte les offres par statut
candibot check          vérifie les sites choisis (sélecteurs HelloWork et Indeed, API), sans rien envoyer
candibot login          connecte le compte Indeed avec le code reçu par email (data/otp.txt)
candibot review         relit les lettres prêtes : garder, modifier ou refuser
candibot retry ID…      remet des offres failed ou needs_review dans la file d'envoi
candibot dashboard      écrit le tableau de bord HTML dans data/dashboard.html
candibot outcome ID R   note la réponse du recruteur (relancee, entretien, refus, acceptee)
"""

import argparse
import asyncio
import sys
from pathlib import Path

from webskrap import WebSkrapError

from candibot.cli import commands
from candibot.core import gluetun
from candibot.core.config import load
from candibot.core.store import OUTCOMES, Store
from candibot.pipeline.runner import check, login, run
from candibot.reports import dashboard


def main() -> None:
    parser = argparse.ArgumentParser(prog="candibot", description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    sub = parser.add_subparsers(dest="command", required=True)
    runP = sub.add_parser("run", help="chercher, noter, rédiger (et envoyer avec --send)")
    runP.add_argument("--send", action="store_true", help="envoyer réellement les candidatures prêtes")
    runP.add_argument(
        "--wait-code",
        dest="waitCode",
        action="store_true",
        help="si HelloWork demande le code reçu par email, l'attendre dans data/otp.txt (15 min)",
    )
    sub.add_parser("status", help="nombre d'offres par statut")
    sub.add_parser("check", help="vérifier les sites choisis, sans rien envoyer")
    sub.add_parser("login", help="connecter le compte Indeed avec le code reçu par email (data/otp.txt)")
    sub.add_parser("review", help="relire les lettres prêtes : garder, modifier ou refuser")
    retryP = sub.add_parser("retry", help="remettre des offres failed ou needs_review dans la file d'envoi")
    retryP.add_argument("ids", nargs="+", metavar="ID", help="identifiant de l'offre")
    outcomeP = sub.add_parser("outcome", help="noter la réponse du recruteur à une candidature envoyée")
    outcomeP.add_argument("id", metavar="ID", help="identifiant de l'offre")
    outcomeP.add_argument("value", choices=OUTCOMES, help="réponse du recruteur")
    dashP = sub.add_parser("dashboard", help="écrire le tableau de bord HTML des statistiques")
    dashP.add_argument("--out", type=Path, help="fichier de sortie (défaut : data/dashboard.html)")
    args = parser.parse_args()

    cfg = load(args.config)
    if args.command in ("check", "run", "login") and cfg.gluetun:
        gluetun.enter()
    if args.command in ("status", "review", "retry", "dashboard", "outcome"):
        store = Store(cfg.dataDir / "candibot.db")
        try:
            if args.command == "review":
                commands.review(store)
            elif args.command == "retry":
                commands.retry(store, args.ids)
            elif args.command == "outcome":
                commands.outcome(store, args.id, args.value)
            elif args.command == "dashboard":
                dashboard.write(store, args.out or cfg.dataDir / "dashboard.html")
            else:
                commands.status(store)
        except (KeyboardInterrupt, EOFError):
            sys.exit(130)
        finally:
            store.close()
        return
    try:
        if args.command == "check":
            sys.exit(0 if asyncio.run(check(cfg)) else 1)
        if args.command == "login":
            sys.exit(0 if asyncio.run(login(cfg)) else 1)
        asyncio.run(run(cfg, args.send, args.waitCode))
    except WebSkrapError as exc:
        raise SystemExit(f"WebSkrap : {exc}") from exc
    except KeyboardInterrupt:
        sys.exit(130)
