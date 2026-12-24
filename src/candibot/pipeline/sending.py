"""Envoi des lettres prêtes, avec une confirmation par email pour chaque candidature."""

import asyncio
import hashlib
import random
from pathlib import Path

from webskrap import WebSkrapSession

from candibot.core.config import Config
from candibot.core.log import log
from candibot.core.store import Store
from candibot.reports import mailer
from candibot.sites import labonnealternance
from candibot.sites.hellowork import application
from candibot.sites.indeed import application as indeedApplication
from candibot.sites.indeed.offers import SITE as INDEED


def codeWaiter(path: Path, timeoutS: int = 900, site: str = "HelloWork"):
    """Fournisseur de code de connexion (HelloWork, Indeed) : attend que les 6 chiffres soient écrits dans `path`."""

    async def wait() -> str | None:
        path.unlink(missing_ok=True)  # jamais un vieux code d'une tentative précédente
        log(f"{site} demande le code envoyé par email : écrire les 6 chiffres dans {path}")
        for _ in range(timeoutS // 3):
            if path.is_file():
                code = path.read_text(encoding="utf-8").strip()
                path.unlink()
                log("code reçu, saisie")
                return code
            await asyncio.sleep(3)
        log("aucun code reçu à temps")
        return None

    return wait


async def sendApplications(
    session: WebSkrapSession, page, cfg: Config, store: Store, otp=None, indeed=None
) -> None:
    """Envoie les lettres prêtes des sites choisis. `indeed` : (session, page) du navigateur d'Indeed,
    sinon celui des autres sites."""
    indeedSession, indeedTab = indeed or (session, page)
    # Pas de LIMIT ici : les doublons écartés ne doivent pas consommer la limite d'envois.
    rows = [r for r in store.byStatus("drafted") if r["site"] in cfg.search.sites]
    shots = cfg.dataDir / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    c = cfg.candidate
    attempts = 0
    for row in rows:
        if attempts >= cfg.search.maxApplications:
            break
        # Marqué avant l'envoi : si le processus meurt en cours de route, l'offre
        # n'est pas renvoyée au passage suivant (pas de candidature en double). Une copie
        # de l'annonce partie plus tôt, dans ce passage ou un autre, est écartée.
        claimed = store.claim(row["id"], "envoi interrompu avant confirmation")
        if claimed is None:
            continue  # prise entre-temps par un autre passage
        if claimed == "rejected":
            log(f"  doublon d'une offre déjà envoyée, pas envoyée : {row['title']} · {row['company']}")
            continue
        if attempts:
            await asyncio.sleep(random.uniform(*cfg.search.pauseSeconds))
        attempts += 1
        try:
            if row["site"] == labonnealternance.SITE:
                result = await labonnealternance.apply(
                    session,
                    page,
                    row["url"],
                    firstName=c.firstName,
                    lastName=c.lastName,
                    email=c.email,
                    phone=cfg.answers.phone,
                    cvPdf=c.cvPdf,
                    letter=row["letter"],
                    screenshot=shots / f"{row['id']}.png",
                )
            elif row["site"] == INDEED:
                result = await indeedApplication.apply(
                    indeedSession,
                    indeedTab,
                    row["id"],
                    firstName=c.firstName,
                    lastName=c.lastName,
                    phone=cfg.answers.phone,
                    cvPdf=c.cvPdf,
                    letter=row["letter"],
                    screenshot=shots / f"{row['id']}.png",
                    answers=cfg.answers,
                )
            else:
                result = await application.apply(
                    session,
                    page,
                    row["url"],
                    title=row["title"],
                    company=row["company"],
                    firstName=c.firstName,
                    lastName=c.lastName,
                    email=c.email,
                    cvPdf=c.cvPdf,
                    letter=row["letter"],
                    screenshot=shots / f"{row['id']}.png",
                    answers=cfg.answers,
                    otp=otp,
                )
            store.setStatus(row["id"], result.status, result.detail)
            log(f"  {result.status} : {row['title']} · {row['company']} ({result.detail})")
        except Exception as exc:  # noqa: BLE001 - une offre cassée ne doit pas arrêter les suivantes
            store.setStatus(row["id"], "failed", str(exc).splitlines()[0][:300])
            log(f"  échec : {row['title']} · {row['company']} ({exc})")
            continue  # "failed" : rien n'est parti, pas de confirmation
        if result.status in ("applied", "needs_review"):  # sinon rien n'est parti
            notify(cfg, row, result.status, result.detail)


def notify(cfg: Config, row, status: str, detail: str) -> None:
    """Confirmation par email à la candidate. Un échec d'email n'annule pas la candidature."""
    if not cfg.mail.enabled:
        return
    subject, body, html = mailer.confirmation(row, status, detail)
    try:
        # Clé dérivée du contenu : un nouvel essai du même email n'envoie rien de plus, et un
        # email différent pour la même offre (nouveau statut, nouveau détail) part normalement.
        digest = hashlib.sha256(f"{subject}\n{body}".encode()).hexdigest()[:16]
        mailer.send(cfg.mail, subject, body, f"confirm-{row['id']}-{digest}", html)
    except Exception as exc:  # noqa: BLE001
        log(f"  confirmation email impossible ({exc})")
