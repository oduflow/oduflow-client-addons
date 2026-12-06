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


class Engagement(http.Controller):
    # A transparent 1 x 1 GIF. GET counts a request, HEAD only inspects headers.
    _pixel = bytes.fromhex(
        "47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b"
    )

    @http.route(
        "/oducustomer/track/<string:kind>/<string:token>",
        type="http",
        auth="public",
        methods=["GET", "HEAD"],
        save_session=False,
        sitemap=False,
    )
    def track(self, kind, token, **params):
        if kind not in ("open", "click") or len(token) != 43:
            return request.not_found()
        tracker = (
            request.env["oducustomer.tracker"]
            .sudo()
            .search([("kind", "=", kind), ("token", "=", token)], limit=1)
        )
        if not tracker:
            return request.not_found()
        if request.httprequest.method == "GET":
            tracker._record_hit()
        headers = [
            ("Cache-Control", "no-store, max-age=0"),
            ("Referrer-Policy", "no-referrer"),
        ]
        if kind == "open":
            return request.make_response(
                self._pixel, headers=headers + [("Content-Type", "image/gif")]
            )
        return request.make_response(
            b"", status=302, headers=headers + [("Location", tracker.destination)]
        )
