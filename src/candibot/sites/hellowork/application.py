"""Candidature sur HelloWork : formulaire en plusieurs étapes et vérification de l'envoi.

Sélecteurs relevés sur le site le 22/10/2026. Si HelloWork change son formulaire,
les corrections se font ici. `candibot check` vérifie ces sélecteurs sans rien envoyer.
"""

import asyncio
import contextlib
import json
import re
from collections.abc import Awaitable, Callable
from pathlib import Path

from webskrap import WebSkrapSession
from webskrap.driver.cdp import CDPPage as Page
from webskrap.driver.cdp_dom import Frame, element_action, human_click, query_elements

from candibot.sites import questions
from candibot.sites.browser import (
    capture,
    clickUncovered,
    clickVisible,
    exists,
    fill,
    navigate,
    settleForm,
    upload,
    visibleElements,
    waitFor,
)
from candibot.sites.common import ApplyResult
from candibot.sites.hellowork.offers import BASE, EXTERNAL, dismissCookies, fetchOffer, parseSearch, searchUrl

# Fiche encore en ligne mais offre close : plus de bouton « Postuler ».
EXPIRED = re.compile(r"offre (n'est plus|a expiré|expirée)|plus disponible", re.I)
# Zone de candidature de la fiche. Toute action y est confinée : hors de cette
# zone, HelloWork propose des boutons « postuler en un clic » à d'autres offres.
APPLY = "#postuler"
LETTER_MAX = 2900  # au-delà, HelloWork tronque le message au recruteur
# Étape de validation de l'adresse email : code à 6 chiffres envoyé par HelloWork
# à la première candidature (création du compte).
OTP_STEP = re.compile(r"saisissez le code", re.I)
FAILED_CARD = re.compile(r"^\s*en erreur\s*$", re.I | re.M)
ALREADY_SENT = re.compile(r"vous avez déjà postulé à cette offre", re.I)
STEP_BUTTON = f"{APPLY} button[type=submit], {APPLY} button[data-cy='submitButton']"
STEP_READY = f"""s => !document.querySelector('{APPLY}')
  || [...document.querySelectorAll(s)].some(e => e.checkVisibility())"""


# Boutons flottants « Analyser mon CV / Résumer l'offre », fixés en bas à droite : ils recouvrent
# les champs du formulaire qui défilent dessous (case des CGU, lien du message).
COACH = "[data-update-turbo-src-turbo-frame-id-value='coach-panel-frame']"


async def hideCoach(page: Page) -> None:
    await page.evaluate(
        "s => document.querySelectorAll(s).forEach(e => e.style.setProperty('display', 'none', 'important'))",
        COACH,
    )


async def openApplication(page: Page) -> None:
    selector = "[data-cy='applyButtonHeader']"
    if not await clickVisible(page, selector):
        raise TimeoutError(selector)
    await waitFor(page, "s => !!document.querySelector(s)", f"{APPLY} [data-cy='submitButton']")
    await hideCoach(page)


async def _answerQuestions(page: Page, submit, answers: questions.Answers) -> str | None:
    """Répond aux questions obligatoires vides du formulaire de `submit`, et au téléphone : HelloWork
    l'exige parfois dans une étape à part sans le marquer obligatoire, et réaffiche l'étape s'il manque.

    Renvoie le libellé de la question si elle trahit une annonce d'école, sinon None.
    Les questions inconnues restent vides : `_blockingFields` les signalera.
    """
    fields = await submit.call(
        """function () { const b = this;
            const phone = e => /t[ée]l[ée]phone/i.test(`${e.labels?.[0]?.innerText || ''} ${e.placeholder || ''}`);
            return b.form ? [...b.form.elements].filter(e => (e.required || phone(e)) && e.offsetParent !== null
                && !e.value && (e.tagName === 'SELECT' || ['text', 'number', 'tel'].includes(e.type)))
            .map(e => ({
                name: e.name,
                label: ((e.labels && e.labels[0] && e.labels[0].innerText) || e.getAttribute('aria-label') || '').trim(),
                options: e.tagName === 'SELECT' ? [...e.options].map(o => [o.value, o.text.trim()]) : null,
            })) : [] }"""
    )
    for field in fields:
        options = [tuple(o) for o in field["options"]] if field["options"] is not None else None
        value = questions.answer(field["label"], options, answers)
        if value == questions.SCHOOL:
            return field["label"]
        if value is None or not field["name"]:
            continue
        target = f"{APPLY} [name={json.dumps(field['name'])}]"
        if options is None:
            await fill(page, target, value)
        else:
            await element_action(page, "select", target, [[value]])
    return None


