import hashlib
import json
from datetime import datetime

from markupsafe import Markup

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import AccessError, ValidationError


# Model, lookup relation and ordering field for each supported source.
SOURCES = {
    "event": ("oducustomer.event", "profile_id", "create_date"),
    "collection": ("oducustomer.collection.item", "collection_id", "sequence"),
    "partner": ("res.partner", "id", "create_date"),
    "sale": ("sale.order", "partner_id", "date_order"),
}
SOURCE_LABELS = [
    ("event", "Profile events"),
    ("partner", "Linked Odoo contact"),
    ("sale", "Sales orders"),
]


class QueryField(models.Model):
    _name = "oducustomer.query.field"
    _description = "Workflow query field"
    _order = "id"

    name = fields.Char(required=True, translate=True)
    source = fields.Selection(SOURCE_LABELS, required=True)
    field_name = fields.Char(required=True)
    _unique_field = models.Constraint(
        "UNIQUE(source, field_name)", "The field is already listed."
    )


class Step(models.Model):
    _inherit = "oducustomer.step"

    query_source = fields.Selection(
        SOURCE_LABELS, default="event", required=True, string="Object type"
    )
    query_event = fields.Char(string="Event name filter")
    query_trigger_order = fields.Boolean(string="Use the order that started this journey")
    query_sale_number_key = fields.Char(
        string="Order number from event",
        help="Top-level property of the triggering event, for example order_number. "
             "Leave empty to use the record order.",
    )
    query_sale_state = fields.Selection(
        [
            ("sale", "Confirmed orders"),
            ("draft", "Quotations"),
            ("all", "All statuses"),
        ],
        default="sale",
        required=True,
        string="Order filter",
    )
    query_order = fields.Selection(
        [
            ("newest", "Newest first"),
            ("oldest", "Oldest first"),
            ("sample", "Sample from latest 100 matches"),
        ],
        default="newest",
        required=True,
        string="Record order",
    )
    query_mode = fields.Selection(
        [("first", "One field from the first record"), ("rows", "List of records")],
        default="first",
        required=True,
        string="Save as",
    )
    query_field_ids = fields.Many2many(
        "oducustomer.query.field", string="Fields to return"
    )
    query_limit = fields.Integer(default=10, string="Maximum records")
    query_key = fields.Char(string="Journey attribute")
    query_branch = fields.Boolean(
        string="Branch on query result",
        help="Route by whether the query matched a record. If step conditions skip the query, the journey finishes here.",
    )
    query_include_currency = fields.Boolean(string="Save order currency with the total")
    query_include_lines = fields.Boolean(string="Save order items for email")
    query_available = fields.Boolean(compute="_compute_query_available")
    query_can_include_currency = fields.Boolean(compute="_compute_query_can_include_currency")

    @api.depends("query_source", "query_mode", "query_field_ids.field_name")
    def _compute_query_can_include_currency(self):
        for step in self:
            step.query_can_include_currency = (
                step.query_source == "sale" and step.query_mode == "first"
                and step.query_field_ids.mapped("field_name") == ["amount_total"]
            )

    @api.depends("query_source")
    def _compute_query_available(self):
        for step in self:
            model = SOURCES.get(step.query_source, (None,))[0]
            step.query_available = bool(model and model in self.env)

    @api.onchange("query_source")
    def _onchange_query_source(self):
        self.query_field_ids = self.query_field_ids.filtered(
            lambda f: f.source == self.query_source
        )

    def _query_config(self):
        self.ensure_one()
        key = (self.query_key or "").strip()
        if not key or not self.query_available:
            raise ValidationError(
                self.env._(
                    "Choose an installed object type and a destination journey attribute."
                )
            )
        selected = self.query_field_ids
        if not selected or any(f.source != self.query_source for f in selected):
            raise ValidationError(
                self.env._("Choose fields belonging to the selected object type.")
            )
        if self.query_mode == "first" and len(selected) != 1:
            raise ValidationError(
                self.env._("Choose exactly one field for a single value.")
            )
        if self.query_mode == "rows" and not 1 <= self.query_limit <= 50:
            raise ValidationError(self.env._("Choose a record limit between 1 and 50."))
        if self.env.uid == SUPERUSER_ID:
            raise ValidationError(
                self.env._(
                    "Use a named internal user to publish or preview an object query."
                )
            )
        config = dict(
            source=self.query_source,
            fields=selected.mapped("field_name"),
            key=key,
            mode=self.query_mode,
            order=self.query_order,
            limit=1 if self.query_mode == "first" else self.query_limit,
            event=(self.query_event or "").strip(),
            sale_state=self.query_sale_state,
            user=self.env.uid,
            company=self.env.company.id,
            seed=self.id,
        )
        if self.query_source == "sale" and self.query_trigger_order:
            campaign = self.campaign_id
            if (campaign.trigger != "object" or campaign.object_model != "sale.order"
                    or campaign.object_action == "unlinked"):
                raise ValidationError(self.env._("Choose a sales order trigger with a current contact."))
            config["trigger_order"] = True
            config["relation"] = campaign._object_config()["relation"]
        elif self.query_source == "sale" and (self.query_sale_number_key or "").strip():
            config["sale_number_key"] = self.query_sale_number_key.strip()
        if self.query_can_include_currency:
            if self.query_include_currency or self.query_include_lines:
                config["include_currency"] = True
            if self.query_include_lines:
                config["include_lines"] = True
        self._query_records(config)
        return config

    @api.model
    def _query_records(self, config):
        model = SOURCES[config["source"]][0]
        user = self.env["res.users"].sudo().browse(config["user"]).exists()
        if (
            model not in self.env
            or not user
            or not user.active
            or user.share
            or config["company"] not in user.company_ids.ids
        ):
            raise AccessError(
                self.env._("The object query's model, user or company is unavailable.")
            )
        records = (
            self.env[model]
            .with_user(user)
            .sudo(False)
            .with_context(
                {},
                allowed_company_ids=[config["company"]],
                lang=user.lang,
                active_test=True,
            )
        )
        records.check_access("read")
        if (
            set(config["fields"])
            - records.fields_get(config["fields"], attributes=["type"]).keys()
        ):
            raise AccessError(
                self.env._("One or more selected object fields are unavailable.")
            )
        return records

    @api.model
    def _query_result(self, config, profile, entry_event=None):
        records = self._query_records(config)
        source = config["source"]
        _, relation, date = SOURCES[source]
        scope = profile.id if source == "event" else profile.partner_id.id
        rows = []
        if scope:
            domain = [(config.get("relation", relation), "=", scope)]
            if config.get("trigger_order"):
                domain.append(("id", "=", config.get("trigger_id") or 0))
            if source == "event" and config["event"]:
                domain.append(("name", "=", config["event"]))
            elif source == "sale":
                domain.append(("company_id", "=", config["company"]))
                if config["sale_state"] != "all":
                    states = (
                        ["sale"]
                        if config["sale_state"] == "sale"
                        else ["draft", "sent"]
                    )
                    domain.append(("state", "in", states))
            elif source == "partner":
                domain.append(("company_id", "in", [False, config["company"]]))
            if number_key := config.get("sale_number_key"):
                payload = entry_event.payload if entry_event and entry_event.profile_id == profile else {}
                number = payload.get(number_key) if isinstance(payload, dict) else None
                if isinstance(number, int) and not isinstance(number, bool):
                    number = str(number)
                found = records.browse()
                if isinstance(number, str) and number.strip():
                    found = records.search([*domain, ("name", "=", number.strip())], limit=2)
                    if len(found) > 1:
                        found = records.browse()
            else:
                direction = "asc" if config["order"] == "oldest" else "desc"
                sample = config["order"] == "sample"
                found = records.search(
                    domain,
                    order=f"{date} {direction}, id {direction}",
                    limit=100 if sample else config["limit"],
                )
                if sample:

                    def rank(record):
                        return hashlib.sha256(
                            f"{config['seed']}/{profile.id}/{record.id}".encode()
                        ).digest()

                    found = found.sorted(key=rank)[: config["limit"]]
            for record in found.read(config["fields"], load=None):
                row = {key: record[key] for key in config["fields"]}
                if config.get("include_currency"):
                    row["currency_code"] = found.currency_id.name
                if config.get("include_lines"):
                    row["order_lines"] = self._order_items(found)
                rows.append(
                    {
                        key: fields.Datetime.to_string(value)
                        if isinstance(value, datetime)
                        else value
                        for key, value in row.items()
                    }
                )
        if config["mode"] == "first":
            value = rows[0][config["fields"][0]] if rows else None
        else:
            value = rows
        return rows, value

    @api.model
    def _order_items(self, order):
        # Use the same composition visibility as the customer-facing Sales report.
        items = []
        for line in order._get_order_lines_to_report():
            if line.display_type or line.is_downpayment:
                continue
            hide_prices = line.parent_id.collapse_prices or line.parent_id.parent_id.collapse_prices
            items.append({
                "product": line.name,
                "quantity": line.product_uom_qty,
                "unit_price": None if hide_prices else line.price_unit,
                "line_total": None if hide_prices else line.price_total,
            })
        return items

    @api.model
    def _query_attributes(self, config, rows, value):
        key = config["key"]
        attributes = {key: value}
        if config.get("include_currency"):
            attributes[f"{key}_currency"] = rows[0]["currency_code"] if rows else None
        if config.get("include_lines"):
            attributes[f"{key}_lines"] = rows[0]["order_lines"] if rows else []
        return attributes

    def _publish(self, position):
        spec = super()._publish(position)
        if self.kind in ("query", "collection"):
            spec["query"] = self._query_config()
        return spec

    def action_preview_query(self):
        self.ensure_one()
        self.check_access("read")
        if self.kind not in ("query", "collection"):
            raise ValidationError(self.env._("Choose a Query Objects step."))
        config = self._query_config()
        return dict(
            type="ir.actions.act_window",
            name=self.env._("Preview collection") if self.kind == "collection" else self.env._("Preview object query"),
            res_model="oducustomer.query.preview",
            views=[(False, "form")],
            target="new",
            context={"default_step_id": self.id, "use_trigger_order": bool(config.get("trigger_order")),
                     "use_order_event": bool(config.get("sale_number_key") or config.get("filter_source") == "entry")},
        )


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    def _run_query(self, query, position):
        if query.get("trigger_order"):
            query = dict(query, trigger_id=self.object_record_id)
        try:
            rows, value = self.env["oducustomer.step"]._query_result(
                query, self.profile_id, self.entry_event_id
            )
        except AccessError:
            self.write(
                dict(
                    state="exit",
                    exit_reason="query_access",
                    exit_step=position,
                    parked_step=0,
                )
            )
            return "query_denied"
        updates = self.env["oducustomer.step"]._query_attributes(query, rows, value)
        if query["source"] == "collection":
            profile = self.profile_id._at_workflow_step(self.campaign_id, self.campaign_id.revision[position - 1], position)
            if self._apply_profile_changes(profile, {}, updates) == "invalid_attributes":
                return "invalid_attributes"
        self.attribute_overrides = (self.attribute_overrides or {}) | updates
        return "query_found" if rows else "query_empty"


