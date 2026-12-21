"""Types et outils partagés par les sites d'offres."""

import html
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Offer:
    id: str
    url: str
    title: str
    company: str
    location: str
    description: str
    onSite: bool  # candidature possible par candibot, sans passer par le site du recruteur
    site: str = "hellowork"  # clé de config.SITES


@dataclass(frozen=True)
class ApplyResult:
    status: str  # applied | needs_review | external | rejected (annonce d'école, offre expirée) | failed
    detail: str


def htmlText(fragment: str) -> str:
    """HTML de description -> texte brut lisible."""
    fragment = re.sub(r"<br\s*/?>|</p>|</li>|</h\d>", "\n", fragment, flags=re.I)
    fragment = re.sub(r"<li[^>]*>", "- ", fragment, flags=re.I)
    fragment = html.unescape(re.sub(r"<[^>]+>", "", fragment))
    lines = "\n".join(line.strip() for line in fragment.splitlines())
    return re.sub(r"\n{3,}", "\n\n", lines).strip()
