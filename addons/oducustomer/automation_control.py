"""The private worker drains stopped automations in bounded transactions."""

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import SQL


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    state = fields.Selection(
        selection_add=[
            ("paused", "Paused"),
            ("finishing", "Finishing"),
            ("stopping", "Stopping"),
            ("stopped", "Stopped"),
            ("archived", "Archived"),
        ]
    )
    stop_at = fields.Datetime(string="Scheduled stop", copy=False)
    stop_policy = fields.Selection(
        [("finish", "Finish current journeys"), ("exit", "Exit immediately")],
        required=True,
        default="finish",
        string="At scheduled stop",
    )
    control_ids = fields.One2many(
        "oducustomer.control.log", "campaign_id", string="Status history"
    )
    _scheduled_stop = models.Index(
        "(stop_at,id) WHERE state IN ('running','paused') AND stop_at IS NOT NULL"
    )
    _closing = models.Index("(state,id) WHERE state IN ('stopping','finishing')")

    @api.constrains("starts_at", "stop_at")
    def _valid_stop_at(self):
        for campaign in self:
            if campaign.stop_at and campaign.stop_at <= campaign.starts_at:
                raise ValidationError(
                    self.env._("The stop time must follow the start time.")
                )

    def _record_control(self, action):
        self.env["oducustomer.control.log"].sudo().create(
            dict(
                campaign_id=self.id,
                operation=action,
                changed_by=self.env.uid,
                changed_at=fields.Datetime.now(),
                deadline=self.stop_at,
            )
        )

    def _schedule(self, *, defer_audience=False):
        if (
            self.state == "draft"
            and self.stop_at
            and self.stop_at <= fields.Datetime.now()
        ):
            raise ValidationError(
                self.env._("Choose a future stop time before scheduling.")
            )
        draft = self.state == "draft"
        result = super()._schedule(defer_audience=defer_audience)
        if draft and not defer_audience and not self.is_transactional:
            self._record_control("publish")
        return result

    def _control_lock(self, allowed):
        self.ensure_one()
        self.check_access("write")
        self.flush_recordset()
        self.env.cr.execute(
            "SELECT id FROM oducustomer_campaign WHERE id=%s FOR UPDATE", [self.id]
        )
        self.invalidate_recordset()
        if self.state not in allowed or self.is_transactional or self.broadcast_ids:
            raise UserError(self.env._("This action is unavailable for this campaign."))

    def _control(self, operation, state, **values):
        self._write_control(dict(state=state, **values))
        self.flush_recordset(["state", "stop_at", "stop_policy"])
        self._record_control(operation)
        self.env["oducustomer.delivery"]._wake()
        return True

    def action_pause_automation(self):
        self._control_lock({"running"})
        return self._control("pause", "paused")

    def action_resume_automation(self):
        self._control_lock({"paused"})
        if self.stop_at and self.stop_at <= fields.Datetime.now():
            raise UserError(self.env._("The scheduled stop has already been reached."))
        return self._control("resume", "running", scan_due=False, scan_after=0)

    def action_schedule_stop(self):
        self.ensure_one()
        self.check_access("write")
        return dict(
            type="ir.actions.act_window",
            name=self.env._("Stop campaign"),
            res_model="oducustomer.stop.campaign",
            views=[(False, "form")],
            target="new",
            context=dict(
                default_campaign_id=self.id,
                default_policy="exit"
                if self.state == "finishing"
                else self.stop_policy,
                default_stop_at=self.stop_at,
                default_timing="later" if self.stop_at else "now",
            ),
        )

    def action_cancel_stop(self):
        self._control_lock({"paused", "running"})
        if not self.stop_at or self.stop_at <= fields.Datetime.now():
            raise UserError(self.env._("Choose a future stop time."))
        return self._control("cancel", self.state, stop_at=False)

    def action_archive_automation(self):
        self._control_lock({"stopped"})
        return self._control("archive", "archived")

    def action_restore_automation(self):
        self._control_lock({"archived"})
        return self._control("restore", "stopped")

    def action_new_revision(self):
        self.ensure_one()
        self.check_access("read")
        if self.is_transactional or self.broadcast_ids or self.state == "draft":
            raise UserError(self.env._("Choose a published automation."))
        draft = self.copy(
            dict(
                name=self.env._("%s · revision", self.name),
                starts_at=fields.Datetime.now(),
            )
        )
        return dict(
            type="ir.actions.act_window",
            res_model=self._name,
            views=[(False, "form")],
            res_id=draft.id,
        )

    def _begin_stop(self, policy):
        return self._control(
            policy,
            "finishing" if policy == "finish" else "stopping",
            stop_policy=policy,
            stop_at=False,
        )

    def _clear_queue(self):
        # Remove stale source changes so they cannot be replayed as a new run.
        for table in ("oducustomer_object_change", "oducustomer_admission_page"):
            if table == "oducustomer_admission_page" and self.state == "finishing":
                continue
            t = SQL.identifier(table)
            self.env.cr.execute(
                SQL(
                    "DELETE FROM %s WHERE id IN (SELECT id FROM %s WHERE campaign_id=%s ORDER BY id LIMIT 250)",
                    t,
                    t,
                    self.id,
                )
            )
            if self.env.cr.rowcount == 250:
                return True
        if self.state == "stopping":
            self.env.cr.execute(
                """
                UPDATE oducustomer_segment_entry SET pending=false,exit_pending=false
                 WHERE id IN (SELECT id FROM oducustomer_segment_entry WHERE campaign_id=%s
                               AND (pending OR exit_pending) ORDER BY id LIMIT 250)
            """,
                [self.id],
            )
            if self.env.cr.rowcount == 250:
                return True
            self.env.cr.execute(
                """
                SELECT id FROM oducustomer_journey WHERE campaign_id=%s AND state NOT IN ('exit','done')
                ORDER BY id LIMIT 128 FOR UPDATE
            """,
                [self.id],
            )
            journeys = self.env["oducustomer.journey"].browse(
                [r[0] for r in self.env.cr.fetchall()]
            )
            if journeys:
                journeys._skip_open_deliveries(
                    self.env._("Campaign stopped before sending.")
                )
                journeys.write(
                    dict(state="exit", exit_reason="stopped", wait_deadline=False)
                )
                self.env["oducustomer.batch.page"].search(
                    [("journey_id", "in", journeys.ids)]
                ).unlink()
                return True
        self._control("complete", "stopped")
        return True


