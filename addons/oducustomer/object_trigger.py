"""Transactional object observations, consumed in bounded pages by the email service."""

import json
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import SQL

from .conditions import matches_attribute, matches_groups
from .trace_log import scoped

# Never project an arbitrary model, field, expression, or relation supplied by a client.
# Keep these lists deliberately small. They are also the maximum private queue payload.
COMMON = ("id", "company_id", "name", "create_date")
ORDER = ("partner_id", "state", "amount_total", "currency_id", "date_order", "invoice_status")
SOURCES = {
    "res.partner": ("active", "parent_id", "is_company", "type", "city", "zip", "country_id", "lang"),
    "sale.order": ORDER + ("partner_invoice_id", "partner_shipping_id", "validity_date", "commitment_date"),
    "purchase.order": ORDER + ("date_approve", "date_planned"),
    "crm.lead": ("partner_id", "active", "type", "stage_id", "won_status", "probability",
                 "expected_revenue", "date_deadline", "date_closed"),
    "account.move": ("partner_id", "state", "move_type", "payment_state", "amount_total",
                     "amount_residual", "currency_id", "invoice_date", "invoice_date_due"),
    "stock.picking": ("partner_id", "state", "picking_type_id", "scheduled_date", "date_done"),
    "project.task": ("partner_id", "active", "project_id", "stage_id", "state", "date_deadline", "date_end"),
    "event.registration": ("partner_id", "event_id", "state", "date_closed"),
    "helpdesk.ticket": ("partner_id", "stage_id", "team_id", "close_date"),
}
CHANGE_PAGE = 64
MEMBER_PAGE = 500


def columns(model):
    return [
        key for key in COMMON + SOURCES[model._name]
        if (field := model._fields.get(key)) and field.store and field.column_type
        and not field.translate and not field.company_dependent
    ]


def snapshot(model, keys=None):
    return SQL("jsonb_build_object(%s)", SQL(", ").join(
        SQL("%s, src.%s", key, SQL.identifier(key)) for key in keys or columns(model)
    ))


