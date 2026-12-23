"""Parcours `indeed.application.apply` dans un vrai Chromium, contre des pages Indeed simulées.

Les requêtes vers Indeed sont interceptées : aucun accès réseau. Les étapes reprennent
les chemins et sélecteurs relevés sur le site (voir sites/indeed/application.py).
"""

import asyncio
import json
from urllib.parse import urlparse

import pytest
from browser_fixture import simulatedBrowser

from candibot.core.store import Store
from candibot.pipeline import sending
from candibot.sites.common import ApplyResult, Offer
from candibot.sites.indeed import application
from candibot.sites.indeed.offers import SITE, offerUrl
from candibot.sites.questions import Answers

JK = "0123456789abcdef"
TITLE, COMPANY = "Chargé de Communication H/F", "ACME"
ANSWERS = Answers("Madame", "immédiate", 1867.02, "100 % du SMIC", "06 12 34 56 78")
FORM = "/beta/indeedapply/form/"


def page(body: str) -> str:
    # Quitter une étape ouvre une boîte « beforeunload » : l'application doit la fermer.
    # Les saisies passent à l'étape suivante par sessionStorage, la revue les renvoie.
    return f"""<html><body><script>
window.onbeforeunload = () => 'Quitter ?';
addEventListener('pagehide', () => {{
  const kept = JSON.parse(sessionStorage.getItem('kept') || '{{}}');
  for (const i of document.querySelectorAll('input[name]:not([type=radio]):not([type=file])')) kept[i.name] = i.value;
  sessionStorage.setItem('kept', JSON.stringify(kept));
}});
</script><main>{body}</main></body></html>"""


def continueTo(step: str) -> str:
    return (
        f"""<button data-testid="continue-button" onclick="location.href='{FORM}{step}'">Continuer</button>"""
    )


CONTACT = page(
    """<input name="names-first-name" value="Maxime">
    <input name="names-last-name" value="NOM">
    <input name="phone" type="tel">"""
    + continueTo("profile-location")
)
PROFILE = page('<input name="postcode">' + continueTo("resume-selection-module/resume-selection"))
RESUME = page(
    """<input type="radio" name="resume-selection" id="cv" checked><label for="cv">cv.pdf</label>
    <input type="file" accept=".pdf">"""
    + continueTo("questions-module/questions/1")
)
QUESTIONS = page(
    """<label for="tel">Quel est votre numéro de téléphone ? *</label>
    <input id="tel" name="q_1" type="text" required>
    <fieldset><legend>Vous pouvez faire le trajet ?</legend>
    <input type="radio" id="oui" name="q_2" value="oui"><label for="oui">Oui, je peux faire le trajet.</label>
    <input type="radio" id="non" name="q_2" value="non"><label for="non">Non</label></fieldset>"""
    + continueTo("review-module")
)
REVIEW = page(
    """<input type="checkbox" id="alerts" name="jobAlerts" checked><label for="alerts">Alertes e-mail</label>
    <button data-testid="submit-application-button" onclick="
      const values = {...JSON.parse(sessionStorage.getItem('kept') || '{}'),
        jobAlerts: document.getElementById('alerts').checked};
      fetch('/beta/indeedapply/submit', {method: 'POST', body: JSON.stringify(values)})
        .then(() => history.pushState({}, '', '/beta/indeedapply/done'))">Déposer ma candidature</button>"""
)
DEMOGRAPHIC = page(
    """<p>Vous déclarez avoir lu l'avis de confidentialité. *</p>
    <input type="checkbox" id="ok" required><label for="ok">Approuver</label>
    <button onclick="if (ok.checked) location.href='/beta/indeedapply/form/review-module'">Examiner ma candidature</button>"""
)
DOCUMENTS = page(
    """<textarea placeholder="Rédigez votre lettre de motivation…"></textarea>
    <button data-testid="continue-button" onclick="if (document.querySelector('textarea').value)
      { sessionStorage.setItem('kept', JSON.stringify({...JSON.parse(sessionStorage.getItem('kept') || '{}'),
        coverLetter: document.querySelector('textarea').value}));
        location.href = '/beta/indeedapply/form/review-module' }">Continuer</button>"""
)
STEPS = {
    FORM + "resume-module/additional-documents": DOCUMENTS,
    FORM + "demographic-questions-module/demographic-questions/1": DEMOGRAPHIC,
    FORM + "contact-info-module": CONTACT,
    FORM + "profile-location": PROFILE,
    FORM + "resume-selection-module/resume-selection": RESUME,
    FORM + "questions-module/questions/1": QUESTIONS,
    FORM + "review-module": REVIEW,
}
OFFER = f"""<html><body>
<div data-testid="primary-apply-action">
  <div aria-hidden="true"><a href="https://smartapply.indeed.com/autre-offre"></a></div>
  <a href="https://smartapply.indeed.com{FORM}contact-info-module" target="_blank">Postuler sur Indeed</a>
</div></body></html>"""
EXTERNAL_OFFER = """<html><body>
<div data-testid="primary-apply-action"><button>Continuer pour postuler</button></div>
</body></html>"""


