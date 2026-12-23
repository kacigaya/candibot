import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from datetime import datetime
from html import escape
from pathlib import Path
from sqlite3 import Row
from urllib.parse import quote

from candibot.core.config import SITES, Mail
from candibot.core.store import EXCLUDED_REASON, FOLLOW_UP_DAYS
from candibot.reports.dashboard import TIMEZONE
from candibot.sites.hellowork.application import MY_APPLICATIONS
from candibot.sites.indeed.application import MY_JOBS

CHECK_PAGES = {
    "hellowork": ("Mes candidatures", MY_APPLICATIONS),
    "indeed": ("Mes emplois", MY_JOBS),
}
CHECK_HINT = "Vérifiez avant de repostuler, pour éviter un doublon."
SECTIONS = [
    ("needs_review", "À vérifier", CHECK_HINT),
    ("external", "À faire à la main", "Postulez sur le site du recruteur avec la lettre."),
    (
        "follow_up",
        "À relancer",
        f"Envoyées il y a {FOLLOW_UP_DAYS} jours ou plus, sans réponse. Notez la suite avec la commande : "
        "remplacez « relancee » par « entretien », « refus » ou « acceptee » selon la réponse.",
    ),
    ("drafted", "Lettres prêtes, pas encore envoyées", ""),
    ("applied", "Candidatures envoyées", ""),
    ("failed", "Échecs techniques", ""),
]
ACTIONS = ("needs_review", "external", "follow_up")

INTER = "https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&display=swap"
LOGO = Path(__file__).with_name("logo.png")
MUTED = "color:#52514e;font-size:13px"
LINK = "color:#047857;font-size:15px;font-weight:600"
LETTER = "margin:8px 0 0;padding:12px;background:#f4f4f2;border-radius:6px;font-size:13px"


def _count(number: int, singular: str, plural: str) -> str:
    return f"{number} {plural if number > 1 else singular}"


def _summary(row: Row) -> str:
    score = f" · {row['score']}/10" if row["score"] is not None else ""
    return f"{row['company']} · {row['location']}{score}"


def _page(content: str) -> str:
    """Page HTML d'un email. Styles en ligne : des messageries retirent les feuilles de style.

    Inter vient de Google Fonts. Une messagerie qui bloque les polices web, comme Gmail, affiche Inter
    seulement si elle est installée, sinon la police du système.
    """
    return (
        '<!doctype html><html lang="fr"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<style>@import url("{INTER}") screen;</style></head>'
        '<body style="margin:0;background:#ffffff">'
        '<div style="max-width:600px;margin:0 auto;padding:20px 16px;color:#0b0b0b;overflow-wrap:anywhere;'
        'font:14px/1.5 Inter,system-ui,-apple-system,Segoe UI,Arial,sans-serif">'
        '<p style="margin:0 0 18px;font-size:15px;font-weight:600">'
        '<img src="cid:logo" alt="" width="40" height="40" '
        'style="vertical-align:middle;margin-right:10px;border-radius:6px">candibot</p>'
        f"{content}</div></body></html>"
    )


def _lead(text: str) -> str:
    return f'<h1 style="margin:0;font-size:17px;line-height:1.4">{escape(text)}</h1>'


def _paragraph(text: str, style: str = "") -> str:
    return f'<p style="margin:6px 0 0;{style}">{escape(text)}</p>'


def _offer(row: Row) -> str:
    title = escape(row["title"])
    if row["url"].startswith("https://"):
        title = f'<a href="{escape(row["url"])}" style="{LINK}">{title}</a>'
    else:
        title = f"<strong>{title}</strong>"
    return f'{title}<div style="{MUTED}">{escape(_summary(row))}</div>'


def _letter(letter: str) -> str:
    return f'<div style="{LETTER}">{escape(letter).replace(chr(10), "<br>")}</div>'


def recap(rows: list[Row], sent: bool, followUps: Sequence[Row] = ()) -> tuple[str, str, str]:
    """Sujet, texte et HTML du récapitulatif d'un passage, actions à faire en premier.

    `followUps` : candidatures anciennes sans réponse, à relancer.
    """
    groups = {status: [r for r in rows if r["status"] == status] for status, _, _ in SECTIONS}
    groups["follow_up"] = list(followUps)
    todo = sum(len(groups[status]) for status in ACTIONS)
    applied = _count(len(groups["applied"]), "envoyée", "envoyées")
    subject = f"candibot : {todo} à traiter, {applied}"

    lead = (
        _count(todo, "offre attend", "offres attendent") + " une action de votre part."
        if todo
        else "Aucune action de votre part."
    )
    lines, parts = [lead], [_lead(lead)]
    if not sent:
        lines.append("Simulation : rien n'a été envoyé.")
        parts.append(_paragraph(lines[-1], MUTED))
    for status, label, hint in SECTIONS:
        group = groups[status]
        if not group:
            continue
        lines += ["", f"== {label} ({len(group)}) =="]
        parts.append(
            '<h2 style="margin:24px 0 0;padding-bottom:6px;border-bottom:1px solid #e4e3df;font-size:14px">'
            f"{label} ({len(group)})</h2>"
        )
        if hint:
            lines.append(hint)
            parts.append(_paragraph(hint, MUTED))
        for r in group:
            lines += [f"- {r['title']} · {_summary(r)}", f"  {r['url']}"]
            parts.append(f'<div style="margin-top:12px">{_offer(r)}')
            notes = []
            if status == "drafted" and r["reason"]:
                notes.append((r["reason"], ""))
            if status == "follow_up":
                day = datetime.fromisoformat(r["updated_at"]).astimezone(TIMEZONE)
                notes += [
                    (f"Envoyée le {day:%d/%m/%Y}", ""),
                    (f"candibot outcome {r['id']} relancee", "font-family:monospace"),
                ]
            elif status != "applied" and r["detail"]:
                notes.append((f"Détail : {r['detail']}", ""))
            for note, style in notes:
                lines.append(f"  {note}")
                parts.append(_paragraph(note, style))
            if status in ("external", "drafted") and r["letter"]:
                lines += ["    " + line for line in r["letter"].splitlines()]
                parts.append(_letter(r["letter"]))
            parts.append("</div>")
    rejected = sum(1 for r in rows if r["status"] == "rejected")
    excluded = sum(1 for r in rows if r["reason"] == EXCLUDED_REASON)
    footer = ""
    if rejected:
        footer = _count(rejected, "offre écartée", "offres écartées")
        if excluded:
            footer += f", dont {_count(excluded, 'organisme', 'organismes')} de formation"
        footer += "."
    elif not rows and not followUps:
        footer = "Aucune nouvelle offre."
    if footer:
        lines += ["", footer]
        parts.append(_paragraph(footer, f"margin-top:24px;{MUTED}"))
    return subject, "\n".join(lines), _page("".join(parts))


