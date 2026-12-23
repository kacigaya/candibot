"""Candidature sur Indeed : « Postuler sur Indeed » (smartapply.indeed.com) et vérification dans « Mes emplois ».

Parcours et sélecteurs relevés sur le site le 21/12/2026, compte connecté. Si Indeed
change son formulaire, les corrections se font ici. Les étapes se reconnaissent à
leur chemin d'URL, sous `/beta/indeedapply/form/`.
"""

import asyncio
import contextlib
import re
from collections.abc import Awaitable, Callable
from pathlib import Path

from webskrap.challenges import recaptcha
from webskrap.driver.cdp import CDPPage as Page
from webskrap.driver.cdp_dom import element_action, human_click

from candibot.sites import questions
from candibot.sites.browser import (
    capture,
    clickUncovered,
    clickVisible,
    exists,
    fill,
    navigate,
    upload,
    visibleElements,
    waitFor,
)
from candibot.sites.common import ApplyResult
from candibot.sites.indeed.offers import APPLY_LINK, jobKey, offerUrl

MY_JOBS = "https://myjobs.indeed.com/applied"
AUTH = "https://secure.indeed.com/auth?hl=fr_FR&co=FR&continue=https%3A%2F%2Fmyjobs.indeed.com%2Fapplied"
EMAIL_INPUT = "input[name='__email']"
EMAIL_SUBMIT = "button[data-tn-element=auth-page-email-submit-button]"
# Compte lié à Google : Indeed propose Google, et le code par email en lien secondaire.
CODE_FALLBACK = "#auth-page-google-otp-fallback"
CODE_INPUT = "input[name=passcode]"
CODE_SUBMIT = "button[data-tn-element=otp-verify-login-submit-button]"
# Après l'envoi, la candidature met parfois plusieurs secondes à apparaître dans la liste.
LIST_DELAY_MS = 15_000
MY_JOBS_LOAD_S = 15
FORM = "/beta/indeedapply/form/"
CONTACT, PROFILE, RESUME, DOCUMENTS, QUESTIONS, DEMOGRAPHIC, REVIEW = (
    "contact-info-module",
    "profile-location",
    "resume-selection-module",
    # « Ajouter des documents pour appuyer la candidature » : lettre de motivation, parfois obligatoire.
    "resume-module",
    "questions-module",
    # « Questions d'auto-identification volontaire de l'employeur » : avis de confidentialité à approuver.
    "demographic-questions-module",
    "review-module",
)
STEPS = {CONTACT, PROFILE, RESUME, DOCUMENTS, QUESTIONS, DEMOGRAPHIC, REVIEW}
# Case obligatoire « Approuver » de l'avis de confidentialité, comme les CGU de HelloWork.
CONSENT = re.compile(r"^(approuver|j'accepte|accepter)$", re.I)
CONSENT_BOXES = """r => [...document.querySelectorAll('main input[type=checkbox]')]
  .filter(e => e.checkVisibility() && !e.checked && e.id && new RegExp(r, 'i').test((e.labels?.[0]?.innerText || '').trim()))
  .map(e => `label[for=${JSON.stringify(e.id)}]`)"""
CONTINUE = "button[data-testid=continue-button]"
SUBMIT = "button[data-testid=submit-application-button]"
CAPTCHA = "[data-testid=captcha]"
CAPTCHA_SETTLE_S = 2
CAPTCHA_BLOCKS = f"s => !!document.querySelector('{CAPTCHA}') && !!document.querySelector(s)?.disabled"
LETTER = re.compile(r"lettre de motivation|cover letter", re.I)
# Champs visibles d'une étape : chaque entrée donne son libellé, son sélecteur et son état.
FIELDS = """() => [...document.querySelectorAll(
    'main input:not([type=hidden]):not([type=file]), main select, main textarea')]
  .filter(e => e.checkVisibility())
  .map((e, i) => {
    const radio = e.type === 'radio' || e.type === 'checkbox';
    const question = radio ? (e.closest('fieldset')?.querySelector('legend')?.innerText || '')
      : (e.labels?.[0]?.innerText || e.getAttribute('aria-label') || e.placeholder || '');
    return {
      name: e.name, label: question.trim(), type: e.type,
      option: radio ? (e.labels?.[0]?.innerText || '').trim() : null,
      selector: radio ? (e.id ? `label[for=${JSON.stringify(e.id)}]` : null)
        : e.id ? '#' + CSS.escape(e.id) : e.name ? `[name=${JSON.stringify(e.name)}]`
        : (e.dataset.candibotField = i, `[data-candibot-field="${i}"]`),
      required: e.required || e.getAttribute('aria-required') === 'true' || /\s\*(\s|$)/.test(question),
      filled: radio ? e.checked : !!e.value,
      options: e.tagName === 'SELECT' ? [...e.options].map(o => [o.value, o.text.trim()]) : null,
    };
  })"""