def text_value(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def payload(before, after):
    return after | {"previous_" + k: v for k, v in before.items()}


class ObjectObserver(models.AbstractModel):
    _inherit = "base"

    def _oc_observe(self, before=None, *, removed=False):
        if not self or self._name not in SOURCES or not self.env.registry.ready:
            return
        model = self._name
        # The EXISTS guard gives unwatched sources a single cheap index probe.
        # Reading the stored columns here avoids computed fields, mail, and ORM recursion.
        if before is None:
            rows = self.env.execute_query(SQL("""
                SELECT src.id,%s FROM %s src WHERE src.id=ANY(%s) AND EXISTS (
                    SELECT FROM oducustomer_campaign WHERE state='running' AND trigger='object'
                      AND (stop_at IS NULL OR stop_at>statement_timestamp() AT TIME ZONE 'UTC')
                      AND object_model=%s AND starts_at<=statement_timestamp() AT TIME ZONE 'UTC'
                )""", snapshot(self), SQL.identifier(self._table), self.ids, model))
            return dict(rows)
        if removed:
            new = SQL("NULL::jsonb")
        else:
            new = snapshot(self)
        self.env.cr.execute(SQL("""
            INSERT INTO oducustomer_object_change(campaign_id,record_id,old_values,new_values)
            SELECT c.id,src.id,old.val,%s FROM %s src
              LEFT JOIN jsonb_each(%s::jsonb) old(key,val) ON old.key::int=src.id
              JOIN oducustomer_campaign c ON c.state='running' AND c.trigger='object'
                   AND (c.stop_at IS NULL OR c.stop_at>statement_timestamp() AT TIME ZONE 'UTC')
                   AND c.object_model=%s AND c.starts_at<=statement_timestamp() AT TIME ZONE 'UTC'
             WHERE src.id=ANY(%s) AND old.val IS DISTINCT FROM %s
             ORDER BY c.id,src.id
        """, new, SQL.identifier(self._table), json.dumps(before), model, self.ids, new))

    def _write_multi(self, vals_list):
        # Observe stored computed fields too, in particular account.move.payment_state.
        watched = self._name in SOURCES and any(
            key in COMMON or key in SOURCES[self._name] for vals in vals_list for key in vals
        )
        before = self._oc_observe() if watched else None
        result = super()._write_multi(vals_list)
        if before:
            self._oc_observe(before)
        return result

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if self._name in SOURCES:
            records._oc_observe({})
        return records

    def unlink(self):
        if self._name in SOURCES and (before := self._oc_observe()):
            self._oc_observe(before, removed=True)
        return super().unlink()


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    trigger = fields.Selection(selection_add=[("object", "Odoo record or relationship")],
                               ondelete={"object": "set default"})
    object_model = fields.Selection(
        lambda self: [(model, self.env[model]._description) for model in SOURCES if model in self.env],
        default="res.partner", string="Odoo model",
    )
    object_action = fields.Selection([
        ("created", "Record created"), ("updated", "Record updated"),
        ("linked", "Relationship added"), ("unlinked", "Relationship removed"),
        ("date", "Record date"),
    ], string="Start when", default="updated")
    object_relation = fields.Selection([
        ("primary", "Contact or customer"), ("parent_id", "Parent company"),
        ("partner_invoice_id", "Invoice address"), ("partner_shipping_id", "Delivery address"),
    ], default="primary", string="Related contact")
    object_frequency = fields.Selection([
        ("once", "Once per contact"), ("record", "Once per contact and record"),
        ("each", "Every matching change or date"),
    ], default="record", string="Record entry frequency")
    object_field = fields.Char(string="Watched field")
    object_before = fields.Char(string="Previous value")
    object_after = fields.Char(string="New value")
    object_exit = fields.Boolean(string="Exit when the record stops matching")
    object_properties = fields.Char(string="Additional shared fields")
    object_catalog = fields.Json(compute="_object_catalog")
    object_keys = fields.Char(compute="_object_catalog", string="Available properties")
    _object_sources = models.Index("(object_model, starts_at) WHERE state='running' AND trigger='object'")
    _object_dates = models.Index(
        "(scan_due NULLS FIRST, id) WHERE state='running' AND trigger='object' AND object_action='date'"
    )

    @api.depends("object_model", "object_action")
    def _object_catalog(self):
        for campaign in self:
            catalog = {}
            keys = []
            if campaign.object_model in SOURCES and campaign.object_model in self.env:
                model = self.env[campaign.object_model]
                info = model.fields_get(columns(model), attributes=["type", "string", "selection"])
                keys = list(info)
                for key, desc in info.items():
                    if campaign.object_action == "date":
                        if desc["type"] not in ("date", "datetime"):
                            continue
                    elif key in ("id", "create_date", "company_id"):
                        continue
                    choices = desc.get("selection", [])
                    if desc["type"] == "boolean":
                        choices = [("true", self.env._("Yes")), ("false", self.env._("No"))]
                    catalog[key] = dict(label=desc["string"], choices=choices)
            campaign.object_catalog = catalog
            campaign.object_keys = ", ".join(sorted(keys))

    @api.onchange("object_model", "object_action")
    def _reset_object(self):
        self.object_relation = "primary"
        self.object_properties = False
        self.object_field = self.object_before = self.object_after = False

    @api.onchange("object_field")
    def _reset_transition(self):
        self.object_before = self.object_after = False

    def _object_config(self):
        self.ensure_one()
        model = self.object_model
        action = self.object_action
        if model not in SOURCES or model not in self.env or not action or not self.object_frequency:
            raise ValidationError(self.env._("Choose an installed Odoo model, trigger and entry frequency."))
        if self.env.uid == SUPERUSER_ID:
            raise ValidationError(self.env._("Publish or preview with a named internal user."))
        relation = self.object_relation
        if relation == "primary":
            relation = "id" if model == "res.partner" else "partner_id"
        keys = columns(self.env[model])
        if relation not in keys or "company_id" not in keys:
            raise ValidationError(self.env._("Choose a contact relationship available on this model."))
        if (action == "date" or (action == "updated" and (
                self.object_field or self.object_before or self.object_after
        ))) and self.object_field not in self.object_catalog:
            raise ValidationError(self.env._("Choose a field available for this trigger."))
        if action == "updated" and self.object_field:
            choices = dict(self.object_catalog[self.object_field]["choices"])
            if choices and any(v and v not in choices for v in (self.object_before, self.object_after)):
                raise ValidationError(self.env._("Choose valid previous and new values."))
        if action == "date" and (not self.date_zone or not self.date_relation or (
            self.date_relation != "on" and not 1 <= self.date_days <= 36500
        )):
            raise ValidationError(self.env._("Check the record date, time zone and calendar offset."))
        rules = [r._freeze({}) for r in self.entry_rule_ids.sorted(lambda r: (r.group_no, r.id))]
        if any(r["key"] not in keys and not (
            action in ("updated", "linked", "unlinked") and r["key"].startswith("previous_")
            and r["key"][9:] in keys
        ) for r in rules):
            raise ValidationError(self.env._("Choose an available record property for each entry rule."))
        shared = {"id", "name"} & set(keys)
        if self.object_field and action in ("updated", "date"):
            shared.add(self.object_field)
        if action in ("linked", "unlinked"):
            shared.add("parent_id" if relation == "id" else relation)
        shared.update(x.strip() for x in (self.object_properties or "").split(",") if x.strip())
        if not shared.issubset(keys):
            raise ValidationError(self.env._("Only share fields listed in Available properties."))
        if self.object_exit and any(
            r["key"].startswith("previous_") and r["key"][9:] not in shared for r in rules
        ):
            raise ValidationError(self.env._("Share the previous fields used by the exit check."))
        spec = dict(user=self.env.uid, company=self.env.company.id, relation=relation, fields=keys,
                    shared=sorted(shared), match=self.entry_match, rules=rules)
        self._object_records(spec)
        return spec

    def _schedule(self, *, defer_audience=False):
        if self.trigger == "object" and self.state == "draft" and self.object_model in self.env:
            # Establish the boundary even when a caller edits the source and
            # schedules in the same transaction.
            source = self.env[self.object_model]
            source.flush_model(columns(source))
        result = super()._schedule(defer_audience=defer_audience)
        if self.trigger == "object":
            self.flush_recordset(["state", "trigger", "object_model", "starts_at"])
        return result

    def _freeze_entry_filter(self):
        return self._object_config() if self.trigger == "object" else super()._freeze_entry_filter()

    def _object_records(self, spec):
        user = self.env["res.users"].sudo().browse(spec["user"]).exists()
        model = self.object_model
        if (model not in SOURCES or model not in self.env or not user or not user.active or user.share
                or spec["company"] not in user.company_ids.ids or not user.has_group("oducustomer.group_marketer")):
            raise AccessError(self.env._("The object query's model, user or company is unavailable."))
        records = self.env[model].with_user(user).sudo(False).with_context(
            {}, allowed_company_ids=[spec["company"]], lang=user.lang, active_test=False
        )
        records.check_access("read")
        if (set(spec["fields"]) - set(columns(records))
                or set(spec["fields"]) - records.fields_get(spec["fields"], attributes=["type"]).keys()):
            raise AccessError(self.env._("One or more selected object fields are unavailable."))
        return records

    def _object_domain(self, spec):
        domain = fields.Domain("company_id", "in", [False, spec["company"]])
        if self.object_model == "account.move":
            domain &= fields.Domain("move_type", "=", "out_invoice")
        return domain

    def _object_rows(self, spec, domain, limit=None):
        records = self._object_records(spec)
        query = records._search(self._object_domain(spec) & domain, order="id", limit=limit)
        return dict(self.env.execute_query(SQL("""
            SELECT src.id,%s FROM %s src WHERE src.id IN (%s) ORDER BY src.id
        """, snapshot(records, spec["fields"]), SQL.identifier(records._table), query.select())))

    def _object_date(self, now):
        zone = ZoneInfo(self.date_zone)
        today = now.replace(tzinfo=UTC).astimezone(zone).date()
        days = {"on": 0, "before": self.date_days, "after": -self.date_days}[self.date_relation]
        target = today + timedelta(days=days)
        key = self.object_field
        field = self.env[self.object_model]._fields[key]
        if field.type == "date":
            domain = fields.Domain(key, "=", target)
        else:
            def midnight(day):
                return datetime.combine(day, time.min, tzinfo=zone).astimezone(UTC).replace(tzinfo=None)
            domain = fields.Domain(key, ">=", midnight(target)) & fields.Domain(
                key, "<", midnight(target + timedelta(days=1))
            )
        return today, target, domain

    def _object_filter(self, spec, before, after):
        data = payload(before, after)
        return not spec["rules"] or matches_groups(spec, lambda rule: (
            matches_attribute(data, rule) != rule["negate"]
        ))

    def _object_matches(self, spec, before, after, date):
        if not after:
            return False
        action = self.object_action
        # A relationship change must never let a rule for one recipient
        # inspect the other recipient's side of the change.
        relation = spec["relation"]
        transferred = before and before.get(relation) != after.get(relation)
        if transferred and action not in ("linked", "unlinked"):
            return False
        if not self._object_filter(
            spec, {} if transferred and action == "linked" else before,
            before if transferred and action == "unlinked" else after,
        ):
            return False
        if action == "date":
            return bool(date)
        if action == "created":
            return not before
        if action == "updated":
            key = self.object_field
            if not key:
                return bool(before) and before != after
            old, new = before.get(key), after.get(key)
            return (bool(before) and old != new
                    and (not self.object_before or text_value(old) == self.object_before)
                    and (not self.object_after or text_value(new) == self.object_after))
        key = "parent_id" if spec["relation"] == "id" else spec["relation"]
        old, new = before.get(key), after.get(key)
        return old != new and bool(new if action == "linked" else old)

    def _object_profiles(self, partners, after=0, limit=MEMBER_PAGE + 1):
        domain = self.segment_id._membership_domain() & self._segment_consent_domain()
        domain &= fields.Domain("partner_id", "in", list(partners)) & fields.Domain("id", ">", after)
        return self.env["oducustomer.profile"].search(domain, order="id", limit=limit)

    def _object_attributes(self, spec, before, after):
        # The marketing workspace is shared across marketers. Never copy a
        # source field to the journey merely because the publisher can read it.
        shared = spec.get("shared", ["id", "name", self.object_field])
        previous = {k: before[k] for k in shared if k in before}
        current = {k: after[k] for k in shared if k in after}
        data = {"object_" + k: v for k, v in payload(previous, current).items()}
        data.update(object_model=self.object_model, object_action=self.object_action)
        if "amount_total" in current and after.get("currency_id"):
            data["object_amount_total_currency"] = self.env["res.currency"].browse(after["currency_id"]).name
        return data

    def workflow_graph(self):
        result = super().workflow_graph()
        if self.trigger == "object":
            label = dict(self._fields["object_action"]._description_selection(self.env)).get(self.object_action)
            result["object_trigger"] = " · ".join(filter(None, (
                self.object_model, label, self.object_field, self.object_before, self.object_after,
            )))
        return result

    def action_preview_object(self):
        self.ensure_one()
        self.check_access("read")
        if self.trigger != "object":
            raise ValidationError(self.env._("Choose an Odoo record trigger."))
        spec = self._object_config()
        # Preview current values under the previewer's own rights. Do not invent a
        # previous value or enroll a profile to illustrate a historical transition.
        domain = fields.Domain.TRUE
        if self.object_action == "date":
            domain = self._object_date(fields.Datetime.now())[2]
        rows = self._object_rows(spec, domain, limit=100)
        partners = {row[spec["relation"]] for row in rows.values()} - {None}
        profiles = self._object_profiles(partners, limit=500)
        names = {p.partner_id.id: p.name for p in profiles}
        lines = []
        for record_id, row in rows.items():
            partner = row.get(spec["relation"])
            if partner not in names:
                continue
            if (self.object_action == "updated" and self.object_after and
                    text_value(row.get(self.object_field)) != self.object_after):
                continue
            if not any(r["key"].startswith("previous_") for r in spec["rules"]) and not self._object_filter(spec, {}, row):
                continue
            values = self._object_attributes(spec, {}, row)
            lines.append(f'{names[partner]} · #{record_id}\n{json.dumps(values, ensure_ascii=False, indent=2)}')
            if len(lines) == 5:
                break
        return dict(
            type="ir.actions.act_window", res_model="oducustomer.object.preview",
            name=self.env._("Preview record trigger"), views=[(False, "form")], target="new",
            context={"default_result": "\n\n".join(lines) or self.env._("No matching records.")},
        )

    def _object_date_page(self, now):
        spec = self.published_entry_filter
        today = now.date()
        rows = {}
        try:
            self._object_records(spec)
            today, target, domain = self._object_date(now)
            after = self.scan_after if self.scan_day == today else 0
            rows = self._object_rows(spec, domain & fields.Domain("id", ">", after), CHANGE_PAGE)
        except AccessError:
            scoped("object.access_denied", campaign=self)
        if rows:
            self.env["oducustomer.object.change"].create([
                dict(campaign_id=self.id, record_id=record_id, new_values=row, target_date=target)
                for record_id, row in rows.items()
            ])
        more = len(rows) == CHANGE_PAGE
        self.env.cr.execute("""
            UPDATE oducustomer_campaign SET scan_after=%s,scan_day=%s,scan_due=%s WHERE id=%s
        """, [max(rows) if more else 0, today, now if more else now + timedelta(minutes=15), self.id])
        self.invalidate_recordset(["scan_after", "scan_day", "scan_due"], flush=False)


class ObjectPreview(models.TransientModel):
    _name = "oducustomer.object.preview"
    _description = "Record trigger preview"

    result = fields.Text(readonly=True)


class Profile(models.Model):
    _inherit = "oducustomer.profile"
    _object_profiles = models.Index("(partner_id, id) WHERE partner_id IS NOT NULL")


class ObjectChange(models.Model):
    _name = "oducustomer.object.change"
    _description = "Pending record trigger"
    _log_access = False

    campaign_id = fields.Many2one("oducustomer.campaign", required=True, ondelete="cascade")
    record_id = fields.Integer(required=True)
    old_values = fields.Json()
    new_values = fields.Json()
    target_date = fields.Date()
    after_profile = fields.Integer()
    after_journey = fields.Integer()
    _pending = models.Index("(campaign_id, id)")

    @api.model
    def _consume_page(self):
        # Serialize only consumers of this campaign. Another worker can take
        # another campaign and a large partner can resume from after_profile.
        row = self.env.execute_query(SQL("""
            SELECT c.id FROM oducustomer_campaign c
              JOIN LATERAL (SELECT id FROM oducustomer_object_change
                            WHERE campaign_id=c.id ORDER BY id LIMIT 1) q ON TRUE
             WHERE c.state='running' AND c.trigger='object'
               AND (c.stop_at IS NULL OR c.stop_at>statement_timestamp() AT TIME ZONE 'UTC')
             ORDER BY q.id LIMIT 1 FOR NO KEY UPDATE OF c SKIP LOCKED
        """))
        if not row:
            return False
        campaign = self.env["oducustomer.campaign"].browse(row[0][0])
        changes = self.search([("campaign_id", "=", campaign.id)], order="id", limit=CHANGE_PAGE)
        if not changes:
            return False
        cursor = changes[0].after_journey
        if cursor:
            changes = changes.filtered(lambda change: change.after_journey == cursor)
        if changes[0].after_profile:
            changes = changes[:1]
        spec = campaign.published_entry_filter
        record_ids = list(set(changes.mapped("record_id")))
        try:
            visible = campaign._object_rows(spec, fields.Domain("id", "in", record_ids))
        except AccessError:
            visible = {}
            scoped("object.access_denied", campaign=campaign)
        journeys = self.env["oducustomer.journey"]
        active = journeys.search([
            ("campaign_id", "=", campaign.id), ("object_record_id", "in", record_ids),
            ("state", "not in", ["exit", "done"]), ("id", ">", cursor),
        ], order="id", limit=MEMBER_PAGE + 1)
        stopped = active[:MEMBER_PAGE].filtered(lambda j: not j._object_valid(visible.get(j.object_record_id)))
        if stopped:
            stopped._exit_object()
        if len(active) > MEMBER_PAGE:
            changes.write({"after_journey": active[MEMBER_PAGE - 1].id})
            return True
        candidates = []
        partners = set()
        for change in changes:
            previous = {k: v for k, v in (change.old_values or {}).items() if k in spec["fields"]}
            current = {k: v for k, v in (change.new_values or {}).items() if k in spec["fields"]}
            live = visible.get(change.record_id)
            if not live or current.get("company_id") not in (None, spec["company"]):
                continue
            if previous.get("company_id") not in (None, spec["company"]):
                continue
            if campaign.object_model == "account.move" and current.get("move_type") != "out_invoice":
                continue
            if not campaign._object_matches(spec, previous, current, change.target_date):
                continue
            removed = campaign.object_action == "unlinked"
            recipient = (previous if removed else current).get(spec["relation"])
            if not recipient or (not removed and live.get(spec["relation"]) != recipient):
                continue
            if change.target_date and current[campaign.object_field] != live[campaign.object_field]:
                continue
            if removed:
                # A former recipient must never get the new recipient's data.
                current = previous
            elif previous.get(spec["relation"]) != recipient:
                previous = {}
            data = campaign._object_attributes(spec, previous, current)
            key = None
            if campaign.object_frequency == "each":
                key = f"{change.record_id}/{change.target_date}" if change.target_date else str(change.id)
            elif campaign.object_frequency == "record":
                key = str(change.record_id)
            candidates.append((change.id, change.record_id, recipient, key, data))
            partners.add(recipient)
        if candidates:
            profiles = campaign._object_profiles(partners, changes[0].after_profile)
            # Bound even the Cartesian case of many changes for one company
            # and hundreds of profiles sharing that same partner.
            if len(profiles) * len(candidates) > MEMBER_PAGE:
                changes = changes.filtered(lambda change: change.id <= candidates[0][0])
                candidates = candidates[:1]
                profiles = campaign._object_profiles([candidates[0][2]], changes[-1].after_profile)
            if profiles:
                journeys._insert_objects(campaign, profiles[:MEMBER_PAGE], candidates)
            if len(profiles) > MEMBER_PAGE:
                changes[-1].after_profile = profiles[MEMBER_PAGE - 1].id
                changes = changes[:-1]
        if changes:
            self.env.cr.execute("DELETE FROM oducustomer_object_change WHERE id=ANY(%s)", [changes.ids])
            changes.invalidate_recordset(flush=False)
        return True


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    object_record_id = fields.Integer(string="Source record ID", readonly=True, copy=False)
    object_contact_id = fields.Integer(readonly=True, copy=False)
    object_entry_key = fields.Char(readonly=True, copy=False)
    object_entry = fields.Json(string="Record at entry", readonly=True, copy=False)
    _active_objects = models.Index(
        "(campaign_id, object_record_id) WHERE object_record_id IS NOT NULL AND state NOT IN ('done','exit')"
    )
    exit_reason = fields.Selection(selection_add=[("object", "Record or relationship changed")],
                                   ondelete={"object": "set null"})

    @api.depends("object_entry")
    def _compute_attributes(self):
        super()._compute_attributes()
        for journey in self:
            if journey.object_entry:
                journey.attributes = journey.object_entry | (journey.attributes or {})

    @api.model
    def _insert_objects(self, campaign, profiles, candidates):
        rows = self.env.execute_query(SQL("""
            INSERT INTO oducustomer_journey
              (campaign_id,profile_id,position,due,state,dispatch_rank,create_date,
               object_record_id,object_contact_id,object_entry_key,object_entry)
            SELECT %s,p.id,0,%s,'waiting',%s,statement_timestamp() AT TIME ZONE 'UTC',
                   v.record_id,v.partner_id,v.key,v.data
              FROM (VALUES %s) AS v(change_id,record_id,partner_id,key,data)
              JOIN oducustomer_profile p ON p.partner_id=v.partner_id AND p.id=ANY(%s)
             ORDER BY v.change_id,p.id ON CONFLICT DO NOTHING RETURNING id
        """, campaign.id, fields.Datetime.now(), campaign._dispatch_rank(),
            SQL(", ").join(SQL("(%s,%s,%s,%s,%s::jsonb)", n, record, partner, key, json.dumps(data))
                           for n, record, partner, key, data in candidates), profiles.ids))
        if rows:
            campaign.invalidate_recordset(["journey_ids", "participant_count"], flush=False)
            for journey in self.browse([r[0] for r in rows]):
                scoped("journey.enrolled", journey=journey, trigger="object", record_id=journey.object_record_id)

    def _object_valid(self, row):
        if not row or self.profile_id.partner_id.id != self.object_contact_id:
            return False
        campaign = self.campaign_id
        spec = campaign.published_entry_filter
        relation = spec["relation"]
        if campaign.object_action != "unlinked" and row[relation] != self.object_contact_id:
            return False
        if not campaign.object_exit:
            return True
        key = campaign.object_field
        if key and campaign.object_action in ("date", "updated") and row[key] != self.object_entry.get("object_" + key):
            return False
        if campaign.object_action in ("linked", "unlinked"):
            field = "parent_id" if relation == "id" else relation
            same = row[field] == self.object_entry.get("object_" + field)
            if same == (campaign.object_action == "unlinked"):
                return False
        before = {k[16:]: v for k, v in self.object_entry.items() if k.startswith("object_previous_")}
        if campaign.object_action == "unlinked" and row.get(relation) != self.object_contact_id:
            # Only the previous relationship was published. A rule cannot
            # depend on current data from the new recipient.
            return True
        return campaign._object_filter(spec, before, row)

    def _exit_object(self, step_number=None):
        self._skip_open_deliveries(self.env._("Record or relationship changed."))
        self.write(dict(state="exit", exit_reason="object", wait_deadline=False,
                        **({"exit_step": step_number} if step_number is not None else {})))
        for journey in self:
            scoped("journey.exit", journey=journey, reason="object", record_id=journey.object_record_id)

    def _stop_for_segment_exit(self, *, lock=False, step_number=None):
        if not self or not self.object_record_id:
            return super()._stop_for_segment_exit(lock=lock, step_number=step_number)
        if self.state in ("exit", "done"):
            return True
        campaign = self.campaign_id
        spec = campaign.published_entry_filter
        try:
            if lock:
                records = campaign._object_records(spec)
                self.env.cr.execute(SQL("SELECT id FROM %s WHERE id=%s FOR SHARE",
                                        SQL.identifier(records._table), self.object_record_id))
                self.env.cr.execute("SELECT id FROM oducustomer_profile WHERE id=%s FOR SHARE", [self.profile_id.id])
            row = campaign._object_rows(spec, fields.Domain("id", "=", self.object_record_id)).get(self.object_record_id)
        except AccessError:
            row = None
        if not self._object_valid(row):
            self._exit_object(step_number)
            return True
        return False


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    def _admission_tick(self):
        worked = super()._admission_tick()
        now = fields.Datetime.now()
        due = self.env.execute_query(SQL("""
            SELECT id FROM oducustomer_campaign WHERE state='running' AND trigger='object'
               AND (stop_at IS NULL OR stop_at>%s) AND object_action='date' AND starts_at<=%s AND (scan_due IS NULL OR scan_due<=%s)
             ORDER BY scan_due NULLS FIRST,id LIMIT 1 FOR NO KEY UPDATE SKIP LOCKED
        """, now, now, now))
        if due:
            self.env["oducustomer.campaign"].sudo().browse(due[0][0])._object_date_page(now)
        return bool(self.env["oducustomer.object.change"].sudo()._consume_page() or due or worked)
