"""Campaign-wide conversion goals. Compute monetary evidence in the summary worker."""

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import SQL



class GoalMixin(models.AbstractModel):
    _name = "oducustomer.goal.mixin"
    _description = "Email goal settings"

    conversion_target = fields.Integer(string="Target contacts")
    revenue_key = fields.Char(string="Amount property")
    revenue_currency_key = fields.Char(string="Currency property", default="currency")
    revenue_currency_id = fields.Many2one(
        "res.currency", string="Goal currency", default=lambda self: self.env.company.currency_id,
        ondelete="restrict",
    )
    revenue_target = fields.Monetary(string="Revenue target", currency_field="revenue_currency_id")

    goal_updated_at = fields.Datetime(string="Goal updated", compute="_goal_report")
    goal_people = fields.Integer(string="Converted contacts", compute="_goal_report")
    goal_events = fields.Integer(string="Attributed events", compute="_goal_report")
    goal_accepted = fields.Integer(string="Reached contacts", compute="_goal_report")
    goal_rate = fields.Float(string="Conversion rate (%)", digits=(6, 2), compute="_goal_report")
    goal_revenue = fields.Monetary(
        string="Attributed revenue", currency_field="revenue_currency_id", compute="_goal_report"
    )
    goal_revenue_progress = fields.Float(string="Revenue target reached (%)", digits=(8, 1), compute="_goal_report")
    goal_excluded = fields.Integer(string="Events without revenue", compute="_goal_report")
    goal_breakdown = fields.Html(string="By step and variant", compute="_goal_report")

    @api.onchange("conversion_event")
    def _reset_goals(self):
        if not self.conversion_event:
            self.conversion_target = 0
            self.revenue_key = False
            self.revenue_target = 0

    @api.onchange("revenue_key")
    def _reset_amount_target(self):
        if not self.revenue_key:
            self.revenue_target = 0

    def _goal_issue(self):
        if self.conversion_target < 0 or self.revenue_target < 0:
            return self.env._("Enter nonnegative contact and revenue targets.")
        if self.conversion_event and (
            not self.conversion_event.strip() or not 1 <= self.conversion_days <= 365
        ):
            return self.env._("Choose a conversion event and a window from 1 to 365 days.")
        if (self.revenue_key or self.conversion_target) and not self.conversion_event:
            return self.env._("Choose a conversion event for this goal.")
        if self.revenue_target and not self.revenue_key:
            return self.env._("Set an amount property for the revenue target.")
        if self.revenue_key:
            keys = (self.revenue_key, self.revenue_currency_key)
            if (not self.revenue_currency_id or any(not k or not k.strip() or k.strip() != k for k in keys)
                    or keys[0] == keys[1]):
                return self.env._("Choose a currency and two distinct property names without surrounding spaces.")
        return False

    def _goal_campaign(self):
        return self._origin if self._name == "oducustomer.campaign" else self.campaign_id

    def _goal_enabled(self):
        # Keep existing broadcast conversion-only reports on their original path.
        return bool(self.conversion_event and (
            self._name == "oducustomer.campaign" or self.revenue_key or self.conversion_target
        ))

    @api.depends("state", "conversion_event", "conversion_target", "revenue_key", "revenue_currency_id", "revenue_target")
    @api.depends_context("lang")
    def _goal_report(self):
        for goal in self:
            updated, payload = False, {}
            if goal.state != "draft" and goal._goal_enabled() and (campaign := goal._goal_campaign()):
                updated, payload = self.env["oducustomer.workflow.summary"]._request(campaign)
            result = payload.get("goal", {})
            goal.goal_updated_at = updated if result else False
            goal.goal_people = result.get("people", 0)
            goal.goal_events = result.get("events", 0)
            goal.goal_accepted = result.get("accepted", 0)
            goal.goal_rate = 100 * goal.goal_people / goal.goal_accepted if goal.goal_accepted else 0
            goal.goal_revenue = result.get("amount", 0)
            goal.goal_revenue_progress = 100 * goal.goal_revenue / goal.revenue_target if goal.revenue_target else 0
            goal.goal_excluded = result.get("excluded", 0)
            goal.goal_breakdown = goal._goal_table(result.get("rows", []))

    def _goal_table(self, rows):
        if not rows:
            return False
        header = [self.env._("Step"), self.env._("Variant"), self.env._("Converted contacts"),
                  self.env._("Attributed events")]
        if self.revenue_key:
            header.append(self.env._("Attributed revenue"))
        headings = Markup("").join(Markup("<th>%s</th>") % h for h in header)
        body = []
        for row in rows:
            values = [row["step"], row["variant"] or "—", row["people"], row["events"]]
            if self.revenue_key:
                values.append(self.revenue_currency_id.format(row["amount"]))
            body.append(Markup("<tr>%s</tr>") % Markup("").join(Markup("<td>%s</td>") % v for v in values))
        return Markup('<table class="table table-sm"><thead><tr>%s</tr></thead><tbody>%s</tbody></table>') % (
            headings, Markup("").join(body)
        )

    def action_goal_credits(self):
        self.ensure_one()
        self.check_access("read")
        return dict(
            type="ir.actions.act_window", name=self.env._("Attributed events"),
            res_model="oducustomer.goal.credit", views=[(False, "list")],
            domain=[("campaign_id", "=", self._goal_campaign().id)],
        )