SET_DATE = """([s, v]) => { const e = document.querySelector(s);
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(e, v);
  for (const t of ['input', 'change']) e.dispatchEvent(new Event(t, {bubbles: true})) }"""


# Listes déroulantes d'Indeed (« Pays ») : un div focusable, pas un <select>. Son texte est l'option
# choisie, ou « Sélectionnez une option » ; ses options ([role=option]) n'existent qu'une fois ouverte.
COMBOS = """() => [...document.querySelectorAll('main div[tabindex][aria-labelledby*=select-question-label]')]
  .filter(e => e.checkVisibility() && e.id)
  .map(e => ({selector: '#' + CSS.escape(e.id), value: e.innerText.trim(),
    label: (document.getElementById(e.getAttribute('aria-labelledby').split(' ')[0])?.innerText || '').trim()}))"""
OPTIONS = """() => { document.querySelectorAll('[data-candibot-option]').forEach(o => delete o.dataset.candibotOption);
  return [...document.querySelectorAll('[role=option]')].filter(o => o.checkVisibility())
  .map((o, i) => { o.dataset.candibotOption = i; return [`[data-candibot-option="${i}"]`, o.innerText.trim()] }) }"""


def _question(label: str) -> str:
    """Énoncé sans la marque « * » ni ce qu'Indeed ajoute après (« requis » après un premier essai)."""
    return re.sub(r"\s\*(\s[\s\S]*)?$", "", label).strip()


class SessionExpired(RuntimeError):
    pass


def _stepName(path: str) -> str | None:
    if not path.startswith(FORM):
        return None
    name = path.removeprefix(FORM).split("/")[0]
    return name if name in STEPS else None


async def appliedJobKeys(page: Page) -> set[str]:
    """Identifiants Indeed (`jk`) des offres listées dans « Mes emplois ».

    La liste se charge après la page : une liste encore vide au bout de `MY_JOBS_LOAD_S` est tenue
    pour vraiment vide (compte sans candidature).
    """
    await navigate(page, MY_JOBS)
    if await page.evaluate("location.hostname") != "myjobs.indeed.com":
        url = await page.evaluate("location.href")
        raise SessionExpired(f"« Mes emplois » inaccessible (session Indeed expirée ?) : {url}")
    with contextlib.suppress(TimeoutError):
        await waitFor(page, "s => !!document.querySelector(s)", 'a[href*="viewjob?jk="]', MY_JOBS_LOAD_S)
    hrefs = await page.evaluate("[...document.querySelectorAll('a[href*=\"viewjob?jk=\"]')].map(a => a.href)")
    return {m.group(1) for href in hrefs if (m := re.search(r"[?&]jk=([0-9a-f]{16})", href))}


async def signedIn(page: Page) -> bool:
    try:
        await appliedJobKeys(page)
    except SessionExpired:
        return False
    return True


