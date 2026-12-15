import json

from ast import literal_eval

import hashlib
import secrets
import random
import uuid
from datetime import timedelta

from .deploy.oducustomer_service.personalization import (
    EMAIL_TOKEN, ORDER_ITEM_FIELDS, ORDER_LINES_TOKEN, RECOMMENDATIONS_TOKEN, is_synthetic_recipient,
)
from .trace_log import active, scoped, smtp_context

from odoo import Command, api, fields, models
from odoo.addons.bus.websocket import WebsocketConnectionHandler
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import SQL


DUE_JOURNEY_LIMIT = 64
EXPIRED_WAIT_LIMIT = 256
SMTP_RETRY_MINUTES = (1, 5, 15)

BRANCH_REPORT_KINDS = {"branch", "split", "until", "cohort", "experiment"}
# Comparisons with literal values only. The any operators take a nested domain.
RULE_OPERATORS = frozenset(
    {
        "=", "!=", "<", "<=", ">", ">=", "in", "not in",
        "like", "not like", "ilike", "not ilike",
        "=like", "not =like", "=ilike", "not =ilike",
        "child_of", "parent_of",
    }
)


class _WaitPage:
    """Shared reads and ordered visit inserts for a locked page of overdue waits."""

    def __init__(self, journeys):
        self.journeys = journeys
        self.visits = []
        self.conversion_candidates = {}
        self.first_events = {}

    def may_have_conversion(self, journey, position):
        # Only rule out impossible matches. For candidates, the normal attribution
        # view checks the window, newer deliveries and the individual deadline.
        if position not in self.conversion_candidates:
            env = self.journeys.env
            env["oducustomer.delivery"].flush_model(
                ["journey_id", "step_sequence", "profile_id", "conversion_event", "state"]
            )
            env["oducustomer.event"].flush_model(["profile_id", "name"])
            env.cr.execute("""
                SELECT DISTINCT d.journey_id FROM oducustomer_delivery d
                 WHERE d.journey_id = ANY(%s) AND d.step_sequence = %s AND d.state = 'accepted'
                   AND EXISTS (SELECT FROM oducustomer_event e
                                WHERE e.profile_id = d.profile_id AND e.name = d.conversion_event)
            """, [self.journeys.ids, position])
            self.conversion_candidates[position] = {row[0] for row in env.cr.fetchall()}
        return journey.id in self.conversion_candidates[position]

    def has_event(self, profile_id, name, cutoff):
        if name not in self.first_events:
            env = self.journeys.env
            env["oducustomer.event"].flush_model(["profile_id", "name", "create_date"])
            # One indexed first-row lookup per distinct profile, even for long histories.
            env.cr.execute("""
                SELECT p.id, first.create_date FROM unnest(%s::integer[]) p(id)
                CROSS JOIN LATERAL (
                    SELECT e.create_date FROM oducustomer_event e
                     WHERE e.profile_id = p.id AND e.name = %s
                     ORDER BY e.create_date, e.id LIMIT 1
                ) first
            """, [self.journeys.profile_id.ids, name])
            self.first_events[name] = dict(env.cr.fetchall())
        dates = self.first_events[name]
        if profile_id not in dates:
            return False
        return cutoff is None or bool(dates[profile_id] and dates[profile_id] <= cutoff)

    def flush(self):
        if self.visits:
            self.journeys.env["oducustomer.visit"].create(self.visits)
            self.visits.clear()
        self.conversion_candidates.clear()
        self.first_events.clear()


class ProfileAttributes(fields.Json):
    """Expose top-level text properties to ordinary Odoo search domains."""

    def property_to_sql(self, field_sql, property_name):
        return SQL(
            "CASE WHEN jsonb_typeof(%s -> %s::text) = 'string' THEN %s ->> %s::text END",
            field_sql,
            property_name,
            field_sql,
            property_name,
        )

    def expression_getter(self, field_expr):
        if field_expr == self.name:
            return super().expression_getter(field_expr)
        key = field_expr.split(".", 1)[1]

        def get_text(record):
            attributes = record[self.name]
            value = attributes.get(key) if isinstance(attributes, dict) else None
            return value if isinstance(value, str) else False

        return get_text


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
    preference_token = fields.Char(
        default=lambda self: secrets.token_urlsafe(32),
        copy=False,
        index=True,
        groups="base.group_system",
    )
    event_ids = fields.One2many("oducustomer.event", "profile_id")
    attributes = ProfileAttributes(default=dict)
    consent_ids = fields.One2many("oducustomer.consent", "profile_id")
    topic_ids = fields.Many2many("oducustomer.topic", string="Subscribed topics")
    _identity = models.Constraint("UNIQUE(external_id)", "External ID must be unique.")

    def _log_consent(self):
        for profile in self:
            self.env["oducustomer.consent"].sudo().create(
                dict(
                    profile_id=profile.id,
                    subscribed=profile.subscribed,
                    language=self.env.context.get("consent_language"),
                    topics=", ".join(sorted(profile.topic_ids.mapped("name"))),
                )
            )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._log_consent()
        return records

    def write(self, values):
        result = super().write(values)
        if {"subscribed", "topic_ids"} & values.keys():
            self._log_consent()
        return result


class Consent(models.Model):
    _name = "oducustomer.consent"
    _description = "Email consent history"
    _order = "id desc"

    profile_id = fields.Many2one(
        "oducustomer.profile", required=True, ondelete="cascade"
    )
    subscribed = fields.Boolean()
    topics = fields.Char()
    language = fields.Char(readonly=True)


class Topic(models.Model):
    _name = "oducustomer.topic"
    _description = "Email subscription topic"

    name = fields.Char(required=True, translate=True)