def confirmation(row: Row, status: str, detail: str) -> tuple[str, str, str]:
    """Sujet, texte et HTML de l'email envoyé à la candidate après une tentative de candidature."""
    offer = f"{row['title']} · {row['company']}"
    site = SITES[row["site"]]
    name, url = CHECK_PAGES.get(row["site"], ("", ""))
    if status == "applied":
        subject = f"Candidature envoyée : {offer}"
        lead = f"Votre candidature a été envoyée sur {site}."
        intro = ""
        letterLabel = "Message envoyé au recruteur"
    else:
        subject = f"À vérifier : {offer}"
        lead = "L'envoi de cette candidature n'est pas confirmé."
        where = f"« {name} » sur {site}" if name else f"les emails reçus de {site}"
        intro = f"Consultez {where}. {CHECK_HINT}"
        letterLabel = "Message préparé pour le recruteur"
    detail = f"Détail : {detail}" if detail else ""
    reason = row["reason"] or ""

    lines = [lead, *filter(None, (intro, detail)), "", f"{row['title']} · {_summary(row)}", row["url"]]
    parts = [_lead(lead), *(_paragraph(text) for text in (intro, detail) if text)]
    if intro and url:
        lines.insert(2, url)
        parts.append(
            f'<p style="margin:14px 0 0"><a href="{url}" style="display:inline-block;padding:9px 14px;'
            'border-radius:6px;background:#047857;color:#ffffff;font-weight:600;text-decoration:none">'
            f"Ouvrir « {name} »</a></p>"
        )
    parts.append(f'<div style="margin-top:20px">{_offer(row)}</div>')
    if reason:
        lines.append(reason)
        parts.append(_paragraph(reason))
    if row["letter"]:
        lines += ["", f"{letterLabel} :", "", row["letter"]]
        parts += [_paragraph(letterLabel, "margin-top:14px;font-weight:600"), _letter(row["letter"])]
    return subject, "\n".join(lines), _page("".join(parts))


API = "https://api.agentmail.to/v0"


def send(mail: Mail, subject: str, body: str, idempotencyKey: str, html: str = "") -> str:
    """Envoie un email via AgentMail et renvoie l'identifiant du message.

    `html` s'ajoute au texte de `body`, avec le logo en pièce jointe intégrée (`cid:logo`).

    `idempotencyKey` rend l'envoi rejouable sans doublon : AgentMail renvoie le
    message d'origine pour une clé déjà vue dans les dernières 24 h.
    """
    key = os.environ.get("AGENTMAIL_API_KEY", "")
    if not (mail.enabled and key):
        raise RuntimeError("AgentMail incomplet : mail.inbox, mail.to et AGENTMAIL_API_KEY sont requis")
    payload = {"to": [mail.to], "subject": subject, "text": body}
    if html:
        payload["html"] = html
        payload["attachments"] = [
            {
                "filename": LOGO.name,
                "content_type": "image/png",
                "content_disposition": "inline",
                "content_id": "logo",
                "content": base64.b64encode(LOGO.read_bytes()).decode(),
            }
        ]
    request = urllib.request.Request(
        f"{API}/inboxes/{quote(mail.inbox, safe='@.')}/messages/send",
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            # AgentMail n'accepte que A-Z a-z 0-9 - . _ ~ (un horodatage ISO contient « : » et « + »).
            "Idempotency-Key": re.sub(r"[^A-Za-z0-9._~-]", "", idempotencyKey),
        },
        method="POST",
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)["message_id"]
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 2:
                # Limite de débit : AgentMail indique l'attente dans Retry-After.
                time.sleep(float(exc.headers.get("Retry-After", "1")) * 2**attempt)
                continue
            detail = exc.read().decode(errors="replace")[:300]
            raise RuntimeError(f"AgentMail {exc.code} : {detail}") from None
    raise AssertionError("unreachable")
