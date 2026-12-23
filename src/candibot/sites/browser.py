import asyncio
import time
from pathlib import Path

from webskrap import ErrorCode, WebSkrapError
from webskrap.challenges import (
    raise_for_challenge,
    record_documents,
    response_headers,
    response_status,
    settle,
)
from webskrap.driver.cdp import CDPPage
from webskrap.driver.cdp_dom import Frame, element_action, human_click, query_elements
from webskrap.driver.polling import poll

SOLVE_CLOUDFLARE = True
SOLVE_RECAPTCHA = True


async def navigate(page: CDPPage, url: str) -> None:
    deadline = time.monotonic() + 30
    events = record_documents(page)
    try:
        response = await page.goto(url, wait_until="domcontentloaded", timeout_s=30)
        response = await settle(
            page,
            events,
            response,
            wait_until="domcontentloaded",
            deadline=deadline,
            solve_cloudflare=SOLVE_CLOUDFLARE,
            solve_recaptcha=SOLVE_RECAPTCHA,
        )
        status = response_status(response)
        await raise_for_challenge(
            page,
            response_headers(response),
            status,
            deadline=deadline,
            solving={"solve_cloudflare": SOLVE_CLOUDFLARE, "solve_recaptcha": SOLVE_RECAPTCHA},
        )
        if status and status >= 400:
            raise WebSkrapError(f"HTTP {status} sur {url}", code=ErrorCode.NAVIGATION)
    finally:
        events.stop()


async def waitFor(page: CDPPage, expression: str, arg: str | list[str], seconds: int = 15) -> None:
    try:
        await poll(lambda: page.evaluate(expression, arg), seconds * 1000, str(arg))
    except WebSkrapError as exc:
        if exc.code != ErrorCode.TIMEOUT:
            raise
        raise TimeoutError(arg) from exc


async def exists(page: CDPPage, selector: str) -> bool:
    return await page.evaluate("s => !!document.querySelector(s)", selector)


def visibleElements(page: CDPPage, selector: str):
    return query_elements(
        Frame(page, page, ""),
        "s => [...document.querySelectorAll(s)].filter(e => e.checkVisibility() && e.getClientRects().length)",
        selector,
    )


async def clickUncovered(click, *args, attempts: int = 3, **kwargs):
    """Relance un clic que WebSkrap dit recouvert. Le 21/12/2026, sur HelloWork et Indeed, le test de recouvrement
    échouait par intermittence sans calque visible (la page bouge pendant le geste). Un vrai calque, lui,
    reste en place : le dernier essai échoue et rien n'est envoyé."""
    for attempt in range(1, attempts + 1):
        try:
            return await click(*args, **kwargs)
        except WebSkrapError as exc:
            if "covers the click point" not in str(exc) or attempt == attempts:
                raise
            await asyncio.sleep(1)


async def clickVisible(page: CDPPage, selector: str) -> bool:
    async with visibleElements(page, selector) as elements:
        if not elements:
            return False
        await clickUncovered(human_click, elements[0], description=selector, timeout_s=15)
        return True


async def fill(page: CDPPage, selector: str, value: str) -> None:
    await element_action(page, "fill", selector, [value])


async def upload(page: CDPPage, selector: str, path: Path) -> None:
    root = await page.send("DOM.getDocument", {"depth": 0})
    result = await page.send("DOM.querySelectorAll", {"nodeId": root["root"]["nodeId"], "selector": selector})
    (nodeId,) = result["nodeIds"]
    await page.send("DOM.setFileInputFiles", {"nodeId": nodeId, "files": [str(path.resolve(strict=True))]})


async def capture(page: CDPPage, path: Path) -> None:
    path.write_bytes(await page.screenshot(full_page=True))


async def settleForm(page: CDPPage) -> None:
    events = page.record("Page.lifecycleEvent")
    try:
        await asyncio.sleep(2)
        await events.wait(
            lambda method, event: event.get("name") == "networkIdle", timeout_s=15, what="networkIdle"
        )
    except WebSkrapError as exc:
        if exc.code != ErrorCode.TIMEOUT:
            raise
    finally:
        events.stop()