class Event(models.Model):
    _name = "oducustomer.event"
    _description = "Profile event"
    _order = "id desc"

    name = fields.Char(required=True, index=True)
    external_id = fields.Char(required=True)
    profile_id = fields.Many2one(
        "oducustomer.profile", required=True, index=True, ondelete="cascade"
    )
    payload = fields.Json(default=dict)
    source_journey_id = fields.Many2one(
        "oducustomer.journey",
        string="Source enrollment",
        readonly=True,
        index="btree_not_null",
        ondelete="restrict",
    )
    source_position = fields.Integer(string="Workflow step", readonly=True)
    _one_emission = models.Constraint(
        "UNIQUE(source_journey_id, source_position, profile_id)",
        "This enrollment has already emitted an event at this step.",
    )
    _identity = models.Constraint("UNIQUE(external_id)", "Event ID already recorded.")

    @api.constrains("source_journey_id", "source_position")
    def _check_workflow_origin(self):
        if any(event.source_journey_id or event.source_position for event in self):
            raise ValidationError(
                self.env._("Only a workflow step can set an event's origin.")
            )

    @api.model
    def track(self, profile_external_id, event_id, name, payload=None):
        return self._track_received(profile_external_id, event_id, name, payload, None)

    def _track_received(self, profile_external_id, event_id, name, payload, received):
        self.check_access("create")
        profile = self.env["oducustomer.profile"].search(
            [("external_id", "=", profile_external_id)], limit=1
        )
        if payload is not None and not isinstance(payload, dict):
            raise ValidationError(self.env._("Event payload must be a JSON object."))
        if not profile or not event_id or not name:
            raise ValidationError(
                self.env._("Supply an existing profile, event ID and name.")
            )
        self._record_event(profile, event_id, name, payload, received=received)
        return True

    def _source_campaign_ids(self, journey):
        # Follow stored origins across worker transactions and contact changes.
        self.env.cr.execute(
            """WITH RECURSIVE lineage AS (
                 SELECT id,campaign_id,entry_event_id,segment_entry_id FROM oducustomer_journey WHERE id=%s
                 UNION
                 SELECT j.id,j.campaign_id,j.entry_event_id,j.segment_entry_id FROM lineage l
                   LEFT JOIN oducustomer_event e ON e.id=l.entry_event_id
                   LEFT JOIN oducustomer_segment_entry s ON s.id=l.segment_entry_id
                   JOIN oducustomer_journey j ON j.id=coalesce(e.source_journey_id,s.source_journey_id)
               ) SELECT DISTINCT campaign_id FROM lineage""",
            [journey.id],
        )
        return {cid for (cid,) in self.env.cr.fetchall()}

    def _record_event(
        self,
        profile,
        event_id,
        name,
        payload,
        journey=None,
        position=None,
        received=None,
    ):
        self.env.cr.execute(
            """
            INSERT INTO oducustomer_event (profile_id, external_id, name, create_date, create_uid, payload, source_journey_id, source_position)
            VALUES (%s,%s,%s,coalesce(%s::timestamp,statement_timestamp() AT TIME ZONE 'UTC'),%s,%s::jsonb,%s,%s)
            ON CONFLICT DO NOTHING RETURNING id
        """,
            [
                profile.id,
                event_id,
                name,
                received,
                self.env.uid,
                json.dumps(payload or {}),
                journey.id if journey else None,
                position,
            ],
        )
        inserted = self.env.cr.fetchone()
        if inserted:
            scoped(
                "event.recorded",
                profile=profile,
                event_id=inserted[0],
                campaign=journey.campaign_id if journey else None,
                source_journey_id=journey.id if journey else None,
            )
            profile.invalidate_recordset(["event_ids"])
            profile.with_context(
                oducustomer_source_journey=journey
            )._mark_segment_changes({"event_ids"})
            campaigns = self.env["oducustomer.campaign"].search_fetch(
                [
                    ("state", "=", "running"),
                    "|", ("stop_at", "=", False), ("stop_at", ">", fields.Datetime.now()),
                    ("trigger", "=", "event"),
                    ("trigger_event", "=", name),
                ],
                [
                    "published_entry_filter",
                    "event_frequency",
                    "trace_enabled",
                    "trace_until",
                ],
            )
            ancestors = (
                self._source_campaign_ids(journey) if journey and campaigns else set()
            )
            for campaign in campaigns:
                if campaign.id in ancestors:
                    scoped(
                        "event.not_enrolled",
                        campaign=campaign,
                        profile=profile,
                        event_id=inserted[0],
                        reason="workflow_cycle",
                    )
                    continue
                eligible = campaign._accepts_event_payload(
                    payload, profile, inserted[0]
                )
                scoped(
                    "event.entry_filter",
                    campaign=campaign,
                    profile=profile,
                    event_id=inserted[0],
                    matched=eligible,
                )
                if eligible:
                    enrolled = campaign._enroll(profile, entry_event_id=inserted[0])
                    if not enrolled and (active(campaign) or active(profile)):
                        reason = "outside_audience"
                        if not profile.subscribed:
                            reason = "unsubscribed"
                        elif campaign.segment_id._audience(profile):
                            reason = "already_enrolled"
                        scoped(
                            "event.not_enrolled",
                            campaign=campaign,
                            profile=profile,
                            event_id=inserted[0],
                            reason=reason,
                        )
            self.env["oducustomer.journey"]._notify_waiters(profile=profile)
            waiting = (
                self.env["oducustomer.journey"]
                .sudo()
                .search(
                    [
                        ("profile_id", "=", profile.id),
                        ("campaign_id.goal_event", "=", name),
                        ("state", "in", ["waiting", "batch"]),
                    ]
                )
            )
            for stopped in waiting:
                scoped(
                    "journey.exit",
                    journey=stopped,
                    reason="goal_event",
                    event_id=inserted[0],
                )
            if journey and journey in waiting:
                if not journey._stop_for_segment_exit(step_number=position):
                    journey.write(
                        dict(state="exit", exit_reason="goal", exit_step=position)
                    )
                waiting -= journey
            waiting.filtered(lambda j: not j._stop_for_segment_exit()).write(
                {"state": "exit", "exit_reason": "goal"}
            )
            self.env["oducustomer.delivery"]._wake()
            return self.browse(inserted[0])
        if journey:
            previous = self.search(
                [
                    ("source_journey_id", "=", journey.id),
                    ("source_position", "=", position),
                    ("profile_id", "=", profile.id),
                ],
                limit=1,
            )
            if previous:
                return previous
        else:
            previous = self.search([("external_id", "=", event_id)], limit=1)
            if (
                previous.profile_id == profile
                and previous.name == name
                and (previous.payload or {}) == (payload or {})
            ):
                scoped("event.replayed", profile=profile, event_id=previous.id)
                return previous
        raise ValidationError(
            self.env._("Event ID already belongs to a different event.")
        )


class Segment(models.Model):
    _name = "oducustomer.segment"
    _description = "Audience segment"

    name = fields.Char(required=True)
    kind = fields.Selection(
        [("manual", "Manual"), ("domain", "Dynamic")], required=True, default="manual"
    )
    email_suffix = fields.Char(string="Email ends with")
    profile_ids = fields.Many2many("oducustomer.profile", string="Manual members")

    event_name = fields.Char(string="Has performed event")
    attribute_key = fields.Char(string="Profile attribute")
    attribute_value = fields.Char(string="Equals text")

    @api.constrains("attribute_key", "attribute_value", "kind")
    def _check_attribute_filter(self):
        for segment in self.filtered(lambda s: s.kind == "domain"):
            if bool((segment.attribute_key or "").strip()) != bool(
                segment.attribute_value
            ) or (segment.attribute_key and not segment.attribute_key.strip()):
                raise ValidationError(
                    self.env._(
                        "Enter both a profile attribute and a text value, or leave both empty."
                    )
                )

    rule = fields.Char(string="Additional conditions", default="[]")

    @api.constrains("rule")
    def _validate_rule(self):
        for segment in self:
            segment._rule_domain()

    def _rule_domain(self):
        try:
            conditions = literal_eval(self.rule or "[]")
            allowed = {
                "name",
                "external_id",
                "email",
                "subscribed",
                "partner_id",
                "segment_ids",
                "topic_ids",
                "event_ids.name",
            }
            scalar = (str, int, float, bool, type(None))
            for term in conditions:
                if isinstance(term, str) and term in ("&", "|", "!"):
                    continue
                # The service evaluates this domain without access rules. A nested
                # domain on a relation would read any model linked to the contact.
                if (
                    not isinstance(term, (tuple, list))
                    or len(term) != 3
                    or term[0] not in allowed
                    or term[1] not in RULE_OPERATORS
                    or not (
                        isinstance(term[2], scalar)
                        or (
                            isinstance(term[2], (tuple, list))
                            and all(isinstance(value, scalar) for value in term[2])
                        )
                    )
                ):
                    raise ValueError()
            return fields.Domain(conditions)
        except (ValueError, SyntaxError, TypeError, KeyError) as exc:
            raise ValidationError(
                self.env._("Choose profile, event, topic or segment fields.")
            ) from exc

    def action_members(self):
        self.ensure_one()
        self.check_access("read")
        return dict(
            type="ir.actions.act_window",
            name=self.name,
            res_model="oducustomer.profile",
            views=[(False, "list"), (False, "form")],
            domain=list(self._audience_domain()),
        )

    def _audience_domain(self):
        self.ensure_one()
        return fields.Domain("subscribed", "=", True) & self._membership_domain()

    def _membership_domain(self):
        self.ensure_one()
        domain = fields.Domain.TRUE
        if self.kind == "manual":
            return domain & fields.Domain("segment_ids", "in", self.ids)
        if self.event_name:
            domain &= fields.Domain("event_ids.name", "=", self.event_name)
        if self.attribute_key:
            domain &= fields.Domain(
                "attributes." + self.attribute_key.strip(), "=", self.attribute_value
            )
        if self.email_suffix:
            domain &= fields.Domain("email", "=ilike", "%" + self.email_suffix)
        return domain & self._rule_domain()

    def _audience(self, profile=None):
        domain = self._audience_domain()
        if profile is not None:
            domain &= fields.Domain("id", "in", profile.ids)
        return self.env["oducustomer.profile"].search(domain)