async def signIn(page: Page, email: str, otp: Callable[[], Awaitable[str | None]]) -> bool:
    """Connecte le compte Indeed de `email` avec le code reçu par email, fourni par `otp`.

    Le profil navigateur garde ensuite la session. Faux si le code manque ou est refusé,
    ou si Indeed demande un mot de passe.
    """
    if await signedIn(page):
        return True
    await navigate(page, AUTH)
    await fill(page, EMAIL_INPUT, email)
    if not await clickVisible(page, EMAIL_SUBMIT):
        raise TimeoutError(EMAIL_SUBMIT)
    ready = "s => !!document.querySelector(s)?.checkVisibility()"
    await waitFor(page, f"([a, b]) => ({ready})(a) || ({ready})(b)", [CODE_INPUT, CODE_FALLBACK], 20)
    if not await page.evaluate(ready, CODE_INPUT):
        await clickVisible(page, CODE_FALLBACK)
        await waitFor(page, ready, CODE_INPUT, 20)
    code = await otp()
    if not code:
        return False
    await fill(page, CODE_INPUT, code)
    if not await clickVisible(page, CODE_SUBMIT):
        raise TimeoutError(CODE_SUBMIT)
    with contextlib.suppress(TimeoutError):
        await waitFor(page, "s => !document.querySelector(s)", CODE_INPUT, 20)
    return await signedIn(page)


async def _fillIfEmpty(page: Page, selector: str, value: str) -> None:
    if value and await page.evaluate(
        "s => {const e = document.querySelector(s); return !!e?.checkVisibility() && !e.value}", selector
    ):
        await fill(page, selector, value)


async def _fillLetter(page: Page, letter: str) -> None:
    """Remplit la lettre de motivation si une zone de texte la demande et qu'elle est vide."""
    if not letter:
        return
    for field in await page.evaluate(FIELDS):
        if LETTER.search(field["label"]) and field["selector"] and not field["filled"]:
            await fill(page, field["selector"], letter)


async def _answerQuestions(session, page: Page, answers: questions.Answers) -> tuple[str | None, list[str]]:
    """Répond aux questions de l'étape. Renvoie (libellé d'une annonce d'école, questions obligatoires vides)."""
    groups: dict[str, list[dict]] = {}
    for field in await page.evaluate(FIELDS):
        if LETTER.search(field["label"]) or not field["selector"]:
            continue
        # Boutons radio et cases d'une même question : regroupés par l'énoncé (légende du fieldset).
        choice = field["type"] in ("radio", "checkbox")
        groups.setdefault(("choix", field["label"]) if choice else field["selector"], []).append(field)
    missing = []
    for fields in groups.values():
        first = fields[0]
        # Seules les questions obligatoires reçoivent une réponse, comme sur HelloWork : une réponse
        # à une question facultative peut être refusée (« À négocier » dans un champ numérique).
        if any(f["filled"] for f in fields) or not any(f["required"] for f in fields):
            continue
        label = _question(first["label"])
        if first["type"] in ("radio", "checkbox"):
            options = [(f["selector"], f["option"]) for f in fields]
        elif first["options"] is not None:
            options = [tuple(o) for o in first["options"]]
        else:
            options = None
        value = questions.answer(label, options, answers)
        if value == questions.SCHOOL:
            return label, []
        if value is None:
            missing.append(label)
        elif first["type"] in ("radio", "checkbox"):
            await clickUncovered(session.human_click, page, value)
        elif first["options"] is not None:
            await element_action(page, "select", first["selector"], [[value]])
        else:
            day = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", value)
            if first["type"] == "date" and day:
                # WebSkrap ne remplit pas un champ date : valeur AAAA-MM-JJ posée par le setter natif,
                # puis les événements qu'écoute React.
                await page.evaluate(SET_DATE, [first["selector"], f"{day[3]}-{day[2]}-{day[1]}"])
            else:
                await fill(page, first["selector"], value)
    for combo in await page.evaluate(COMBOS):
        if not re.search(r"\s\*(\s|$)", combo["label"]) or not combo["value"].startswith("Sélectionnez"):
            continue
        label = _question(combo["label"])
        await clickUncovered(session.human_click, page, combo["selector"])
        await waitFor(
            page,
            "() => [...document.querySelectorAll('[role=option]')].some(o => o.checkVisibility())",
            [],
            10,
        )
        value = questions.answer(label, [tuple(o) for o in await page.evaluate(OPTIONS)], answers)
        if value == questions.SCHOOL:
            return label, []
        if value is None:
            await page.evaluate("() => document.activeElement?.blur()")
            missing.append(label)
        else:
            await clickUncovered(session.human_click, page, value)
    return None, missing


