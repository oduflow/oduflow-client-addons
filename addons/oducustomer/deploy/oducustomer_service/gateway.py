"""Public email boundary. Only explicitly named operations can reach the private RPC pool."""

import asyncio
import base64
from collections import OrderedDict, deque
import hashlib
import hmac
import json
import re
from html import escape
import secrets
import time

from aiohttp import web
from signup import SignupPages

HEADERS = {
    "Cache-Control": "private, no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
}
COOKIE = "__Host-oducustomer-form"
STYLE = """*{box-sizing:border-box}body{margin:0;background:#f4f3f7;color:#292333;font:17px/1.5 system-ui,sans-serif}
main{width:min(36rem,calc(100% - 2rem));margin:8vh auto;padding:clamp(1.5rem,5vw,3rem);background:white;border:1px solid #dedbe3;border-radius:12px}
h1{font-size:2rem;line-height:1.15;margin:0 0 1.5rem}fieldset{margin:1.4rem 0;border:0;border-top:1px solid #ddd;padding:1rem 0 0}
legend{font-weight:650;padding-right:.7rem}label{display:flex;align-items:center;gap:.7rem;padding:.45rem 0}
input{width:1.2rem;height:1.2rem;accent-color:#654b80}button{margin-top:1rem;background:#543968;color:white;font:inherit;font-weight:600;border:0;padding:.65rem 1.15rem;border-radius:6px;cursor:pointer}
[role=status]{border-left:3px solid #456847;padding:.5rem .8rem;background:#f0f5f0}"""
# Only these CSS values can be supplied by a form definition.
FORM_COLORS = {
    "input_background": "#ffffff",
    "input_text": "#292333",
    "input_border": "#968c9d",
    "button_background": "#543968",
    "button_text": "#ffffff",
}


def public_page(title, content, frame, appearance=None):
    appearance = appearance or {}
    palette = appearance.get("colors", {})
    colors = {}
    for key, default in FORM_COLORS.items():
        value = palette.get(key)
        colors[key] = (
            value
            if isinstance(value, str) and re.fullmatch(r"#[a-fA-F0-9]{6}", value)
            else default
        )
    header = escape(appearance.get("header") or frame.get("header") or "")
    logo = frame.get("logo") or ""
    if re.fullmatch(r"[a-f0-9]{64}", logo):
        header = f'<img class="brand" src="/forms/assets/logo/{logo}" alt="">{header}'
    footer = escape(appearance.get("footer") or frame.get("footer") or "")
    title = escape(title)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><style>{STYLE}
