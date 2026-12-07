import secrets
from functools import lru_cache
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit


from odoo import fields, models


def _trackable(url):
    try:
        parts = urlsplit(url)
        return (
            parts.scheme in {"http", "https"}
            and bool(parts.hostname)
            and not parts.username
            and not parts.password
            and not any(ord(ch) < 32 for ch in url)
            and "\\" not in url
            and "{{" not in url
            and not parts.path.startswith("/oducustomer/")
        )
    except ValueError:
        return False


class _LinkPlan(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.line_starts = [0] + [i + 1 for i, c in enumerate(source) if c == "\n"]
        self.parts = []
        self.end = 0

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        destination = (dict(attrs).get("href") or "").strip()
        if not _trackable(destination):
            return
        line, column = self.getpos()
        start = self.line_starts[line - 1] + column
        self.parts.extend((self.source[self.end : start], "<a"))
        for name, value in attrs:
            if name == "href":
                self.parts.extend((' href="', ("click", destination), '"'))
            else:
                self.parts.append(
                    " " + name
                    if value is None
                    else f' {name}="{escape(value, quote=True)}"'
                )
        self.parts.append(">")
        self.end = start + len(self.get_starttag_text())


def _compile_links(body):
    parser = _LinkPlan(body)
    parser.feed(body)
    parser.close()
    return (*parser.parts, body[parser.end :])


_cached_links = lru_cache(maxsize=64)(_compile_links)


def _email_parts(body, tracking):
    parts = (
        (_cached_links(body) if len(body) <= 65536 else _compile_links(body))
        if tracking["click"]
        else (body,)
    )
    if tracking["open"]:
        parts += ('<img src="', ("open", ""), '" width="1" height="1" alt="">')
    return parts


class Step(models.Model):
    _inherit = "oducustomer.step"

    campaign_tracking = fields.Boolean(related="campaign_id.track_engagement")
    track_opens = fields.Boolean(string="Track opens", default=True)
    track_clicks = fields.Boolean(string="Track clicks", default=True)

    def _email_tracking(self):
        self.ensure_one()
        return dict(
            open=self.campaign_tracking and self.track_opens,
            click=self.campaign_tracking and self.track_clicks,
        )


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    track_engagement = fields.Boolean(string="Track opens and clicks", default=True)
    opened_count = fields.Integer(string="Opened emails", compute="_engagement_counts")
    clicked_count = fields.Integer(
        string="Clicked emails", compute="_engagement_counts"
    )

    def _engagement_counts(self):
        rows = self.env["oducustomer.tracker"]._read_group(
            [("campaign_id", "in", self.ids), ("hits", ">", 0)],
            ["campaign_id", "kind"],
            ["delivery_id:count_distinct"],
        )
        counts = {(campaign, kind): count for campaign, kind, count in rows}
        for campaign in self:
            campaign.opened_count = counts.get((campaign, "open"), 0)
            campaign.clicked_count = counts.get((campaign, "click"), 0)


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    tracker_ids = fields.One2many(
        "oducustomer.tracker", "delivery_id", string="Engagement"
    )

    def _outgoing_body(self):
        self.ensure_one()
        if not self.campaign_id.track_engagement:
            return self.body
        # Older revisions and standalone deliveries inherit the campaign switch.
        tracking = self._published_step().get("tracking", {"open": True, "click": True})
        if not any(tracking.values()):
            return self.body
        # Claims hold the delivery row lock. Reuse targets across lease recovery.
        trackers = {(t.kind, t.destination or ""): t for t in self.tracker_ids}
        base = (
            self.env.ref("oducustomer.service_config").sudo()._public_origin()
            + "/oducustomer/track/"
        )
        parts = _email_parts(str(self.body or ""), tracking)
        missing = dict.fromkeys(
            part for part in parts if isinstance(part, tuple) and part not in trackers
        )
        if missing:
            records = self.env["oducustomer.tracker"].create(
                [
                    {"delivery_id": self.id, "kind": kind, "destination": destination}
                    for kind, destination in missing
                ]
            )
            trackers.update({(t.kind, t.destination or ""): t for t in records})
        return "".join(
            escape(base + part[0] + "/" + trackers[part].token, quote=True)
            if isinstance(part, tuple)
            else part
            for part in parts
        )


class Tracker(models.Model):
    _name = "oducustomer.tracker"
    _description = "Email engagement"
    _order = "delivery_id, id"

    delivery_id = fields.Many2one(
        "oducustomer.delivery", required=True, index=True, ondelete="cascade"
    )
    campaign_id = fields.Many2one(
        related="delivery_id.campaign_id", store=True, index=True
    )
    kind = fields.Selection([("open", "Open"), ("click", "Click")], required=True)
    destination = fields.Char()
    token = fields.Char(
        default=lambda self: secrets.token_urlsafe(32),
        required=True,
        copy=False,
        groups="base.group_system",
    )
    hits = fields.Integer(string="Requests", default=0, required=True)
    first_at = fields.Datetime(string="First request")
    last_at = fields.Datetime(string="Latest request")
    _token_unique = models.Constraint(
        "UNIQUE(token)", "Engagement token must be unique."
    )

    def _record_hit(self):
        self.ensure_one()
        self.env.cr.execute(
            """UPDATE oducustomer_tracker
                                  SET hits=hits+1,
                                      first_at=COALESCE(first_at, timezone('UTC', now())),
                                      last_at=GREATEST(last_at, timezone('UTC', now()))
                                WHERE id=%s RETURNING hits""",
            [self.id],
        )
        first = self.env.cr.fetchone()[0] == 1
        self.invalidate_recordset(["hits", "first_at", "last_at"], flush=False)
        if first:
            self.env["oducustomer.journey"]._notify_waiters(
                journey=self.delivery_id.journey_id
            )