async def _clickContinue(page: Page) -> bool:
    if await clickVisible(page, CONTINUE):
        return True
    async with visibleElements(page, "main button") as buttons:
        for button in buttons:
            # « Examiner ma candidature » : dernière étape avant la relecture (questions démographiques).
            if await button.call(
                "function () { return ['Continuer', 'Examiner ma candidature'].includes(this.innerText.trim()) }"
            ):
                await clickUncovered(human_click, button, description="Continuer", timeout_s=15)
                return True
    return False


async def _stepReady(page: Page) -> None:
    """Attend qu'une étape du formulaire s'affiche : l'adresse du lien d'entrée charge d'abord
    une page d'attente, puis l'application monopage passe à l'étape et dessine ses boutons."""
    with contextlib.suppress(TimeoutError):
        await waitFor(
            page, "f => location.pathname.startsWith(f) && !!document.querySelector('main button')", FORM, 30
        )


async def _leftPage(page: Page, path: str) -> bool:
    try:
        await waitFor(page, "p => location.pathname !== p", path, 15)
    except TimeoutError:
        return False
    return True


async def _passCaptcha(page: Page) -> str | None:
    """Coche le reCAPTCHA qu'Indeed ajoute à certaines visites. Renvoie None si le bouton d'envoi est
    libre, sinon l'état donné par WebSkrap (`challenge` : test d'images, jamais tenté).

    WebSkrap clique sans faire défiler la page, et Indeed insère son bloc d'alerte emploi après le
    chargement, ce qui déplace la case : elle est centrée, puis la page a le temps de se poser.
    """
    if not await page.evaluate(CAPTCHA_BLOCKS, SUBMIT):
        return None
    for _ in range(2):
        await page.evaluate("s => document.querySelector(s)?.scrollIntoView({block: 'center'})", CAPTCHA)
        await asyncio.sleep(CAPTCHA_SETTLE_S)
        state = (await recaptcha.solve(page))["state"]
        with contextlib.suppress(TimeoutError):
            await waitFor(page, "s => document.querySelector(s)?.disabled === false", SUBMIT, 5)
            return None
        if state != "timeout":
            break
    return state


async def _walk(
    page: Page, session, *, screenshot: Path, letter, firstName, lastName, phone, cvPdf, answers, maxSteps
):
    """Remplit les étapes jusqu'à la revue. Renvoie None si la revue est atteinte, sinon le résultat à rendre."""
    shot = lambda suffix: screenshot.with_name(f"{screenshot.stem}-{suffix}.png")  # noqa: E731
    for step in range(1, maxSteps + 1):
        await _stepReady(page)
        path = await page.evaluate("location.pathname")
        name = _stepName(path)
        if name in (REVIEW, None):
            break
        await _fillLetter(page, letter)
        if name == CONTACT:
            await _fillIfEmpty(page, "input[name='names-first-name']", firstName)
            await _fillIfEmpty(page, "input[name='names-last-name']", lastName)
            await _fillIfEmpty(page, "input[name=phone]", phone)
        elif name == RESUME:
            if not await exists(page, "input[name=resume-selection]:checked"):
                await upload(page, "input[type=file]", cvPdf)
                await waitFor(
                    page, "s => !!document.querySelector(s)", "input[name=resume-selection]:checked", 30
                )
        elif name in (QUESTIONS, DEMOGRAPHIC):
            for consent in await page.evaluate(CONSENT_BOXES, CONSENT.pattern):
                await clickUncovered(session.human_click, page, consent)
            school, missing = await _answerQuestions(session, page, answers)
            if school:
                await capture(page, screenshot)
                return ApplyResult("rejected", f"annonce d'école : « {school} »")
            if missing:
                await capture(page, screenshot)
                return ApplyResult(
                    "needs_review", f"questions obligatoires sans réponse : {', '.join(missing)}"
                )
        await capture(page, shot(f"etape{step}"))
        if not await _clickContinue(page):
            await capture(page, screenshot)
            return ApplyResult("needs_review", "bouton « Continuer » introuvable")
        if not await _leftPage(page, path):
            error = await page.evaluate("document.querySelector('[role=alert]')?.innerText || ''")
            await capture(page, screenshot)
            return ApplyResult("needs_review", f"étape bloquée : {error.strip() or path}".splitlines()[0])
    await _stepReady(page)
    path = await page.evaluate("location.pathname")
    if _stepName(path) != REVIEW:
        await capture(page, screenshot)
        return ApplyResult("needs_review", f"étape Indeed inconnue : {path}")
    return None


