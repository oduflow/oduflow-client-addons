from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    @api.model
    def _report_period(self, start, end):
        zone = ZoneInfo(self.env.context.get("tz") or self.env.user.tz or "UTC")
        if start is None and end is None:
            last = datetime.now(zone).date()
            first = last - timedelta(days=29)
        else:
            try:
                first, last = date.fromisoformat(start), date.fromisoformat(end)
                if first > last or last == date.max:
                    raise ValueError()
            except (TypeError, ValueError) as exc:
                raise ValidationError(
                    self.env._("Choose a valid start and end date.")
                ) from exc

        def utc_midnight(day):
            local = datetime.combine(day, time.min, tzinfo=zone)
            return fields.Datetime.to_string(
                local.astimezone(timezone.utc).replace(tzinfo=None)
            )

        domain = fields.Domain(
            [
                ("state", "=", "accepted"),
                ("claimed_at", ">=", utc_midnight(first)),
                ("claimed_at", "<", utc_midnight(last + timedelta(days=1))),
            ]
        )
        return first.isoformat(), last.isoformat(), domain

    @api.model
    def _report_domains(self, period):
        def engaged(kind):
            return period & fields.Domain(
                "tracker_ids", "any", [("kind", "=", kind), ("hits", ">", 0)]
            )

        return {
            "accepted": period,
            "opened": engaged("open"),
            "clicked": engaged("click"),
        }

    @api.model
    def performance(self, start=None, end=None):
        self.check_access("read")
        start, end, period = self._report_period(start, end)
        rows = {}
        totals = dict(accepted=0, opened=0, clicked=0)
        for metric, domain in self._report_domains(period).items():
            for campaign, count in self._read_group(
                domain, ["campaign_id"], ["__count"]
            ):
                if campaign.id not in rows:
                    rows[campaign.id] = dict(
                        id=campaign.id,
                        name=campaign.name,
                        accepted=0,
                        opened=0,
                        clicked=0,
                    )
                rows[campaign.id][metric] = count
                totals[metric] += count
        return dict(
            start=start,
            end=end,
            totals=totals,
            campaigns=sorted(
                rows.values(),
                key=lambda row: (-row["accepted"], row["name"], row["id"]),
            ),
        )

    @api.model
    def email_step_performance(self, start, end, campaign_id):
        self.check_access("read")
        _, _, period = self._report_period(start, end)
        if type(campaign_id) is not int:
            raise ValidationError(self.env._("Select a campaign"))
        campaign = self.env["oducustomer.campaign"].browse(campaign_id).exists()
        if not campaign:
            return []
        campaign.check_access("read")
        emails = {
            position: step
            for position, step in enumerate(campaign.revision or [], start=1)
            if step["kind"] == "email"
        }
        if not emails:
            return []
        deliveries = period & fields.Domain(
            [
                ("campaign_id", "=", campaign.id),
                ("journey_id", "!=", False),
                ("step_sequence", "in", list(emails)),
            ]
        )

        def recipients(domain):
            return dict(
                self._read_group(
                    domain, ["step_sequence"], ["profile_id:count_distinct"]
                )
            )

        accepted = recipients(deliveries)
        goals = [pos for pos, step in emails.items() if step.get("conversion")]
        converted = {}
        if goals:
            attributed = fields.Domain(
                [
                    ("step_sequence", "in", goals),
                    ("conversion_ids", "any", []),
                ]
            )
            converted = recipients(deliveries & attributed)
        return [
            dict(
                position=pos,
                name=step.get("label")
                or step.get("display_label")
                or self.env._("Email"),
                event=(step.get("conversion") or {}).get("event"),
                recipients=accepted.get(pos, 0),
                converted=converted.get(pos, 0),
            )
            for pos, step in emails.items()
        ]

    @api.model
    def performance_deliveries(self, start, end, metric, campaign_id=None):
        self.check_access("read")
        _, _, period = self._report_period(start, end)
        domains = self._report_domains(period)
        if metric not in domains:
            raise ValidationError(self.env._("Unknown report measure."))
        domain = domains[metric]
        if campaign_id is not None:
            domain &= fields.Domain("campaign_id", "=", campaign_id)
        return dict(
            type="ir.actions.act_window",
            name={
                "accepted": self.env._("SMTP accepted"),
                "opened": self.env._("Opened emails"),
                "clicked": self.env._("Clicked emails"),
            }[metric],
            res_model=self._name,
            views=[(False, "list"), (False, "form")],
            domain=list(domain),
        )


class SavedReport(models.Model):
    _name = "oducustomer.saved.report"
    _description = "Saved Campaign Report"
    _order = "name, id"

    name = fields.Char(required=True, trim=True)
    start = fields.Date(required=True)
    end = fields.Date(required=True)

    _unique_name = models.Constraint(
        "UNIQUE(create_uid, name)", "You already have a saved report with this name."
    )
    _valid_name = models.Constraint(
        "CHECK(name = btrim(name) AND char_length(name) BETWEEN 1 AND 100)",
        "Enter a report name between 1 and 100 characters without surrounding spaces.",
    )
    _valid_period = models.Constraint(
        'CHECK(start <= "end" AND "end" < DATE \'9999-12-31\')',
        "Choose a valid start and end date.",
    )
