"""Parcours `application.apply` dans un vrai Chromium, contre des pages HelloWork simulées.

Les requêtes vers hellowork.com sont interceptées : aucun accès réseau. Le
formulaire reprend les sélecteurs relevés sur le site (voir sites/hellowork/application.py).
"""

import asyncio
import dataclasses
from urllib.parse import urlparse

from browser_fixture import simulatedBrowser

from candibot.sites.hellowork import application, offers
from candibot.sites.questions import Answers

TITLE, COMPANY = "Chargé de Communication H/F", "ACME"
ANSWERS = Answers("Madame", "immédiate", 1867.02, "100 % du SMIC", "06 12 34 56 78")

OFFER = """<html><body>
<a data-cy="applyButtonHeader" href="#postuler">Postuler</a>
<div id="postuler">
  <form method="post" action="/fr-fr/postuler">
    <input name="Firstname" required>
    <input name="LastName" required>
    <input name="Email" required>
    <input type="hidden" name="JweHashResume" value="jeton-cv">
    <input type="checkbox" id="cover-letter-collapse-funnel">
    <label for="cover-letter-collapse-funnel">Ajouter un message</label>
    <textarea name="MotivationLetter"></textarea>
    <input type="checkbox" name="HasAcceptedCGU" required>
    {extra}
    <button type="submit" data-cy="submitButton">Postuler</button>
  </form>
</div>
</body></html>"""


def card(number: int, status: str = "Envoyée") -> str:
    return (
        f'<div><p>{status}</p><a href="/fr-fr/candidat/mes-candidatures/{number}">{TITLE}</a>'
        f"<p>{COMPANY}</p><p>Paris - 75</p><p>Envoyée le 22 octobre</p></div>"
    )


def runApply(tmp_path, *, offerHtml: str, listedAfterReads: int = 1, sameTitle: int = 0, status="Envoyée"):
    """Lance `apply` sur l'offre simulée. Renvoie le résultat et les envois reçus.

    `listedAfterReads` : nombre de lectures de « Mes candidatures » après l'envoi
    avant que la carte n'y apparaisse (HelloWork l'affiche parfois en retard).
    """
    posts: list[str] = []
    reads = 0

    def handle(request):
        nonlocal reads
        path = urlparse(request["url"]).path
        if request["method"] == "POST":
            posts.append(request["postData"])
            return "<html><body>Merci</body></html>"
        if path.endswith("/mes-candidatures.html"):
            reads += bool(posts)
            listed = posts and reads >= listedAfterReads
            cards = [card(0, status)] * bool(listed) + [card(n) for n in range(1, sameTitle + 1)]
            return f"<html><body>{''.join(cards[: sameTitle or 1])}</body></html>"
        if path.startswith("/fr-fr/emplois/"):
            return offerHtml
        return None

    async def main():
        async with simulatedBrowser(handle) as (session, page):
            return await application.apply(
                session,
                page,
                offers.offerUrl("1"),
                title=TITLE,
                company=COMPANY,
                firstName="Maxime",
                lastName="NOM",
                email="maxime@example.com",
                cvPdf=tmp_path / "cv.pdf",
                letter="Bonjour,\nMaxime NOM",
                screenshot=tmp_path / "1.png",
                answers=ANSWERS,
            )

    return asyncio.run(main()), posts


def testApplyFillsFormAndChecksMyApplications(tmp_path):
    extra = """<label for="c">Civilité</label>
    <select name="civility" id="c" required>
    <option value="">Choisir</option><option value="mme">Madame</option></select>"""
    result, posts = runApply(tmp_path, offerHtml=OFFER.replace("{extra}", extra))
    assert result.status == "applied", result.detail
    assert len(posts) == 1
    sent = posts[0]
    assert "civility=mme" in sent
    assert "Firstname=Maxime" in sent and "LastName=NOM" in sent and "maxime%40example.com" in sent
    assert "MotivationLetter=Bonjour" in sent and "HasAcceptedCGU=on" in sent
    assert (tmp_path / "1-etape1-avant.png").is_file()


def testApplyAnswersPhoneAndWaitsForLateListing(tmp_path, monkeypatch):
    monkeypatch.setattr(application, "LIST_DELAY_MS", 0)
    extra = '<label for="t">Téléphone</label><input id="t" type="tel" name="sav2_field1" required>'
    result, posts = runApply(tmp_path, offerHtml=OFFER.replace("{extra}", extra), listedAfterReads=2)
    assert result.status == "applied", result.detail
    assert "sav2_field1=0612345678" in posts[0]


def testApplyStopsOnUnknownRequiredField(tmp_path):
    extra = '<label for="q">Permis B ?</label><input id="q" name="Question" required>'
    result, posts = runApply(tmp_path, offerHtml=OFFER.replace("{extra}", extra))
    assert result.status == "needs_review" and "Question" in result.detail
    assert posts == []  # rien n'est soumis tant qu'un champ obligatoire reste vide


