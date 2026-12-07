from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .trace_log import BATCH, emit, scoped


class Trace(models.Model):
    _name = "oducustomer.trace"
    _description = "Pending diagnostic log record"
    _log_access = False

    line = fields.Text(required=True)
    queued_at = fields.Datetime(required=True, index=True)

    def _exchange(self, acknowledgements):
        if (
            not isinstance(acknowledgements, list)
            or len(acknowledgements) > BATCH
            or any(type(i) is not int or i <= 0 for i in acknowledgements)
        ):
            raise ValidationError(self.env._("Invalid trace acknowledgement."))
        cr = self.env.cr
        if acknowledgements:
            cr.execute(
                "DELETE FROM oducustomer_trace WHERE id = ANY(%s)", [acknowledgements]
            )
        cr.execute(
            "SELECT id,line FROM oducustomer_trace ORDER BY id LIMIT %s", [BATCH]
        )
        return cr.fetchall()

    @api.autovacuum
    def _gc_trace(self):
        self.env.cr.execute(
            "DELETE FROM oducustomer_trace WHERE queued_at < timezone('UTC', now()) - interval '1 day'"
        )


class Profile(models.Model):
    _inherit = "oducustomer.profile"

    trace_enabled = fields.Boolean(string="Trace contact", copy=False)

    _traced_contacts = models.Index("(id) WHERE trace_enabled")

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for profile in records.filtered("trace_enabled"):
            scoped("profile.created", profile=profile, subscribed=profile.subscribed)
        return records

    def write(self, values):
        disabling = (
            self.filtered("trace_enabled")
            if values.get("trace_enabled") is False
            else self.browse()
        )
        result = super().write(values)
        for profile in disabling:
            emit(self.env, "profile.trace_disabled", profile_id=profile.id)
        for profile in self.filtered("trace_enabled"):
            scoped(
                "profile.changed",
                profile=profile,
                fields=sorted(values),
                subscribed=profile.subscribed,
            )
        return result

    def unlink(self):
        for profile in self.filtered("trace_enabled"):
            scoped("profile.deleted", profile=profile)
        return super().unlink()


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    trace_enabled = fields.Boolean(string="Trace campaign", copy=False)

    def write(self, values):
        result = super().write(values)
        if "trace_enabled" in values:
            for campaign in self:
                emit(
                    self.env,
                    "campaign.trace_changed",
                    campaign_id=campaign.id,
                    enabled=campaign.trace_enabled,
                )
        return result


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    def write(self, values):
        result = super().write(values)
        if "state" in values:
            for journey in self:
                scoped("journey.state", journey=journey, state=journey.state)
        return result


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    @api.model_create_multi
    def create(self, vals_list):
        deliveries = super().create(vals_list)
        for delivery in deliveries:
            scoped("delivery.created", delivery=delivery, state=delivery.state)
        return deliveries

    def write(self, values):
        result = super().write(values)
        if "state" in values:
            for delivery in self:
                scoped("delivery.state", delivery=delivery, state=delivery.state)
        return result
