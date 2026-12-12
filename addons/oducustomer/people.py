"""Contact workspace. Activity is read from existing business records."""

import json
from typing import NamedTuple

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import SQL


class _AttributeStep(NamedTuple):
    campaign_id: int
    campaign: str
    number: int
    label: str


def _value_changes(before, after, source):
    changes = []
    for key in sorted(before.keys() | after.keys()):
        change = {"key": key, "source": source}
        # JSON literals preserve types and large integers all the way to the browser.
        for side, values in (("old", before), ("new", after)):
            if key in values:
                change[side] = json.dumps(
                    values[key], ensure_ascii=False, sort_keys=True
                )
        if change.get("old") != change.get("new"):
            changes.append(change)
    return changes


class Profile(models.Model):
    _inherit = "oducustomer.profile"

    def _at_workflow_step(self, campaign, step, number):
        origin = _AttributeStep(campaign.id, campaign.name, number, step["label"])
        return self.with_context(oducustomer_attribute_step=origin)

    def _record_attribute_changes(self, previous, watched):
        rows = []
        # Only the workflow runner can supply this Python type. RPC context is client input.
        origin = self.env.context.get("oducustomer_attribute_step")
        workflow = isinstance(origin, _AttributeStep)
        identity_fields = watched - {"attributes"}
        for profile in self:
            old = previous.get(profile.id, {})
            delta = _value_changes(
                {k: old[k] for k in identity_fields},
                {k: profile[k] for k in identity_fields},
                "field",
            )
            if "attributes" in watched:
                before = old.get("attributes") or {}
                after = profile.attributes or {}
                if isinstance(before, dict) and isinstance(after, dict):
                    delta.extend(_value_changes(before, after, "attribute"))
                else:
                    # Older imports can store a scalar or list instead of a key/value object.
                    delta.extend(
                        _value_changes(
                            {"attributes": before}, {"attributes": after}, "field"
                        )
                    )
            if delta:
                keys = sorted({item["key"] or '""' for item in delta})
                rows.append(
                    dict(
                        profile_id=profile.id,
                        name=", ".join(keys),
                        value_changes=delta,
                        workflow_campaign_id=origin.campaign_id if workflow else False,
                        workflow_source=dict(
                            campaign=origin.campaign,
                            number=origin.number,
                            label=origin.label,
                        )
                        if workflow
                        else False,
                    )
                )
        if rows:
            self.env["oducustomer.attribute.change"].sudo().create(rows)

    @api.model_create_multi
    def create(self, vals_list):
        profiles = super().create(vals_list)
        profiles._record_attribute_changes({}, {"attributes"})
        return profiles

    def write(self, values):
        watched = {"name", "email", "external_id", "attributes"} & values.keys()
        if not watched:
            return super().write(values)
        previous = {p.id: {k: p[k] for k in watched} for p in self}
        result = super().write(values)
        self._record_attribute_changes(previous, watched)
        return result

    def action_edit_attribute(self):
        self.ensure_one()
        self.check_access("write")
        return dict(
            type="ir.actions.act_window",
            name=self.env._("Edit attribute"),
            res_model="oducustomer.attribute.edit",
            views=[(False, "form")],
            target="new",
            context={"default_profile_id": self.id},
        )

    def matching_segments(self, offset=0, limit=21):
        self.ensure_one()
        self.check_access("read")
        if (
            type(offset) is not int
            or offset < 0
            or type(limit) is not int
            or not 1 <= limit <= 51
        ):
            raise ValidationError(self.env._("Choose a valid segment page."))
        if not self.subscribed:
            return []
        segments = self.env["oducustomer.segment"]
        after = 0
        result = []
        while len(result) < limit:
            page = segments.search(
                [("kind", "=", "domain"), ("id", ">", after)], order="id", limit=50
            )
            if not page:
                break
            after = page[-1].id
            # Combine at most 50 indexed single-profile lookups in one statement.
            clauses = []
            for segment in page:
                query = self._search(
                    segment._audience_domain() & fields.Domain("id", "=", self.id)
                )
                clauses.append(
                    SQL("SELECT %s AS id WHERE EXISTS (%s)", segment.id, query.select())
                )
            matches = [
                i
                for (i,) in self.env.execute_query(
                    SQL(
                        "SELECT id FROM (%s) matches ORDER BY id",
                        SQL(" UNION ALL ").join(clauses),
                    )
                )
            ]
            result.extend(matches[offset : offset + limit - len(result)])
            offset = max(0, offset - len(matches))
            if len(page) < 50:
                break
        return segments.browse(result).read(["name"])


class Change(models.Model):
    _name = "oducustomer.attribute.change"
    _description = "Profile attribute change"
    _order = "id desc"

    profile_id = fields.Many2one(
        "oducustomer.profile", index=True, required=True, ondelete="cascade"
    )
    name = fields.Char(required=True)
    value_changes = fields.Json(readonly=True)
    workflow_campaign_id = fields.Many2one(
        "oducustomer.campaign", readonly=True, ondelete="set null"
    )
    workflow_source = fields.Json(readonly=True)