def testApplyRejectsSchoolQuestion(tmp_path):
    extra = (
        '<label for="q">Souhaitez-vous rejoindre le CFA ?</label>'
        '<select id="q" name="Cfa" required><option value="">Choisir</option><option value="1">Oui</option></select>'
    )
    result, posts = runApply(tmp_path, offerHtml=OFFER.replace("{extra}", extra))
    assert result.status == "rejected" and "CFA" in result.detail
    assert posts == []


def testApplySkipsExternalOffer(tmp_path):
    external = (
        "<html><body><a data-cy='applyButtonHeader'>Postuler sur le site du recruteur</a></body></html>"
    )
    result, posts = runApply(tmp_path, offerHtml=external)
    assert result.status == "external"
    assert posts == []


POSTING = (
    '<script type="application/ld+json">{"@type": "JobPosting", "title": "Chargé", "description": "x",'
    ' "hiringOrganization": {"name": "ACME"}}</script>'
)


def runCheck(*, searchHtml: str, offerHtml: str) -> list[str]:
    """Lance `application.check` contre une recherche et une fiche simulées."""

    def handle(request):
        path = urlparse(request["url"]).path
        if path.endswith("/recherche.html"):
            return searchHtml
        if path.startswith("/fr-fr/emplois/"):
            return offerHtml
        return None

    async def main():
        async with simulatedBrowser(handle) as (session, page):
            return await application.check(page, "marketing", "Paris", ("CDI",))

    return asyncio.run(main())


SEARCH = '<html><body><div data-id-storage-item-id="1"></div></body></html>'


def testCheckFindsFormWithoutSubmitting():
    offer = OFFER.replace("{extra}", "").replace("<body>", f"<body>{POSTING}")
    assert runCheck(searchHtml=SEARCH, offerHtml=offer) == []


def testCheckReportsBrokenPages():
    assert runCheck(searchHtml="<html><body></body></html>", offerHtml="")[0].startswith("recherche")
    noForm = f"<html><body>{POSTING}<a data-cy='applyButtonHeader'>Postuler</a></body></html>"
    problems = runCheck(searchHtml=SEARCH, offerHtml=noForm)
    assert len(problems) == 1 and "formulaire introuvable" in problems[0]


def testApplyHidesFloatingCoachPanel(tmp_path):
    coach = """<div data-update-turbo-src-turbo-frame-id-value="coach-panel-frame" hidden
      style="position:fixed;inset:0;z-index:40;background:white">Analyser mon CV</div>"""
    offer = OFFER.replace("{extra}", "").replace(
        '<a data-cy="applyButtonHeader" href="#postuler">',
        '<a data-cy="applyButtonHeader" href="#postuler" onclick="setTimeout(() => coach.hidden = false)">',
    )
    result, posts = runApply(
        tmp_path, offerHtml=offer.replace("</body>", coach.replace("<div ", '<div id="coach" ') + "</body>")
    )
    assert result.status == "applied", result.detail
    assert "HasAcceptedCGU=on" in posts[0]


def testApplyRetriesAClickBrieflyCovered(tmp_path):
    overlay = '<div id="flash" hidden style="position:fixed;inset:0;z-index:50"></div>'
    offer = OFFER.replace("{extra}", "").replace(
        '<a data-cy="applyButtonHeader" href="#postuler">',
        '<a data-cy="applyButtonHeader" href="#postuler"'
        ' onclick="setTimeout(() => flash.hidden = false); setTimeout(() => flash.hidden = true, 1500)">',
    )
    result, posts = runApply(tmp_path, offerHtml=offer.replace("</body>", overlay + "</body>"))
    assert result.status == "applied", result.detail
    assert "HasAcceptedCGU=on" in posts[0]


def testApplyCapturesTheBlockingOverlayBeforeSending(tmp_path):
    import pytest
    from webskrap import WebSkrapError

    overlay = '<div id="modal" hidden style="position:fixed;inset:0;z-index:50;background:white">Pop-up</div>'
    offer = OFFER.replace("{extra}", "").replace(
        '<a data-cy="applyButtonHeader" href="#postuler">',
        '<a data-cy="applyButtonHeader" href="#postuler" onclick="setTimeout(() => modal.hidden = false)">',
    )
    # Le faux serveur tourne dans un TaskGroup : l'erreur peut arriver dans un ExceptionGroup.
    with pytest.raises((WebSkrapError, ExceptionGroup)) as error:
        runApply(tmp_path, offerHtml=offer.replace("</body>", overlay + "</body>"))
    assert "covers the click point" in repr(error.value)
    assert (tmp_path / "1.png").is_file()