class Event(models.Model):
    _inherit = "oducustomer.event"
    _rec_names_search = ["name", "external_id"]

    @api.depends("name", "external_id")
    @api.depends_context("query_order_event")
    def _compute_display_name(self):
        super()._compute_display_name()
        if self.env.context.get("query_order_event"):
            for event in self:
                event.display_name = f"{event.name} · {event.external_id}"


class QueryPreview(models.TransientModel):
    _name = "oducustomer.query.preview"
    _description = "Workflow object query preview"

    step_id = fields.Many2one("oducustomer.step", required=True, readonly=True)
    profile_id = fields.Many2one("oducustomer.profile", string="Test contact")
    entry_event_id = fields.Many2one("oducustomer.event", string="Sample purchase event")
    sample_order_id = fields.Integer(string="Sample sales order ID")

    @api.onchange("profile_id")
    def _onchange_profile_id(self):
        if self.entry_event_id.profile_id != self.profile_id:
            self.entry_event_id = False

    table = fields.Html(string="Matching records", compute="_preview")
    result = fields.Text(string="Journey attribute value", compute="_preview")

    @api.depends("profile_id", "step_id", "entry_event_id.payload", "sample_order_id")
    def _preview(self):
        for preview in self:
            preview.table = preview.result = False
            if not preview.profile_id or not preview.step_id:
                continue
            step = preview.step_id
            config = step._query_config()
            if config.get("trigger_order"):
                config["trigger_id"] = preview.sample_order_id
            if config.get("sale_number_key") and not preview.entry_event_id:
                preview.table = self.env._("Select a sample event to look up its order number.")
                continue
            rows, value = step._query_result(config, preview.profile_id, preview.entry_event_id)
            columns = config["fields"] + (["currency_code"] if config.get("include_currency") else [])
            header = Markup("").join(
                Markup("<th>%s</th>") % name for name in columns
            )
            body = Markup("").join(
                Markup("<tr>%s</tr>")
                % Markup("").join(
                    Markup("<td>%s</td>") % ("—" if row[name] is None else row[name]) for name in columns
                )
                for row in rows
            )
            preview.table = (
                (
                    Markup(
                        '<table class="table table-sm"><thead><tr>%s</tr></thead><tbody>%s</tbody></table>'
                    )
                    % (header, body)
                )
                if rows
                else self.env._("No matching records.")
            )
            preview.result = json.dumps(
                step._query_attributes(config, rows, value), ensure_ascii=False, indent=2
            )