class Campaign(models.Model):
    _name = "oducustomer.campaign"
    _inherit = ["oducustomer.campaign", "oducustomer.goal.mixin"]

    conversion_event = fields.Char(string="Conversion event")
    conversion_days = fields.Integer(string="Conversion window (days)", default=3)
    conversion_start = fields.Selection(
        [("sent", "SMTP acceptance"), ("open", "First open"), ("click", "First click on any tracked link")],
        string="Start counting from", default="sent", required=True,
    )
    goal_filter_key = fields.Char(string="Event property")
    goal_filter_value = fields.Char(string="Equals")

    @api.onchange("goal_filter_key")
    def _reset_goal_filter(self):
        if not self.goal_filter_key:
            self.goal_filter_value = False

    def _supports_goal(self, step):
        if step["kind"] != "email":
            return False
        if self.conversion_start == "sent":
            return True
        if not step.get("tracking", {}).get(self.conversion_start):
            return False
        if self.conversion_start != "click":
            return True
        for email in (step, step.get("experiment")):
            if email:
                parts = self.env["oducustomer.template"]._tracking_parts(email)
                if any(isinstance(part, tuple) for part in parts):
                    return True
        return False

    def _publish_workflow(self):
        revision = super()._publish_workflow()
        if issue := self._goal_issue():
            raise ValidationError(issue)
        if self.conversion_event:
            if (self.goal_filter_key or self.goal_filter_value) and not (
                (self.goal_filter_key or "").strip() and (self.goal_filter_value or "").strip()
            ):
                raise ValidationError(self.env._("Enter both a goal property and its expected value."))
            if not any(self._supports_goal(step) for step in revision):
                raise ValidationError(self.env._("Choose a goal start supported by at least one email step."))
        return revision


class Broadcast(models.Model):
    _name = "oducustomer.broadcast"
    _inherit = ["oducustomer.broadcast", "oducustomer.goal.mixin"]

    @api.depends("conversion_target", "revenue_key", "revenue_currency_key", "revenue_currency_id", "revenue_target")
    def _review_issue(self):
        super()._review_issue()

    def _setup_issue(self):
        return super()._setup_issue() or self._goal_issue()


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    _goal_candidates = models.Index(
        "(campaign_id,profile_id,finished_at DESC,id DESC) WHERE state='accepted' "
        "AND journey_id IS NOT NULL AND step_sequence>0"
    )