@pytest.fixture(autouse=True)
def shortEmptyList(monkeypatch):
    monkeypatch.setattr(application, "MY_JOBS_LOAD_S", 3)


def runApply(
    tmp_path, *, offerHtml=OFFER, questionsBody=QUESTIONS, listed=False, signedIn=True, answers=ANSWERS
):
    """Lance `apply` sur l'offre simulée. Renvoie le résultat, les envois reçus et les étapes visitées."""
    posts: list[dict] = []
    visits: list[str] = []
    steps = {**STEPS, FORM + "questions-module/questions/1": questionsBody}

    def route(url, request):
        if request["method"] == "POST":
            posts.append(json.loads(request["postData"]))
            return "{}"
        if url.netloc == "myjobs.indeed.com":
            if not signedIn:
                return '<script>location.replace("https://secure.indeed.com/auth")</script>'
            card = f'<a href="https://fr.indeed.com/viewjob?jk={JK}">{TITLE}</a>'
            return f"<html><body>{card if listed or posts else ''}</body></html>"
        if url.netloc == "fr.indeed.com" and url.path == "/viewjob":
            return offerHtml
        if url.netloc == "smartapply.indeed.com":
            visits.append(url.path)
            return steps.get(url.path, "<html><body>Étape inconnue</body></html>")
        return "<html><body></body></html>"

    def handle(request):
        body = route(urlparse(request["url"]), request)
        # Sans icône déclarée, Chrome demande /favicon.ico : une requête annulée par la
        # navigation suivante fait échouer le faux serveur à la fermeture du test.
        return (
            body.replace("<html>", '<html><head><link rel="icon" href="data:,"></head>', 1) if body else body
        )

    async def main():
        async with simulatedBrowser(handle) as (session, page):
            return await application.apply(
                session,
                page,
                f"indeed-{JK}",
                firstName="Maxime",
                lastName="NOM",
                phone="0612345678",
                cvPdf=tmp_path / "cv.pdf",
                letter="Bonjour,\nMaxime NOM",
                screenshot=tmp_path / "1.png",
                answers=answers,
            )

    return asyncio.run(main()), posts, visits


def testApplyFillsEveryStepAndChecksMyJobs(tmp_path, monkeypatch):
    monkeypatch.setattr(application, "LIST_DELAY_MS", 0)
    result, posts, visits = runApply(tmp_path)
    assert result.status == "applied", result.detail
    assert len(posts) == 1  # le bouton final n'a été cliqué qu'une fois
    sent = posts[0]
    assert sent["names-first-name"] == "Maxime" and sent["phone"] == "0612345678"
    assert sent["q_1"] == "0612345678"  # question téléphone : réponse de la config
    assert sent["jobAlerts"] is False


def testApplyAnswersRequiredQuestionsOnlyAndApprovesPrivacyNotice(tmp_path, monkeypatch):
    import dataclasses

    monkeypatch.setattr(application, "LIST_DELAY_MS", 0)
    question = page(
        """<label for="s">Quel est votre salaire mensuel actuel (brut mensuel) ?</label>
        <input id="s" name="q_salaire" type="text">
        <label for="e">De combien d'années d'expérience en Restauration disposez-vous ? *</label>
        <input id="e" name="q_3" type="text" required>
        <fieldset><legend>Êtes-vous en mesure de faire le trajet jusqu'à Bordeaux ? *</legend>
        <input type="radio" id="oui" name="q_4" value="oui"><label for="oui">Oui, je peux faire le trajet.</label>
        <input type="radio" id="non" name="q_4" value="non"><label for="non">Non</label></fieldset>
        <button data-testid="continue-button" onclick="if (oui.checked)
          location.href='/beta/indeedapply/form/demographic-questions-module/demographic-questions/1'">Continuer</button>"""
    )
    answers = dataclasses.replace(ANSWERS, experience=(("restauration", 2),), commute="Oui")
    result, posts, _ = runApply(tmp_path, questionsBody=question, answers=answers)
    assert result.status == "applied", result.detail
    assert posts[0]["q_3"] == "2" and posts[0]["q_salaire"] == ""