class DesignBlock(models.Model):
    _name = "oducustomer.design.block"
    _description = "Reusable email design block"
    _order = "name, id"

    name = fields.Char(required=True)
    body = fields.Html(string="Content", required=True, sanitize=True)
    active = fields.Boolean(default=True)


class TemplateBlock(models.Model):
    _name = "oducustomer.template.block"
    _description = "Email template block placement"
    _order = "sequence, id"
    _rec_name = "block_id"

    template_id = fields.Many2one(
        "oducustomer.template", required=True, ondelete="cascade"
    )
    block_id = fields.Many2one(
        "oducustomer.design.block",
        string="Design block",
        required=True,
        ondelete="restrict",
    )
    sequence = fields.Integer(default=10)
    placement = fields.Selection(
        [("before", "Before message"), ("after", "After message")],
        required=True,
        default="after",
    )


class Template(models.Model):
    _name = "oducustomer.template"
    _description = "Customer email template"

    name = fields.Char(required=True)
    subject = fields.Char(required=True)
    body = fields.Html(required=True, sanitize=True)

    block_ids = fields.One2many("oducustomer.template.block", "template_id", copy=True)

    preview_profile_id = fields.Many2one(
        "oducustomer.profile", string="Preview profile"
    )
    preview_journey_id = fields.Many2one(
        "oducustomer.journey", string="Sample journey", copy=False, ondelete="set null"
    )

    @api.onchange("preview_profile_id")
    def _onchange_preview_profile(self):
        if self.preview_journey_id.profile_id != self.preview_profile_id:
            self.preview_journey_id = False

    @api.constrains("preview_profile_id", "preview_journey_id")
    def _check_preview_journey(self):
        for template in self:
            if template.preview_journey_id and template.preview_journey_id.profile_id != template.preview_profile_id:
                raise ValidationError(self.env._("Choose a journey belonging to the preview profile."))

    preview_body = fields.Html(compute="_preview")
    preview_subject = fields.Char(compute="_preview")

    def action_test(self):
        self.ensure_one()
        self.check_access("write")
        return self._test_for_profile(self.preview_profile_id, self.preview_journey_id, self.preview_language)

    def _test_for_profile(self, profile, sample=None, language=None):
        self.ensure_one()
        if not profile.subscribed or not is_synthetic_recipient(profile.email):
            raise UserError(
                self.env._("Select a subscribed test profile at example.test.")
            )
        segment = self.env["oducustomer.segment"].create(
            dict(
                name=self.env._("Preview · %s", profile.name),
                kind="manual",
                profile_ids=[(4, profile.id)],
            )
        )
        campaign = self.env["oducustomer.campaign"].create(
            dict(
                name=self.env._("Test · %s", self.name),
                segment_id=segment.id,
                step_ids=[(0, 0, dict(kind="email", template_id=self.id))],
            )
        )
        campaign.action_schedule()
        if sample:
            sample.check_access("read")
        step = campaign.revision[0]
        if sample or language or step.get("versions"):
            selected = self._select_email(step, profile, sample, language)
            values = (sample or self.env["oducustomer.journey"])._email_template_values(
                selected["subject"], selected["body"], profile=profile,
            )
            campaign.journey_ids.sudo().preview_email_context = dict(
                name=profile.name, selected_email=selected, **values,
            )
        return dict(
            type="ir.actions.act_window",
            res_model=campaign._name,
            res_id=campaign.id,
            views=[(False, "form")],
        )


class Campaign(models.Model):
    _name = "oducustomer.campaign"
    _description = "Email campaign"

    name = fields.Char(required=True)
    segment_id = fields.Many2one(
        "oducustomer.segment", ondelete="restrict"
    )
    starts_at = fields.Datetime(required=True, default=fields.Datetime.now)
    step_ids = fields.One2many("oducustomer.step", "campaign_id", copy=True)
    delivery_ids = fields.One2many("oducustomer.delivery", "campaign_id")
    state = fields.Selection(
        [("draft", "Draft"), ("running", "Scheduled")],
        default="draft",
        readonly=True,
        copy=False,
    )

    trigger = fields.Selection(
        [
            ("audience", "Current audience"),
            ("event", "Profile event"),
            ("segment", "Enter segment"),
            ("date", "Contact attribute date"),
            ("api", "API request"),
            ("form", "Confirmed signup form"),
        ],
        default="audience",
        required=True,
    )
    signup_form_id = fields.Many2one("oducustomer.signup.form", string="Signup form", ondelete="restrict")
    _trigger_audience = models.Constraint(
        "CHECK ((is_transactional IS TRUE AND trigger='api' AND segment_id IS NULL) OR "
        "(is_transactional IS NOT TRUE AND ((trigger='form' AND signup_form_id IS NOT NULL) "
        "OR (trigger!='form' AND segment_id IS NOT NULL))))",
        "Choose a signup form for confirmed form entry or a segment for other triggers.",
    )
    trigger_event = fields.Char()
    event_frequency = fields.Selection(
        [("once", "Once per contact"), ("each_event", "For each matching event")],
        string="Entry frequency",
        default="once",
        required=True,
    )
    goal_event = fields.Char(string="Exit on event")
    topic_id = fields.Many2one("oducustomer.topic", ondelete="restrict")
    revision = fields.Json(readonly=True, copy=False)
    journey_ids = fields.One2many("oducustomer.journey", "campaign_id")

    participant_count = fields.Integer(compute="_counts")
    accepted_count = fields.Integer(compute="_counts")

    def _counts(self):
        participants = dict(
            self.env["oducustomer.journey"]._read_group(
                [("campaign_id", "in", self.ids)], ["campaign_id"], ["__count"]
            )
        )
        accepted = dict(
            self.env["oducustomer.delivery"]._read_group(
                [("campaign_id", "in", self.ids), ("state", "=", "accepted")],
                ["campaign_id"],
                ["__count"],
            )
        )
        for campaign in self:
            campaign.participant_count = participants.get(campaign, 0)
            campaign.accepted_count = accepted.get(campaign, 0)

    def write(self, values):
        if values.keys() - {"trace_enabled", "trace_until"} and any(
            c.state != "draft" for c in self
        ):
            raise UserError(self.env._("Duplicate a scheduled campaign to revise it."))
        if {"revision", "state", "published_entry_filter"} & values.keys():
            raise AccessError(self.env._("Use Schedule to publish a revision."))
        return super().write(values)

    def _write_control(self, values):
        return super().write(values)

    def action_schedule(self):
        return self._schedule()

    def _schedule(self, *, defer_audience=False):
        self.ensure_one()
        self.check_access("write")
        self.env.cr.execute(
            "SELECT id FROM oducustomer_campaign WHERE id=%s FOR UPDATE", [self.id]
        )
        self.invalidate_recordset()
        if self.state != "draft":
            return
        if not self.step_ids or not any(
            step.kind in ("email", "send_event", "segment_update", "person", "batch", "query", "collection")
            for step in self.step_ids
        ):
            raise UserError(
                self.env._("Add an email or a data action before scheduling.")
            )
        if self.trigger == "event" and not self.trigger_event:
            raise ValidationError(self.env._("Choose a trigger event."))
        if self.trigger == "date":
            self._validate_date_trigger()
        # Compiling a draft is read-only. Only actual publication materializes
        # experiment records and normalizes the editable step fields.
        revision = self._publish_workflow()
        for position, (node, spec) in enumerate(zip(self.step_ids, revision), 1):
            if "experiment" in spec:
                spec["experiment"].update(node._create_email_arms(position))
            if spec["kind"] == "experiment" and node.success_event != spec["success_event"]:
                node.success_event = spec["success_event"]
        super(Campaign, self).write(
            {
                "state": "running",
                "revision": revision,
                "published_entry_filter": self._freeze_entry_filter(),
            }
        )
        scoped("campaign.published", campaign=self, trigger=self.trigger)
        if self.trigger == "segment" and (
            self.segment_frequency == "each_entry" or self.exit_on_segment_leave
        ):
            self._record_segment_edges()
        elif self.trigger in ("audience", "segment") and not defer_audience:
            self._freeze_audience()
        self.env["oducustomer.delivery"]._wake()


