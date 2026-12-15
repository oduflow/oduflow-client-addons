"""POST-only marketing opt-out. The service never receives an opt-in command here."""

import re
from email.headerregistry import BaseHeader, UnstructuredHeader
from urllib.parse import urlsplit

from aiohttp import web


PATH = r"/oducustomer/preferences/unsubscribe/{token:[a-f0-9]{32}\.[A-Za-z0-9_-]{43}}"


class _ListUnsubscribe(UnstructuredHeader, BaseHeader):
    def fold(self, *, policy):
        # aiosmtplib replaces the message policy when flattening. Keep only
        # this validated ASCII URL literal, without MIME encoded words.
        return super().fold(policy=policy.clone(max_line_length=998))


def add_headers(message, job):
    if not (url := job.get("one_click_url")):
        return
    origin = urlsplit(job["preferences"])
    token = url.rsplit("/", 1)[-1]
    if (
        origin.scheme != "https"
        or not origin.hostname
        or origin.username
        or origin.password
        or url != f"https://{origin.netloc}/oducustomer/preferences/unsubscribe/{token}"
        or not re.fullmatch(r"[a-f0-9]{32}\.[A-Za-z0-9_-]{43}", token)
        or not url.isascii()
        or any(ch.isspace() or ch in "<>" for ch in url)
        or len(url) > 950
    ):
        raise ValueError("Invalid one-click unsubscribe URL")
    message["List-Unsubscribe"] = _ListUnsubscribe("List-Unsubscribe", f"<{url}>")
    message["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"


def register(app, gateway):
    from gateway import HEADERS

    async def unsubscribe(request):
        if request.content_type not in (
            "application/x-www-form-urlencoded",
            "multipart/form-data",
        ):
            raise web.HTTPUnsupportedMediaType(headers=HEADERS)
        form = await request.post()
        if list(form.items()) != [("List-Unsubscribe", "One-Click")]:
            raise web.HTTPBadRequest(headers=HEADERS)
        await gateway.submit("one_click", {"token": request.match_info["token"]})
        # Identical response for an applied, repeated, stale or invalid grant.
        return web.Response(status=204, headers=HEADERS)

    app.router.add_post(PATH, unsubscribe)