class StopCampaign(models.TransientModel):
    _name = "oducustomer.stop.campaign"
    _description = "Stop campaign"

    campaign_id = fields.Many2one("oducustomer.campaign", required=True, readonly=True)
    timing = fields.Selection(
        [("now", "Now"), ("later", "At a specific time")], required=True, default="now"
    )
    stop_at = fields.Datetime(string="Scheduled stop")
    policy = fields.Selection(
        [("finish", "Finish current journeys"), ("exit", "Exit immediately")],
        required=True,
        default="finish",
        string="Existing participants",
    )

    def action_confirm(self):
        self.ensure_one()
        self.check_access("read")
        c = self.campaign_id
        c._control_lock({"running", "paused", "finishing"})
        if c.state == "finishing" and (self.policy != "exit" or self.timing != "now"):
            raise UserError(
                self.env._("This campaign is already finishing its journeys.")
            )
        if c.stop_at and c.stop_at <= fields.Datetime.now():
            raise UserError(self.env._("The scheduled stop has already been reached."))
        if self.timing == "later":
            if not self.stop_at or self.stop_at <= fields.Datetime.now():
                raise ValidationError(self.env._("Choose a future stop time."))
            c._control(
                "schedule", c.state, stop_at=self.stop_at, stop_policy=self.policy
            )
        else:
            c._begin_stop(self.policy)
        return dict(type="ir.actions.act_window_close")


class ControlLog(models.Model):
    _name = "oducustomer.control.log"
    _description = "Campaign status history"
    _order = "id desc"
    _rec_name = "operation"

    campaign_id = fields.Many2one(
        "oducustomer.campaign", required=True, index=True, ondelete="cascade"
    )
    operation = fields.Selection(
        [
            ("publish", "Scheduled"),
            ("pause", "Paused"),
            ("resume", "Resumed"),
            ("schedule", "Stop scheduled"),
            ("cancel", "Stop cancelled"),
            ("exit", "Exit requested"),
            ("finish", "Admissions closed"),
            ("complete", "Stopped"),
            ("archive", "Archived"),
            ("restore", "Restored"),
        ],
        required=True,
    )
    changed_by = fields.Many2one("res.users", string="Changed by")
    changed_at = fields.Datetime(required=True)
    deadline = fields.Datetime(string="Scheduled stop")


class Journey(models.Model):
    _inherit = "oducustomer.journey"
    exit_reason = fields.Selection(selection_add=[("stopped", "Campaign stopped")])
    _active_control = models.Index(
        "(campaign_id, id) WHERE state NOT IN ('exit','done')"
    )


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    def _admission_tick(self):
        controls = self.sudo()._control_tick()
        return super()._admission_tick() or controls

    def _control_tick(self):
        self.env.cr.execute(
            """
            SELECT id FROM oducustomer_campaign c
             WHERE (state IN ('running','paused') AND stop_at<=%s)
                OR state='stopping'
                OR (state='finishing'
                    AND NOT EXISTS (SELECT FROM oducustomer_journey WHERE campaign_id=c.id AND state NOT IN ('exit','done'))
                    AND NOT EXISTS (SELECT FROM oducustomer_admission_page WHERE campaign_id=c.id)
                    AND NOT EXISTS (SELECT FROM oducustomer_segment_entry WHERE campaign_id=c.id AND (pending OR exit_pending)))
             ORDER BY stop_at NULLS LAST,id LIMIT 1 FOR UPDATE SKIP LOCKED
        """,
            [fields.Datetime.now()],
        )
        if row := self.env.cr.fetchone():
            campaign = self.env["oducustomer.campaign"].browse(row[0])
            if campaign.state in ("running", "paused"):
                campaign._begin_stop(campaign.stop_policy)
            else:
                campaign._clear_queue()
            return True
        return False
