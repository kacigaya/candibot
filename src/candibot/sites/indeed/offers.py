"""Recherche et lecture des offres Indeed (fr.indeed.com) via un navigateur WebSkrap.

Sélecteurs relevés sur le site le 21/12/2026. La candidature « Postuler sur Indeed »
est dans `application.py`. Les fiches `viewjob` demandent un compte connecté :
sans lui, Indeed répond 401 et redirige vers la connexion.
"""

import re
from html.parser import HTMLParser
from urllib.parse import urlencode

from webskrap.driver.cdp import CDPPage as Page

from candibot.sites.browser import navigate
from candibot.sites.common import Offer

SITE = "indeed"
BASE = "https://fr.indeed.com"
PREFIX = "indeed-"  # préfixe des identifiants en base, pour les distinguer des autres sites
JK = re.compile(r"[0-9a-f]{16}")
# Lien « Postuler sur Indeed » de l'offre. La page contient aussi des liens smartapply masqués
# (`aria-hidden`, sans texte) qui pointent vers une autre offre et donnent HTTP 400.
APPLY_LINK = """[...document.querySelectorAll('a[href*="smartapply.indeed.com"]')]
  .find(a => !a.closest('[aria-hidden=true]') && a.innerText.trim() === 'Postuler sur Indeed')"""
# Lit une fiche `viewjob` : titre, entreprise, lieu (fin du <title>), description et candidature Indeed.
OFFER_JS = r"""() => {
  const text = selector => document.querySelector(selector)?.innerText.trim() ?? "";
  const parts = document.title.replace(/ - Indeed\.com$/, "").split(" - ");
  return {
    title: text("[data-testid=vj-job-title]"),
    company: text("[data-testid=company-info-metadata]").split("\n")[0].trim(),
    location: parts.length > 1 ? parts.pop().trim() : "",
    description: text("[data-testid=viewjob-job-content]"),
    indeedApply: !!APPLY_LINK,
  };
}""".replace("APPLY_LINK", APPLY_LINK)


def offerUrl(jobKey: str) -> str:
    return f"{BASE}/viewjob?jk={jobKey}"


def jobKey(offerId: str) -> str:
    """Identifiant Indeed (`jk`, 16 caractères hexadécimaux) d'un identifiant en base."""
    return offerId.removeprefix(PREFIX)


def searchUrl(query: str, location: str, page: int) -> str:
    params = {"q": query, "l": location}
    if page > 1:
        params["start"] = 10 * (page - 1)
    return f"{BASE}/jobs?{urlencode(params)}"


def parseSearch(pageHtml: str) -> list[str]:
    """Clés `jk` des cartes d'une page de résultats, dans l'ordre, sans doublon.

    Les gabarits masqués (`aria-hidden="true"`, ex. `123456789abcdef0`) ne sont pas des offres.
    """
    keys: list[str] = []
    openTags: list[tuple[str, bool]] = []

    def onStart(tag, attrs):
        attributes = dict(attrs)
        hidden = attributes.get("aria-hidden") == "true"
        key = attributes.get("data-jk") or ""
        if JK.fullmatch(key) and not hidden and not any(h for _, h in openTags):
            keys.append(key)
        openTags.append((tag, hidden))

    def onEnd(tag):
        for i in range(len(openTags) - 1, -1, -1):
            if openTags[i][0] == tag:
                del openTags[i:]
                return

    parser = HTMLParser()
    parser.handle_starttag = onStart
    parser.handle_endtag = onEnd
    parser.feed(pageHtml)
    return list(dict.fromkeys(keys))


def parseOffer(jk: str, data: dict) -> Offer | None:
    """Offre à partir du résultat de `OFFER_JS`. None si le titre ou la description manquent."""
    title = data.get("title", "").strip()
    description = data.get("description", "").strip()
    if not title or not description:
        return None
    return Offer(
        id=PREFIX + jk,
        url=offerUrl(jk),
        title=title,
        company=data.get("company", "").strip(),
        location=data.get("location", "").strip(),
        description=description[:8000],
        onSite=bool(data.get("indeedApply")),
        site=SITE,
    )


async def search(page: Page, query: str, location: str, contracts: tuple[str, ...], pages: int) -> list[str]:
    # shortcut: le filtre de contrat Indeed passe par du JavaScript sans paramètre d'URL connu, la notation filtre les contrats ; à revoir quand un paramètre est trouvé
    ids: list[str] = []
    for n in range(1, pages + 1):
        await navigate(page, searchUrl(query, location, n))
        found = parseSearch(await page.evaluate("document.documentElement.outerHTML"))
        if not found:
            break
        ids.extend(found)
    return [PREFIX + key for key in dict.fromkeys(ids)]


async def fetchOffer(page: Page, offerId: str) -> Offer | None:
    key = jobKey(offerId)
    await navigate(page, offerUrl(key))
    return parseOffer(key, await page.evaluate(OFFER_JS))


async def check(page: Page, query: str, location: str) -> list[str]:
    """Vérifie les sélecteurs sur le site réel, sans rien envoyer. Renvoie les problèmes trouvés."""
    await navigate(page, searchUrl(query, location, 1))
    keys = parseSearch(await page.evaluate("document.documentElement.outerHTML"))
    if not keys:
        return ["recherche : aucune offre trouvée (cartes data-jk)"]
    if await fetchOffer(page, PREFIX + keys[0]) is None:
        return [f"fiche {keys[0]} : illisible (titre ou description absents)"]
    return []
