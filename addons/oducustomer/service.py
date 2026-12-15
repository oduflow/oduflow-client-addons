from datetime import datetime, timedelta
import hashlib
import json
from urllib.parse import urlsplit
from uuid import UUID

from .deploy.oducustomer_service.public_i18n import language_tag, match_language, messages
from .models import SMTP_RETRY_MINUTES
from .trace_log import active, scoped

from psycopg2 import DataError
from psycopg2.errors import ProgramLimitExceeded

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.translate import get_translation


def public_languages(env):
    # System copy comes from module catalogs even before the administrator activates
    # a language. Read translated record fields only in installed ORM contexts.
    result = {
        "en": ("en_US", "English"),
        "pl": ("pl_PL", "Polski"),
        "ru": ("ru_RU", "Русский"),
    }
    installed = dict(env["res.lang"].get_installed())
    for code, name in installed.items():
        tag = language_tag(code)
        if tag and code not in ("en_US", "pl_PL", "ru_RU"):
            result[tag] = (code, name)
    return {
        tag: (code, name, code if code in installed else "en_US")
        for tag, (code, name) in result.items()
    }


def public_copy(code):
    return messages(lambda source: get_translation("oducustomer", code, source, ()))


def profile_locale(profile):
    attributes = profile.attributes
    return language_tag(attributes.get("locale")) if isinstance(attributes, dict) else ""


