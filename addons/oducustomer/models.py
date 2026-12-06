import hashlib
import random
import uuid
from datetime import timedelta

from odoo import api, fields, models
from odoo.addons.bus.websocket import WebsocketConnectionHandler
from odoo.exceptions import AccessError, UserError, ValidationError


class Profile(models.Model):
    _name = "oducustomer.profile"
    _description = "Audience profile"

    name = fields.Char(required=True)
    external_id = fields.Char(required=True, index=True)
    email = fields.Char(required=True)
    partner_id = fields.Many2one("res.partner")
    subscribed = fields.Boolean(string="Email consent", default=False)
    segment_ids = fields.Many2many("oducustomer.segment", string="Manual segments")
    delivery_ids = fields.One2many("oducustomer.delivery", "profile_id")
    _identity = models.Constraint("UNIQUE(external_id)", "External ID must be unique.")


class Segment(models.Model):
    _name = "oducustomer.segment"
    _description = "Audience segment"

    name = fields.Char(required=True)
    kind = fields.Selection([("manual", "Manual"), ("domain", "Dynamic")], required=True, default="manual")
    email_suffix = fields.Char(string="Email ends with")
    profile_ids = fields.Many2many("oducustomer.profile", string="Manual members")

    def _audience(self):
        self.ensure_one()
        if self.kind == "manual":
            return self.profile_ids.filtered("subscribed")
        domain = [("subscribed", "=", True)]
        if self.email_suffix:
            domain.append(("email", "=ilike", "%" + self.email_suffix))
        return self.env["oducustomer.profile"].search(domain)


class Template(models.Model):
    _name = "oducustomer.template"
    _description = "Customer email template"

    name = fields.Char(required=True)
    subject = fields.Char(required=True)
    body = fields.Html(required=True, sanitize=True)


class Campaign(models.Model):
    _name = "oducustomer.campaign"
    _description = "Email campaign"

    name = fields.Char(required=True)
    segment_id = fields.Many2one("oducustomer.segment", required=True, ondelete="restrict")
    starts_at = fields.Datetime(required=True, default=fields.Datetime.now)
    step_ids = fields.One2many("oducustomer.step", "campaign_id", copy=True)
    delivery_ids = fields.One2many("oducustomer.delivery", "campaign_id")
    state = fields.Selection([("draft", "Draft"), ("running", "Scheduled")], default="draft", readonly=True)

    def action_schedule(self):
        self.ensure_one()
        self.check_access("write")
        self.env.cr.execute("SELECT id FROM oducustomer_campaign WHERE id=%s FOR UPDATE", [self.id])
        self.invalidate_recordset()
        if self.state != "draft":
            return
        if not self.step_ids or not any(step.kind == "email" for step in self.step_ids):
            raise UserError(self.env._("Add an email step before scheduling."))
        audience = self.segment_id._audience()
        if not audience:
            raise UserError(self.env._("The segment has no subscribed profiles."))
        # Freeze content and due dates together with the recipient selection.
        rows = []
        for profile in audience:
            due = self.starts_at
            for step in self.step_ids:
                if step.kind == "wait":
                    due += timedelta(minutes=random.randint(step.min_minutes, step.max_minutes))
                else:
                    rows.append(dict(campaign_id=self.id, profile_id=profile.id, due=due,
                                     subject=step.template_id.subject, body=step.template_id.body,
                                     step_sequence=step.sequence))
        self.env["oducustomer.delivery"].sudo().create(rows)
        self.state = "running"
        self.env["bus.bus"]._sendone(self.env["oducustomer.delivery"]._channel(), "oducustomer.wake", {})


class Step(models.Model):
    _name = "oducustomer.step"
    _description = "Campaign step"
    _order = "sequence, id"

    sequence = fields.Integer(default=10)
    campaign_id = fields.Many2one("oducustomer.campaign", required=True, ondelete="cascade")
    kind = fields.Selection([("email", "Send email"), ("wait", "Wait")], required=True, default="email")
    template_id = fields.Many2one("oducustomer.template", ondelete="restrict")
    min_minutes = fields.Integer()
    max_minutes = fields.Integer()
    _delay = models.Constraint("CHECK(min_minutes >= 0 AND max_minutes >= min_minutes)", "Check the delay bounds.")
    _template = models.Constraint("CHECK(kind != 'email' OR template_id IS NOT NULL)", "Choose an email template.")


class Delivery(models.Model):
    _name = "oducustomer.delivery"
    _description = "Scheduled email"
    _order = "due, id"

    campaign_id = fields.Many2one("oducustomer.campaign", required=True, ondelete="restrict")
    profile_id = fields.Many2one("oducustomer.profile", required=True, ondelete="restrict")
    step_sequence = fields.Integer()
    subject = fields.Char(required=True)
    body = fields.Html(required=True)
    due = fields.Datetime(required=True, index=True)
    state = fields.Selection([(key, label) for key, label in [
        ("pending", "Pending"), ("sending", "Sending"), ("accepted", "SMTP accepted"),
        ("skipped", "Skipped"), ("failed", "Failed"), ("unknown", "Unconfirmed")]],
        required=True, default="pending", index=True)
    claim = fields.Char(copy=False, groups="oducustomer.group_worker")
    claimed_at = fields.Datetime()
    detail = fields.Char()

    def _worker(self):
        if not self.env.user.has_group("oducustomer.group_worker"):
            raise AccessError(self.env._("Delivery service access required."))

    def _channel(self):
        secret = self.env["ir.config_parameter"].sudo().get_param("database.secret")
        return hashlib.sha256(("oducustomer.wake:" + secret).encode()).hexdigest()

    @api.model
    def bus_settings(self):
        self._worker()
        return dict(version=WebsocketConnectionHandler._VERSION, channel=self._channel())

    @api.model
    def claim_batch(self):
        self._worker()
        now = fields.Datetime.now()
        deliveries = self.sudo()
        stale = deliveries.search([("state", "=", "sending"), ("claimed_at", "<", now - timedelta(minutes=5))])
        if stale:
            self.env.cr.execute("""UPDATE oducustomer_delivery SET state='unknown'
                                   WHERE id = ANY(%s) AND state='sending'""", [stale.ids])
        self.env.cr.execute("""
            SELECT d.id FROM oducustomer_delivery d
            WHERE d.state='pending' AND d.due <= %s
              AND NOT EXISTS (SELECT 1 FROM oducustomer_delivery prior
                               WHERE prior.campaign_id=d.campaign_id AND prior.profile_id=d.profile_id
                                 AND prior.id < d.id AND prior.state IN ('pending','sending','unknown'))
            ORDER BY d.due, d.id LIMIT 16 FOR UPDATE OF d SKIP LOCKED
        """, [now])
        batch = []
        for record in deliveries.browse([row[0] for row in self.env.cr.fetchall()]):
            profile = record.profile_id
            if not profile.subscribed:
                record.state = "skipped"
                continue
            token = uuid.uuid4().hex
            record.write({"state": "sending", "claim": token, "claimed_at": now})
            batch.append(dict(id=record.id, claim=token, email=profile.email,
                              name=profile.name, subject=record.subject, body=record.body))
        return batch

    @api.model
    def finish(self, delivery_id, claim, outcome, detail=""):
        self._worker()
        if outcome not in ("accepted", "unknown", "failed", "skipped"):
            raise ValidationError(self.env._("Unsupported delivery status."))
        self.env.cr.execute("""UPDATE oducustomer_delivery SET state=%s, detail=%s
                               WHERE id=%s AND claim=%s AND state IN ('sending','unknown')""",
                            [outcome, detail[:200], delivery_id, claim])
        return True