class GoalCredit(models.Model):
    _name = "oducustomer.goal.credit"
    _description = "Attributed goal event"
    _log_access = False
    _order = "event_at desc, id desc"
    _rec_name = "event_id"

    campaign_id = fields.Many2one("oducustomer.campaign", required=True, ondelete="cascade")
    delivery_id = fields.Many2one("oducustomer.delivery", required=True, ondelete="cascade")
    profile_id = fields.Many2one("oducustomer.profile", required=True, ondelete="cascade")
    event_id = fields.Many2one("oducustomer.event", required=True, ondelete="cascade")
    external_id = fields.Char(related="event_id.external_id", string="External event ID")
    event_at = fields.Datetime(string="Event time")
    step_sequence = fields.Integer(string="Step")
    variant = fields.Selection([("A", "A"), ("B", "B")])
    currency_id = fields.Many2one("res.currency")
    amount = fields.Monetary(string="Attributed revenue")
    result = fields.Selection([
        ("count", "Conversion only"), ("credited", "Revenue credited"),
        ("currency", "Missing or different currency"), ("invalid", "Missing or invalid amount"),
    ], string="Revenue status")
    _event_once = models.Constraint("UNIQUE(campaign_id,event_id)", "This event has already been attributed.")
    _recent = models.Index("(campaign_id, event_at DESC, id DESC)")

    def _attribution_sql(self, goal):
        window = SQL("%s * interval '1 day'", goal.conversion_days)
        if goal.conversion_start == "sent":
            # Start from one row per reached profile. Probe the partial delivery
            # index once per candidate event, even when many windows overlap.
            return SQL("""
                SELECT e.*,d.id AS delivery_id,d.step_sequence,d.arm_id
                  FROM (SELECT profile_id,min(finished_at) AS first_at,max(finished_at) AS last_at
                          FROM accepted GROUP BY profile_id) p
                  JOIN events e ON e.profile_id=p.profile_id
                               AND e.event_at BETWEEN p.first_at AND p.last_at + %(window)s
                  CROSS JOIN LATERAL (
                      SELECT id,step_sequence,arm_id FROM accepted
                       WHERE profile_id=p.profile_id
                         AND finished_at BETWEEN e.event_at - %(window)s AND e.event_at
                       ORDER BY finished_at DESC,id DESC LIMIT 1
                  ) d
            """, window=window)
        # Engagement can start long after acceptance and out of send order.
        # Compute the selected first hit only once per accepted delivery.
        return SQL("""
            WITH tracked AS MATERIALIZED (
                SELECT d.*, (SELECT min(t.first_at) FROM oducustomer_tracker t
                              WHERE t.delivery_id=d.id AND t.hits>0 AND t.kind=%s) AS start_at
                  FROM accepted d
            )
            SELECT DISTINCT ON (e.event_id) e.*,d.id AS delivery_id,d.step_sequence,d.arm_id
              FROM tracked d JOIN events e ON e.profile_id=d.profile_id
               AND e.event_at BETWEEN d.start_at AND d.start_at + %s
             ORDER BY e.event_id,d.finished_at DESC,d.id DESC
        """, goal.conversion_start, window)

    def _refresh_credits(self, goal):
        """One latest eligible acceptance per event, including across different variants."""
        campaign = goal._goal_campaign()
        for model, names in (
            ("oducustomer.delivery", ["profile_id", "state", "journey_id", "campaign_id", "step_sequence",
                                      "finished_at", "arm_id"]),
            ("oducustomer.event", ["profile_id", "name", "create_date", "payload"]),
            ("oducustomer.tracker", ["first_at", "delivery_id", "kind", "hits"]),
            ("oducustomer.arm", ["variant"]),
        ):
            self.env[model].flush_model(names)
        properties = SQL("TRUE")
        if goal._name == "oducustomer.broadcast":
            self.env["oducustomer.broadcast.goal.filter"].flush_model()
            properties = SQL("""NOT EXISTS (
                SELECT FROM oducustomer_broadcast_goal_filter f
                 WHERE f.broadcast_id=%s AND (e.payload ->> f.property_name) IS DISTINCT FROM f.expected_value
            )""", goal.id)
        elif goal.goal_filter_key:
            properties = SQL("(e.payload ->> %s) = %s", goal.goal_filter_key, goal.goal_filter_value)
        currency = goal.revenue_currency_id
        # Restrict the decimal grammar and size before casting untrusted event
        # values. Never let a malformed payload interrupt the reporting worker.
        self.env.cr.execute(SQL("""
            WITH accepted AS NOT MATERIALIZED (
                SELECT d.id,d.finished_at,d.profile_id,d.step_sequence,d.arm_id
                  FROM oducustomer_delivery d
                 WHERE d.campaign_id=%(campaign)s AND d.state='accepted' AND d.finished_at IS NOT NULL
                   AND d.journey_id IS NOT NULL AND d.step_sequence>0
            ), events AS (
                SELECT e.id AS event_id,e.profile_id,e.create_date AS event_at,e.payload ->> %(value_key)s AS raw,
                       e.payload ->> %(currency_key)s AS code
                  FROM oducustomer_event e
                 WHERE e.name=%(event)s AND %(properties)s
                   AND e.create_date<=statement_timestamp() AT TIME ZONE 'UTC'
            ), attributed AS (%(attribution)s), classified AS (
                SELECT x.*,a.variant,CASE WHEN NOT %(enabled)s THEN 'count'
                               WHEN upper(btrim(code)) IS DISTINCT FROM %(currency)s THEN 'currency'
                               WHEN raw ~ '^[0-9]{1,14}([.][0-9]{1,8})?$' THEN 'credited'
                               ELSE 'invalid' END AS result
                  FROM attributed x LEFT JOIN oducustomer_arm a ON a.id=x.arm_id
            ), credits AS MATERIALIZED (
                SELECT *,CASE WHEN result='credited'
                              THEN round(raw::numeric / %(unit)s::numeric) * %(unit)s::numeric
                              ELSE 0 END AS amount FROM classified
            ), obsolete AS (
                DELETE FROM oducustomer_goal_credit old WHERE old.campaign_id=%(campaign)s
                   AND NOT EXISTS (SELECT FROM credits c WHERE c.event_id=old.event_id)
            )
            INSERT INTO oducustomer_goal_credit
                (campaign_id,event_id,delivery_id,profile_id,step_sequence,variant,event_at,currency_id,amount,result)
            SELECT %(campaign)s,c.event_id,c.delivery_id,c.profile_id,c.step_sequence,c.variant,c.event_at,
                   %(currency_id)s,c.amount,c.result
              FROM credits c LEFT JOIN oducustomer_goal_credit old
                ON old.campaign_id=%(campaign)s AND old.event_id=c.event_id
             WHERE (old.delivery_id,old.event_at,old.amount,old.result,old.variant,old.step_sequence,old.profile_id)
                   IS DISTINCT FROM (c.delivery_id,c.event_at,c.amount,c.result,c.variant,c.step_sequence,c.profile_id)
            ON CONFLICT(campaign_id,event_id) DO UPDATE SET
                delivery_id=excluded.delivery_id,profile_id=excluded.profile_id,step_sequence=excluded.step_sequence,
                variant=excluded.variant,event_at=excluded.event_at,amount=excluded.amount,result=excluded.result
        """, attribution=self._attribution_sql(goal), campaign=campaign.id, event=goal.conversion_event.strip(),
            properties=properties, enabled=bool(goal.revenue_key), value_key=goal.revenue_key or "",
            currency_key=goal.revenue_currency_key or "", currency=currency.name or "", currency_id=currency.id or None,
            unit=str(currency.rounding or 0.01)))
        self.invalidate_model(flush=False)
        self.env.cr.execute("""
            SELECT step_sequence,variant,count(DISTINCT profile_id),count(*),sum(amount),
                   count(*) FILTER (WHERE result IN ('currency','invalid'))
              FROM oducustomer_goal_credit WHERE campaign_id=%s
             GROUP BY GROUPING SETS ((),(step_sequence,variant)) ORDER BY step_sequence NULLS FIRST,variant
        """, [campaign.id])
        total, *parts = self.env.cr.fetchall()
        self.env.cr.execute("""
            SELECT count(DISTINCT profile_id) FROM oducustomer_delivery
             WHERE campaign_id=%s AND state='accepted' AND finished_at IS NOT NULL
               AND journey_id IS NOT NULL AND step_sequence>0
        """, [campaign.id])
        return dict(
            accepted=self.env.cr.fetchone()[0], people=total[2], events=total[3],
            amount=float(total[4] or 0), excluded=total[5],
            rows=[dict(step=step, variant=variant, people=people, events=events, amount=float(amount))
                  for step, variant, people, events, amount, _ in parts],
        )

    def action_event(self):
        self.ensure_one()
        self.check_access("read")
        return dict(type="ir.actions.act_window", res_model="oducustomer.event", res_id=self.event_id.id,
                    views=[(self.env.ref("oducustomer.view_event_form").id, "form")], target="new")

    def action_profile(self):
        self.ensure_one()
        self.check_access("read")
        return dict(type="ir.actions.act_window", res_model="oducustomer.profile", res_id=self.profile_id.id,
                    views=[(self.env.ref("oducustomer.view_profile_form").id, "form")])


class Summary(models.Model):
    _inherit = "oducustomer.workflow.summary"

    def _refresh(self):
        super()._refresh()
        goal = self.campaign_id.broadcast_ids or self.campaign_id
        if goal._goal_enabled():
            report = self.env["oducustomer.goal.credit"]._refresh_credits(goal)
            self.payload = dict(self.payload, goal=report)
            goal.invalidate_recordset([
                "goal_updated_at", "goal_people", "goal_events", "goal_accepted", "goal_rate", "goal_revenue",
                "goal_excluded", "goal_breakdown", "goal_revenue_progress",
            ], flush=False)