class Step(models.Model):
    _name = "oducustomer.step"
    _description = "Campaign step"
    _order = "sequence, id"

    sequence = fields.Integer(default=10)
    campaign_id = fields.Many2one(
        "oducustomer.campaign", required=True, ondelete="cascade"
    )
    kind = fields.Selection(
        [
            ("email", "Send email"),
            ("wait", "Wait"),
            ("branch", "Branch"),
            ("until", "Wait Until"),
            ("window", "Time Window"),
            ("split", "Multi-Split"),
            ("cohort", "Random Cohort"),
            ("experiment", "Path experiment"),
            ("set_attributes", "Set Journey Attributes"),
            ("send_event", "Send Event"),
            ("segment_update", "Manual Segment Update"),
            ("person", "Create or Update Person"),
            ("batch", "Batch Update"),
            ("query", "Query Objects"),
            ("collection", "Query Collection"),
        ],
        required=True,
        default="email",
    )
    target_segment_id = fields.Many2one(
        "oducustomer.segment", string="Manual segment", ondelete="restrict"
    )
    membership_action = fields.Selection(
        [("add", "Add participant"), ("remove", "Remove participant")],
        required=True,
        default="add",
        string="Membership change",
    )
    template_id = fields.Many2one("oducustomer.template", ondelete="restrict")
    alternate_id = fields.Many2one(
        "oducustomer.template", string="Variant B", ondelete="restrict"
    )
    b_share = fields.Integer(string="B share (%)", default=50, required=True)
    _valid_experiment = models.Constraint(
        "CHECK(alternate_id IS NULL OR (kind='email' AND alternate_id != template_id AND b_share BETWEEN 1 AND 99))",
        "Choose two different email templates and a B share between 1 and 99 percent.",
    )

    def _publish(self, position):
        spec = dict(
            kind=self.kind,
            **(self.template_id._email_snapshot() if self.template_id else {"subject": False, "body": ""}),
            minimum=self.min_minutes,
            maximum=self.max_minutes,
            condition=self.condition_event,
        )
        if self.kind == "segment_update":
            if self.target_segment_id.kind != "manual":
                raise ValidationError(self.env._("Choose a manual segment."))
            spec.update(
                segment=self.target_segment_id.id, membership=self.membership_action
            )
        if self.kind == "email":
            spec["tracking"] = self._email_tracking()
        if self.alternate_id:
            if not any(spec["tracking"].values()):
                raise ValidationError(
                    self.env._(
                        "Enable open or click tracking on this email to compare variants."
                    )
                )
            spec["experiment"] = dict(
                seed=self.id,
                b_share=self.b_share,
                **self.alternate_id._email_snapshot(),
            )
        return spec

    def _create_email_arms(self, position):
        arms = (
            self.env["oducustomer.arm"]
            .sudo()
            .create(
                [
                    dict(
                        campaign_id=self.campaign_id.id,
                        position=position,
                        variant=variant,
                        name=template.name,
                        share=share,
                    )
                    for variant, template, share in [
                        ("A", self.template_id, 100 - self.b_share),
                        ("B", self.alternate_id, self.b_share),
                    ]
                ]
            )
        )
        return dict(a=arms[0].id, b=arms[1].id)

    condition_event = fields.Char(string="Only after event")
    summary = fields.Char(compute="_summary")

    @api.depends(
        "kind",
        "min_minutes",
        "max_minutes",
        "template_id.name",
        "label",
        "predicate",
        "branch_event",
        "rule_ids",
    )
    def _summary(self):
        for step in self:
            if step.kind == "email":
                step.summary = step.template_id.name or self.env._("Choose a template")
            elif step.kind in (
                "until",
                "window",
                "split",
                "cohort",
                "experiment",
                "set_attributes",
                "send_event",
                "segment_update",
                "person",
                "batch",
                "query",
                "collection",
            ):
                step.summary = (
                    step.label
                    or dict(step._fields["kind"]._description_selection(self.env))[
                        step.kind
                    ]
                )
            elif step.kind == "branch":
                step.summary = (
                    step.label
                    or (self.env._("Branch on conditions") if step.rule_ids else False)
                    or (step.branch_event if step.predicate == "event" else False)
                    or dict(
                        self._fields["predicate"]._description_selection(self.env)
                    ).get(step.predicate)
                )
            elif step.min_minutes == step.max_minutes:
                step.summary = self.env._("%s minutes", step.min_minutes)
            else:
                step.summary = self.env._(
                    "%s–%s minutes", step.min_minutes, step.max_minutes
                )

    @api.constrains(
        "campaign_id",
        "sequence",
        "kind",
        "template_id",
        "condition_event",
        "min_minutes",
        "max_minutes",
    )
    def _draft_steps(self):
        if any(step.campaign_id.state != "draft" for step in self):
            raise UserError(
                self.env._("Scheduled steps belong to a published revision.")
            )

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        self._draft_steps()

    def write(self, values):
        self._draft_steps()
        return super().write(values)

    min_minutes = fields.Integer()
    max_minutes = fields.Integer()
    _delay = models.Constraint(
        "CHECK(min_minutes >= 0 AND max_minutes >= min_minutes)",
        "Check the delay bounds.",
    )
    _template = models.Constraint(
        "CHECK(kind != 'email' OR template_id IS NOT NULL)", "Choose an email template."
    )