class ServiceConfig(models.Model):
    _name = "oducustomer.service.config"
    _description = "Email service settings"

    name = fields.Char(default="Email service", required=True)
    form_logo = fields.Image(string="Shared form logo", max_width=640, max_height=240)
    form_logo_digest = fields.Char(compute="_compute_form_logo_digest", store=True)
    form_header = fields.Text(string="Default header", translate=True)
    form_footer = fields.Text(string="Default footer", translate=True)
    public_url = fields.Char(string="Public service URL")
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

    @api.depends("form_logo")
    def _compute_form_logo_digest(self):
        for config in self:
            config.form_logo_digest = (
                hashlib.sha256(config.form_logo.content).hexdigest()
                if config.form_logo
                else False
            )

    @api.constrains("form_logo")
    def _check_form_logo(self):
        for config in self:
            if config.form_logo and config.form_logo.mimetype not in (
                "image/png",
                "image/jpeg",
            ):
                raise ValidationError(self.env._("Choose a PNG or JPEG logo."))

    def _public_origin(self):
        self.ensure_one()
        if not self.public_url:
            raise ValidationError(
                self.env._("Configure the public service URL in Email service.")
            )
        return self.public_url.rstrip("/")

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
    ingress_metrics = fields.Json(readonly=True)
    retry_waiting = fields.Integer(readonly=True)
    retry_exhausted = fields.Integer(readonly=True)
    retries_reported_at = fields.Datetime(readonly=True)

    reported_at = fields.Datetime(readonly=True)
    stale = fields.Boolean(compute="_compute_stale")

    def _retry_snapshot_values(self, now):
        self.ensure_one()
        if self.retries_reported_at and self.retries_reported_at > now - timedelta(minutes=1):
            return {}
        self.env["oducustomer.delivery"].flush_model(["state", "smtp_code", "smtp_retry_count"])
        self.env.cr.execute("""
            SELECT count(*) FILTER (WHERE state IN ('pending', 'claimed')),
                   count(*) FILTER (WHERE state='failed' AND smtp_retry_count >= %s
                                      AND smtp_code BETWEEN 400 AND 499)
              FROM oducustomer_delivery
             WHERE smtp_retry_count > 0 AND state IN ('pending', 'claimed', 'failed')
        """, [len(SMTP_RETRY_MINUTES)])
        waiting, exhausted = self.env.cr.fetchone()
        return dict(retry_waiting=waiting, retry_exhausted=exhausted, retries_reported_at=now)

    def action_retry_deliveries(self, bucket):
        self.ensure_one()
        self.check_access("read")
        self.env["oducustomer.delivery"].check_access("read")
        if bucket == "waiting":
            name = self.env._("Delivery log — waiting to retry")
            domain = [("smtp_retry_count", ">", 0), ("state", "in", ["pending", "claimed"])]
        elif bucket == "exhausted":
            name = self.env._("Delivery log — retries exhausted")
            domain = [
                ("state", "=", "failed"), ("smtp_retry_count", ">=", len(SMTP_RETRY_MINUTES)),
                ("smtp_code", ">=", 400), ("smtp_code", "<", 500),
            ]
        else:
            raise ValidationError(self.env._("Unknown SMTP retry counter."))
        action = self.env["ir.actions.actions"]._for_xml_id("oducustomer.action_delivery")
        return dict(action, name=name, display_name=name, domain=domain)

    @api.model
    def _validate_ingress_metrics(self, metrics):
        if not isinstance(metrics, dict) or set(metrics) != {"events", "purchases"}:
            raise ValidationError(self.env._("Invalid incoming event queue report."))
        for row in metrics.values():
            if not isinstance(row, dict) or set(row) != {"pending", "age", "confirmed"}:
                raise ValidationError(self.env._("Invalid incoming event queue report."))
            for key in ("pending", "confirmed"):
                if type(row[key]) is not int or not 0 <= row[key] < 2**53:
                    raise ValidationError(self.env._("Invalid incoming event queue count."))
            age = row["age"]
            if row["pending"]:
                if type(age) is not int or not 0 <= age < 2**53:
                    raise ValidationError(self.env._("Invalid incoming event queue age."))
            elif age is not None:
                raise ValidationError(self.env._("An empty queue cannot have an oldest event."))
        for key in ("pending", "age", "confirmed"):
            if (metrics["purchases"][key] or 0) > (metrics["events"][key] or 0):
                raise ValidationError(self.env._("Purchase metrics exceed incoming event metrics."))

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

    def _preference_label(self, language):
        languages = public_languages(self.env)
        code = languages[match_language(languages, language) or "en"][0]
        return get_translation("oducustomer", code, "Email preferences", ())

    def _public_topics(self):
        topics = self.env["oducustomer.topic"].sudo().search([], order="id")
        catalog = [(t.id, t.name) for t in topics.with_context(lang="en_US")]
        translations = {}
        for tag, (_, _, lang) in public_languages(self.env).items():
            if lang != "en_US":
                localized = [(t.id, t.name) for t in topics.with_context(lang=lang)]
                if localized != catalog:
                    translations[tag] = localized
        return dict(topics=catalog, topic_translations=translations)

    @api.model
    def preference_states(self, tokens):
        self._worker()
        if not isinstance(tokens, list) or not 1 <= len(tokens) <= 128:
            raise ValidationError(self.env._("Invalid preference lookup."))
        catalog = self._public_topics()
        profiles = (
            self.env["oducustomer.profile"]
            .sudo()
            .search([("preference_token", "in", tokens)])
        )
        for profile in profiles.filtered(active):
            scoped("preferences.read", profile=profile)
        return {
            p.preference_token: self._preference_state(p, catalog) for p in profiles
        }

    def _preference_state(self, profile, catalog):
        state = dict(
            subscribed=profile.subscribed,
            selected=sorted(profile.topic_ids.ids),
            locale=profile_locale(profile),
            **catalog,
        )
        state["version"] = hashlib.sha256(
            json.dumps(state, sort_keys=True).encode()
        ).hexdigest()
        return state

    @api.model
    def save_preferences(self, token, version, subscribed, topics, language=None):
        self._worker()
        languages = public_languages(self.env)
        if (
            (language is not None and (not isinstance(language, str) or language not in languages))
            or type(subscribed) is not bool
            or not isinstance(topics, list)
            or any(type(t) is not int for t in topics)
        ):
            raise ValidationError(self.env._("Invalid preferences."))
        self.env.cr.execute(
            "SELECT id FROM oducustomer_profile WHERE preference_token=%s FOR UPDATE",
            [token],
        )
        row = self.env.cr.fetchone()
        if not row:
            return {"status": "missing"}
        profile = self.env["oducustomer.profile"].sudo().browse(row[0])
        if language:
            profile = profile.with_context(lang=languages[language][2], consent_language=language)
        catalog = self._public_topics()
        state = self._preference_state(profile, catalog)
        selected = sorted(set(topics))
        if selected == state["selected"] and subscribed == state["subscribed"]:
            scoped("preferences.unchanged", profile=profile)
            return {"status": "saved", "state": state}
        if version != state["version"] or not set(selected).issubset(dict(catalog["topics"])):
            scoped("preferences.conflict", profile=profile)
            return {"status": "conflict", "state": state}
        profile.write(dict(subscribed=subscribed, topic_ids=[(6, 0, selected)]))
        return {"status": "saved", "state": self._preference_state(profile, catalog)}

    @api.model
    def service_settings(
        self,
        pending_events=None,
        oldest_age_seconds=None,
        confirmed_per_minute=None,
        include_signup_forms=False,
        known_logo=None,
        signup_submissions=None,
        ingress_metrics=None,
    ):
        self._worker()
        if ingress_metrics is not None:
            self.env["oducustomer.tracking.queue"]._validate_ingress_metrics(ingress_metrics)
            if pending_events is None:
                raise ValidationError(self.env._("Incoming event metrics require a service report."))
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
            snapshot = self.env.ref("oducustomer.tracking_queue").sudo()
            now = fields.Datetime.now()
            snapshot.write(
                {
                    "pending_events": pending_events,
                    "oldest_age_seconds": oldest_age_seconds or 0,
                    "confirmed_per_minute": confirmed_per_minute or 0,
                    "has_processing_metrics": extended,
                    "ingress_metrics": ingress_metrics or False,
                    "reported_at": now,
                    **snapshot._retry_snapshot_values(now),
                }
            )
        if signup_submissions:
            if not isinstance(signup_submissions, list) or len(signup_submissions) > 100:
                raise ValidationError(self.env._("Invalid signup statistics batch."))
            self.env["oducustomer.signup.stat"]._record(signup_submissions)
        config = self.env.ref("oducustomer.service_config").sudo()
        return dict(
            signup_submissions_recorded=bool(signup_submissions),
            **(
                {"signup_catalog": self.signup_catalog(known_logo)}
                if include_signup_forms
                else {}
            ),
            split_wait_queues=True,
            report_ingress_metrics=True,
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
        return targets._service_targets()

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
            RETURNING t.id,t.delivery_id,t.hits=b.hits,t.kind,b.hits,b.first_at,b.last_at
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
        traced = self.sudo().search_fetch(
            [
                ("id", "in", [r[1] for r in updated]),
                "|",
                "|",
                "|",
                ("campaign_id.trace_enabled", "=", True),
                ("profile_id.trace_enabled", "=", True),
                ("campaign_id.trace_until", ">", fields.Datetime.now()),
                ("profile_id.trace_until", ">", fields.Datetime.now()),
            ],
            ["profile_id", "campaign_id", "journey_id", "step_sequence"],
        )
        deliveries = {d.id: d for d in traced}
        for tracker_id, delivery_id, _, kind, hits, first, last in updated:
            if delivery_id not in deliveries:
                continue
            scoped(
                "tracking.applied",
                delivery=deliveries[delivery_id],
                tracker_id=tracker_id,
                kind=kind,
                hits=hits,
                first_at=str(first),
                last_at=str(last),
            )
        first_deliveries = self.sudo().browse([r[1] for r in updated if r[2]])
        journeys = first_deliveries.journey_id
        if journeys:
            self.env["oducustomer.journey"]._notify_waiters(journey=journeys)
        return True


class ExternalIngress(models.AbstractModel):
    _name = "oducustomer.external.ingress"
    _description = "Private batch processing for the public email service"

    @api.model
    def apply_requests(self, scope, rows):
        group = {
            "events": "oducustomer.group_marketer",
            "identify": "oducustomer.group_api_identify",
            "sends": "oducustomer.group_api_sender",
            "transactional": "oducustomer.group_api_sender",
        }.get(scope)
        if (
            not group
            or not self.env.user.has_group(group)
            or not self.env.user.has_group("oducustomer.group_service_ingress")
        ):
            raise AccessError(self.env._("Integration permission required."))
        if not isinstance(rows, list) or not 1 <= len(rows) <= 32:
            raise ValidationError(self.env._("Invalid request batch."))
        if scope == "identify":
            return self.env["oducustomer.identify.receipt"]._apply_identify(rows)
        results = []
        for row in rows:
            try:
                with self.env.cr.savepoint():
                    if scope == "events":
                        received = datetime.fromisoformat(row["received"])
                        result = self.env["oducustomer.event"]._track_received(
                            **{"payload": None, **row["body"]}, received=received
                        )
                    elif scope == "transactional":
                        result = self.env["oducustomer.transactional"].send(**row["body"])
                    else:
                        result = self.env["oducustomer.send.request"]._send(
                            **row["body"], freeze=True
                        )
                status = "applied"
            except (TypeError, ValueError, UserError, DataError, ProgramLimitExceeded):
                # A row that can never be stored must not fail its batch. The service
                # would replay that batch forever ahead of the integration's later commands.
                status, result = (
                    "rejected",
                    "Invalid request or insufficient permission.",
                )
            results.append(dict(id=row["id"], status=status, result=result))
        return results
