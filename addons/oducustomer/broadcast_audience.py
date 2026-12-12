from odoo import api, fields, models

from .tracking import _email_parts


class Broadcast(models.Model):
    _inherit = "oducustomer.broadcast"

    previous_broadcast_id = fields.Many2one(
        "oducustomer.broadcast", string="Previous broadcast", ondelete="restrict",
        domain=[("captured_at", "!=", False)],
    )
    previous_metric = fields.Selection(
        [
            ("accepted", "SMTP accepted"),
            ("open", "Opened"),
            ("click", "Clicked"),
            ("no_click", "Did not click"),
        ],
        string="Previous email", required=True, default="accepted",
    )
    click_destination = fields.Char(string="Tracked link")
    click_options = fields.Json(compute="_compute_click_options")

    @api.onchange("previous_broadcast_id")
    def _onchange_previous_broadcast(self):
        self.click_destination = False

    @api.depends("previous_broadcast_id.campaign_id.revision", "previous_broadcast_id.track_engagement")
    def _compute_click_options(self):
        for broadcast in self:
            source = broadcast.previous_broadcast_id
            revision = source.campaign_id.revision
            if not source.track_engagement or not revision:
                broadcast.click_options = []
                continue
            # Use the same frozen HTML and URL parser as SMTP, including links with no hits.
            bodies = [source.template_id._catalog_body(revision[0])]
            if alternate := revision[0].get("experiment"):
                bodies.append(source.template_id._catalog_body(alternate))
            parts = (part for body in bodies for part in _email_parts(body, {"open": False, "click": True}))
            broadcast.click_options = list(dict.fromkeys(
                part[1] for part in parts if isinstance(part, tuple)
            ))

    def _previous_issue(self):
        source = self.previous_broadcast_id
        if not source.captured_at:
            return self.env._("Choose a broadcast whose audience has already been selected.")
        if self.previous_metric != "accepted" and not source.track_engagement:
            return self.env._("Tracking was disabled for the previous broadcast. Choose SMTP accepted.")
        if self.previous_metric in ("click", "no_click"):
            if not self.click_options:
                return self.env._("The previous email has no tracked links.")
            if self.click_destination and self.click_destination not in self.click_options:
                return self.env._("Choose a tracked link from the previous email.")
        return False

    def _previous_audience(self):
        if self._previous_issue():
            return fields.Domain.FALSE
        campaign_id = self.previous_broadcast_id.campaign_id.id
        delivery = fields.Domain([
            ("campaign_id", "=", campaign_id),
            ("journey_id", "!=", False),
            ("step_sequence", "=", 1),
            ("state", "=", "accepted"),
        ])
        if self.previous_metric != "accepted":
            kind = "open" if self.previous_metric == "open" else "click"
            tracked = fields.Domain("campaign_id", "=", campaign_id) & fields.Domain("kind", "=", kind)
            if kind == "click" and self.click_destination:
                tracked &= fields.Domain("destination", "=", self.click_destination)
            hit = tracked & fields.Domain("hits", ">", 0)
            if self.previous_metric == "no_click":
                # Missing tracking evidence cannot establish a non-click.
                delivery &= fields.Domain("tracker_ids", "any", tracked)
                delivery &= fields.Domain("tracker_ids", "not any", hit)
            else:
                delivery &= fields.Domain("tracker_ids", "any", hit)
        return fields.Domain("delivery_ids", "any", delivery)
