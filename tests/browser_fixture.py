import asyncio
import base64
from contextlib import asynccontextmanager

from webskrap import SessionConfig, WebSkrapClient


class Redirect(str):
    pass


@asynccontextmanager
async def simulatedBrowser(handle):
    async with WebSkrapClient(default_config=SessionConfig(channel="chromium")) as client:
        session = await client.session("test")
        page = await session.new_page()

        async def respond(event):
            request = event["request"]
            body = handle(request)
            headers = [{"name": "Content-Type", "value": "text/html; charset=utf-8"}]
            code = 200 if body is not None else 204
            if isinstance(body, Redirect):
                headers.append({"name": "Location", "value": body})
                code, body = 302, ""
            await page.send(
                "Fetch.fulfillRequest",
                {
                    "requestId": event["requestId"],
                    "responseCode": code,
                    "responseHeaders": headers,
                    "body": base64.b64encode((body or "").encode()).decode(),
                },
            )

        async with asyncio.TaskGroup() as group:

            def paused(event):
                group.create_task(respond(event))

            page.connection.on("Fetch.requestPaused", paused, session_id=page.session_id)
            await page.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})
            try:
                yield session, page
            finally:
                page.connection.off("Fetch.requestPaused", paused, session_id=page.session_id)