async def apply(
    session,
    page: Page,
    offerId: str,
    *,
    firstName: str,
    lastName: str,
    phone: str,
    cvPdf: Path,
    letter: str,
    screenshot: Path,
    answers: questions.Answers,
    maxSteps: int = 10,
) -> ApplyResult:
    """Remplit et envoie la candidature Indeed, étape par étape.

    La preuve d'envoi est la présence de l'offre dans « Mes emplois », vérifiée
    avant (jamais deux candidatures à la même offre) et après l'envoi. Avant le
    clic final, toute erreur remonte : rien n'est parti. Après, elle donne
    `needs_review`.
    """

    def acceptDialog(params) -> None:
        # Quitter une page Indeed ouvre une boîte « beforeunload » qui bloque la page.
        asyncio.ensure_future(page.send("Page.handleJavaScriptDialog", {"accept": True}))

    page.connection.on("Page.javascriptDialogOpening", acceptDialog, session_id=page.session_id)
    clicked = False  # clic final effectué : dès lors, une erreur ne doit plus donner "failed"
    try:
        jk = jobKey(offerId)
        try:
            if jk in await appliedJobKeys(page):
                return ApplyResult("applied", "déjà dans « Mes emplois », rien de renvoyé")
        except SessionExpired:
            return ApplyResult(
                "needs_review", "compte Indeed non connecté : connectez-vous une fois (README)"
            )

        await navigate(page, offerUrl(jk))
        link = await page.evaluate(f"({APPLY_LINK})?.href ?? null")
        if not link:
            return ApplyResult("external", "pas de « Postuler sur Indeed » sur la fiche")
        await navigate(page, link)

        result = await _walk(
            page,
            session,
            screenshot=screenshot,
            letter=letter,
            firstName=firstName,
            lastName=lastName,
            phone=phone,
            cvPdf=cvPdf,
            answers=answers,
            maxSteps=maxSteps,
        )
        if result is not None:
            return result

        if await exists(page, "input[type=checkbox]:checked"):
            await element_action(page, "uncheck", "input[type=checkbox]", [])
        state = await _passCaptcha(page)
        if state:
            await capture(page, screenshot)
            return ApplyResult(
                "needs_review", f"reCAPTCHA non validé ({state}) : candidature à finir à la main"
            )
        review = await page.evaluate("location.pathname")
        async with visibleElements(page, SUBMIT) as buttons:
            if not buttons:
                await capture(page, screenshot)
                return ApplyResult("needs_review", "bouton « Déposer ma candidature » introuvable")
            clicked = True
            await clickUncovered(human_click, buttons[0], description=SUBMIT, timeout_s=15)

        with contextlib.suppress(TimeoutError):
            await waitFor(page, "p => location.pathname !== p", review, 30)
        for attempt in range(2):
            if attempt:
                await asyncio.sleep(LIST_DELAY_MS / 1000)
            if jk in await appliedJobKeys(page):
                return ApplyResult("applied", "vérifiée dans « Mes emplois »")
        await capture(page, screenshot)
        return ApplyResult("needs_review", "absente de « Mes emplois » après l'envoi")
    except Exception as exc:
        if not clicked:
            raise  # rien n'est parti : l'appelant marque l'offre "failed"
        return ApplyResult("needs_review", f"erreur après l'envoi : {exc}".splitlines()[0])
    finally:
        page.connection.off("Page.javascriptDialogOpening", acceptDialog, session_id=page.session_id)
