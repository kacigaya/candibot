"""Passage complet (collecte, notation, envoi, récapitulatif) et vérification des sites."""

from datetime import UTC, datetime

from webskrap import SessionConfig, WebSkrapClient, WebSkrapError

from candibot.core.config import Config
from candibot.core.log import log
from candibot.core.store import Store
from candibot.pipeline.collection import collect, collectLba
from candibot.pipeline.scoring import score
from candibot.pipeline.sending import codeWaiter, sendApplications
from candibot.reports import dashboard, mailer
from candibot.sites import labonnealternance
from candibot.sites.browser import navigate
from candibot.sites.hellowork import application, offers

ALERT_AFTER = 3  # passages en échec d'affilée avant l'email d'alerte


def runProblem(found: int, rows: list, send: bool) -> str | None:
    """Raison pour laquelle un passage a échoué, ou None s'il s'est bien passé.

    Aucune offre trouvée signale une recherche cassée (site changé, IP bloquée).
    Avec --send, des envois tentés sans aucun `applied` signalent un formulaire
    cassé ou une session expirée.
    """
    if not found:
        return "aucune offre trouvée dans les résultats de recherche"
    attempted = [r for r in rows if r["status"] in ("applied", "needs_review", "failed")]
    if send and attempted and not any(r["status"] == "applied" for r in attempted):
        return f"{len(attempted)} envoi(s) tenté(s), aucun confirmé"
    return None


def alert(cfg: Config, store: Store, started: str, problem: str | None) -> None:
    """Enregistre l'issue du passage et prévient par email au 3ᵉ échec d'affilée, une fois par série."""
    store.recordRun(started, problem)
    if not problem:
        return
    streak = store.failedStreak()
    log(f"passage en échec ({problem}), {streak} d'affilée")
    if streak != ALERT_AFTER or not cfg.mail.enabled:
        return
    body = (
        f"Les {streak} derniers passages de candibot ont échoué.\n"
        f"Dernière cause : {problem}\n\n"
        "Lancez `uv run candibot check` pour vérifier les sites choisis, "
        "et consultez data/logs/ et data/shots/."
    )
    try:
        mailer.send(cfg.mail, f"candibot : {streak} passages en échec", body, f"alert-{started}")
    except Exception as exc:  # noqa: BLE001 - l'alerte ne doit pas masquer l'erreur du passage
        log(f"alerte email impossible ({exc})")


def browserConfig(cfg: Config) -> SessionConfig:
    return SessionConfig(
        solve_cloudflare=True,
        channel="chromium",
        headless=True,
        virtual_display=True,
        # Profil persistant : cookies et compte HelloWork conservés d'un passage à l'autre.
        user_data_dir=cfg.dataDir / "browser",
    )


async def check(cfg: Config) -> bool:
    """Vérifie chaque site choisi : sélecteurs HelloWork sur la première requête, recherche par l'API
    de La bonne alternance. Vrai si tout est trouvé."""
    problems: list[str] = []
    async with WebSkrapClient(default_config=browserConfig(cfg)) as client:
        session = await client.session("hellowork")
        page = await session.new_page()
        if "hellowork" in cfg.search.sites:
            problems += await application.check(
                page, cfg.search.queries[0], cfg.search.location, cfg.search.contracts
            )
        if labonnealternance.SITE in cfg.search.sites:
            try:
                offers = labonnealternance.search(cfg.lba.romes, cfg.lba.departements)
            except Exception as exc:  # noqa: BLE001 - signalé comme problème, pas comme plantage
                offers = []
                problems.append(f"La bonne alternance : recherche impossible ({str(exc).splitlines()[0]})")
            else:
                if not offers:
                    problems.append("La bonne alternance : aucune offre pour labonnealternance.romes")
                problems += await labonnealternance.check(page, offers)
    for problem in problems:
        log(f"problème : {problem}")
    if not problems:
        log(f"sites OK : {', '.join(cfg.search.sites)}")
    return not problems


async def run(cfg: Config, send: bool, waitCode: bool = False) -> None:
    started = datetime.now(UTC).isoformat(timespec="seconds")
    store = Store(cfg.dataDir / "candibot.db")
    problem: str | None = "passage interrompu par une erreur"
    try:
        async with WebSkrapClient(default_config=browserConfig(cfg)) as client:
            # Un seul profil navigateur pour les deux sites : cookies et historique d'envoi conservés.
            session = await client.session("hellowork")
            page = await session.new_page()
            found = 0
            if "hellowork" in cfg.search.sites:
                await navigate(page, offers.BASE + "/fr-fr/")
                await offers.dismissCookies(page)
                found += await collect(page, cfg, store)
            if labonnealternance.SITE in cfg.search.sites:
                found += collectLba(cfg, store)
            score(cfg, store)
            if send:
                otp = codeWaiter(cfg.dataDir / "otp.txt") if waitCode else None
                await sendApplications(session, page, cfg, store, otp)

        body = mailer.render(store.since(started), send, store.followUps(datetime.now(UTC)))
        print(body)
        if cfg.mail.enabled:
            applied = sum(1 for r in store.since(started) if r["status"] == "applied")
            # Clé dérivée du début du passage : un nouvel essai du même passage n'envoie rien de plus.
            key = "recap-" + started.replace(":", "").replace("+", "")
            mailer.send(cfg.mail, f"candibot : {applied} candidature(s) envoyée(s)", body, key)
            log(f"récapitulatif envoyé à {cfg.mail.to}")
        problem = runProblem(found, store.since(started), send)
    except WebSkrapError as exc:
        problem = str(exc)
        raise
    finally:
        alert(cfg, store, started, problem)
        try:
            dashboard.write(store, cfg.dataDir / "dashboard.html")
        except Exception as exc:  # noqa: BLE001 - le tableau de bord ne doit pas masquer l'issue du passage
            log(f"tableau de bord impossible ({exc})")
        store.close()
