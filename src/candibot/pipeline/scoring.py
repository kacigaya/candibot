"""Notation : écarte les exclusions et les doublons, puis note les offres et rédige les lettres."""

import shutil

from candibot.core.config import Config
from candibot.core.log import log
from candibot.core.store import EXCLUDED_REASON, Store
from candibot.pipeline import llm


def score(cfg: Config, store: Store) -> None:
    for tool in (cfg.agent, "bwrap"):
        if shutil.which(tool) is None:
            raise SystemExit(f"`{tool}` introuvable dans le PATH (ajouter ~/.local/bin pour cron)")
    # Les offres exclues ne coûtent pas d'appel au modèle : on les écarte avant la limite max_scored.
    # Les lettres prêtes sont revérifiées aussi, pour qu'un nom ajouté à la liste prenne effet
    # avant le prochain envoi.
    for row in [*store.byStatus("new"), *store.byStatus("drafted"), *store.byStatus("external")]:
        if cfg.search.excluded(row["company"]):
            store.scored(row["id"], 0, EXCLUDED_REASON, "", cfg.search.minScore)
    # Pas de limite à la lecture : les doublons écartés sans appel au modèle ne consomment
    # pas le budget `max_scored`, qui compte les appels réels.
    calls = 0
    for row in store.byStatus("new"):
        if calls >= cfg.search.maxScored:
            break
        duplicate = store.duplicateOf(row["id"], ("drafted", "applied", "needs_review"))
        if duplicate:
            store.setStatus(row["id"], "rejected", f"doublon de l'offre {duplicate}")
            log(f"  doublon de {duplicate} : {row['title']} · {row['company']}")
            continue
        evaluate(cfg, store, row, "drafted")
        calls += 1
    # Les offres à faire à la main sont notées aussi, avec le budget restant : la note dit
    # lesquelles faire d'abord, et la lettre sert à postuler sur le site du recruteur.
    # Pas de limite à la lecture : les copies écartées ne doivent pas occuper le budget.
    for row in store.unscoredExternal():
        if calls >= cfg.search.maxScored:
            break
        # La première copie gardée reste `external` : les suivantes la trouvent et sont écartées.
        duplicate = store.duplicateOf(row["id"], ("external", "drafted", "applied", "needs_review"))
        if duplicate:
            store.setStatus(row["id"], "rejected", f"doublon de l'offre {duplicate}")
            log(f"  doublon de {duplicate} : {row['title']} · {row['company']}")
            continue
        evaluate(cfg, store, row, "external")
        calls += 1
    log(f"{calls} offre(s) notée(s) (max_scored = {cfg.search.maxScored})")


def evaluate(cfg: Config, store: Store, row, passing: str) -> None:
    """Note une offre et rédige sa lettre. Au-dessus de min_score, elle passe en `passing`."""
    try:
        result = llm.evaluate(
            cfg.candidate,
            cfg.search,
            cfg.agent,
            cfg.models,
            title=row["title"],
            company=row["company"],
            location=row["location"],
            description=row["description"],
        )
    except Exception as exc:  # noqa: BLE001 - l'offre garde son statut et sera retentée au prochain passage
        log(f"  {row['id']} : notation impossible ({exc})")
        return
    store.scored(row["id"], result.score, result.reason, result.letter, cfg.search.minScore, passing)
    log(f"  {result.score}/10 {row['title']} · {row['company']}")
