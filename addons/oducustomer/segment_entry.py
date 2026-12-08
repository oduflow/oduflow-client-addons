"""Record segment edges in the changing transaction; consume admissions in the service."""

from ast import literal_eval

from odoo import api, fields, models
from odoo.tools import SQL

from .admission import PAGE


class SegmentEntry(models.Model):
    _name = "oducustomer.segment.entry"
    _description = "Segment campaign membership interval"
    _log_access = False

    campaign_id = fields.Many2one(
        "oducustomer.campaign", required=True, ondelete="cascade"
    )
    profile_id = fields.Many2one(
        "oducustomer.profile", required=True, ondelete="cascade"
    )
    number = fields.Integer(required=True)
    entered_at = fields.Datetime(required=True)
    left_at = fields.Datetime()
    pending = fields.Boolean()
    source_journey_id = fields.Many2one("oducustomer.journey", ondelete="restrict")
    _number = models.Constraint(
        "UNIQUE(campaign_id,profile_id,number)", "Already recorded."
    )
    _current = models.UniqueIndex("(campaign_id,profile_id) WHERE left_at IS NULL")
    _pending = models.Index("(id) WHERE pending")

    @api.model
    def _consume_page(self):
        rows = self.env.execute_query(
            SQL(
                """SELECT id,campaign_id FROM oducustomer_segment_entry
                WHERE pending ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED""",
                PAGE,
            )
        )
        grouped = {}
        for entry_id, cid in rows:
            grouped.setdefault(cid, []).append(entry_id)
        for cid, ids in grouped.items():
            campaign = self.env["oducustomer.campaign"].sudo().browse(cid)
            eligible = (
                self.env["oducustomer.profile"]
                .sudo()
                ._search(campaign._segment_consent_domain())
                .select()
            )
            members = SQL(
                """SELECT profile_id AS id,id AS segment_entry_id FROM oducustomer_segment_entry
                            WHERE id=ANY(%s) AND profile_id IN (%s)""",
                ids,
                eligible,
            )
            campaign._insert_members(
                members,
                max(campaign.starts_at, fields.Datetime.now()),
                segment_entries=True,
            )
        if rows:
            self.env.cr.execute(
                "UPDATE oducustomer_segment_entry SET pending=false WHERE id=ANY(%s)",
                [[i for i, _ in rows]],
            )
        return bool(rows)


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    segment_frequency = fields.Selection(
        [("once", "Once per contact"), ("each_entry", "On every segment entry")],
        string="Entry frequency",
        default="once",
        required=True,
    )

    _recurring_segments = models.Index(
        "(segment_id,id) WHERE state='running' AND trigger='segment' AND segment_frequency='each_entry'"
    )

    def _segment_consent_domain(self):
        domain = fields.Domain("subscribed", "=", True)
        if self.topic_id:
            domain &= fields.Domain("topic_ids", "in", self.topic_id.ids)
        return domain

    @api.model
    def _observe_segment_changes(
        self, profiles=None, changed_fields=None, edited_segments=None
    ):
        """Restrict edge capture to opted-in campaigns and relevant membership inputs."""
        campaigns = self.sudo().search(
            [
                ("state", "=", "running"),
                ("trigger", "=", "segment"),
                ("segment_frequency", "=", "each_entry"),
            ]
        )
        source = self.env.context.get("oducustomer_source_journey")
        if not isinstance(source, type(self.env["oducustomer.journey"])):
            source = None
        ancestors = (
            self.env["oducustomer.event"]._source_campaign_ids(source)
            if source and campaigns
            else set()
        )
        for campaign in campaigns:
            segment = campaign.segment_id
            definition_changed = (
                edited_segments is not None
                and segment in edited_segments
                and changed_fields is None
            )
            if edited_segments is not None and not definition_changed:
                if not changed_fields or (
                    segment.kind == "manual" and segment not in edited_segments
                ):
                    continue
            if (
                changed_fields is not None
                and not segment._membership_fields().intersection(changed_fields)
            ):
                continue
            campaign._record_segment_edges(
                profiles, source, campaign.id not in ancestors
            )

    def _record_segment_edges(self, profiles=None, source=None, allow_entry=True):
        domain = self.segment_id._membership_domain()
        scope = SQL("")
        if profiles is not None:
            if not profiles:
                return
            domain &= fields.Domain("id", "in", profiles.ids)
            scope = SQL("AND e.profile_id=ANY(%s)", profiles.ids)
        profile_model = self.env["oducustomer.profile"]
        members = profile_model._search(domain).select()
        consent = profile_model._search(self._segment_consent_domain()).select()
        self.env.execute_query(
            SQL(
                """
            WITH members AS MATERIALIZED (%s), closed AS (
                UPDATE oducustomer_segment_entry e SET left_at=statement_timestamp() AT TIME ZONE 'UTC'
                 WHERE e.campaign_id=%s AND e.left_at IS NULL %s
                   AND NOT EXISTS (SELECT FROM members m WHERE m.id=e.profile_id)
            )
            INSERT INTO oducustomer_segment_entry(campaign_id,profile_id,number,entered_at,pending,source_journey_id)
            SELECT %s,m.id,1+coalesce((SELECT max(e.number) FROM oducustomer_segment_entry e
                                        WHERE e.campaign_id=%s AND e.profile_id=m.id),0),
                   statement_timestamp() AT TIME ZONE 'UTC', %s AND m.id IN (%s), %s
              FROM members m WHERE NOT EXISTS (SELECT FROM oducustomer_segment_entry e
                               WHERE e.campaign_id=%s AND e.profile_id=m.id AND e.left_at IS NULL)
             ORDER BY m.id ON CONFLICT DO NOTHING
            """,
                members,
                self.id,
                scope,
                self.id,
                self.id,
                allow_entry,
                consent,
                source.id if source else None,
                self.id,
            )
        )


class Segment(models.Model):
    _inherit = "oducustomer.segment"

    def _membership_fields(self):
        if self.kind == "manual":
            return {"segment_ids"}
        watched = {
            term[0].split(".", 1)[0]
            for term in literal_eval(self.rule or "[]")
            if isinstance(term, (tuple, list))
        }
        if self.attribute_key:
            watched.add("attributes")
        if self.event_name:
            watched.add("event_ids")
        if self.email_suffix:
            watched.add("email")
        return watched


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    segment_entry_id = fields.Many2one(
        "oducustomer.segment.entry", readonly=True, copy=False, ondelete="restrict"
    )
    segment_entry_number = fields.Integer(
        related="segment_entry_id.number", string="Entry no."
    )
    segment_entered_at = fields.Datetime(
        related="segment_entry_id.entered_at", string="Entered at"
    )


class Event(models.Model):
    _inherit = "oducustomer.event"

    @api.model_create_multi
    def create(self, vals_list):
        events = super().create(vals_list)
        events.profile_id._mark_segment_changes({"event_ids"})
        return events

    def write(self, values):
        if not {"name", "profile_id"}.intersection(values):
            return super().write(values)
        previous = self.profile_id
        result = super().write(values)
        (previous | self.profile_id)._mark_segment_changes({"event_ids"})
        return result

    def unlink(self):
        profiles = self.profile_id
        result = super().unlink()
        profiles._mark_segment_changes({"event_ids"})
        return result
