import secrets
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit


from odoo import fields, models
from odoo.exceptions import UserError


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


class _EmailLinks(HTMLParser):
    """Replace only trackable anchor start tags, preserving all other email markup."""

    def __init__(self, source, tracker_url):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.tracker_url = tracker_url
        self.line_starts = [0] + [
            index + 1 for index, char in enumerate(source) if char == "\n"
        ]
        self.parts = []
        self.end = 0

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        destination = (dict(attrs).get("href") or "").strip()
        if not _trackable(destination):
            return
        url = self.tracker_url("click", destination)
        line, column = self.getpos()
        start = self.line_starts[line - 1] + column
        self.parts.append(self.source[self.end : start])
        rendered = []
        for name, value in attrs:
            if name == "href":
                value = url
            rendered.append(
                name if value is None else f'{name}="{escape(value, quote=True)}"'
            )
        self.parts.append("<a " + " ".join(rendered) + ">")
        self.end = start + len(self.get_starttag_text())

    def render(self, track_opens=True, track_clicks=True):
        body = self.source
        if track_clicks:
            self.feed(body)
            self.close()
            self.parts.append(body[self.end :])
            body = "".join(self.parts)
        if track_opens:
            pixel = escape(self.tracker_url("open"), quote=True)
            body += f'<img src="{pixel}" width="1" height="1" alt="">'
        return body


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
        service_url = self.env.ref("oducustomer.service_config").sudo().public_url
        if not service_url:
            raise UserError(
                self.env._(
                    "Configure the public tracking URL in Email service before sending tracked email."
                )
            )
        base = service_url.rstrip("/") + "/oducustomer/track/"

        def tracker_url(kind, destination=""):
            key = (kind, destination)
            if key not in trackers:
                trackers[key] = self.env["oducustomer.tracker"].create(
                    {"delivery_id": self.id, "kind": kind, "destination": destination}
                )
            return base + kind + "/" + trackers[key].token

        return _EmailLinks(str(self.body or ""), tracker_url).render(
            track_opens=tracking["open"], track_clicks=tracking["click"]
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
