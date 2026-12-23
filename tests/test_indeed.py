import asyncio
import types
from urllib.parse import parse_qs, urlparse

from browser_fixture import simulatedBrowser

from candibot.core.config import Search
from candibot.core.store import Store
from candibot.pipeline import collection
from candibot.sites.indeed import offers

KEY = "0965d5816c5bc91d"
VIEWJOB = """<html><head><title>Shift Manager H/F - 33300 Bordeaux - Indeed.com</title></head><body>
<h5 data-testid="vj-job-title">Shift Manager H/F</h5>
<div data-testid="company-info-metadata"><div><a href="/cmp/Acme">Acme France</a></div><div>4,2</div></div>
<div data-testid="primary-apply-action"><a href="https://smartapply.indeed.com/x">Postuler sur Indeed</a></div>
<div data-testid="viewjob-job-content"><p>Gérer l'équipe.</p><ul><li>Planning</li></ul></div>
</body></html>"""


def searchCard(key: str, *, hidden: bool = False) -> str:
    attrs = ' aria-hidden="true"' if hidden else ""
    return f'<div{attrs} class="cardOutline job_{key}"><a data-jk="{key}" role="button">Offre</a><span>x</span></div>'


def testSearchUrlPagesAndStart():
    first = urlparse(offers.searchUrl("assistant manager", "Bordeaux", 1))
    second = urlparse(offers.searchUrl("assistant manager", "Bordeaux", 2))
    assert first.netloc == "fr.indeed.com" and first.path == "/jobs"
    assert parse_qs(first.query) == {"q": ["assistant manager"], "l": ["Bordeaux"]}
    assert parse_qs(second.query) == {"q": ["assistant manager"], "l": ["Bordeaux"], "start": ["10"]}


def testParseSearchSkipsHiddenPlaceholderAndDedupes():
    page = (
        searchCard("66b1b964fccd4a45")
        + searchCard("123456789abcdef0", hidden=True)
        + searchCard("5089f949eb77e462")
        + searchCard("66b1b964fccd4a45")
        + '<a data-jk="not-a-key">x</a>'
    )
    assert offers.parseSearch(page) == ["66b1b964fccd4a45", "5089f949eb77e462"]


def testParseOfferReadsFieldsAndIndeedApply():
    data = {
        "title": " Shift Manager H/F ",
        "company": "Acme France",
        "location": "33300 Bordeaux",
        "description": "Gérer l'équipe.",
        "indeedApply": True,
    }
    offer = offers.parseOffer(KEY, data)
    assert offer.id == f"indeed-{KEY}"
    assert offer.url == f"https://fr.indeed.com/viewjob?jk={KEY}"
    assert (offer.title, offer.company, offer.location) == (
        "Shift Manager H/F",
        "Acme France",
        "33300 Bordeaux",
    )
    assert offer.onSite is True and offer.site == "indeed"


def testParseOfferWithoutIndeedApplyIsExternal():
    offer = offers.parseOffer(KEY, {"title": "Shift", "description": "Texte", "indeedApply": False})
    assert offer.onSite is False and offer.location == ""


def testParseOfferWithoutTitleOrDescriptionIsNone():
    assert offers.parseOffer(KEY, {"title": "", "description": "Texte"}) is None
    assert offers.parseOffer(KEY, {"title": "Shift", "description": "  "}) is None


def testOfferScriptReadsViewjobPage():
    def handle(request):
        return VIEWJOB if request["url"].startswith(offers.offerUrl(KEY)) else None

    async def main():
        async with simulatedBrowser(handle) as (_, page):
            return await offers.fetchOffer(page, f"indeed-{KEY}")

    offer = asyncio.run(main())
    assert offer.title == "Shift Manager H/F"
    assert offer.company == "Acme France"
    assert offer.location == "33300 Bordeaux"
    assert offer.description == "Gérer l'équipe.\n\nPlanning"
    assert offer.onSite is True


def testOfferScriptIgnoresHiddenSmartapplyTemplate():
    page = VIEWJOB.replace(
        '<a href="https://smartapply.indeed.com/x">Postuler sur Indeed</a>',
        '<div aria-hidden="true"><a href="https://smartapply.indeed.com/autre-offre"></a></div>'
        "<button>Continuer pour postuler</button>",
    )

    def handle(request):
        return page if request["url"].startswith(offers.offerUrl(KEY)) else None

    async def main():
        async with simulatedBrowser(handle) as (_, browserPage):
            return await offers.fetchOffer(browserPage, f"indeed-{KEY}")

    assert asyncio.run(main()).onSite is False


