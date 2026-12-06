from odoo import http
from odoo.http import request


class Preferences(http.Controller):
    @http.route(
        "/oducustomer/preferences/<string:token>",
        type="http",
        auth="public",
        methods=["GET", "POST"],
        website=False,
        sitemap=False,
    )
    def preferences(self, token, **values):
        profile = (
            request.env["oducustomer.profile"]
            .sudo()
            .search([("preference_token", "=", token)], limit=1)
        )
        if not profile:
            return request.not_found()
        topics = request.env["oducustomer.topic"].sudo().search([])
        saved = request.httprequest.method == "POST"
        if saved:
            selected = topics.filtered(
                lambda topic: values.get(f"topic_{topic.id}") == "on"
            )
            profile.write(
                {
                    "subscribed": values.get("subscribed") == "on",
                    "topic_ids": [(6, 0, selected.ids)],
                }
            )
        response = request.render(
            "oducustomer.preferences", dict(profile=profile, topics=topics, saved=saved)
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response