async def _fillIfEmpty(page: Page, selector: str, value: str) -> None:
    target = f"{APPLY} {selector}"
    if await page.evaluate(
        "s => {const e = document.querySelector(s); return e?.checkVisibility() && !e.value}", target
    ):
        await fill(page, target, value)


async def _blockingFields(submit) -> list[str]:
    """Champs obligatoires visibles et vides du formulaire de `submit`.

    On ne soumet jamais une étape incomplète : `form.elements` inclut aussi les
    champs rattachés par l'attribut `form=`, comme le fait HelloWork.
    """
    # Les cases à cocher sont masquées et stylées via leur <label> : un champ
    # compte comme visible si lui-même ou l'un de ses labels l'est.
    return await submit.call(
        """function () { const b = this; return b.form ? [...b.form.elements].filter(e => e.required
                && (e.offsetParent !== null || [...(e.labels || [])].some(l => l.offsetParent !== null))
                && (e.type === 'checkbox' || e.type === 'radio' ? !e.checked : !e.value))
            .map(e => e.name || e.id) : ['(bouton hors formulaire)'] }"""
    )


async def _enterCode(page: Page, code: str) -> None:
    """Saisit le code dans les cases de l'étape de validation.

    HelloWork affiche une case par chiffre et valide seul au 6ᵉ : on tape dans la
    première case vide et le focus avance. « Valider » ne sert que si la
    validation automatique n'a pas eu lieu.
    """
    if not re.fullmatch(r"\d{6}", code):
        raise ValueError(f"code invalide : {code!r}")
    if not await clickVisible(
        page, f"{APPLY} :is([data-cy='otp-input-1'], input[aria-label='Chiffre 1 du code'])"
    ):
        raise RuntimeError("Champ de validation introuvable")
    for digit in code:
        await page.send("Input.insertText", {"text": digit})
        await asyncio.sleep(0.15)
    await asyncio.sleep(3)
    async with query_elements(
        Frame(page, page, ""),
        """() => [...document.querySelectorAll('#postuler button')]
        .filter(b => b.checkVisibility() && !b.disabled && b.innerText.trim() === 'Valider')""",
    ) as buttons:
        if len(buttons) == 1:
            await human_click(buttons[0], description="Valider", timeout_s=10)
    await settleForm(page)


MY_APPLICATIONS = f"{BASE}/fr-fr/candidat/mes-candidatures.html"


# Après l'envoi, la candidature met parfois plusieurs secondes à apparaître dans la liste.
LIST_DELAY_MS = 15_000
# Mots trop courants pour identifier une entreprise à eux seuls.
COMPANY_NOISE = {
    "groupe",
    "group",
    "sarl",
    "sasu",
    "france",
    "paris",
    "entreprise",
    "societe",
    "société",
    "alternance",
    "services",
    "sas",
    "sa",
}


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def _compact(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())


def _sameCompany(company: str, shown: str) -> bool:
    """Vrai si le nom affiché sur la carte désigne l'entreprise de la fiche.

    La fiche et la liste ne donnent pas toujours le même nom : « Lelu France » devient
    « SARL LE LU », « Groupe ONET » devient « Onet Airport Services ». On retire les mots
    courants (forme juridique, pays…), puis on colle le reste sans espaces ni ponctuation :
    l'un des deux noms doit contenir l'autre en entier (4 lettres au moins, sinon égalité
    stricte). Un mot partagé ne suffit pas :
    « Orange Business » n'est pas « Business & Decision ».
    """

    def core(name: str) -> str:
        return "".join(w for w in map(_compact, name.split()) if w not in COMPANY_NOISE)

    mine, theirs = core(company), core(shown)
    if not mine or not theirs:
        return False
    # Un nom court se retrouve partout (« AI » dans « Mistral AI ») : il doit être identique.
    shorter, longer = sorted((mine, theirs), key=len)
    return shorter == longer or (len(shorter) >= 4 and shorter in longer)


def isListed(cards: list[str], title: str, company: str) -> bool:
    """Vrai si une carte de « Mes candidatures » porte ce titre, suivi de cette entreprise.

    La liste n'affiche pas l'identifiant de l'offre. Une carte donne, ligne par ligne,
    le statut, le titre, l'entreprise, le lieu, puis la date (relevé le 22/10/2026) :
    le titre doit être une ligne entière, et l'entreprise la ligne suivante. Les offres
    anonymes n'y montrent pas de nom d'entreprise, d'où la comparaison sur le seul titre.
    """
    title = _norm(title)
    anonymous = _norm(company) in ("", "entreprise anonyme")
    for card in cards:
        lines = [_norm(line) for line in card.splitlines() if line.strip()]
        for i, line in enumerate(lines):
            if line != title:
                continue
            shown = lines[i + 1] if i + 1 < len(lines) else ""
            if anonymous or _sameCompany(company, shown):
                return True
    return False


