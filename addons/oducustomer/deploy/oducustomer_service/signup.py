"""Public double-opt-in forms and the persistent confirmation outbox."""

import asyncio
from email.message import EmailMessage
import hashlib
import hmac
from html import escape
import json
import re
import secrets
import time

import aiosmtplib
from aiohttp import web

from public_i18n import copy_for

SYNTHETIC = re.compile(r"[a-z0-9._+-]+@(?:[a-z0-9-]+\.)*example\.test")
SCHEMA = """
CREATE TABLE IF NOT EXISTS signup(
    digest TEXT PRIMARY KEY, form_key TEXT NOT NULL, version TEXT NOT NULL, email TEXT NOT NULL,
    attrs TEXT NOT NULL, secret TEXT, created INTEGER NOT NULL, retry INTEGER NOT NULL,
    confirmed INTEGER NOT NULL DEFAULT 0, language TEXT NOT NULL DEFAULT 'en', UNIQUE(form_key,email));
CREATE TABLE IF NOT EXISTS signup_stat_outbox(
    ticket TEXT PRIMARY KEY, form_key TEXT NOT NULL, tags TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS signup_created ON signup(created);
CREATE INDEX IF NOT EXISTS signup_recipient ON signup(email,created);
CREATE INDEX IF NOT EXISTS signup_outbox ON signup(retry) WHERE secret IS NOT NULL;
"""


