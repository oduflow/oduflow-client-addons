from odoo import fields, models


class DeliveryAttempt(models.Model):
    _name = "oducustomer.delivery.attempt"
    _description = "Email send attempt"
    _rec_name = "number"
    _order = "number, id"
    _log_access = False

    delivery_id = fields.Many2one("oducustomer.delivery", required=True, ondelete="cascade")
    number = fields.Integer(string="Attempt", required=True)
    started_at = fields.Datetime(string="Started", index=True)
    ended_at = fields.Datetime(string="Finished")
    outcome = fields.Selection([
        ("sending", "Sending"), ("accepted", "SMTP accepted"), ("failed", "Failed"),
        ("unknown", "Unconfirmed"), ("skipped", "Skipped"),
    ], string="Result", required=True)
    smtp_code = fields.Integer(string="SMTP code")
    reason = fields.Char(string="Reason")

    _unique_number = models.Constraint("UNIQUE(delivery_id, number)", "Attempt numbers must be unique per email.")