class SessionExpired(RuntimeError):
    pass


async def myApplications(page: Page) -> dict[str, str]:
    """Cartes de « Mes candidatures » (première page, les 10 plus récentes) : lien de détail, propre à
    chaque candidature, et texte."""
    await navigate(page, MY_APPLICATIONS)
    if not await page.evaluate("location.pathname.endsWith('/candidat/mes-candidatures.html')"):
        url = await page.evaluate("location.href")
        raise SessionExpired(f"« Mes candidatures » inaccessible (session HelloWork expirée ?) : {url}")
    return await page.evaluate(
        """Object.fromEntries([...document.querySelectorAll("a[href*='/candidat/mes-candidatures/']")].map(a => {
            let card = a;
            while (card.parentElement && card.innerText.trim().length < 40) card = card.parentElement;
            return [a.getAttribute('href'), card.innerText];
        }))""",
    )


async def apply(
    session: WebSkrapSession,
    page: Page,
    url: str,
    *,
    title: str,
    company: str,
    firstName: str,
    lastName: str,
    email: str,
    cvPdf: Path,
    letter: str,
    screenshot: Path,
    answers: questions.Answers,
    otp: Callable[[], Awaitable[str | None]] | None = None,
    maxSteps: int = 4,
) -> ApplyResult:
    """Remplit et soumet le formulaire HelloWork, étape par étape.

    La preuve d'envoi est une nouvelle carte au même titre et à la même entreprise dans
    « Mes candidatures ». Une entreprise publie parfois plusieurs offres au même titre :
    une carte déjà présente ne suffit pas. Une carte « En erreur » n'a pas abouti. HelloWork refuse une deuxième candidature à la
    même offre (« Vous avez déjà postulé à cette offre »), ce qui donne aussi `applied`.
    S'arrête en `needs_review` dès qu'une étape contient un champ obligatoire
    inconnu ou que l'envoi n'est pas vérifiable : mieux vaut une candidature à
    finir à la main qu'une candidature envoyée incomplète ou en double.

    `otp` fournit le code de validation email quand HelloWork le demande. Sans
    lui, cette étape arrête la candidature en `needs_review`.
    """
    if len(letter) > LETTER_MAX:
        return ApplyResult(
            "needs_review", f"lettre de {len(letter)} caractères, HelloWork coupe à {LETTER_MAX}"
        )
    try:
        before = set(await myApplications(page))
    except SessionExpired:
        before = set()  # pas encore de compte connecté : la première candidature le créera

    await navigate(page, url)
    await dismissCookies(page)
    content = await page.evaluate("document.documentElement.outerHTML")
    if EXTERNAL.search(content):
        return ApplyResult("external", "candidature sur le site du recruteur ou d'un partenaire")
    if not await exists(page, "[data-cy='applyButtonHeader']") and EXPIRED.search(content):
        return ApplyResult("rejected", "offre expirée")

    try:
        await openApplication(page)

        # Profil déjà connecté : HelloWork pré-remplit ou masque ces champs.
        await _fillIfEmpty(page, "input[name='Firstname']", firstName)
        await _fillIfEmpty(page, "input[name='LastName']", lastName)
        await _fillIfEmpty(page, "input[name='Email']", email)

        resume = f"{APPLY} input[name='JweHashResume']"
        if await exists(page, resume) and not await page.evaluate(
            "s => document.querySelector(s).value", resume
        ):
            await upload(page, f"{APPLY} input[name='upload']", cvPdf)
            await waitFor(page, "s => !!document.querySelector(s)?.value", resume, 30)

        if letter:
            if not await exists(page, f"{APPLY} #cover-letter-collapse-funnel:checked"):
                toggle = f"{APPLY} label[for='cover-letter-collapse-funnel']"
                await clickUncovered(session.human_click, page, toggle)
            await fill(page, f"{APPLY} textarea[name='MotivationLetter']", letter)

        cgu = f"{APPLY} input[name='HasAcceptedCGU']"
        if await exists(page, cgu):
            await clickUncovered(element_action, page, "check", cgu, [])
    except Exception:
        with contextlib.suppress(Exception):
            await capture(page, screenshot)  # rien n'est parti : la capture montre ce qui a bloqué
        raise

    shot = lambda suffix: screenshot.with_name(f"{screenshot.stem}-{suffix}.png")  # noqa: E731
    clicked = 0  # étapes soumises : dès la première, une erreur ne doit plus donner "failed"
    try:
        for step in range(1, maxSteps + 1):
            await hideCoach(page)
            # Chaque étape a son bouton (« Continuer », « Postuler », « Envoyer ma candidature »).
            selector = STEP_BUTTON
            async with visibleElements(page, selector) as buttons:
                if not buttons:
                    break
                submit = buttons[0]
                school = await _answerQuestions(page, submit, answers)
                if school:
                    await capture(page, screenshot)
                    return ApplyResult("rejected", f"annonce d'école : « {school} »")
                missing = await _blockingFields(submit)
                if missing:
                    await capture(page, screenshot)
                    return ApplyResult("needs_review", f"étape {step} : champs obligatoires vides {missing}")
                await capture(page, shot(f"etape{step}-avant"))
                if not await submit.call("function () {return this.isConnected && !this.disabled}"):
                    return ApplyResult("needs_review", "bouton de candidature indisponible")
                clicked = step
                await clickUncovered(human_click, submit, description=selector, timeout_s=15)
            await settleForm(page)
            with contextlib.suppress(TimeoutError):
                await waitFor(page, STEP_READY, STEP_BUTTON, 10)
            await capture(page, shot(f"etape{step}-apres"))
            if ALREADY_SENT.search(await page.evaluate("document.body.innerText")):
                return ApplyResult("applied", "HelloWork : « Vous avez déjà postulé à cette offre »")
            # Page entière : après l'envoi, HelloWork quitte la fiche et la zone n'existe plus.
            if OTP_STEP.search(await page.evaluate("document.body.innerText")):
                screenshot.with_suffix(".html").write_text(
                    await page.evaluate("document.querySelector('#postuler')?.innerHTML || ''"),
                    encoding="utf-8",
                )
                code = await otp() if otp else None
                if not code:
                    await capture(page, screenshot)
                    return ApplyResult("needs_review", "code de validation HelloWork demandé, non saisi")
                await _enterCode(page, code)
                await capture(page, shot(f"etape{step}-code"))
                if OTP_STEP.search(await page.evaluate("document.body.innerText")):
                    return ApplyResult("needs_review", "code de validation refusé ou expiré")
        await capture(page, screenshot)
        for attempt in range(2):
            if attempt:
                await asyncio.sleep(LIST_DELAY_MS / 1000)
            cards = await myApplications(page)
            new = [text for link, text in cards.items() if link not in before]
            if FAILED_CARD.search("\n".join(card for card in new if isListed([card], title, company))):
                return ApplyResult(
                    "needs_review", "« En erreur » dans « Mes candidatures » : voir son détail"
                )
            if isListed(new, title, company):
                return ApplyResult("applied", f"vérifiée dans « Mes candidatures » après {clicked} étape(s)")
    except Exception as exc:
        if not clicked:
            with contextlib.suppress(Exception):
                await capture(page, screenshot)
            raise  # rien n'est parti : l'appelant marque l'offre "failed"
        return ApplyResult("needs_review", f"erreur après l'étape {clicked} : {exc}".splitlines()[0])
    return ApplyResult("needs_review", "absente de « Mes candidatures » après l'envoi")