class Journey(models.Model):
    _name = "oducustomer.journey"
    _description = "Campaign participant"
    _rec_name = "profile_id"

    profile_id = fields.Many2one(
        "oducustomer.profile", required=True, index=True, ondelete="restrict"
    )
    campaign_id = fields.Many2one(
        "oducustomer.campaign", required=True, ondelete="restrict"
    )
    position = fields.Integer(string="Workflow cursor")
    parked_step = fields.Integer(string="Waiting at step", readonly=True, copy=False)
    _parked_contacts = models.Index(
        "(campaign_id, parked_step, profile_id) WHERE parked_step > 0"
    )

    due = fields.Datetime(index=True, required=True)
    state = fields.Selection(
        [
            ("waiting", "Waiting"),
            ("batch", "Processing batch"),
            ("sending", "Sending"),
            ("done", "Completed"),
            ("exit", "Exited"),
            ("review", "Needs review"),
            ("draft", "Awaiting email approval"),
        ],
        required=True,
        index=True,
    )
    request_id = fields.Many2one("oducustomer.send.request", ondelete="restrict")
    entry_date = fields.Date(string="Trigger attribute date", readonly=True, copy=False)
    # Legacy and one-time journeys keep their original trigger event for conditions.
    # Only repeatable event entries use that event as part of the uniqueness key.
    repeat_event_id = fields.Many2one(
        "oducustomer.event", readonly=True, copy=False, ondelete="restrict"
    )
    _repeat_trigger = models.Constraint(
        "CHECK(repeat_event_id IS NULL OR repeat_event_id IS NOT DISTINCT FROM entry_event_id)",
        "The enrollment key must match the triggering event.",
    )
    _member = models.Constraint(
        "UNIQUE NULLS NOT DISTINCT (campaign_id,profile_id,request_id,entry_date,repeat_event_id,segment_entry_id,object_entry_key)",
        "Already enrolled.",
    )

    exit_step = fields.Integer(string="Exit step number", readonly=True, copy=False)
    _step_exits = models.Index(
        "(campaign_id, exit_step, profile_id) WHERE exit_step > 0 AND state='exit'"
    )

    ended_at = fields.Datetime(string="Ended at", readonly=True, copy=False)
    exit_reason = fields.Selection(
        [
            ("segment", "Left campaign segment"),
            ("goal", "Campaign exit event received"),
            ("consent", "Campaign consent withdrawn"),
            ("recipient", "Recipient address changed"),
            ("query_access", "Object query access unavailable"),
            ("skipped", "Email skipped by service"),
        ],
        string="Exit reason",
        readonly=True,
        copy=False,
    )

    def write(self, values):
        if values.get("state") in ("exit", "done"):
            values = {"ended_at": fields.Datetime.now(), **values}
        if values.get("state") == "exit" and "exit_step" not in values:
            # Capture the actual parked card before clearing it. The cursor may
            # already point beyond a delay or email, including at the end.
            for number, journeys in self.grouped("parked_step").items():
                super(Journey, journeys).write(
                    {**values, "exit_step": number, "parked_step": 0}
                )
            return True
        if values.get("state") in ("waiting", "exit", "done"):
            values = {"parked_step": 0, **values}
        return super().write(values)

    def _eligible(self):
        profile = self.profile_id
        campaign = self.campaign_id
        return profile.subscribed and (
            not campaign.topic_id or campaign.topic_id in profile.topic_ids
        )

    def _bucket(self, seed, member_id):
        key = f"{seed}:{member_id}".encode("ascii")
        return int.from_bytes(hashlib.sha256(key).digest()[:8], "big") % 100

    def _named_path(self, step, position=None):
        if step["kind"] == "split":
            for path in step["routes"]:
                if self._matches_rules(path, position=position):
                    return path["port"], path["name"]
            return "otherwise", self.env._("All others")
        bucket = self._bucket(
            step["seed"], self.profile_id.id if step["sticky"] else self.id
        )
        for path in step["routes"]:
            if bucket < path["share"]:
                return path["port"], path["name"]
            bucket -= path["share"]
        raise ValidationError(self.env._("Invalid published cohort allocation."))

    # Only the one-recipient test campaign carries the values selected in Preview.
    preview_email_context = fields.Json(readonly=True, copy=False, groups="oducustomer.group_worker")

    def _email_template_values(self, subject, body, *, profile=None):
        template = (subject or "") + (body or "")
        if not any(token in template for token in ("{{event.", "{{journey.", "{{profile.", "{{data.")):
            return {}
        profile = self.profile_id if profile is None else profile
        sources = {"profile": profile.attributes, "journey": self.attributes, "event": self.entry_event_id.payload}
        needs_locale = False
        references = {}
        result = {}
        for match in EMAIL_TOKEN.finditer(template):
            namespace, key, money, currency = match.groups()
            if namespace is None or (namespace == "event" and not self.entry_event_id):
                continue
            keys = references.setdefault("journey" if namespace == "data" else namespace, set())
            keys.add(key)
            if money:
                needs_locale = True
                if not currency:
                    keys.add(f"{key}_currency")
        for namespace, keys in references.items():
            source = sources[namespace]
            attributes = source if isinstance(source, dict) else {}
            result[f"{namespace}_values"] = {
                key: value if isinstance(value, str) else json.dumps(value)
                for key in keys
                if isinstance(value := attributes.get(key), (str, int, float, bool))
            }
        for key in set(ORDER_LINES_TOKEN.findall(body or "")):
            attrs = self.attributes or {}
            items = attrs.get(key)
            if isinstance(items, list):
                # Share only the four scalars used in a receipt, including for API-supplied rows.
                projected = [
                    {field: row[field] for field in ORDER_ITEM_FIELDS
                     if isinstance(row.get(field), (str, int, float))}
                    for row in items if isinstance(row, dict)
                ]
                currency = attrs.get(f"{key.removesuffix('_lines')}_currency")
                result.setdefault("order_tables", {})[key] = {
                    "items": projected, "currency": currency if isinstance(currency, str) else None,
                }
                needs_locale = True
        for scope, key in set(RECOMMENDATIONS_TOKEN.findall(body or "")):
            source = sources[scope]
            items = source.get(key) if isinstance(source, dict) else None
            if isinstance(items, list):
                result.setdefault("recommendations", {})[f"{scope}.{key}"] = [
                    {field: row[field] for field in ("product", "price")
                     if isinstance(row.get(field), (str, int, float)) and not isinstance(row[field], bool)}
                    for row in items[:12] if isinstance(row, dict)
                ]
        if needs_locale:
            profile_attributes = profile.attributes
            locale = profile_attributes.get("locale") if isinstance(profile_attributes, dict) else None
            result["money_locale"] = locale if isinstance(locale, str) else "en_US"
        return result

    def _email_values(self, step):
        values = {}
        snapshot = step
        experiment = step.get("experiment")
        if experiment:
            # A broadcast assigns its exact sample and winner at admission.
            variant = self.ab_variant
            if not variant:
                bucket = self._bucket(experiment["seed"], self.profile_id.id)
                variant = "B" if bucket < experiment["b_share"] else "A"
            if variant == "B":
                snapshot = experiment
                values["arm_id"] = experiment["b"]
            else:
                values["arm_id"] = experiment["a"]
        selected = (self.sudo().preview_email_context or {}).get("selected_email")
        values.update(selected or self.env["oducustomer.template"]._select_email(snapshot, self.profile_id, self))
        return values

    def _advance(self, now, *, wait_page=None):
        if self.state != "waiting" or self._stop_for_segment_exit(lock=True):
            return
        self = self.with_context(oducustomer_source_journey=self)
        campaign = self.campaign_id
        revision = campaign.revision
        required = {campaign.goal_event} if campaign.goal_event else set()
        for step in revision[self.position :]:
            if step.get("condition"):
                required.add(step["condition"])
            if step.get("predicate") == "event":
                required.add(step["event"])
        events = (
            {
                name
                for (name,) in self.env["oducustomer.event"]._read_group(
                    [
                        ("profile_id", "=", self.profile_id.id),
                        ("name", "in", list(required)),
                    ],
                    ["name"],
                    [],
                )
            }
            if required
            else set()
        )
        if not self._eligible() or campaign.goal_event in events:
            scoped(
                "journey.exit",
                journey=self,
                reason="goal_event" if campaign.goal_event in events else "ineligible",
            )
            self.write(
                dict(
                    state="exit",
                    exit_reason="goal" if campaign.goal_event in events else "consent",
                )
            )
            return
        due = self.due
        offset = self.position
        incoming_window = None
        while offset < len(revision):
            step = revision[offset]
            kind = step["kind"]
            if wait_page is not None and kind not in ("until", "branch"):
                # The next action may inspect visits or change evidence for another
                # contact in this claim. Materialize the prefix before executing it.
                wait_page.flush()
                wait_page = None
            scoped(
                "node.enter",
                journey=self,
                step=offset + 1,
                kind=kind,
                label=step.get("label"),
            )
            port = "next"
            following = step.get("next", offset + 1)
            outcome = "visited"
            route_name = False
            visit_values = {}
            if kind in ("split", "cohort", "experiment"):
                if kind == "experiment":
                    port, route_name, visit_values = self._experiment_path(step)
                else:
                    port, route_name = self._named_path(step, offset + 1)
                outcome = "routed"
                following = step[port]
            elif kind == "until":
                selected = self._wait_route(step, offset, now, wait_page=wait_page)
                if selected is None:
                    scoped(
                        "node.wait",
                        journey=self,
                        step=offset + 1,
                        kind=kind,
                        due=str(self.due),
                        deadline=str(self.wait_deadline),
                    )
                    return
                port, route_name = selected
                outcome = "matched" if route_name else port
                following = step[port]
                due = now
            elif kind == "branch":
                matched = (
                    self._matches_rules(step, position=offset + 1, wait_page=wait_page)
                    if step.get("rules")
                    else self._branch_matches(step, events)
                )
                outcome = "yes" if matched else "no"
                port = outcome
                following = step[outcome]
            elif (step["condition"] and step["condition"] not in events) or (
                step.get("rules") and not self._matches_rules(step, position=offset + 1)
            ):
                outcome = "skipped"
            elif kind == "batch":
                self.write(
                    dict(
                        state="batch",
                        position=offset,
                        parked_step=offset + 1,
                        batch_prepared=False,
                        batch_total=0,
                        batch_affected=0,
                    )
                )
                return
            elif kind in ("query", "collection"):
                outcome = self._run_query(step["query"], offset + 1)
            elif kind == "person":
                outcome = self._update_person(step, offset + 1)
            elif kind == "segment_update":
                segment = self.env["oducustomer.segment"].browse(step["segment"])
                if segment.kind != "manual":
                    outcome = "skipped"
                else:
                    add = step["membership"] == "add"
                    change = (
                        Command.link(segment.id) if add else Command.unlink(segment.id)
                    )
                    self.profile_id.write({"segment_ids": [change]})
                    outcome = "segment_added" if add else "segment_removed"
            elif kind == "set_attributes":
                outcome = self._assign_attributes(step["assignments"])
            elif kind == "send_event":
                event = self._emit_event(step, offset + 1)
                outcome = "emitted"
                visit_values["emitted_event_id"] = event.id
                if event.profile_id == self.profile_id:
                    events.add(event.name)
            elif kind == "window":
                opening = self._window_due(step, now)
                if opening > now:
                    scoped(
                        "node.wait",
                        journey=self,
                        step=offset + 1,
                        kind=kind,
                        due=str(opening),
                    )
                    self.write(
                        dict(position=offset, parked_step=offset + 1, due=opening)
                    )
                    return
                due = now
            query_branch = "query_found" in step
            if query_branch:
                # A skipped query and an access exit have no matching result to count.
                port = outcome if outcome in ("query_found", "query_empty") else False
                following = step[port] if port else len(revision)
            if not offset < following <= len(revision):
                raise ValidationError(
                    self.env._("Invalid published workflow transition.")
                )
            scoped(
                "node.result",
                journey=self,
                step=offset + 1,
                kind=kind,
                outcome=outcome,
                emitted_event_id=visit_values.get("emitted_event_id"),
                path=route_name or None,
                port=port,
                next_step=following + 1 if following < len(revision) else 0,
            )
            if kind in ("person", "segment_update", "send_event"):
                self._stop_for_segment_exit(step_number=offset + 1)
            if "label" in step:
                visit = dict(
                    journey_id=self.id,
                    position=offset + 1,
                    label=step["label"],
                    outcome=outcome,
                    route_name=route_name,
                    branch_port=port if kind in BRANCH_REPORT_KINDS or query_branch else False,
                    **visit_values,
                    destination=following + 1
                    if self.state != "exit" and following < len(revision)
                    else 0,
                )
                if wait_page is None:
                    self.env["oducustomer.visit"].create(visit)
                else:
                    wait_page.visits.append(visit)
            if self.state == "exit":
                return
            if outcome == "visited" and kind == "wait":
                due += timedelta(
                    minutes=random.randint(step["minimum"], step["maximum"])
                )
                if due > now:
                    scoped(
                        "node.wait",
                        journey=self,
                        step=offset + 1,
                        kind=kind,
                        due=str(due),
                    )
                    self.write(
                        dict(position=following, parked_step=offset + 1, due=due)
                    )
                    return
            elif outcome == "visited" and kind == "email":
                schedule = {"due": due}
                if "fallback_send_hour" in step:
                    schedule = self.profile_id._send_time(step["fallback_send_hour"], max(now, due), incoming_window)
                delivery = self.env["oducustomer.delivery"].create(
                    dict(
                        campaign_id=campaign.id,
                        profile_id=self.profile_id.id,
                        journey_id=self.id,
                        dispatch_rank=self.dispatch_rank,
                        step_sequence=offset + 1,
                        **self._email_values(step),
                        **schedule,
                    )
                )
                policy = step.get("policy", {})
                self.write(dict(position=following, parked_step=offset + 1))
                if policy.get("mode") == "suppress":
                    delivery._skip_step(self.env._("Suppressed by the email step."))
                elif (
                    policy.get("topic")
                    and policy["topic"] not in self.profile_id.topic_ids.ids
                ):
                    delivery._skip_step(
                        self.env._("Required email topic is not subscribed.")
                    )
                elif policy.get("mode") == "draft":
                    delivery.state = "draft"
                    self.state = "draft"
                else:
                    self.state = "sending"
                return
            incoming_window = step["window"] if kind == "window" and outcome == "visited" else None
            offset = following
        self.write(dict(position=len(revision), state="done"))


