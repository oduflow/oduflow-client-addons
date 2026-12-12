"""Published single-recipient messages on the existing API enrollment and delivery queue."""

import json
import re
from datetime import timedelta

from psycopg2.extensions import TransactionRollbackError

from odoo import SUPERUSER_ID, Command, api, fields, models
from odoo.exceptions import AccessError, MissingError, UserError, ValidationError
from odoo.tools import SQL
from odoo.tools.binary import BinaryBytes

from .deploy.oducustomer_service.personalization import is_synthetic_recipient, valid_report_pdf


# Never resolve an action, model, method or filename from a request.
PDF_REPORTS = {
    "contact": ("res.partner", "oducustomer.action_report_contact", "oducustomer.report_contact"),
    "order": ("sale.order", "sale.action_report_saleorder", "sale.report_saleorder"),
    "invoice": ("account.move", "account.account_invoices", "account.report_invoice_with_payments"),
}
PDF_RETRY_MINUTES = (1, 5, 15)


class Transactional(models.Model):
    _name = "oducustomer.transactional"
    _description = "Transactional email"
    _order = "id desc"
    _rec_names_search = ("name", "template_key")

    name = fields.Char(required=True)
    template_key = fields.Char(string="Template key", required=True)
    template_id = fields.Many2one("oducustomer.template", string="Email template", required=True, ondelete="restrict")
    topic_id = fields.Many2one("oducustomer.topic", string="Required subscription topic", ondelete="restrict")
    state = fields.Selection(
        [("draft", "Draft"), ("published", "Published"), ("paused", "Paused")],
        default="draft", required=True, readonly=True, copy=False,
    )
    campaign_id = fields.Many2one("oducustomer.campaign", readonly=True, copy=False, ondelete="restrict")
    request_ids = fields.One2many(related="campaign_id.send_request_ids", string="API requests")
    accepted_count = fields.Integer(related="campaign_id.accepted_count", string="SMTP accepted")
    preview_subject = fields.Char(compute="_preview", string="Subject")
    preview_body = fields.Html(compute="_preview", string="Message")
    request_example = fields.Text(compute="_request_example", string="Example request")
    pdf_report = fields.Selection([
        ("contact", "Contact details"),
        ("order", "Quotation or sales order"),
        ("invoice", "Customer invoice or credit note"),
    ], string="PDF report")
    pdf_record_key = fields.Char(string="Record ID in data", default="report_id")
    pdf_user_id = fields.Many2one("res.users", string="Report publisher", readonly=True, copy=False, ondelete="restrict")
    pdf_company_id = fields.Many2one("res.company", string="Report company", readonly=True, copy=False, ondelete="restrict")

    _unique_key = models.Constraint("UNIQUE(template_key)", "Choose a unique transactional template key.")
    _unique_campaign = models.Constraint("UNIQUE(campaign_id)", "This campaign already has a transactional email.")

    @api.constrains("template_key")
    def _check_template_key(self):
        for message in self:
            if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9._-]{0,99}", message.template_key or ""):
                raise ValidationError(self.env._(
                    "Start the template key with a letter. Use up to 100 ASCII letters, digits, dots, hyphens or underscores."
                ))

    @api.depends("template_key", "pdf_report", "pdf_record_key")
    def _request_example(self):
        for message in self:
            data = {"order": "598"}
            if message.pdf_report:
                data[message.pdf_record_key or "report_id"] = 598
            message.request_example = json.dumps({
                "template": message.template_key or "order.confirmed", "recipient": "customer-42",
                "request_id": "order-598", "data": data,
            }, indent=2)

    @api.constrains("pdf_report", "pdf_record_key")
    def _check_pdf_record_key(self):
        for message in self:
            if message.pdf_report and not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}", message.pdf_record_key or ""):
                raise ValidationError(self.env._(
                    "Use a top-level data key of up to 64 ASCII letters, digits, hyphens or underscores, starting with a letter."
                ))

    def _report_scope(self, user, company):
        """Only report configuration metadata is privileged, as in Odoo's _get_report."""
        self.ensure_one()
        model, action_ref, qweb_name = PDF_REPORTS[self.pdf_report]
        action = self.env.ref(action_ref, raise_if_not_found=False)
        if not action or model not in self.env:
            raise ValidationError(self.env._("Install the application that provides the selected PDF report."))
        action = action.sudo()
        if (
            not user or user.id == SUPERUSER_ID or not user.active or user.share
            or company.id not in user.company_ids.ids
            or self.env.ref("oducustomer.group_marketer") not in user.all_group_ids
            or action._name != "ir.actions.report" or action.model != model
            or action.report_name != qweb_name or not action.report_type.startswith("qweb-pdf")
            or (action.group_ids and not action.group_ids & user.all_group_ids)
        ):
            raise AccessError(self.env._("Publish with an active marketing user who can print this report in the current company."))
        records = self.env[model].with_user(user).sudo(False).with_context(
            {}, allowed_company_ids=[company.id], lang=user.lang, active_test=True,
            report_pdf_no_attachment=True, force_report_rendering=True,
        )
        records.check_access("read")
        return records, action.id

    def _report_document(self, request, partner_id):
        """Match one exact partner, mailbox and document under the publisher's current rules."""
        records, action_id = self._report_scope(self.pdf_user_id, self.pdf_company_id)
        record_id = (request.attributes or {}).get(self.pdf_record_key)
        profile = request.profile_id
        if (
            type(record_id) is not int or not 0 < record_id < 2**31
            or not partner_id or partner_id != profile.partner_id.id
            or self.campaign_id != request.campaign_id
        ):
            raise AccessError(self.env._("The PDF report is unavailable for this recipient."))
        partner = records.env["res.partner"].search([
            ("id", "=", partner_id), ("company_id", "in", [False, self.pdf_company_id.id]),
        ], limit=1)
        if not partner or (partner.email or "").strip() != profile.email.strip():
            raise AccessError(self.env._("The PDF report is unavailable for this recipient."))
        if self.pdf_report == "contact":
            document = partner if record_id == partner_id else False
        else:
            domain = [
                ("id", "=", record_id), ("partner_id", "=", partner_id),
                ("company_id", "=", self.pdf_company_id.id),
            ]
            if self.pdf_report == "invoice":
                domain.extend([("move_type", "in", ["out_invoice", "out_refund"]), ("state", "=", "posted")])
            else:
                domain.append(("state", "in", ["draft", "sent", "sale"]))
            document = records.search(domain, limit=1)
        if not document:
            raise AccessError(self.env._("The PDF report is unavailable for this recipient."))
        document.check_access("read")
        return document.with_context(lang=partner.lang or records.env.lang), action_id

    @api.depends("campaign_id.revision", "template_id.studio_snapshot")
    def _preview(self):
        for message in self:
            template = message.template_id
            snapshot = message.campaign_id.revision[0] if message.campaign_id else template.studio_snapshot
            content = template._select_email(snapshot, self.env["oducustomer.profile"]) if snapshot else {}
            message.preview_subject = content.get("subject")
            message.preview_body = content.get("body")

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([
            dict(vals, campaign_id=False, state="draft", pdf_user_id=False, pdf_company_id=False)
            for vals in vals_list
        ])

    def _lock(self):
        self.check_access("write")
        if self:
            self.env.execute_query(SQL(
                "SELECT id FROM oducustomer_transactional WHERE id IN %s ORDER BY id FOR UPDATE", tuple(self.ids)
            ))
            self.invalidate_recordset()

    def write(self, vals):
        self._lock()
        if {"state", "campaign_id", "pdf_user_id", "pdf_company_id"} & vals.keys() or any(
            message.state != "draft" for message in self
        ):
            raise UserError(self.env._("Only draft transactional emails can be edited."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_drafts(self):
        self._lock()
        if any(message.state != "draft" for message in self):
            raise UserError(self.env._("Pause published transactional emails to stop new requests."))

    def action_publish(self):
        self.ensure_one()
        self._lock()
        if self.state == "draft":
            publisher = {}
            if self.pdf_report:
                self._report_scope(self.env.user, self.env.company)
                publisher = {"pdf_user_id": self.env.uid, "pdf_company_id": self.env.company.id}
            campaign = self.env["oducustomer.campaign"].with_context({})._create_transactional(self)
            campaign.action_schedule()
            super().write({"campaign_id": campaign.id, "state": "published", **publisher})
        elif self.state == "paused":
            super().write({"state": "published"})
        return True

    def action_pause(self):
        self.ensure_one()
        self._lock()
        if self.state == "published":
            super().write({"state": "paused"})
        return True

    def action_deliveries(self):
        self.ensure_one()
        self.check_access("read")
        action = self.env["ir.actions.actions"]._for_xml_id("oducustomer.action_delivery")
        return dict(action, domain=[("campaign_id", "=", self.campaign_id.id)])

    @api.model
    def send(self, template, recipient, request_id, data=None):
        """Resolve a published technical key and enroll exactly one external profile ID."""
        if not self.env.user.has_group("oducustomer.group_api_sender"):
            raise AccessError(self.env._("Email API sender access required."))
        if not isinstance(recipient, str) or not recipient.strip():
            raise ValidationError(self.env._("Supply a valid profile identifier."))
        if not isinstance(template, str) or not template.strip():
            raise ValidationError(self.env._("Choose a published transactional template key."))
        # A pause and a new enrollment must take effect in a definite order. Existing
        # requests remain replayable if the service lost an acknowledgement.
        self.flush_model(["template_key", "state", "campaign_id"])
        rows = self.env.execute_query(SQL(
            "SELECT campaign_id, state FROM oducustomer_transactional "
            "WHERE template_key=%s AND state != 'draft' FOR SHARE", template,
        ))
        if not rows:
            raise ValidationError(self.env._("Choose a published transactional template key."))
        campaign_id, state = rows[0]
        return self.env["oducustomer.send.request"]._submit(
            self.env["oducustomer.campaign"].sudo().browse(campaign_id), request_id, recipient, data,
            replay_only=state == "paused",
        )


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    is_transactional = fields.Boolean(readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        # Also override context defaults. Only the private publisher may assign priority zero.
        return super().create([dict(vals, is_transactional=False) for vals in vals_list])

    def write(self, vals):
        if "is_transactional" in vals:
            raise AccessError(self.env._("Use Transactional emails to publish a single-recipient message."))
        return super().write(vals)

    def _create_transactional(self, message):
        return super().create({
            "name": message.name, "trigger": "api", "is_transactional": True,
            "topic_id": message.topic_id.id, "track_engagement": False,
            "step_ids": [Command.create({"kind": "email", "template_id": message.template_id.id})],
        })

    def _enroll_transactional(self, profile, request):
        self.ensure_one()
        profile.ensure_one()
        if (not profile.subscribed or (self.topic_id and self.topic_id not in profile.topic_ids)
                or not is_synthetic_recipient(profile.email)):
            return 0
        message = self.env["oducustomer.transactional"].search([("campaign_id", "=", self.id)], limit=1)
        if message.pdf_report:
            try:
                message._report_document(request, profile.partner_id.id)
            except (AccessError, MissingError, ValidationError):
                raise ValidationError(self.env._("The PDF report is unavailable for this recipient.")) from None
            request.write({"pdf_message_id": message.id, "pdf_partner_id": profile.partner_id.id})
        request.requested_email = profile.email
        return self._insert_members(SQL("SELECT %s AS id", profile.id), fields.Datetime.now(), request.id)


class SendRequest(models.Model):
    _inherit = "oducustomer.send.request"

    requested_email = fields.Char(string="Requested address", readonly=True, copy=False)
    pdf_message_id = fields.Many2one(
        "oducustomer.transactional", string="PDF email", readonly=True, copy=False, ondelete="restrict"
    )
    pdf_partner_id = fields.Integer(string="PDF contact ID", readonly=True, copy=False)


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    def _email_values(self, step):
        values = super()._email_values(step)
        if self.campaign_id.is_transactional:
            values["recipient_email"] = self.request_id.requested_email
            if self.request_id.pdf_message_id:
                values["pdf_status"] = "pending"
        return values


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    pdf_status = fields.Selection([
        ("pending", "Awaiting PDF"), ("retry", "Retry scheduled"), ("ready", "PDF ready"),
        ("attached", "PDF attached"), ("failed", "PDF failed"), ("skipped", "Skipped"),
    ], string="PDF attachment", readonly=True, copy=False)
    pdf_filename = fields.Char(string="PDF filename", readonly=True, copy=False)
    pdf_size = fields.Integer(string="PDF size (bytes)", readonly=True, copy=False)
    pdf_failures = fields.Integer(string="PDF rendering failures", readonly=True, copy=False)
    # No public attachment, chatter copy, or file URL. Only held while a retry is possible.
    pdf_cache = fields.Binary(
        string="Temporary PDF", attachment=False, groups="oducustomer.group_worker", readonly=True, copy=False
    )

    def _email_personalization(self):
        values = super()._email_personalization()
        if self.pdf_status:
            values["requires_pdf"] = True
        return values

    def _pdf_source(self):
        request = self.journey_id.request_id
        message = request.pdf_message_id
        if not message or request.profile_id != self.profile_id or request.campaign_id != self.campaign_id:
            raise AccessError(self.env._("The PDF report is unavailable for this recipient."))
        return message._report_document(request, request.pdf_partner_id)

    def _pdf_error(self, reason):
        self.write(dict(
            state="failed", pdf_status="failed", detail=reason, finished_at=fields.Datetime.now(),
            claim=False, claimed_at=False, pdf_cache=False,
        ))
        self._advance_after_outcome("failed")
        self._wake()
        return False

    def _pdf_retry(self):
        attempt = self.pdf_failures
        self.pdf_failures = attempt + 1
        if attempt >= len(PDF_RETRY_MINUTES):
            return self._pdf_error(self.env._("PDF rendering failed after four attempts."))
        self.write(dict(
            state="pending", pdf_status="retry", claim=False, claimed_at=False,
            due=fields.Datetime.now() + timedelta(minutes=PDF_RETRY_MINUTES[attempt]),
            detail=self.env._("PDF rendering failed. Another attempt is scheduled."),
        ))
        return False

    @api.model
    def prepare_pdf(self, delivery_id, claim):
        """One short-lived claim can retrieve only its own server-rendered report."""
        self._worker()
        self.flush_model()
        rows = self.env.execute_query(SQL(
            "SELECT id FROM oducustomer_delivery WHERE id=%s AND claim=%s AND state='claimed' "
            "AND claimed_at >= %s FOR UPDATE",
            delivery_id, claim, fields.Datetime.now() - timedelta(minutes=5),
        ))
        if not rows:
            return False
        delivery = self.sudo().browse(delivery_id)
        if not delivery.pdf_status:
            return False
        if delivery.profile_id.email != delivery.recipient_email or not delivery.journey_id._eligible():
            delivery._skip_step(
                self.env._("Recipient address or campaign consent changed."),
                exit_reason="recipient" if delivery.profile_id.email != delivery.recipient_email else "consent",
            )
            return False
        try:
            document, action_id = delivery._pdf_source()
        except (AccessError, MissingError, ValidationError):
            return delivery._pdf_error(self.env._("The PDF report is unavailable for this recipient."))
        if not delivery.pdf_cache:
            try:
                # A broken QWeb extension must not roll back an unrelated send.
                with self.env.cr.savepoint():
                    content, kind = document.env["ir.actions.report"]._render_qweb_pdf(
                        action_id, res_ids=document.ids,
                    )
            except TransactionRollbackError:
                raise
            except (AccessError, MissingError):
                return delivery._pdf_error(self.env._("The PDF report is unavailable for this recipient."))
            except Exception:
                return delivery._pdf_retry()
            if kind != "pdf" or not valid_report_pdf(content):
                return delivery._pdf_error(self.env._("The report is invalid or exceeds 2 MiB."))
            prefix = delivery.journey_id.request_id.pdf_message_id.pdf_report
            delivery.write(dict(
                pdf_status="ready", pdf_cache=BinaryBytes(content), pdf_size=len(content),
                pdf_filename=f"{prefix}-{document.id}.pdf", detail=False,
            ))
        return {"filename": delivery.pdf_filename, "content": delivery.pdf_cache.to_base64()}

    def _authorize_pdf(self, checksum):
        # A legacy worker cannot accidentally send the HTML without its required report.
        if self.pdf_status != "ready" or not checksum or checksum != self.pdf_cache.checksum:
            return False
        try:
            self._pdf_source()
        except (AccessError, MissingError, ValidationError):
            return self._pdf_error(self.env._("The PDF report is unavailable for this recipient."))
        return True

    def _skip_step(self, reason, *, exit_reason=False):
        if self.pdf_status:
            self.write(dict(pdf_status="skipped", pdf_cache=False))
        return super()._skip_step(reason, exit_reason=exit_reason)

    def _advance_after_outcome(self, outcome):
        if self.pdf_status:
            status = {"accepted": "attached", "skipped": "skipped"}.get(outcome, self.pdf_status)
            self.write(dict(pdf_status=status, pdf_cache=False))
        return super()._advance_after_outcome(outcome)