def testCollectStoresIndeedOffersWithTheirSite(tmp_path, monkeypatch, capsys):
    async def noSleep(_):
        return None

    monkeypatch.setattr(collection.asyncio, "sleep", noSleep)
    applyable = offers.parseOffer(KEY, {"title": "A", "description": "Texte", "indeedApply": True})
    external = offers.parseOffer("0123456789abcdef", {"title": "B", "description": "Texte"})

    async def search(page, query, location, contracts, pages):
        return [applyable.id, external.id]

    async def fetchOffer(page, offerId):
        return applyable if offerId == applyable.id else external

    site = types.SimpleNamespace(SITE="indeed", search=search, fetchOffer=fetchOffer)
    searchParams = Search(["assistant manager"], "Bordeaux", (), 1, 7, 1, 1, (0, 0), ())
    cfg = types.SimpleNamespace(search=searchParams)
    store = Store(tmp_path / "db.sqlite")
    found = asyncio.run(collection.collect(None, cfg, store, site=site))

    assert found == 2
    assert "Indeed « assistant manager » : 2 offres, 2 nouvelles" in capsys.readouterr().out
    rows = {row["id"]: row for row in store.byStatus("new") + store.byStatus("external")}
    assert rows[applyable.id]["site"] == "indeed" and rows[applyable.id]["status"] == "new"
    assert rows[external.id]["status"] == "external"
    store.close()


def testCollectIndeedSkipsSignedOutOrBlockedSite(monkeypatch):
    from webskrap import ErrorCode, WebSkrapError

    from candibot.pipeline import collection

    async def signedOut(page):
        return False

    async def blocked(page, cfg, store, *, site):
        raise WebSkrapError("Cloudflare", code=ErrorCode.BLOCKED)

    async def signedIn(page):
        return True

    monkeypatch.setattr(collection.indeedApplication, "signedIn", signedOut)
    assert asyncio.run(collection.collectIndeed(None, None, None)) == 0
    monkeypatch.setattr(collection.indeedApplication, "signedIn", signedIn)
    monkeypatch.setattr(collection, "collect", blocked)
    assert asyncio.run(collection.collectIndeed(None, None, None)) == 0

    async def emptyResponse(page):
        raise WebSkrapError(
            "net::ERR_EMPTY_RESPONSE at https://myjobs.indeed.com/applied", code=ErrorCode.NAVIGATION
        )

    monkeypatch.setattr(collection.indeedApplication, "signedIn", emptyResponse)
    assert asyncio.run(collection.collectIndeed(None, None, None)) == 0


def testIndeedBrowserUsesOwnProfileAndAProxyFromEnv(tmp_path, monkeypatch):
    from test_candibot import writeConfig

    from candibot.core.config import load
    from candibot.pipeline import runner

    cfg = load(writeConfig(tmp_path, 'contracts = ["CDI"]'))
    monkeypatch.delenv("PROXIES", raising=False)
    assert runner.indeedConfig(cfg).proxy is None
    monkeypatch.setenv("PROXIES", "http://client-pays-fr:mot%2Fpasse@proxy.example:6060, ")
    config = runner.indeedConfig(cfg)
    assert config.user_data_dir == tmp_path / "data" / "browser-indeed"
    assert config.geoip and config.profile_mode == "locale"
    assert config.proxy.server == "http://proxy.example:6060"
    assert (config.proxy.username, config.proxy.password) == ("client-pays-fr", "mot/passe")
    assert runner.browserConfig(cfg).proxy is None


def testOpenPageRetriesNetworkErrorsWithAFreshConfig(monkeypatch):
    import pytest
    from webskrap import ErrorCode, WebSkrapError

    from candibot.pipeline import runner

    configs = []

    class Session:
        async def new_page(self):
            return "onglet"

    class Client:
        failures = 2
        code = ErrorCode.NAVIGATION

        async def session(self, name, *, config):
            configs.append(config)
            if len(configs) <= self.failures:
                raise WebSkrapError("geoip lookup failed: URLError", code=self.code)
            return Session()

    monkeypatch.setattr(runner, "LAUNCH_RETRY_S", 0)
    client = Client()
    proxies = iter("abcdef")
    assert asyncio.run(runner.openPage(client, "indeed", lambda: next(proxies)))[1] == "onglet"
    assert configs == ["a", "b", "c"]
    configs.clear()
    client.failures = 3
    with pytest.raises(WebSkrapError):
        asyncio.run(runner.openPage(client, "indeed", lambda: next(proxies)))
    configs.clear()
    client.code = ErrorCode.USAGE
    with pytest.raises(WebSkrapError):
        asyncio.run(runner.openPage(client, "indeed", lambda: "x"))
    assert len(configs) == 1
