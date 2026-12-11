from datetime import timedelta

from odoo import fields, models


REFUSAL_WINDOW = timedelta(minutes=1)
SLOW_PERIOD = timedelta(minutes=5)
SEND_INTERVAL = timedelta(seconds=10)


class SmtpPace(models.Model):
    _name = "oducustomer.smtp.pace"
    _description = "SMTP slowdown by recipient domain"
    _rec_name = "domain"
    _order = "slow_until desc, domain"
    _log_access = False

    domain = fields.Char(string="Recipient domain", required=True)
    previous_refusal = fields.Datetime()
    last_refusal = fields.Datetime(string="Last temporary refusal")
    last_code = fields.Integer(string="Last SMTP code")
    slow_until = fields.Datetime(string="Reduced speed until")
    next_send = fields.Datetime(string="Next send allowed")
    _domain_unique = models.Constraint(
        "UNIQUE(domain)", "The SMTP domain must be unique."
    )

    def _record_refusal(self, address, code, now):
        domain = (address or "").rpartition("@")[2].strip().lower()
        if not domain:
            return
        # The upsert serializes competing receipts even for a newly seen domain.
        self.env.cr.execute(
            """
            INSERT INTO oducustomer_smtp_pace(domain) VALUES (%s)
            ON CONFLICT(domain) DO UPDATE SET domain=EXCLUDED.domain RETURNING id
        """,
            [domain],
        )
        pace = self.browse(self.env.cr.fetchone()[0])
        vals = dict(
            previous_refusal=pace.last_refusal, last_refusal=now, last_code=code
        )
        if (
            pace.previous_refusal and pace.previous_refusal >= now - REFUSAL_WINDOW
        ) or (pace.slow_until and pace.slow_until > now):
            vals.update(slow_until=now + SLOW_PERIOD, next_send=now + SEND_INTERVAL)
        pace.write(vals)
        pace.flush_recordset()

    def _reserve(self, now):
        self.next_send = now + SEND_INTERVAL


class ServiceConfig(models.Model):
    _inherit = "oducustomer.service.config"

    def action_slow_domains(self):
        self.check_access("read")
        return dict(
            type="ir.actions.act_window",
            name=self.env._("SMTP slowdown"),
            res_model="oducustomer.smtp.pace",
            views=[(False, "list")],
            domain=[("slow_until", ">", "now")],
        )