def testApplyAnswersCheckboxGroupsCustomQuestionsAndDates(tmp_path, monkeypatch):
    import dataclasses

    monkeypatch.setattr(application, "LIST_DELAY_MS", 0)
    question = page(
        """<fieldset><legend>Sous quel délai êtes-vous disponible pour prendre le poste ? *<br>requis</legend>
        <input type="checkbox" id="d1" name="q_5"><label for="d1">Immédiatement</label>
        <input type="checkbox" id="d2" name="q_6"><label for="d2">Dans 1 mois</label></fieldset>
        <fieldset><legend>Avez-vous déjà managé des équipes? *</legend>
        <input type="radio" id="m1" name="q_7" value="oui"><label for="m1">Oui</label>
        <input type="radio" id="m2" name="q_7" value="non"><label for="m2">Non</label></fieldset>
        <label for="j">A partir de quand pouvez-vous intégrer l'équipe ? *</label>
        <input id="j" name="q_8" type="date" required>
        <span id="single-select-question-label-pays">Pays *</span>
        <div tabindex="0" id="pays" aria-labelledby="single-select-question-label-pays"
          onclick="liste.hidden = false">Sélectionnez une option</div>
        <ul id="liste" role="listbox" hidden>
          <li role="option" onclick="pays.textContent = 'Belgique'; liste.hidden = true">Belgique</li>
          <li role="option" onclick="pays.textContent = 'France'; liste.hidden = true">France</li></ul>
        <button data-testid="continue-button" onclick="if (d1.checked && !d2.checked && m1.checked && pays.textContent === 'France')
          location.href='/beta/indeedapply/form/review-module'">Continuer</button>"""
    )
    custom = (("managé des équipes", "Oui"), ("à partir de quand", "22/12/2026"), ("pays", "France"))
    result, posts, _ = runApply(
        tmp_path, questionsBody=question, answers=dataclasses.replace(ANSWERS, custom=custom)
    )
    assert result.status == "applied", result.detail
    assert posts[0]["q_8"] == "2026-12-22"


def runCaptcha(tmp_path, monkeypatch, state):
    visible = []

    async def solve(page):
        visible.append(
            await page.evaluate(
                "(() => { const r = document.querySelector('[data-testid=captcha]').getBoundingClientRect();"
                " return r.top >= 0 && r.bottom <= innerHeight })()"
            )
        )
        if state == "checked" or len(visible) == 2:
            await page.evaluate(
                "document.querySelector('[data-testid=submit-application-button]').disabled = false"
            )
        return {"provider": "reCAPTCHA", "state": state}

    monkeypatch.setattr(application.recaptcha, "solve", solve)
    monkeypatch.setattr(application, "CAPTCHA_SETTLE_S", 0)
    monkeypatch.setattr(application, "LIST_DELAY_MS", 0)
    monkeypatch.setitem(
        STEPS,
        FORM + "review-module",
        REVIEW.replace(
            '<button data-testid="submit-application-button"',
            '<div style="height:3000px"></div><div data-testid="captcha">case</div>'
            '<button disabled data-testid="submit-application-button"',
        ),
    )
    result, posts, _ = runApply(tmp_path)
    assert all(visible)
    return result, posts, len(visible)


def testApplyTicksTheCaptchaThenSends(tmp_path, monkeypatch):
    result, posts, tries = runCaptcha(tmp_path, monkeypatch, "checked")
    assert result.status == "applied", result.detail
    assert len(posts) == 1 and tries == 1


def testApplyTicksTheCaptchaAgainAfterAMissedClick(tmp_path, monkeypatch):
    result, posts, tries = runCaptcha(tmp_path, monkeypatch, "timeout")
    assert result.status == "applied", result.detail
    assert len(posts) == 1 and tries == 2


def testApplyStopsBeforeSendingWhenTheCaptchaAsksForImages(tmp_path, monkeypatch):
    result, posts, tries = runCaptcha(tmp_path, monkeypatch, "challenge")
    assert result.status == "needs_review" and "challenge" in result.detail
    assert posts == [] and tries == 1


def testApplyWritesTheLetterWhenADocumentStepAsksForIt(tmp_path, monkeypatch):
    monkeypatch.setattr(application, "LIST_DELAY_MS", 0)
    question = page("<p>Aucune question</p>" + continueTo("resume-module/additional-documents"))
    result, posts, _ = runApply(tmp_path, questionsBody=question)
    assert result.status == "applied", result.detail
    assert posts[0]["coverLetter"] == "Bonjour,\nMaxime NOM"


def testApplyReportsUnknownRequiredQuestion(tmp_path):
    question = page(
        """<label for="e">De combien d'années d'expérience en Restauration disposez-vous ? *</label>
        <input id="e" name="q_3" type="text" required>"""
        + continueTo("review-module")
    )
    result, posts, _ = runApply(tmp_path, questionsBody=question)
    assert result.status == "needs_review" and "Restauration" in result.detail
    assert posts == []


def testApplyRejectsSchoolQuestion(tmp_path):
    question = page(
        """<label for="c">Souhaitez-vous rejoindre le CFA ?</label>
        <input id="c" name="q_9" type="text" required>"""
    )
    result, posts, _ = runApply(tmp_path, questionsBody=question)
    assert result.status == "rejected" and "CFA" in result.detail
    assert posts == []


