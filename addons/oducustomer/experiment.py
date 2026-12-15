from odoo import fields, models


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    arm_ids = fields.One2many(
        "oducustomer.arm", "campaign_id", string="A/B results", copy=False
    )


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    arm_id = fields.Many2one(
        "oducustomer.arm", string="Email variant", index=True, ondelete="restrict"
    )


class Arm(models.Model):
    _name = "oducustomer.arm"
    _description = "Published email variant"
    _order = "position, variant"

    name = fields.Char(required=True, string="Template at publication")
    campaign_id = fields.Many2one(
        "oducustomer.campaign", required=True, index=True, ondelete="cascade"
    )
    position = fields.Integer(string="Step", required=True)
    variant = fields.Selection([("A", "A"), ("B", "B")], required=True)
    share = fields.Integer(string="Target %", required=True)
    assigned = fields.Integer(compute="_results")
    accepted = fields.Integer(compute="_results")
    opened = fields.Integer(compute="_results")
    clicked = fields.Integer(compute="_results")
    open_rate = fields.Float(string="Open %", compute="_results", digits=(5, 1))
    click_rate = fields.Float(string="Click %", compute="_results", digits=(5, 1))
    _unique_variant = models.Constraint(
        "UNIQUE(campaign_id,position,variant)", "Variant already published."
    )

    def _results(self):
        self.env["oducustomer.delivery"].flush_model(["arm_id", "state"])
        self.env["oducustomer.tracker"].flush_model(["delivery_id", "kind", "hits"])
        self.env.cr.execute(
            """
            SELECT d.arm_id, count(*), count(*) FILTER (WHERE d.state='accepted'),
                   count(*) FILTER (WHERE d.state='accepted' AND signals.opened),
                   count(*) FILTER (WHERE d.state='accepted' AND signals.clicked)
              FROM oducustomer_delivery d
              LEFT JOIN LATERAL (
                  SELECT bool_or(kind='open') AS opened, bool_or(kind='click') AS clicked
                    FROM oducustomer_tracker WHERE delivery_id=d.id AND hits>0
              ) signals ON true
             WHERE d.arm_id=ANY(%s) GROUP BY d.arm_id
        """,
            [self.ids],
        )
        counts = {arm: values for arm, *values in self.env.cr.fetchall()}
        for arm in self:
            arm.assigned, arm.accepted, arm.opened, arm.clicked = counts.get(
                arm.id, (0, 0, 0, 0)
            )
            arm.open_rate = 100 * arm.opened / arm.accepted if arm.accepted else 0
            arm.click_rate = 100 * arm.clicked / arm.accepted if arm.accepted else 0
