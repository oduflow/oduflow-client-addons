from odoo import http
from odoo.http import request

from .deploy.oducustomer_service.public_i18n import language_tag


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
        if len(token) != 43:
            return request.not_found()
        origin = request.env.ref("oducustomer.service_config").sudo()._public_origin()
        language = language_tag(values.get("lang"))
        query = "?lang=" + language if language else ""
        # A form opened before cutover must reload with a service-issued CSRF token.
        return request.make_response(
            b"",
            status=303,
            headers=[
                ("Location", f"{origin}/oducustomer/preferences/{token}{query}"),
                ("Cache-Control", "no-store"),
                ("Referrer-Policy", "no-referrer"),
            ],
        )


class Engagement(http.Controller):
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
        # Links in messages sent before the service cutover retain the Odoo host.
        origin = request.env.ref("oducustomer.service_config").sudo().public_url
        if not origin:
            return request.make_response(b"", status=503)
        return request.make_response(
            b"",
            status=307,
            headers=[
                ("Location", f"{origin.rstrip('/')}/oducustomer/track/{kind}/{token}"),
                ("Cache-Control", "no-store"),
                ("Referrer-Policy", "no-referrer"),
            ],
        )
