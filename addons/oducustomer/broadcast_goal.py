from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .tracking import _email_parts


class Broadcast(models.Model):
    _inherit = "oducustomer.broadcast"

    conversion_start = fields.Selection(
        [
            ("sent", "SMTP acceptance"),
            ("open", "First open"),
            ("click", "First click on any tracked link"),
        ],
        string="Start counting from",
        default="sent",
        required=True,
    )
    conversion_filter_ids = fields.One2many(
        "oducustomer.broadcast.goal.filter",
        "broadcast_id",
        string="Event properties",
        copy=True,
    )

    @api.depends(
        "conversion_start", "track_engagement",
        "template_id.body", "template_id.block_ids.block_id.body",
    )
    def _review_issue(self):
        super()._review_issue()

    def _setup_issue(self):
        issue = super()._setup_issue()
        if issue or not self.conversion_event or self.conversion_start == "sent":
            return issue
        if not self.track_engagement:
            return self.env._("Enable tracking or start the conversion window at SMTP acceptance.")
        if self.conversion_start == "click":
            parts = _email_parts(self.template_id._composed_body(), {"open": False, "click": True})
            if not any(isinstance(part, tuple) for part in parts):
                return self.env._("Add a trackable link to the email to count conversions after a click.")
        return False


class BroadcastGoalFilter(models.Model):
    _name = "oducustomer.broadcast.goal.filter"
    _description = "Broadcast conversion property"
    _rec_name = "property_name"

    broadcast_id = fields.Many2one("oducustomer.broadcast", required=True, ondelete="cascade")
    property_name = fields.Char(string="Event property", required=True)
    expected_value = fields.Char(string="Equals", required=True)
    _unique_property = models.Constraint(
        "UNIQUE(broadcast_id, property_name)",
        "Use each event property only once per goal.",
    )

    @api.constrains("property_name", "expected_value")
    def _check_entries(self):
        for rule in self:
            if not rule.property_name.strip() or not rule.expected_value.strip():
                raise ValidationError(self.env._("Enter a property name and the expected value."))

    @api.ondelete(at_uninstall=False)
    def _lock_drafts(self):
        broadcasts = self.broadcast_id
        if broadcasts:
            broadcasts._lock()
            if any(b.state != "draft" for b in broadcasts):
                raise UserError(self.env._("Only draft broadcasts can be edited."))

    @api.model_create_multi
    def create(self, vals_list):
        rows = super().create(vals_list)
        rows._lock_drafts()
        return rows

    def write(self, vals):
        if "broadcast_id" in vals and any(row.broadcast_id.id != vals["broadcast_id"] for row in self):
            raise ValidationError(self.env._("A goal property must stay with its broadcast."))
        self._lock_drafts()
        return super().write(vals)
