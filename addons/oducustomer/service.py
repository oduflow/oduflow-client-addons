from datetime import timedelta
import json
from urllib.parse import urlsplit
from uuid import UUID

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ServiceConfig(models.Model):
    _name = "oducustomer.service.config"
    _description = "Email service settings"

    name = fields.Char(default="Email service", required=True)
    public_url = fields.Char(string="Public tracking URL")
    connections = fields.Integer(
        string="Concurrent Odoo requests", default=1, required=True
    )
    batch_size = fields.Integer(
        string="Tracking targets per batch", default=250, required=True
    )
    interval = fields.Integer(
        string="Flush interval (seconds)", default=5, required=True
    )
    _limits = models.Constraint(
        "CHECK(connections BETWEEN 1 AND 16 AND batch_size BETWEEN 1 AND 1000 AND interval BETWEEN 1 AND 300)",
        "Use 1–16 connections, 1–1000 targets per batch and a 1–300 second interval.",
    )

    @api.constrains("public_url")
    def _check_url(self):
        for config in self.filtered("public_url"):
            try:
                url = urlsplit(config.public_url)
                valid = (
                    url.scheme == "https"
                    and url.hostname
                    and not url.username
                    and not url.password
                    and url.path in ("", "/")
                    and not url.query
                    and not url.fragment
                    and url.hostname != urlsplit(self.get_base_url()).hostname
                    and not any(c.isspace() or c == "\\" for c in config.public_url)
                )
                _ = url.port
            except ValueError:
                valid = False
            if not valid:
                raise ValidationError(
                    self.env._(
                        "Enter the HTTPS origin of the tracking service, on a separate hostname from Odoo."
                    )
                )


class TrackingQueue(models.Model):
    _name = "oducustomer.tracking.queue"
    _description = "Tracking queue snapshot"
    _log_access = False

    pending_events = fields.Float(digits=(20, 0), readonly=True)
    oldest_age_seconds = fields.Integer(readonly=True)
    confirmed_per_minute = fields.Float(digits=(20, 0), readonly=True)
    has_processing_metrics = fields.Boolean(readonly=True)
    reported_at = fields.Datetime(readonly=True)
    stale = fields.Boolean(compute="_compute_stale")

    @api.depends("reported_at")
    def _compute_stale(self):
        cutoff = fields.Datetime.now() - timedelta(seconds=60)
        for snapshot in self:
            snapshot.stale = bool(
                snapshot.reported_at and snapshot.reported_at <= cutoff
            )


class TrackingBatch(models.Model):
    _name = "oducustomer.tracking.batch"
    _description = "Applied tracking batch"
    _log_access = False

    batch_key = fields.Char(required=True)
    _once = models.Constraint("UNIQUE(batch_key)", "Tracking batch already applied.")


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    @api.model
    def service_settings(
        self, pending_events=None, oldest_age_seconds=None, confirmed_per_minute=None
    ):
        self._worker()
        if pending_events is not None:
            if type(pending_events) is not int or not 0 <= pending_events < 2**53:
                raise ValidationError(self.env._("Invalid tracking event count."))
            extended = confirmed_per_minute is not None
            if extended and (
                type(confirmed_per_minute) is not int
                or not 0 <= confirmed_per_minute < 2**53
            ):
                raise ValidationError(self.env._("Invalid tracking confirmation rate."))
            if oldest_age_seconds is not None and (
                type(oldest_age_seconds) is not int
                or not 0 <= oldest_age_seconds < 2**31
            ):
                raise ValidationError(self.env._("Invalid tracking event age."))
            if (oldest_age_seconds is not None) != bool(extended and pending_events):
                raise ValidationError(
                    self.env._("Tracking event age does not match the queue.")
                )
            self.env.ref("oducustomer.tracking_queue").sudo().write(
                {
                    "pending_events": pending_events,
                    "oldest_age_seconds": oldest_age_seconds or 0,
                    "confirmed_per_minute": confirmed_per_minute or 0,
                    "has_processing_metrics": extended,
                    "reported_at": fields.Datetime.now(),
                }
            )
        config = self.env.ref("oducustomer.service_config").sudo()
        return dict(
            connections=config.connections,
            batch_size=config.batch_size,
            interval=config.interval,
        )

    @api.model
    def tracking_targets(self, after_id=0):
        self._worker()
        targets = (
            self.env["oducustomer.tracker"]
            .sudo()
            .search([("id", ">", after_id)], order="id", limit=1000)
        )
        return targets.read(["token", "kind", "destination"])

    @api.model
    def apply_tracking_batch(self, batch_key, rows):
        self._worker()
        if str(UUID(batch_key)) != batch_key or not 1 <= len(rows) <= 1000:
            raise ValidationError(self.env._("Invalid tracking batch."))
        self.env.cr.execute(
            "INSERT INTO oducustomer_tracking_batch (batch_key) VALUES (%s) ON CONFLICT DO NOTHING RETURNING id",
            [batch_key],
        )
        if not self.env.cr.fetchone():
            return True
        self.env.cr.execute(
            """
            WITH batch AS (
                SELECT * FROM jsonb_to_recordset(%s::jsonb)
                    AS b(token text, hits integer, first_at timestamp, last_at timestamp)
            )
            UPDATE oducustomer_tracker t SET hits=t.hits+b.hits,
                first_at=least(t.first_at,b.first_at), last_at=greatest(t.last_at,b.last_at)
            FROM batch b WHERE t.token=b.token AND b.hits>0 AND b.first_at<=b.last_at
            RETURNING t.id,t.delivery_id,t.hits=b.hits
        """,
            [json.dumps(rows)],
        )
        updated = self.env.cr.fetchall()
        if len(updated) != len(rows):
            raise ValidationError(
                self.env._("The tracking batch contains invalid or unknown targets.")
            )
        self.env["oducustomer.tracker"].browse(
            [r[0] for r in updated]
        ).invalidate_recordset(["hits", "first_at", "last_at"], flush=False)
        first_deliveries = self.sudo().browse([r[1] for r in updated if r[2]])
        journeys = first_deliveries.journey_id
        if journeys:
            self.env["oducustomer.journey"]._notify_waiters(journey=journeys)
        return True
