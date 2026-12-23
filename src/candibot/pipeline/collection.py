"""Collecte : enregistre les nouvelles offres des sites choisis."""

import asyncio
import random

from webskrap import ErrorCode, WebSkrapError

from candibot.core.config import SITES, Config
from candibot.core.log import log
from candibot.core.store import Store
from candibot.sites import labonnealternance
from candibot.sites.hellowork import offers
from candibot.sites.indeed import application as indeedApplication
from candibot.sites.indeed import offers as indeedOffers

MAX_CONSECUTIVE_ERRORS = 5  # au-delà, HelloWork bloque ou est en panne : inutile d'insister


async def collect(page, cfg: Config, store: Store, *, site=offers) -> int:
    """Enregistre les nouvelles offres. Une page en erreur n'est pas stockée et sera retentée au passage suivant.

    `site` est un module de `candibot.sites` (`search`, `fetchOffer`) : HelloWork par défaut.
    Renvoie le nombre d'offres trouvées dans les résultats, nouvelles ou non.
    """
    errors = found = 0
    for query in cfg.search.queries:
        try:
            ids = await site.search(page, query, cfg.search.location, cfg.search.contracts, cfg.search.pages)
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, WebSkrapError) and exc.code == ErrorCode.BLOCKED:
                raise
            errors += 1
            log(f"« {query} » : recherche impossible ({str(exc).splitlines()[0]})")
            if errors >= MAX_CONSECUTIVE_ERRORS:
                break
            continue
        errors = 0
        found += len(ids)
        fresh = [i for i in ids if not store.known(i)]
        label = "" if site is offers else f"{SITES[site.SITE]} "
        log(f"{label}« {query} » : {len(ids)} offres, {len(fresh)} nouvelles")
        for offerId in fresh:
            try:
                offer = await site.fetchOffer(page, offerId)
            except Exception as exc:  # noqa: BLE001
                if isinstance(exc, WebSkrapError) and exc.code == ErrorCode.BLOCKED:
                    raise
                errors += 1
                log(f"  {offerId} : fiche inaccessible ({str(exc).splitlines()[0]})")
                if errors >= MAX_CONSECUTIVE_ERRORS:
                    log(f"{errors} erreurs d'affilée : collecte interrompue")
                    return found
                continue
            errors = 0
            if offer is None:
                log(f"  {offerId} : fiche illisible (expirée ou balisage changé), ignorée")
                continue
            store.add(offer, query)
            await asyncio.sleep(random.uniform(1, 3))
    return found


async def collectIndeed(page, cfg: Config, store: Store) -> int:
    """Enregistre les nouvelles offres Indeed. Les fiches demandent un compte connecté ; Cloudflare et le
    proxy résidentiel échouent par intermittence (défi, réponse vide). Dans ces cas, Indeed est sauté
    et les autres sites continuent."""
    try:
        if not await indeedApplication.signedIn(page):
            log("Indeed : compte non connecté, recherche sautée (voir README)")
            return 0
        return await collect(page, cfg, store, site=indeedOffers)
    except WebSkrapError as exc:
        cause = "bloqué par Cloudflare" if exc.code == ErrorCode.BLOCKED else "inaccessible"
        log(f"Indeed : {cause}, recherche reportée au prochain passage ({str(exc).splitlines()[0]})")
        return 0


def collectLba(cfg: Config, store: Store) -> int:
    """Enregistre les nouvelles offres de La bonne alternance. Renvoie le nombre d'offres trouvées."""
    query = "La bonne alternance " + ", ".join(cfg.lba.romes)
    try:
        offers = labonnealternance.search(cfg.lba.romes, cfg.lba.departements)
    except Exception as exc:  # noqa: BLE001 - HelloWork peut encore trouver des offres dans ce passage
        log(f"La bonne alternance : recherche impossible ({str(exc).splitlines()[0]})")
        return 0
    fresh = [o for o in offers if not store.known(o.id)]
    log(f"La bonne alternance : {len(offers)} offres, {len(fresh)} nouvelles")
    for offer in fresh:
        store.add(offer, query)
    return len(offers)