main{{overflow-wrap:anywhere}}header,footer,.intro{{white-space:pre-line}}
header{{border-bottom:1px solid #dedbe3;margin-bottom:1.5rem;padding-bottom:.8rem;font-weight:650}}
header .brand{{display:block;max-width:100%;max-height:3.5rem;width:auto;height:auto}}
header .brand:not(:last-child){{margin-bottom:.4rem}}
footer{{border-top:1px solid #dedbe3;margin-top:1.5rem;padding-top:.8rem;font-size:.9rem}}
.entry{{display:block;margin:.9rem 0}}.entry input{{display:block;width:100%;height:auto;font:inherit;border:1px solid {colors["input_border"]};border-radius:5px;padding:.5rem .65rem;margin-top:.3rem;background:{colors["input_background"]};color:{colors["input_text"]}}}
button{{background:{colors["button_background"]};color:{colors["button_text"]}}}
</style><main>{f"<header>{header}</header>" if header else ""}<h1>{title}</h1>{content}{f"<footer>{footer}</footer>" if footer else ""}</main></html>"""


OPERATIONS = {
    "events": (
        "oducustomer.event",
        "track",
        "event_id",
        {"profile_external_id", "event_id", "name", "payload"},
    ),
    "sends": (
        "oducustomer.send.request",
        "send",
        "request_key",
        {"campaign_id", "request_key", "profile_external_id", "attributes"},
    ),
    "transactional": (
        "oducustomer.transactional",
        "send",
        "request_id",
        {"template", "recipient", "request_id", "data"},
    ),
}


def _contains_nul(value):
    if isinstance(value, dict):
        return any("\x00" in k or _contains_nul(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_contains_nul(v) for v in value)
    return isinstance(value, str) and "\x00" in value


class Gateway:
    def __init__(self, spool, activity, credentials):
        self.spool = spool
        self.activity = activity
        self.credentials = credentials
        self.form_key = secrets.token_bytes(32)
        self.pending = deque()
        self.cache = OrderedDict()
        self.waiters = 0
        self.logo_bytes = b""
        self.logo_type = "image/png"
        self.frame = {}
        self.signup = SignupPages(self)

    def apply_catalog(self, catalog):
        frame = catalog.get("frame", {})
        digest = frame.get("logo")
        if not digest:
            self.logo_bytes = b""
        elif digest != self.frame.get("logo"):
            data = base64.b64decode(catalog["logo_data"], validate=True)
            mime = catalog["logo_type"]
            if hashlib.sha256(data).hexdigest() != digest or mime not in (
                "image/png",
                "image/jpeg",
            ):
                raise ValueError("Invalid public form logo")
            self.logo_bytes, self.logo_type = data, mime
        self.frame = frame
        self.signup.forms = catalog["forms"]
        self.signup.origin = (catalog["origin"] or "").rstrip("/")

    async def form_logo(self, request):
        if not self.logo_bytes or request.match_info["digest"] != self.frame.get(
            "logo"
        ):
            raise web.HTTPNotFound()
        return web.Response(
            body=self.logo_bytes,
            content_type=self.logo_type,
            headers={
                "Cache-Control": "public, max-age=31536000, immutable",
                "X-Content-Type-Options": "nosniff",
            },
        )

    def routes(self, app):
        app.router.add_get(r"/forms/assets/logo/{digest:[a-f0-9]{64}}", self.form_logo)
        self.signup.routes(app)
        path = r"/oducustomer/preferences/{token:[A-Za-z0-9_-]{43}}"
        app.router.add_get(path, self.preferences)
        app.router.add_post(path, self.preferences)
        for scope, (model, method, _, _) in OPERATIONS.items():
            # Only the two historical integrations have public synchronous adapters.
            if scope in ("events", "sends"):
                app.router.add_post(
                    f"/json/2/{model}/{method}", self.integration, name=f"sync-{scope}"
                )
            app.router.add_post(
                f"/api/v1/{scope}", self.integration, name=f"queue-{scope}"
            )
        app.router.add_get(r"/api/v1/receipts/{receipt:[a-f0-9]{32}}", self.receipt)

    async def submit(self, op, args):
        if self.waiters >= 256:
            raise web.HTTPServiceUnavailable(headers={"Retry-After": "2"})
        future = asyncio.get_running_loop().create_future()
        self.waiters += 1
        self.pending.append((op, args, future))
        self.activity.set()
        try:
            async with asyncio.timeout(35):
                return await future
        except TimeoutError:
            raise web.HTTPServiceUnavailable(
                text="Service busy. Please try again.", headers=HEADERS
            ) from None
        finally:
            self.waiters -= 1

    def remember(self, token, state):
        self.cache[token] = (time.monotonic() + 10, state)
        self.cache.move_to_end(token)
        if len(self.cache) > 4096:
            self.cache.popitem(last=False)

    def _runnable(self, entry, sending):
        op, args, future = entry
        if future.done() or op != "save":
            return True
        smtp = sending.get(args["token"])
        return smtp is None or smtp.done()

    def has_work(self, sending):
        return any(self._runnable(entry, sending) for entry in self.pending)

    async def pump(self, rpc, sending):
        for _ in range(len(self.pending)):
            entry = self.pending.popleft()
            if entry[2].done():
                continue
            if self._runnable(entry, sending):
                op, args, f = entry
                break
            self.pending.append(entry)
        else:
            return
        entries = [(args, f)]
        if op == "read":
            while self.pending and self.pending[0][0] == "read" and len(entries) < 128:
                _, other, waiter = self.pending.popleft()
                entries.append((other, waiter))
        try:
            if op == "read":
                states = await rpc(
                    "preference_states",
                    {"tokens": list(dict.fromkeys(t for t, _ in entries))},
                )
                for token, waiter in entries:
                    self.remember(token, states.get(token))
                    if not waiter.done():
                        waiter.set_result(states.get(token))
                return
            if op == "confirm_signup":
                result = await rpc("confirm_signup", args)
            elif op == "save":
                result = await rpc("save_preferences", args)
                self.remember(args["token"], result.get("state"))
            else:
                result = await self.apply_integration(rpc, **args)
            if not f.done():
                f.set_result(result)
        except Exception as exc:
            for _, waiter in entries:
                if not waiter.done():
                    waiter.set_exception(exc)

    def form_mac(self, token, version, browser, expiry):
        return hmac.digest(
            self.form_key, f"{token}:{version}:{browser}:{expiry}".encode(), "sha256"
        ).hex()

    async def preferences(self, request):
        token = request.match_info["token"]
        browser = request.cookies.get(COOKIE) or secrets.token_hex(24)
        note = ""
        status = 200
        if request.method == "POST":
            if request.content_type != "application/x-www-form-urlencoded":
                raise web.HTTPUnsupportedMediaType(headers=HEADERS)
            form = await request.post()
            version, expiry = form.get("version", ""), form.get("expires", "")
            mac = self.form_mac(token, version, browser, expiry)
            if not (
                expiry.isascii()
                and expiry.isdecimal()
                and len(expiry) <= 11
                and int(expiry) >= time.time()
                and hmac.compare_digest(
                    mac.encode(), str(form.get("csrf", "")).encode()
                )
            ):
                raise web.HTTPForbidden(
                    text="Please reopen the form and try again.", headers=HEADERS
                )
            topics = form.getall("topic", [])
            if any(not t.isascii() or not t.isdecimal() or len(t) > 10 for t in topics):
                raise web.HTTPBadRequest(headers=HEADERS)
            result = await self.submit(
                "save",
                dict(
                    token=token,
                    version=version,
                    subscribed=form.get("subscribed") == "on",
                    topics=list(map(int, topics)),
                ),
            )
            state = result.get("state")
            if result["status"] == "conflict":
                status, note = (
                    409,
                    "Preferences changed. Review the current choices and save again.",
                )
            else:
                note = "Your email preferences have been saved."
        else:
            expires, state = self.cache.get(token, (0, None))
            if expires <= time.monotonic():
                state = await self.submit("read", token)
        if not state:
            raise web.HTTPNotFound(text="Preference link unavailable.", headers=HEADERS)
        expiry = str(int(time.time()) + 3600)
        version = state["version"]
        items = "".join(
            f'<label><input type="checkbox" name="topic" value="{int(i)}"'
            f"{' checked' if i in state['selected'] else ''}>{escape(name)}</label>"
            for i, name in state["topics"]
        )
        topics = (
            f"<fieldset><legend>Email topics</legend>{items}</fieldset>"
            if items
            else ""
        )
        content = f"""{f'<p role="status">{note}</p>' if note else ""}<form method="post">
<input type="hidden" name="csrf" value="{self.form_mac(token, version, browser, expiry)}"><input type="hidden" name="version" value="{escape(version, quote=True)}">
<input type="hidden" name="expires" value="{expiry}"><label><input type="checkbox" name="subscribed" {"checked" if state["subscribed"] else ""}>Receive email</label>
{topics}<button type="submit">Save preferences</button></form>"""
        body = public_page("Email preferences", content, self.frame)
        response = web.Response(
            text=body, status=status, content_type="text/html", headers=HEADERS
        )
        response.set_cookie(
            COOKIE, browser, secure=True, httponly=True, samesite="Strict", path="/"
        )
        return response

    def identity(self, request):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            raise web.HTTPUnauthorized()
        digest = hashlib.sha256(auth[7:].encode()).hexdigest()
        for identity, spec in self.credentials.items():
            if hmac.compare_digest(digest, spec["sha256"]):
                return identity, spec
        raise web.HTTPUnauthorized()

    async def integration(self, request):
        identity, spec = self.identity(request)
        mode, scope = request.match_info.route.name.split("-")
        if scope not in spec["scopes"]:
            raise web.HTTPForbidden()
        try:
            body = await request.json()
        except (ValueError, UnicodeError, RecursionError):
            raise web.HTTPBadRequest(text="Invalid JSON.") from None
        _, _, key_field, allowed = OPERATIONS[scope]
        if not isinstance(body, dict) or body.keys() - allowed:
            raise web.HTTPBadRequest(text="Invalid request fields.")
        key = body.get(key_field)
        if not isinstance(key, str) or not key.strip() or len(key) > 200:
            raise web.HTTPBadRequest(text="A stable request ID is required.")
        try:
            json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        except (ValueError, UnicodeError, RecursionError):
            raise web.HTTPBadRequest(text="Unsupported JSON value.") from None
        if _contains_nul(body):
            raise web.HTTPBadRequest(text="Unsupported null character.")

        def valid_text(value):
            return isinstance(value, str) and bool(value.strip())

        profile = body.get("profile_external_id")
        if scope == "events":
            valid = (
                valid_text(profile)
                and valid_text(body.get("name"))
                and isinstance(body.get("payload", {}), (dict, type(None)))
            )
        elif scope == "transactional":
            valid = (
                valid_text(body.get("recipient"))
                and valid_text(body.get("template"))
                and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9._-]{0,99}", body["template"])
                and isinstance(body.get("data", {}), dict)
            )
        else:
            campaign_id = body.get("campaign_id")
            valid = (
                type(campaign_id) is int
                and 0 < campaign_id < 2**31
                and (profile is None or valid_text(profile))
                and isinstance(body.get("attributes", {}), (dict, type(None)))
            )
        if not valid:
            raise web.HTTPBadRequest(text="Invalid request fields.")
        if mode == "sync":
            output = await self.submit(
                "integration", dict(identity=identity, scope=scope, body=body)
            )
            return web.json_response(output)
        status, receipt = await self.spool.call("admit", identity, scope, key, body)
        if status == 409:
            raise web.HTTPConflict(text="ID already used for a different request.")
        if status == 503:
            raise web.HTTPServiceUnavailable(headers={"Retry-After": "5"})
        self.activity.set()
        return web.json_response(
            receipt,
            status=status,
            headers={"Location": "/api/v1/receipts/" + receipt["id"]},
        )

    async def receipt(self, request):
        identity, _ = self.identity(request)
        row = await self.spool.call("receipt", identity, request.match_info["receipt"])
        if not row:
            raise web.HTTPNotFound()
        return web.json_response(row, headers=HEADERS)

    async def apply_integration(self, rpc, identity, scope, body):
        spec = self.credentials.get(identity)
        if not spec or scope not in spec["scopes"]:
            raise web.HTTPForbidden()
        model, method, _, _ = OPERATIONS[scope]
        return await rpc(method, body, model=model, integration_key=spec["odoo_key"])
