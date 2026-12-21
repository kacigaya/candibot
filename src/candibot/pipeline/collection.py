"""Collecte : enregistre les nouvelles offres des sites choisis."""

import asyncio
import random

from webskrap import ErrorCode, WebSkrapError

from candibot.core.config import Config
from candibot.core.log import log
from candibot.core.store import Store
from candibot.sites import labonnealternance
from candibot.sites.hellowork import offers

MAX_CONSECUTIVE_ERRORS = 5  # au-delà, HelloWork bloque ou est en panne : inutile d'insister


async def collect(page, cfg: Config, store: Store) -> int:
    """Enregistre les nouvelles offres. Une page en erreur n'est pas stockée et sera retentée au passage suivant.

    Renvoie le nombre d'offres trouvées dans les résultats, nouvelles ou non.
    """
    errors = found = 0
    for query in cfg.search.queries:
        try:
            ids = await offers.search(
                page, query, cfg.search.location, cfg.search.contracts, cfg.search.pages
            )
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
        log(f"« {query} » : {len(ids)} offres, {len(fresh)} nouvelles")
        for offerId in fresh:
            try:
                offer = await offers.fetchOffer(page, offerId)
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