async def check(page: Page, query: str, location: str, contracts: tuple[str, ...]) -> list[str]:
    """Vérifie les sélecteurs sur le site réel, sans rien envoyer. Renvoie les problèmes trouvés.

    Lit une page de résultats, puis la première fiche à candidature HelloWork
    parmi les 5 premières, et ouvre son formulaire sans le soumettre.
    """
    await navigate(page, searchUrl(query, location, contracts, 1))
    await dismissCookies(page)
    ids = parseSearch(await page.evaluate("document.documentElement.outerHTML"))
    if not ids:
        return ["recherche : aucune offre trouvée (data-id-storage-item-id)"]
    problems = []
    for offerId in ids[:5]:
        offer = await fetchOffer(page, offerId)
        if offer is None:
            problems.append(f"fiche {offerId} : illisible (ni JSON-LD JobPosting, ni repli HTML)")
            continue
        if not offer.onSite:
            continue
        try:
            await openApplication(page)
        except TimeoutError:
            return [*problems, f"fiche {offerId} : formulaire introuvable ({APPLY} [data-cy='submitButton'])"]
        if not await exists(page, f"{APPLY} textarea[name='MotivationLetter']"):
            problems.append(f"fiche {offerId} : champ du message absent (textarea[name='MotivationLetter'])")
        return problems
    return [*problems, f"aucune candidature sur HelloWork parmi les offres {', '.join(ids[:5])}"]