def testApplySkipsOfferAlreadyInMyJobs(tmp_path):
    result, posts, visits = runApply(tmp_path, listed=True)
    assert result.status == "applied" and "déjà" in result.detail
    assert visits == [] and posts == []


def testApplySkipsOffersWithoutIndeedApply(tmp_path):
    result, posts, visits = runApply(tmp_path, offerHtml=EXTERNAL_OFFER)
    assert result.status == "external"
    assert visits == [] and posts == []


def testApplyNeedsSignedInAccount(tmp_path):
    result, posts, visits = runApply(tmp_path, signedIn=False)
    assert result.status == "needs_review" and "connectez-vous" in result.detail
    assert posts == [] and visits == []


def testAppliedJobKeysWaitsForTheLateList():
    late = f"""<html><head><link rel="icon" href="data:,"></head><body><script>setTimeout(() => {{
      document.body.innerHTML = '<a href="https://fr.indeed.com/viewjob?jk={JK}">Offre</a>' }}, 1500)</script>
      </body></html>"""

    async def main():
        async with simulatedBrowser(lambda request: late) as (_, page):
            return await application.appliedJobKeys(page)

    assert asyncio.run(main()) == {JK}


def testSendRoutesIndeedOffersToTheApplication(tmp_path, monkeypatch):
    store = Store(tmp_path / "db.sqlite")
    offer = Offer(
        id=f"indeed-{JK}",
        url=offerUrl(JK),
        title=TITLE,
        company=COMPANY,
        location="Paris",
        description="",
        onSite=True,
        site=SITE,
    )
    store.add(offer)
    store.scored(offer.id, 9, "bon profil", "Bonjour", minScore=7)
    sent = []

    async def fakeApply(session, page, offerId, **kwargs):
        sent.append((session, page, offerId, kwargs["phone"]))
        return ApplyResult("applied", "confirmée")

    monkeypatch.setattr(sending.indeedApplication, "apply", fakeApply)
    monkeypatch.setattr(sending, "notify", lambda *args: None)
    cfg = type("Cfg", (), {})()
    cfg.dataDir = tmp_path
    cfg.search = type("Search", (), {"sites": (SITE,), "maxApplications": 5, "pauseSeconds": (0, 0)})()
    cfg.candidate = type("C", (), {"firstName": "A", "lastName": "B", "email": "e", "cvPdf": None})()
    cfg.answers = type("A", (), {"phone": "0600000000"})()
    asyncio.run(sending.sendApplications(None, None, cfg, store, indeed=("session Indeed", "onglet Indeed")))
    assert sent == [("session Indeed", "onglet Indeed", f"indeed-{JK}", "0600000000")]
    assert store.counts() == {"applied": 1}
    store.close()


AUTH_PAGE = """<html><head><link rel="icon" href="data:,"></head><body>
<input name="__email" type="email">
<button data-tn-element="auth-page-email-submit-button" onclick="document.getElementById('g').hidden = false">
  Continuer</button>
<div id="g" hidden><a id="auth-page-google-otp-fallback" href="#"
  onclick="document.getElementById('c').hidden = false; return false">Se connecter avec un code</a></div>
<div id="c" hidden><input name="passcode">
<button data-tn-element="otp-verify-login-submit-button" onclick="fetch('/verify', {method: 'POST', body:
  JSON.stringify({email: document.querySelector('[name=__email]').value,
  code: document.querySelector('[name=passcode]').value})})
  .then(() => location.href = 'https://myjobs.indeed.com/applied')">Connexion</button></div>
</body></html>"""


def runSignIn(code):
    posts: list[dict] = []

    def handle(request):
        url = urlparse(request["url"])
        if request["method"] == "POST":
            posts.append(json.loads(request["postData"]))
            return "{}"
        if url.netloc == "myjobs.indeed.com":
            if not posts:
                return '<html><head><link rel="icon" href="data:,"></head><body><script>location.replace("https://secure.indeed.com/auth")</script></body></html>'
            return '<html><head><link rel="icon" href="data:,"></head><body>Mes emplois</body></html>'
        if url.netloc == "secure.indeed.com":
            return AUTH_PAGE
        return '<html><head><link rel="icon" href="data:,"></head><body></body></html>'

    async def otp():
        return code

    async def main():
        async with simulatedBrowser(handle) as (_, page):
            return await application.signIn(page, "maxime@example.com", otp)

    return asyncio.run(main()), posts


def testSignInUsesEmailCodeThroughGoogleFallback():
    ok, posts = runSignIn("123456")
    assert ok and posts == [{"email": "maxime@example.com", "code": "123456"}]


def testSignInStopsWithoutCode():
    ok, posts = runSignIn(None)
    assert not ok and posts == []