def testApplyWaitsForALateQuestionStep(tmp_path, monkeypatch):
    async def noSettle(page):
        pass

    monkeypatch.setattr(application, "settleForm", noSettle)
    late = """<script>document.querySelector('form').addEventListener('submit', event => {
      if (document.querySelector('[name=permis]')) return;
      event.preventDefault();
      const button = document.querySelector('[data-cy=submitButton]');
      button.hidden = true;
      button.removeAttribute('type');
      setTimeout(() => {
        button.insertAdjacentHTML('beforebegin', '<label for="p">Possédez-vous le permis B ? *</label>'
          + '<select id="p" name="permis" required><option value="">Choisir</option><option>Oui</option></select>');
        button.hidden = false;
      }, 1500);
    })</script>"""
    monkeypatch.setitem(globals(), "ANSWERS", dataclasses.replace(ANSWERS, custom=(("permis b", "Oui"),)))
    offer = OFFER.replace("{extra}", "").replace("</body>", late + "</body>")
    result, posts = runApply(tmp_path, offerHtml=offer)
    assert result.status == "applied", result.detail
    assert "permis=Oui" in posts[0]


def testApplySendsAnotherOfferWithTheSameTitle(tmp_path, monkeypatch):
    monkeypatch.setattr(application, "LIST_DELAY_MS", 0)
    result, posts = runApply(tmp_path, offerHtml=OFFER.replace("{extra}", ""), sameTitle=1)
    assert result.status == "applied" and len(posts) == 1
    result, posts = runApply(
        tmp_path, offerHtml=OFFER.replace("{extra}", ""), sameTitle=1, listedAfterReads=99
    )
    assert result.status == "needs_review" and len(posts) == 1


def testApplyFillsAPhoneFieldNotMarkedRequired(tmp_path):
    extra = '<label for="t">Téléphone</label><input id="t" name="Phone" type="text" maxlength="10" placeholder="Votre téléphone">'
    result, posts = runApply(tmp_path, offerHtml=OFFER.replace("{extra}", extra))
    assert result.status == "applied", result.detail
    assert "Phone=0612345678" in posts[0]


def testApplyDoesNotConfirmACardInError(tmp_path):
    offer = OFFER.replace("{extra}", "")
    result, posts = runApply(tmp_path, offerHtml=offer, sameTitle=2, status="En erreur")
    assert result.status == "needs_review" and "En erreur" in result.detail
    assert len(posts) == 1


def testApplyReadsAlreadySentMessage(tmp_path):
    late = """<script>document.querySelector('form').addEventListener('submit', event => {
      event.preventDefault();
      document.body.innerHTML = 'Vous avez déjà postulé à cette offre. Nous ne pouvons pas la transmettre.';
    })</script>"""
    offer = OFFER.replace("{extra}", "").replace("</body>", late + "</body>")
    result, posts = runApply(tmp_path, offerHtml=offer, listedAfterReads=99)
    assert result.status == "applied" and "déjà postulé" in result.detail
    assert posts == []


def testOverlayPreventsApplyClick():
    import pytest
    from webskrap import WebSkrapError

    html = """<button data-cy="applyButtonHeader">Postuler</button>
    <div style="position:fixed;inset:0" onclick="document.title='clic'"></div>"""

    async def main():
        async with simulatedBrowser(lambda request: html) as (_, page):
            await page.goto(offers.offerUrl("1"), wait_until="load", timeout_s=5)
            with pytest.raises(WebSkrapError, match="covers"):
                await application.openApplication(page)
            assert await page.evaluate("document.title") == ""

    asyncio.run(main())


def testBlockedSearchStopsCollection(monkeypatch):
    import pytest
    from webskrap import ErrorCode, WebSkrapError

    from candibot.core.config import Search
    from candibot.pipeline import collection
    from candibot.sites import browser

    async def blocked(page, events, response, **options):
        assert options["solve_cloudflare"] is True
        raise WebSkrapError("Cloudflare", code=ErrorCode.BLOCKED)

    monkeypatch.setattr(browser, "settle", blocked)

    async def main():
        async with simulatedBrowser(lambda request: SEARCH) as (_, page):
            search = Search(["x"], "Paris", ("CDI",), 1, 7, 1, 1, (0, 0), ())
            cfg = type("Config", (), {"search": search})()
            with pytest.raises(WebSkrapError, match="Cloudflare"):
                await collection.collect(page, cfg, None)

    asyncio.run(main())


def testMyApplicationsDetectsLoginRedirect():
    import pytest
    from browser_fixture import Redirect

    def handle(request):
        if urlparse(request["url"]).path.endswith("/mes-candidatures.html"):
            return Redirect(
                "/fr-fr/candidat/connexion-inscription.html?ReturnUrl=%2Ffr-fr%2Fcandidat%2Fmes-candidatures.html"
            )
        return "<html><body>Se connecter</body></html>"

    async def main():
        async with simulatedBrowser(handle) as (_, page):
            with pytest.raises(application.SessionExpired, match="connexion-inscription"):
                await application.myApplications(page)

    asyncio.run(main())
