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

SYNTHETIC = re.compile(r"[a-z0-9._+-]+@(?:[a-z0-9-]+\.)*example\.test")
SCHEMA = """
CREATE TABLE IF NOT EXISTS signup(
    digest TEXT PRIMARY KEY, form_key TEXT NOT NULL, version TEXT NOT NULL, email TEXT NOT NULL,
    attrs TEXT NOT NULL, secret TEXT, created INTEGER NOT NULL, retry INTEGER NOT NULL,
    confirmed INTEGER NOT NULL DEFAULT 0, UNIQUE(form_key,email));
CREATE TABLE IF NOT EXISTS signup_stat_outbox(
    ticket TEXT PRIMARY KEY, form_key TEXT NOT NULL, tags TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS signup_created ON signup(created);
CREATE INDEX IF NOT EXISTS signup_recipient ON signup(email,created);
CREATE INDEX IF NOT EXISTS signup_outbox ON signup(retry) WHERE secret IS NOT NULL;
"""


class SignupStore:
    def signup_request(self, form_key, version, email, attrs, tags):
        now = int(time.time())
        with self.db:
            self.db.execute("DELETE FROM signup WHERE created<=?", (now - 86400,))
            recent = self.db.execute(
                "SELECT form_key,version,attrs,confirmed FROM signup WHERE email=? AND created>?",
                (email, now - 300),
            ).fetchall()
            for old_key, old_version, old_attrs, confirmed in recent:
                if old_key == form_key:
                    return (
                        not confirmed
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
                (digest, form_key,version,email,attrs,secret,created,retry) VALUES(?,?,?,?,?,?,?,?)""",
                (digest, form_key, version, email, json.dumps(attrs), token, now, now),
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
                """SELECT digest,form_key,version,email,secret FROM signup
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
            """SELECT form_key,version,email,attrs,confirmed FROM signup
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
            app.router.add_get(path, handler)
            app.router.add_post(path, handler)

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
            raise web.HTTPForbidden(text="Please reopen the form.")
        return data

    def page(self, title, content, browser, status=200, *, form=None):
        from gateway import HEADERS, COOKIE, public_page

        html = public_page(
            title, content, self.gateway.frame, (form or {}).get("appearance")
        )
        res = web.Response(
            text=html, content_type="text/html", status=status, headers=HEADERS
        )
        res.set_cookie(
            COOKIE, browser, secure=True, httponly=True, samesite="Strict", path="/"
        )
        return res

    async def form(self, request):
        key = request.match_info["key"]
        form = self.forms.get(key)
        if not form or not self.origin:
            raise web.HTTPNotFound()
        attrs = {}
        visible = []
        for field in form["fields"]:
            parameter = field.get("parameter")
            if not parameter:
                visible.append(field)
                continue
            values = request.query.getall(parameter, [])
            if len(values) > 1 or any(len(v) > 500 or "\x00" in v for v in values):
                raise web.HTTPBadRequest(text="Check the parameters in the form link.")
            if values and values[0].strip():
                attrs[field["key"]] = values[0].strip()
        scope = key + form["version"]
        if attrs:
            scope += ":" + json.dumps(attrs, sort_keys=True)
        browser, hidden = self.inputs(request, scope)
        if request.method == "POST":
            data = await self.posted(request, scope)
            email = data.get("email", "").strip().lower()
            tags = attrs.copy()
            for field in visible:
                value = data.get("attr." + field["key"], "").strip()
                if (
                    len(value) > 500
                    or "\x00" in value
                    or (field["required"] and not value)
                ):
                    raise web.HTTPBadRequest(
                        text="Check the required fields and their length."
                    )
                if value:
                    attrs[field["key"]] = value
            if (
                not SYNTHETIC.fullmatch(email)
                or len(email) > 254
                or data.get("consent") != "yes"
            ):
                raise web.HTTPBadRequest(
                    text="Enter an example.test email address and agree to receive email."
                )
            if not await self.gateway.spool.call(
                "signup_request", key, form["version"], email, attrs, tags
            ):
                raise web.HTTPTooManyRequests(headers={"Retry-After": "60"})
            self.mail_ready.set()
            return self.page(
                "Check your email",
                "<p>Open the confirmation email to finish signing up.</p>",
                browser,
                form=form,
            )
        fields_html = "".join(
            f'<label class="entry">{escape(f["label"])}<input name="attr.{escape(f["key"])}" maxlength="500" {"required" if f["required"] else ""}></label>'
            for f in visible
        )
        content = f"""<p class="intro">{escape(form["description"])}</p><form method="post">{hidden}
<label class="entry">Email<input type="email" name="email" autocomplete="email" maxlength="254" required></label>{fields_html}
<label><input name="consent" type="checkbox" value="yes" required>I agree to receive email.</label>
<button>Send confirmation email</button></form>"""
        return self.page(form["title"], content, browser, form=form)

    async def confirm(self, request):
        digest = hashlib.sha256(request.match_info["token"].encode()).hexdigest()
        browser, hidden = self.inputs(request, digest)
        row = await self.gateway.spool.call("signup_lookup", digest)
        if not row:
            return self.page(
                "Link unavailable",
                "<p>Please fill in the signup form again.</p>",
                browser,
                410,
            )
        key, version, email, attrs, confirmed = row
        form = self.forms.get(key)
        if confirmed:
            return self.page(
                "Email confirmed", "<p>Your signup is complete.</p>", browser, form=form
            )
        if not form or form["version"] != version:
            return self.page(
                "Form changed",
                "<p>Please fill in the current signup form.</p>",
                browser,
                410,
                form=form,
            )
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
                ),
            )
            if result != "confirmed":
                return self.page(
                    "Signup unavailable",
                    "<p>Please contact the organizer or submit the current form.</p>",
                    browser,
                    409,
                    form=form,
                )
            await self.gateway.spool.call("signup_complete", digest)
            return self.page(
                "Email confirmed", "<p>Your signup is complete.</p>", browser, form=form
            )
        values = json.loads(attrs)
        details = "".join(
            f"<dt>{escape(f['label'])}</dt><dd>{escape(values[f['key']])}</dd>"
            for f in form["fields"]
            if not f.get("parameter") and f["key"] in values
        )
        return self.page(
            "Confirm your email",
            f'<p>Sign up for {escape(form["title"])} and receive email at {escape(email)}.</p><dl>{details}</dl><form method="post">{hidden}<button>Confirm signup</button></form>',
            browser,
            form=form,
        )

    async def send_mail(self, host):
        while True:
            self.mail_ready.clear()
            if self.origin:
                for digest, key, version, email, token in await self.gateway.spool.call(
                    "signup_jobs"
                ):
                    form = self.forms.get(key)
                    if (
                        form
                        and form["version"] == version
                        and SYNTHETIC.fullmatch(email)
                    ):
                        msg = EmailMessage()
                        msg["To"], msg["From"] = email, "campaigns@example.test"
                        msg["Subject"] = "Confirm your email"
                        msg["Message-ID"] = f"<signup-{digest}@example.test>"
                        msg.set_content(
                            f"Confirm your signup for {form['title']}:\n\n{self.origin}/forms/confirm/{token}\n\nThis link expires in 24 hours."
                        )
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