class Delivery(models.Model):
    _name = "oducustomer.delivery"
    _description = "Scheduled email"
    _rec_name = "subject"
    _order = "due, id"

    def _email_personalization(self):
        journey = self.journey_id
        values = dict(journey.preview_email_context or {}) or dict(
            name=self.profile_id.name,
            **journey._email_template_values(self.subject, self.body, profile=self.profile_id),
        )
        values.pop("selected_email", None)
        if self.email_language:
            if self._email_variant().get("versions"):
                values["message_language"] = self.email_language
        attributes = self.profile_id.attributes
        locale = attributes.get("locale") if isinstance(attributes, dict) else None
        values["preference_label"] = self._preference_label(values.get("message_language") or locale)
        return values

    def _published_step(self):
        self.ensure_one()
        if not self.journey_id or not self.step_sequence:
            return {}
        return self.campaign_id.revision[self.step_sequence - 1]

    campaign_id = fields.Many2one(
        "oducustomer.campaign", required=True, ondelete="restrict"
    )
    profile_id = fields.Many2one(
        "oducustomer.profile", required=True, index=True, ondelete="restrict"
    )
    journey_id = fields.Many2one("oducustomer.journey", ondelete="restrict")
    step_sequence = fields.Integer()
    _journey_step = models.Index("(journey_id, step_sequence) WHERE journey_id IS NOT NULL")
    subject = fields.Char(required=True)
    body = fields.Html(required=True)
    due = fields.Datetime(required=True, index=True)
    state = fields.Selection(
        [
            (key, label)
            for key, label in [
                ("pending", "Pending"),
                ("draft", "Awaiting approval"),
                ("claimed", "Claimed"),
                ("sending", "Sending"),
                ("accepted", "SMTP accepted"),
                ("skipped", "Skipped"),
                ("failed", "Failed"),
                ("unknown", "Unconfirmed"),
            ]
        ],
        required=True,
        default="pending",
        index=True,
    )
    recipient_email = fields.Char(readonly=True)
    message_ref = fields.Char(
        default=lambda self: uuid.uuid4().hex, readonly=True, copy=False
    )
    claim = fields.Char(copy=False, groups="oducustomer.group_worker")
    claimed_at = fields.Datetime()
    finished_at = fields.Datetime(string="Delivery outcome at", readonly=True)
    routed_unknown_at = fields.Datetime(readonly=True, copy=False)
    detail = fields.Char()
    smtp_code = fields.Integer(string="SMTP code", readonly=True, copy=False)
    smtp_retry_count = fields.Integer(string="Scheduled retries", readonly=True, copy=False)
    _smtp_retry_monitor = models.Index(
        "(state, smtp_retry_count, smtp_code) WHERE smtp_retry_count > 0 AND state IN ('pending', 'claimed', 'failed')"
    )
    smtp_reason = fields.Char(string="SMTP refusal reason", readonly=True, copy=False)

    attempt_ids = fields.One2many(
        "oducustomer.delivery.attempt", "delivery_id", string="Send attempts", readonly=True, copy=False
    )

    def _worker(self):
        if not self.env.user.has_group("oducustomer.group_worker"):
            raise AccessError(self.env._("Delivery service access required."))

    def _wake(self):
        self.env["bus.bus"]._sendone(self._channel(), "oducustomer.wake", {})

    @api.model
    def refresh_segments(self):
        self._worker()
        self._admission_tick()
        self.env["oducustomer.step"].sudo()._evaluate_due_experiments()
        return True

    def _channel(self):
        secret = self.env["ir.config_parameter"].sudo().get_str("database.secret")
        return hashlib.sha256(("oducustomer.wake:" + secret).encode()).hexdigest()

    @api.model
    def bus_settings(self):
        self._worker()
        return dict(
            version=WebsocketConnectionHandler._VERSION, channel=self._channel()
        )

    def _claim_due_journeys(self, now, tracking_pending_since, events_safe_before):
        eligible = SQL("""
            SELECT id, due, dispatch_rank, wait_deadline <= %s AS expired FROM oducustomer_journey
             WHERE state = 'waiting' AND due <= %s
               AND NOT EXISTS (SELECT FROM oducustomer_campaign c WHERE c.id=oducustomer_journey.campaign_id
                               AND (c.state IN ('paused','stopping','stopped','archived')
                                    OR (c.stop_policy='exit' AND c.stop_at<=statement_timestamp() AT TIME ZONE 'UTC')))
               AND NOT EXISTS (SELECT 1 FROM oducustomer_broadcast b
                    WHERE b.campaign_id=oducustomer_journey.campaign_id AND b.state='paused')
               AND (wait_deadline IS NULL OR wait_deadline > %s
                    OR wait_deadline < COALESCE(CASE WHEN wait_event_queue_only THEN %s::timestamp END,
                                                %s::timestamp, 'infinity'::timestamp))
        """, now, now, now, events_safe_before, tracking_pending_since)
        cr = self.env.cr
        cr.execute(SQL("%s ORDER BY dispatch_rank,due,id LIMIT %s FOR UPDATE SKIP LOCKED", eligible, DUE_JOURNEY_LIMIT))
        head = cr.fetchall()
        ids = [row[0] for row in head]
        if len(head) < DUE_JOURNEY_LIMIT or not all(expired for _, _, _, expired in head):
            return ids

        # Extend only a continuous run of expired waits. Inspect the next rows
        # without locking ordinary work or crossing the ingress cutoff.
        last_id, last_due, rank, _ = head[-1]
        cr.execute(SQL("%s AND (dispatch_rank,due,id) > (%s,%s,%s) ORDER BY dispatch_rank,due,id LIMIT %s",
                       eligible, rank, last_due, last_id, EXPIRED_WAIT_LIMIT - DUE_JOURNEY_LIMIT))
        extra = []
        for journey_id, _, _, expired in cr.fetchall():
            if not expired:
                break
            extra.append(journey_id)
        if extra:
            cr.execute("""
                SELECT id FROM oducustomer_journey WHERE id = ANY(%s)
                 ORDER BY dispatch_rank,due,id FOR UPDATE SKIP LOCKED
            """, [extra])
            ids.extend(row[0] for row in cr.fetchall())
        return ids

    @api.model
    def claim_batch(
        self, tracking_pending_since=None, include_progress=False, trace_ack=None, events_safe_before=None
    ):
        self._worker()
        self.env.flush_all()
        more_admissions = False
        if include_progress:
            decided = self.env["oducustomer.broadcast"].sudo()._choose_due_winner(tracking_pending_since)
            more_admissions = self._admission_tick() or decided
        now = fields.Datetime.now()
        deliveries = self.sudo()
        journey_ids = self._claim_due_journeys(now, tracking_pending_since, events_safe_before)
        journeys = self.env["oducustomer.journey"].sudo().browse(journey_ids)
        page = _WaitPage(journeys) if len(journeys) > 1 else None
        for journey in journeys:
            if page is not None and journey.wait_deadline and journey.wait_deadline <= now:
                journey._advance(now, wait_page=page)
            else:
                if page is not None:
                    page.flush()
                journey._advance(now)
        if page is not None:
            page.flush()
        batch_work = self.env["oducustomer.journey"].sudo()._process_batch_page()
        deliveries.flush_model()
        self.env.cr.execute(
            """UPDATE oducustomer_delivery SET state='pending', claim=NULL
                               WHERE id IN (SELECT id FROM oducustomer_delivery
                               WHERE state='claimed' AND claimed_at < %s
                               ORDER BY claimed_at,id LIMIT 128 FOR UPDATE SKIP LOCKED) RETURNING id""",
            [now - timedelta(minutes=5)],
        )
        deliveries.browse(
            [row[0] for row in self.env.cr.fetchall()]
        ).invalidate_recordset(["state", "claim"], flush=False)
        stale = deliveries.search(
            [
                ("state", "=", "sending"),
                ("claimed_at", "<", now - timedelta(minutes=5)),
            ],
            order="claimed_at,id",
            limit=128,
        )
        if stale:
            self.env.cr.execute(
                """UPDATE oducustomer_delivery SET state='unknown', detail=%s,
                                          finished_at=statement_timestamp() AT TIME ZONE 'UTC'
                                   WHERE id = ANY(%s) AND state='sending' RETURNING id""",
                [
                    self.env._(
                        "The service did not confirm the send before its lease expired."
                    ),
                    stale.ids,
                ],
            )
            expired = deliveries.browse([r[0] for r in self.env.cr.fetchall()])
            expired.invalidate_recordset(["state", "detail", "finished_at"], flush=False)
            expired.attempt_ids.filtered(lambda a: a.outcome == "sending").write({
                "outcome": "unknown", "ended_at": now,
                "reason": self.env._("The service did not confirm the send before its lease expired."),
            })
            for record in expired:
                record._advance_after_outcome("unknown")
        self.env.cr.execute(
            """
            SELECT d.id FROM oducustomer_delivery d
            WHERE d.state='pending' AND d.due <= %s
              AND NOT EXISTS (SELECT FROM oducustomer_campaign c WHERE c.id=d.campaign_id
                              AND (c.state IN ('paused','stopping','stopped','archived')
                                    OR (c.stop_policy='exit' AND c.stop_at<=statement_timestamp() AT TIME ZONE 'UTC')))
              AND NOT EXISTS (SELECT 1 FROM oducustomer_broadcast b
                               WHERE b.campaign_id=d.campaign_id
                                 AND (b.state='paused' OR b.pace_resume_at > %s
                                      OR (b.daily_ramp AND b.ramp_day=%s AND b.ramp_used>=b.ramp_limit
                                          AND COALESCE(d.smtp_retry_count,0)=0)))
              AND NOT EXISTS (SELECT 1 FROM oducustomer_smtp_pace s
                               JOIN oducustomer_profile p ON s.domain=lower(btrim(split_part(p.email,'@',2)))
                               WHERE p.id=d.profile_id AND s.slow_until > %s AND s.next_send > %s)
              AND NOT EXISTS (SELECT 1 FROM oducustomer_delivery prior
                               WHERE prior.campaign_id=d.campaign_id AND prior.profile_id=d.profile_id
                                 AND prior.journey_id IS NOT DISTINCT FROM d.journey_id AND prior.id < d.id
                                 AND (prior.state IN ('pending','claimed','sending') OR (prior.state='unknown' AND prior.routed_unknown_at IS NULL)))
            ORDER BY d.dispatch_rank, d.due, d.id LIMIT 16 FOR UPDATE OF d SKIP LOCKED
        """,
            [now, now, now.date(), now, now],
        )
        batch = []
        for record in deliveries.browse([row[0] for row in self.env.cr.fetchall()]):
            if record.smtp_retry_count and record.journey_id and record.journey_id.state != "sending":
                record.write(dict(state="skipped", finished_at=now,
                                  detail=self.env._("The journey has left this email step.")))
                continue
            if record.journey_id._stop_for_segment_exit():
                continue
            profile = record.profile_id
            if not profile.subscribed or (
                record.journey_id and not record.journey_id._eligible()
            ):
                record._skip_step(
                    self.env._("Campaign consent withdrawn."), exit_reason="consent"
                )
                continue
            if (record.smtp_retry_count or record.campaign_id.is_transactional) and record.recipient_email != profile.email:
                record._skip_step(
                    self.env._("Recipient address or campaign consent changed."), exit_reason="recipient"
                )
                continue
            token = uuid.uuid4().hex
            record.write(
                {
                    "state": "claimed",
                    "claim": token,
                    "claimed_at": now,
                    "recipient_email": profile.email,
                }
            )
            batch.append(
                dict(
                    id=record.id,
                    **smtp_context(record),
                    claim=token,
                    email=profile.email,
                    message_ref=record.message_ref,
                    **record._email_personalization(),
                    subject=record.subject,
                    body=record._outgoing_body(),
                    tracking_targets=record.tracker_ids._service_targets(),
                    preferences=self.env.ref("oducustomer.service_config")
                    .sudo()
                    ._public_origin()
                    + "/oducustomer/preferences/"
                    + profile.preference_token,
                )
            )
        if include_progress:
            return {
                **(
                    {"trace_rows": self.env["oducustomer.trace"]._exchange(trace_ack)}
                    if trace_ack is not None
                    else {}
                ),
                "jobs": batch,
                "more_due": batch_work or more_admissions or len(journey_ids) >= DUE_JOURNEY_LIMIT,
            }
        return batch

    @api.model
    def authorize_send(self, delivery_id, claim, pdf_checksum=None):
        self._worker()
        self.flush_model()
        now = fields.Datetime.now()
        # Lock the broadcast and any active domain slowdown through authorization.
        self.env.cr.execute(
            """SELECT (SELECT b.state FROM oducustomer_broadcast b
                        WHERE b.campaign_id=d.campaign_id AND COALESCE(b.emails_per_minute,0)=0 AND b.daily_ramp IS NOT TRUE FOR SHARE),
                      (SELECT b.id FROM oducustomer_broadcast b
                        WHERE b.campaign_id=d.campaign_id AND (b.emails_per_minute>0 OR b.daily_ramp) FOR UPDATE),
                      (SELECT s.id FROM oducustomer_smtp_pace s
                        WHERE s.domain=lower(btrim(split_part(d.recipient_email,'@',2)))
                          AND s.slow_until > %s FOR UPDATE),
                      (SELECT CASE WHEN c.stop_at<=%s AND c.stop_policy='exit' THEN 'stopping' ELSE c.state END
                         FROM oducustomer_campaign c WHERE c.id=d.campaign_id FOR SHARE)
                 FROM oducustomer_delivery d
                WHERE d.id=%s AND d.claim=%s AND d.state='claimed' FOR UPDATE OF d""",
            [now, now, delivery_id, claim],
        )
        row = self.env.cr.fetchone()
        if not row:
            return False
        delivery = self.sudo().browse(delivery_id)
        capped = self.env["oducustomer.broadcast"].sudo().browse(row[1])
        pace = self.env["oducustomer.smtp.pace"].sudo().browse(row[2])
        if (
            row[3] in ("paused", "stopping", "stopped", "archived")
            or row[0] == "paused" or (capped and capped.state == "paused")
            or (pace and pace.next_send > now)
        ):
            delivery.write({"state": "pending", "claim": False, "claimed_at": False})
            return False
        if delivery.journey_id._stop_for_segment_exit(lock=True):
            return False
        if (
            delivery.recipient_email != delivery.profile_id.email
            or not delivery.profile_id.subscribed
            or (delivery.journey_id and not delivery.journey_id._eligible())
        ):
            delivery._skip_step(
                self.env._("Recipient address or campaign consent changed."),
                exit_reason="recipient"
                if delivery.recipient_email != delivery.profile_id.email
                else "consent",
            )
            return False
        goal = delivery.campaign_id.goal_event
        if goal and self.env["oducustomer.event"].sudo().search_count(
            [("profile_id", "=", delivery.profile_id.id), ("name", "=", goal)], limit=1
        ):
            delivery._skip_step(
                self.env._("Campaign exit event received."), exit_reason="goal"
            )
            return False
        if not delivery._authorize_policy(now):
            return False
        if delivery.pdf_status and not delivery._authorize_pdf(pdf_checksum):
            return False
        if capped and not capped._reserve_send_slot(now, retry=bool(delivery.smtp_retry_count)):
            delivery.write({"state": "pending", "claim": False, "claimed_at": False})
            return False
        if pace:
            pace._reserve(now)
        delivery.write(dict(state="sending", claimed_at=now, smtp_code=False, smtp_reason=False, detail=False))
        self.env["oducustomer.delivery.attempt"].sudo().create({
            "delivery_id": delivery.id, "number": delivery.smtp_retry_count + 1,
            "started_at": now, "outcome": "sending",
        })
        return True

    @api.model
    def authorize_batch(self, claims):
        self._worker()
        return [
            item["id"]
            for item in claims
            if self.authorize_send(item["id"], item["claim"], item.get("pdf_checksum"))
        ]

    def _advance_after_outcome(self, outcome):
        journey = self.journey_id
        if not journey or journey.state == "exit" or journey._stop_for_segment_exit(lock=True):
            return
        if journey.parked_step not in (0, self.step_sequence) or journey.state not in ("sending", "review"):
            # A late receipt can wake a wait, but must never rewind a later step.
            journey._notify_waiters(journey=journey)
            return
        handled = outcome in self._published_step().get("handled_outcomes", ())
        if handled and outcome == "unknown":
            self.routed_unknown_at = self.finished_at
        if handled or outcome == "accepted":
            state = "waiting"
        else:
            state = "exit" if outcome == "skipped" else "review"
        journey.write(dict(state=state, due=fields.Datetime.now(), exit_reason="skipped" if state == "exit" else False))

    @api.model
    def finish_batch(self, results):
        self._worker()
        for result in results:
            self.finish(**result)
        return True

    @api.model
    def finish(self, delivery_id, claim, outcome, detail="", smtp_code=None, smtp_reason=""):
        self._worker()
        self.flush_model()
        if outcome not in ("accepted", "unknown", "failed", "skipped"):
            raise ValidationError(self.env._("Unsupported delivery status."))
        if smtp_code is not None and not (
            type(smtp_code) is int and (
                (outcome == "accepted" and smtp_code == 250)
                or (outcome in ("failed", "unknown") and 400 <= smtp_code <= 599)
            )
        ):
            raise ValidationError(self.env._("Invalid SMTP refusal code."))
        refusal_code = smtp_code if outcome in ("failed", "unknown") else None
        reason = " ".join(smtp_reason.replace("\x00", "").split())[:2048] if refusal_code else None
        delivery = self.sudo().browse(delivery_id)
        temporary = refusal_code is not None and refusal_code < 500
        previous_state = delivery.exists().state if temporary else False
        already_reported = previous_state == "unknown" and 400 <= delivery.smtp_code < 500
        self.env.cr.execute(
            """UPDATE oducustomer_delivery SET state=%s, detail=%s, smtp_code=%s, smtp_reason=%s, finished_at=statement_timestamp() AT TIME ZONE 'UTC'
                               WHERE id=%s AND claim=%s AND (state='sending' OR (state='unknown' AND %s!='unknown') OR (state='claimed' AND %s='skipped')) RETURNING journey_id""",
            [outcome, detail[:200], refusal_code, reason, delivery_id, claim, outcome, outcome],
        )
        row = self.env.cr.fetchone()
        self.browse(delivery_id).invalidate_recordset(
            ["state", "detail", "smtp_code", "smtp_reason", "finished_at"], flush=False
        )
        if not row:
            return True
        attempt = self.env["oducustomer.delivery.attempt"].sudo().search([
            ("delivery_id", "=", delivery.id), ("number", "=", delivery.smtp_retry_count + 1),
        ], limit=1)
        attempt.write({
            "outcome": outcome, "ended_at": delivery.finished_at, "smtp_code": smtp_code or False,
            "reason": reason or detail[:200] or False,
        })
        now = fields.Datetime.now()
        if temporary and not already_reported:
            self.env["oducustomer.smtp.pace"].sudo()._record_refusal(
                delivery.recipient_email, smtp_code, now
            )
        if (
            temporary and outcome == "failed" and previous_state == "sending"
            and delivery.smtp_retry_count < len(SMTP_RETRY_MINUTES)
            and (not delivery.journey_id or delivery.journey_id.state == "sending")
        ):
            retry = delivery.smtp_retry_count
            due = now + timedelta(minutes=SMTP_RETRY_MINUTES[retry])
            delivery.write(dict(state="pending", due=due, claim=False, claimed_at=False,
                                finished_at=False, smtp_retry_count=retry + 1))
            scoped("delivery.retry_scheduled", delivery=delivery, retry=retry + 1,
                   smtp_code=smtp_code, due=fields.Datetime.to_string(due))
            return True
        scoped("delivery.finished", delivery=delivery, state=outcome)
        if row[0]:
            delivery._advance_after_outcome(outcome)
            self._wake()
        return True
