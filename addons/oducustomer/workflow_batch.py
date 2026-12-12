"""One segment snapshot per enrollment and one bounded page per private claim."""

import uuid

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import SQL

from .trace_log import scoped

PAGE = 25


class Step(models.Model):
    _inherit = "oducustomer.step"

    batch_segment_id = fields.Many2one(
        "oducustomer.segment", string="Target segment", ondelete="restrict"
    )
    batch_action = fields.Selection(
        [("attributes", "Update profile attributes"), ("event", "Record an event")],
        required=True,
        default="attributes",
        string="Action",
    )

    def _publish(self, position):
        spec = super()._publish(position)
        if self.kind == "batch":
            if not self.batch_segment_id:
                raise ValidationError(
                    self.env._("Choose a target segment for Batch Update.")
                )
            spec.update(
                segment=self.batch_segment_id.id, batch_action=self.batch_action
            )
            if self.batch_action == "event":
                spec.update(self._event_config())
                spec.pop("event_profile")
            else:
                spec["assignments"] = self._assignment_map()
                if not spec["assignments"]:
                    raise ValidationError(
                        self.env._("Add at least one profile attribute change.")
                    )
        return spec


class BatchPage(models.Model):
    _name = "oducustomer.batch.page"
    _description = "Pending workflow batch page"
    _log_access = False

    journey_id = fields.Many2one(
        "oducustomer.journey", required=True, index=True, ondelete="cascade"
    )
    members = fields.Json(required=True)


class Visit(models.Model):
    _inherit = "oducustomer.visit"
    batch_summary = fields.Char(string="Affected / selected", readonly=True)


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    batch_prepared = fields.Boolean(copy=False)
    batch_total = fields.Integer(string="Profiles selected", copy=False)
    batch_affected = fields.Integer(string="Profiles changed", copy=False)
    has_batch = fields.Boolean(compute="_compute_has_batch")

    @api.depends("campaign_id.revision")
    def _compute_has_batch(self):
        for journey in self:
            journey.has_batch = any(
                s["kind"] == "batch" for s in journey.campaign_id.revision or []
            )

    def write(self, values):
        if values.get("state") == "exit" and self:
            self.env.cr.execute(
                "DELETE FROM oducustomer_batch_page WHERE journey_id=ANY(%s)",
                [self.ids],
            )
        return super().write(values)

    def _prepare_batch(self, step):
        segment = self.env["oducustomer.segment"].browse(step["segment"])
        members = (
            self.env["oducustomer.profile"]._search(segment._audience_domain()).select()
        )
        [(count,)] = self.env.execute_query(
            SQL(
                """
            WITH pages AS (
                INSERT INTO oducustomer_batch_page(journey_id,members)
                SELECT %s,jsonb_agg(id ORDER BY id)
                FROM (SELECT id,(row_number() OVER (ORDER BY id)-1)/%s AS page FROM (%s) eligible) numbered
                GROUP BY page ORDER BY page RETURNING jsonb_array_length(members) AS n
            ) SELECT coalesce(sum(n),0) FROM pages
        """,
                self.id,
                PAGE,
                members,
            )
        )
        self.write({"batch_prepared": True, "batch_total": count})
        scoped("batch.selected", journey=self, step=self.position + 1, selected=count)

    @api.model
    def _process_batch_page(self):
        self.flush_model(["state", "position"])
        self.env.cr.execute(
            """SELECT id FROM oducustomer_journey WHERE state='batch' AND NOT EXISTS (SELECT FROM oducustomer_campaign c WHERE c.id=oducustomer_journey.campaign_id AND (c.state IN ('paused','stopping','stopped','archived')
                                    OR (c.stop_policy='exit' AND c.stop_at<=statement_timestamp() AT TIME ZONE 'UTC'))) ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED"""
        )
        row = self.env.cr.fetchone()
        if not row:
            return False
        journey = self.browse(row[0])
        if journey._stop_for_segment_exit(lock=True):
            return True
        if not journey._eligible():
            journey.write(dict(state="exit", exit_reason="consent"))
            return True
        step = journey.campaign_id.revision[journey.position]
        if not journey.batch_prepared:
            journey._prepare_batch(step)
        pages = self.env["oducustomer.batch.page"].search(
            [("journey_id", "=", journey.id)], order="id", limit=2
        )
        if pages:
            page = pages[0]
            affected = journey._apply_batch_targets(step, page.members)
            journey.batch_affected += affected
            if journey.state == "exit":
                return True
            page.unlink()
            if len(pages) > 1:
                return True
        following = step["next"]
        destination = (
            following + 1 if following < len(journey.campaign_id.revision) else 0
        )
        self.env["oducustomer.visit"].create(
            dict(
                journey_id=journey.id,
                position=journey.position + 1,
                label=step["label"],
                outcome="batch_done",
                destination=destination,
                batch_summary=f"{journey.batch_affected} / {journey.batch_total}",
            )
        )
        scoped(
            "node.result",
            journey=journey,
            kind="batch",
            step=journey.position + 1,
            outcome="batch_done",
            affected=journey.batch_affected,
            selected=journey.batch_total,
            next_step=destination,
        )
        journey.write(
            dict(position=following, state="waiting", due=fields.Datetime.now())
        )
        return True

    def _apply_batch_targets(self, step, members):
        self = self.with_context(oducustomer_source_journey=self)
        profiles = self.env["oducustomer.profile"]
        if step["batch_action"] == "attributes":
            profiles = profiles._at_workflow_step(
                self.campaign_id, step, self.position + 1
            )
        profiles = profiles.search(
            [("id", "in", members), ("subscribed", "=", True)], order="id"
        )
        affected = 0
        for target in profiles:
            assignments = step.get("assignments", {})
            if "event_data" in step:
                data = step["event_data"]
            else:
                data = self._resolve_assignments(assignments, profile=target)
            if step["batch_action"] == "event":
                self.env["oducustomer.event"]._record_event(
                    target,
                    str(uuid.uuid4()),
                    step["event_name"],
                    data,
                    journey=self,
                    position=self.position + 1,
                )
                outcome = "emitted"
            else:
                outcome = self._apply_profile_changes(target, assignments, data)
            affected += outcome in ("emitted", "person_updated")
            scoped(
                "batch.target",
                profile=target,
                campaign=self.campaign_id,
                journey_id=self.id,
                step=self.position + 1,
                outcome=outcome,
            )
            if self.state == "exit" or self._stop_for_segment_exit():
                break
        return affected