class SignupStore:
    def signup_request(self, form_key, version, email, attrs, tags, language="en"):
        now = int(time.time())
        with self.db:
            self.db.execute("DELETE FROM signup WHERE created<=?", (now - 86400,))
            recent = self.db.execute(
                "SELECT form_key,version,attrs,confirmed,language FROM signup WHERE email=? AND created>?",
                (email, now - 300),
            ).fetchall()
            for old_key, old_version, old_attrs, confirmed, old_language in recent:
                if old_key == form_key:
                    return (
                        not confirmed
                        and old_language == language
                        and old_version == version
                        and json.loads(old_attrs) == attrs
                    )
            if len(recent) >= 3:
                return False
            if (
                self.db.execute(
                    "SELECT count(*) FROM signup WHERE created>?", (now - 60,)
                ).fetchone()[0]
                >= 60
            ):
                return False
            token = secrets.token_urlsafe(32)
            digest = hashlib.sha256(token.encode()).hexdigest()
            self.db.execute(
                """INSERT OR REPLACE INTO signup
                (digest,form_key,version,email,attrs,secret,created,retry,language) VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    digest,
                    form_key,
                    version,
                    email,
                    json.dumps(attrs),
                    token,
                    now,
                    now,
                    language,
                ),
            )
            self.db.execute(
                "INSERT INTO signup_stat_outbox(ticket,form_key,tags) VALUES(?,?,?)",
                (digest, form_key, json.dumps(tags)),
            )
        return True

    def signup_stat_batch(self):
        rows = self.db.execute(
            "SELECT ticket,form_key,tags FROM signup_stat_outbox ORDER BY rowid LIMIT 100"
        )
        return [
            dict(ticket=ticket, form_key=key, tags=json.loads(tags))
            for ticket, key, tags in rows
        ]

    def signup_stat_ack(self, tickets):
        with self.db:
            self.db.executemany(
                "DELETE FROM signup_stat_outbox WHERE ticket=?", ((t,) for t in tickets)
            )

    def signup_jobs(self):
        now = int(time.time())
        with self.db:
            self.db.execute("DELETE FROM signup WHERE created<=?", (now - 86400,))
            rows = self.db.execute(
                """SELECT digest,form_key,version,email,secret,language FROM signup
                WHERE secret IS NOT NULL AND retry<=? ORDER BY retry LIMIT 8""",
                (now,),
            ).fetchall()
            self.db.executemany(
                "UPDATE signup SET retry=? WHERE digest=?",
                ((now + 60, r[0]) for r in rows),
            )
        return rows

    def signup_sent(self, digest):
        with self.db:
            self.db.execute("UPDATE signup SET secret=NULL WHERE digest=?", (digest,))

    def signup_lookup(self, digest):
        return self.db.execute(
            """SELECT form_key,version,email,attrs,confirmed,language FROM signup
                                  WHERE digest=? AND created>?""",
            (digest, int(time.time()) - 86400),
        ).fetchone()

    def signup_complete(self, digest):
        with self.db:
            self.db.execute(
                "UPDATE signup SET confirmed=1,attrs='{}',secret=NULL WHERE digest=?",
                (digest,),
            )


class SignupPages:
    def __init__(self, gateway):
        self.gateway = gateway
        self.forms = {}
        self.origin = ""
        self.mail_ready = asyncio.Event()

    def routes(self, app):
        for path, handler in [
            (r"/forms/{key:[a-f0-9]{32}}", self.form),
            (r"/forms/confirm/{token:[A-Za-z0-9_-]{43}}", self.confirm),
        ]:
            app.router.add_get(path, self.gateway.public_handler(handler))
            app.router.add_post(path, self.gateway.public_handler(handler))

    def inputs(self, request, scope):
        from gateway import COOKIE

        browser = request.cookies.get(COOKIE) or secrets.token_hex(24)
        expiry = str(int(time.time()) + 3600)
        mac = self.gateway.form_mac(scope, "signup", browser, expiry)
        return (
            browser,
            f'<input type="hidden" name="expires" value="{expiry}"><input type="hidden" name="csrf" value="{mac}">',
        )

    async def posted(self, request, scope):
        from gateway import COOKIE

        if request.content_type != "application/x-www-form-urlencoded":
            raise web.HTTPUnsupportedMediaType()
        data = await request.post()
        expiry = data.get("expires", "")
        browser = request.cookies.get(COOKIE, "")
        if not (
            browser
            and re.fullmatch(r"[0-9]{1,11}", expiry)
            and int(expiry) >= time.time()
            and hmac.compare_digest(
                self.gateway.form_mac(scope, "signup", browser, expiry).encode(),
                data.get("csrf", "").encode(),
            )
        ):
            raise web.HTTPForbidden()
        return data

    def definition(self, key, language):
        form = self.forms.get(key, {})
        return form.get("locales", {}).get(language, form)

    def page(self, request, title, content, status=200, *, browser=None):
        from gateway import HEADERS, COOKIE, public_page

        html = public_page(
            title,
            content,
            self.gateway.frame,
            request.get("appearance"),
            language=request["language"],
        )
        res = web.Response(
            text=html, content_type="text/html", status=status, headers=HEADERS
        )
        if browser:
            res.set_cookie(
                COOKIE, browser, secure=True, httponly=True, samesite="Strict", path="/"
            )
        if status == 429:
            res.headers["Retry-After"] = "60"
        return res

    def notice(self, request, title, detail, status=200):
        copy = copy_for(self.gateway.frame, request["language"])
        return self.page(request, copy[title], f"<p>{escape(copy[detail])}</p>", status)

    async def form(self, request):
        from gateway import language_switch

        key = request.match_info["key"]
        frame = self.gateway.frame
        locales = frame.get("locales", {})
        data = {}
        if request.method == "POST":
            if request.content_type != "application/x-www-form-urlencoded":
                raise web.HTTPUnsupportedMediaType()
            data = await request.post()
            if data.get("language") in locales:
                request["language"] = data["language"]
        language = request["language"]
        form = self.definition(key, language)
        if not form or not self.origin:
            return self.notice(request, "unavailable", "missing", 404)
        request["appearance"] = form.get("appearance")
        tags = {}
        for field in form["fields"]:
            if not (parameter := field.get("parameter")):
                continue
            values = request.query.getall(parameter, [])
            if len(values) > 1 or any(len(v) > 500 or "\x00" in v for v in values):
                return self.notice(request, "problem", "parameters", 400)
            if values and values[0].strip():
                tags[field["key"]] = values[0].strip()

        def scope(definition, tag):
            return (
                key
                + definition["version"]
                + ":"
                + tag
                + ":"
                + json.dumps(tags, sort_keys=True)
            )

        error = ""
        if request.method == "POST":
            await self.posted(request, scope(form, language))
            if "switch" in data:
                if data["switch"] not in locales:
                    raise web.HTTPBadRequest()
                language = request["language"] = data["switch"]
                form = self.definition(key, language)
                request["appearance"] = form.get("appearance")
            else:
                email = data.get("email", "").strip().lower()
                attrs = tags.copy()
                for field in form["fields"]:
                    if field.get("parameter"):
                        continue
                    value = data.get("attr." + field["key"], "").strip()
                    if (
                        len(value) > 500
                        or "\x00" in value
                        or (field["required"] and not value)
                    ):
                        error = "fields"
                        break
                    if value:
                        attrs[field["key"]] = value
                if (
                    not SYNTHETIC.fullmatch(email)
                    or len(email) > 254
                    or data.get("consent") != "yes"
                ):
                    error = "address"
                if not error:
                    if not await self.gateway.spool.call(
                        "signup_request",
                        key,
                        form["version"],
                        email,
                        attrs,
                        tags,
                        language,
                    ):
                        return self.notice(request, "invalid", "retry", 429)
                    self.mail_ready.set()
                    return self.notice(request, "check", "finish")
        copy = copy_for(frame, language)
        browser, hidden = self.inputs(request, scope(form, language))
        fields_html = "".join(
            f'<label class="entry">{escape(f["label"])}<input name="attr.{escape(f["key"])}" '
            f'value="{escape(data.get("attr." + f["key"], "")[:500])}" maxlength="500" '
            f"{'required' if f['required'] else ''}></label>"
            for f in form["fields"]
            if not f.get("parameter")
        )
        message = f'<p role="alert">{escape(copy[error])}</p>' if error else ""
        content = f"""<p class="intro">{escape(form["description"])}</p>{message}<form method="post">{hidden}
<input type="hidden" name="language" value="{escape(language)}">
<label class="entry">{escape(copy["email"])}<input type="email" name="email" autocomplete="email" maxlength="254" value="{escape(data.get("email", "")[:254])}" required></label>{fields_html}
<label><input name="consent" type="checkbox" value="yes" required {"checked" if data.get("consent") == "yes" else ""}>{escape(copy["consent"])}</label>
<button type="submit">{escape(copy["send"])}</button>{language_switch(frame, language)}</form>"""
        return self.page(
            request, form["title"], content, 400 if error else 200, browser=browser
        )

    async def confirm(self, request):
        digest = hashlib.sha256(request.match_info["token"].encode()).hexdigest()
        row = await self.gateway.spool.call("signup_lookup", digest)
        if not row:
            return self.notice(request, "unavailable", "expired", 410)
        key, version, email, attrs, confirmed, language = row
        request["language"] = language
        form = self.definition(key, language)
        request["appearance"] = form.get("appearance")
        if confirmed:
            return self.notice(request, "confirmed", "complete")
        if not form or form["version"] != version:
            return self.notice(request, "changed", "current", 410)
        if request.method == "POST":
            await self.posted(request, digest)
            result = await self.gateway.submit(
                "confirm_signup",
                dict(
                    form_key=key,
                    version=version,
                    ticket=digest,
                    email=email,
                    attributes=json.loads(attrs),
                    language=language,
                ),
            )
            if result != "confirmed":
                return self.notice(request, "invalid", "contact", 409)
            await self.gateway.spool.call("signup_complete", digest)
            return self.notice(request, "confirmed", "complete")
        copy = copy_for(self.gateway.frame, language)
        browser, hidden = self.inputs(request, digest)
        values = json.loads(attrs)
        details = "".join(
            f"<dt>{escape(f['label'])}</dt><dd>{escape(values[f['key']])}</dd>"
            for f in form["fields"]
            if not f.get("parameter") and f["key"] in values
        )
        return self.page(
            request,
            copy["confirm"],
            f"<p>{escape(form['title'])}</p><dl><dt>{escape(copy['recipient'])}</dt><dd>{escape(email)}</dd>{details}</dl>"
            f'<form method="post">{hidden}<button>{escape(copy["signup"])}</button></form>',
            browser=browser,
        )

    def message(self, email, digest, token, form, language):
        frame = self.gateway.frame
        copy = copy_for(frame, language)
        shared = frame.get("locales", {}).get(language, frame)
        appearance = form.get("appearance", {})
        msg = EmailMessage()
        msg["To"], msg["From"] = email, "campaigns@example.test"
        msg["Subject"] = copy["confirm"]
        msg["Message-ID"] = f"<signup-{digest}@example.test>"
        lines = [
            appearance.get("header") or shared.get("header"),
            form["title"],
            copy["signup"],
            f"{self.origin}/forms/confirm/{token}?lang={language}",
            copy["expires"],
            appearance.get("footer") or shared.get("footer"),
        ]
        msg.set_content("\n\n".join(line for line in lines if line))
        # set_content() clears existing Content-* headers.
        msg["Content-Language"] = language
        return msg

    async def send_mail(self, host):
        while True:
            self.mail_ready.clear()
            if self.origin:
                for (
                    digest,
                    key,
                    version,
                    email,
                    token,
                    language,
                ) in await self.gateway.spool.call("signup_jobs"):
                    form = self.definition(key, language)
                    if (
                        form
                        and form["version"] == version
                        and SYNTHETIC.fullmatch(email)
                    ):
                        msg = self.message(email, digest, token, form, language)
                        try:
                            await aiosmtplib.send(
                                msg,
                                hostname=host,
                                port=1025,
                                start_tls=False,
                                timeout=10,
                            )
                        except (OSError, aiosmtplib.SMTPException, TimeoutError):
                            continue
                    await self.gateway.spool.call("signup_sent", digest)
            try:
                await asyncio.wait_for(self.mail_ready.wait(), timeout=5)
            except TimeoutError:
                pass