class EditAttribute(models.TransientModel):
    _name = "oducustomer.attribute.edit"
    _description = "Edit a profile attribute"

    profile_id = fields.Many2one("oducustomer.profile", required=True, readonly=True)
    key = fields.Char(required=True, string="Attribute name")
    operation = fields.Selection(
        [("text", "Set text"), ("json", "Set JSON value"), ("remove", "Remove")],
        required=True,
        default="text",
    )
    value = fields.Text()

    def action_apply(self):
        self.ensure_one()
        self.profile_id.check_access("write")
        key = (self.key or "").strip()
        if not key:
            raise ValidationError(self.env._("Enter an attribute name."))
        attributes = self.profile_id.attributes or {}
        if not isinstance(attributes, dict):
            raise ValidationError(
                self.env._("The stored attributes must be a JSON object.")
            )
        updated = dict(attributes)
        if self.operation == "remove":
            updated.pop(key, None)
        elif self.operation == "text":
            updated[key] = self.value or ""
        else:
            raw = self.value or ""
            self.env.cr.execute("SELECT pg_input_is_valid(%s,'jsonb')", [raw])
            if not self.env.cr.fetchone()[0]:
                raise ValidationError(self.env._("Enter a valid JSON value."))
            updated[key] = json.loads(raw)
        self.profile_id.write({"attributes": updated})
        return {"type": "ir.actions.act_window_close"}


class Activity(models.Model):
    _name = "oducustomer.profile.activity"
    _description = "Profile activity"
    _auto = False
    _log_access = False
    _depends = {
        "oducustomer.event": ["name", "profile_id", "create_date", "source_journey_id"],
        "oducustomer.consent": ["profile_id", "create_date", "subscribed", "topics", "language"],
        "oducustomer.attribute.change": ["profile_id", "create_date", "name"],
        "oducustomer.delivery": [
            "profile_id",
            "create_date",
            "subject",
            "journey_id",
            "finished_at",
            "state",
        ],
        "oducustomer.tracker": ["delivery_id", "last_at", "kind", "hits"],
        "oducustomer.journey": ["campaign_id", "profile_id", "create_date"],
        "oducustomer.campaign": ["name"],
        "oducustomer.segment.entry": [
            "campaign_id", "profile_id", "entered_at", "skipped_interval_days", "next_entry_at",
        ],
        "oducustomer.visit": ["journey_id", "label", "create_date"],
    }
    _order = "occurred_at desc, id desc"

    profile_id = fields.Many2one("oducustomer.profile", readonly=True)
    occurred_at = fields.Datetime(readonly=True)
    kind = fields.Selection(
        [
            ("event", "Event"),
            ("consent", "Consent"),
            ("attribute", "Attributes"),
            ("message", "Email created"),
            ("accepted", "SMTP accepted"),
            ("failed", "Email failed"),
            ("unknown", "Delivery unconfirmed"),
            ("skipped", "Email skipped"),
            ("open", "Email opened"),
            ("click", "Link clicked"),
            ("journey", "Journey entered"),
            ("step", "Workflow step"),
            ("reentry_skipped", "Repeat entry skipped"),
        ],
        readonly=True,
    )
    name = fields.Char(readonly=True)
    event_id = fields.Many2one("oducustomer.event", readonly=True)
    delivery_id = fields.Many2one("oducustomer.delivery", readonly=True)
    journey_id = fields.Many2one("oducustomer.journey", readonly=True)

    campaign_id = fields.Many2one("oducustomer.campaign", readonly=True)
    skipped_interval_days = fields.Integer(readonly=True)
    next_entry_at = fields.Datetime(readonly=True)

    @property
    def _table_sql(self):
        return SQL(
            """(
            SELECT history.*, NULL::int AS campaign_id, NULL::int AS skipped_interval_days,
                   NULL::timestamp AS next_entry_at FROM (
            SELECT id::bigint*8 AS id, profile_id, create_date AS occurred_at, 'event' AS kind,
                   name, id AS event_id, NULL::int AS delivery_id, source_journey_id AS journey_id FROM oducustomer_event
            UNION ALL SELECT id::bigint*8+1,profile_id,create_date,'consent',
                CASE WHEN subscribed THEN 'Subscribed' ELSE 'Unsubscribed' END
                    || coalesce(' · ' || nullif(topics,''),'') || coalesce(' · ' || nullif(language,''),''),
                NULL,NULL,NULL FROM oducustomer_consent
            UNION ALL SELECT id::bigint*8+2,profile_id,create_date,'attribute',name,NULL,NULL,NULL FROM oducustomer_attribute_change
            UNION ALL SELECT id::bigint*8+3,profile_id,create_date,'message',subject,NULL,id,journey_id FROM oducustomer_delivery
            UNION ALL SELECT t.id::bigint*8+4,d.profile_id,t.last_at,t.kind,d.subject,NULL,d.id,d.journey_id
                FROM oducustomer_tracker t JOIN oducustomer_delivery d ON d.id=t.delivery_id WHERE t.hits>0
            UNION ALL SELECT j.id::bigint*8+5,j.profile_id,j.create_date,'journey',c.name,NULL,NULL,j.id
                FROM oducustomer_journey j JOIN oducustomer_campaign c ON c.id=j.campaign_id WHERE j.create_date IS NOT NULL
            UNION ALL SELECT v.id::bigint*8+6,j.profile_id,v.create_date,'step',v.label,NULL,NULL,j.id
                FROM oducustomer_visit v JOIN oducustomer_journey j ON j.id=v.journey_id
            UNION ALL SELECT id::bigint*8+7,profile_id,finished_at,state,subject,NULL,id,journey_id
                FROM oducustomer_delivery WHERE finished_at IS NOT NULL AND state IN ('accepted','failed','skipped','unknown')
            ) history
            -- Existing activity IDs pack a positive int4 source ID and a 3-bit kind.
            UNION ALL SELECT (1::bigint << 34) + e.id, e.profile_id, e.entered_at, 'reentry_skipped',
                c.name, NULL, NULL, NULL, e.campaign_id, e.skipped_interval_days, e.next_entry_at
                FROM oducustomer_segment_entry e JOIN oducustomer_campaign c ON c.id=e.campaign_id
                WHERE e.skipped_interval_days > 0
        )""",
            to_flush=(
                self.env[m]._fields[f]
                for m, names in self._depends.items()
                for f in names
            ),
        )
