"""One live profile domain for segment previews, admissions, broadcasts and history."""

from datetime import UTC, datetime, timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import SQL

from .conditions import decimal_value


NUMBER_OPS = {
    "num_eq": SQL("="),
    "lt": SQL("<"),
    "lte": SQL("<="),
    "gt": SQL(">"),
    "gte": SQL(">="),
}
COUNTS = {"at_least": SQL(">="), "at_most": SQL("<="), "exact": SQL("=")}
METRICS = {"accepted", "failed", "skipped", "unknown", "open", "click"}
GROUPS = {"all", "any"}


def walk(node):
    if node:
        yield node
        for child in node.get("children", []):
            yield from walk(child)


def _comparison(field, node):
    """Compare only scalar JSON values. Invalid numerics never abort a send."""
    key, op = node["key"], node["op"]

    def predicate(table):
        raw = SQL("(%s -> %s::text)", table[field], key)
        if op == "exists":
            return SQL("(%s IS NOT NULL AND %s <> 'null'::jsonb)", raw, raw)
        text = SQL("(%s ->> %s::text)", table[field], key)
        if op in NUMBER_OPS:
            value = SQL("replace(btrim(%s), ',', '.')", text)
            return SQL(
                """CASE WHEN %s ~ '^[+-]?([0-9]+([.][0-9]+)?|[.][0-9]+)([eE][+-]?[0-9]+)?$'
                        AND pg_input_is_valid(%s, 'numeric')
                   THEN %s::numeric %s %s ELSE false END""",
                value,
                value,
                value,
                NUMBER_OPS[op],
                decimal_value(node["value"]),
            )
        match = (
            SQL("%s = %s", text, node["value"])
            if op == "eq"
            else SQL("strpos(%s, %s)>0", text, node["value"])
        )
        return SQL(
            "(jsonb_typeof(%s) IN ('string','number','boolean') AND %s)", raw, match
        )

    return fields.Domain.custom(to_sql=predicate)


def _time_range(field, days, now):
    if not days:
        return fields.Domain.TRUE
    return fields.Domain.custom(
        to_sql=lambda t: SQL(
            "(%s BETWEEN %s AND %s)",
            t[field],
            now - timedelta(days=days),
            now,
        )
    )


class Event(models.Model):
    _inherit = "oducustomer.event"
    _index_received = models.Index("(create_date)")
    _by_profile_event_time = models.Index("(profile_id, name, create_date)")


class Profile(models.Model):
    _inherit = "oducustomer.profile"

    # Keep actions JSON-serializable. The compiler runs after normal ORM access checks.
    smart_match = fields.Integer(store=False, search="_search_smart_match")

    def _search_smart_match(self, operator, value):
        if operator != "in":
            return NotImplemented
        segments = self.env["oducustomer.segment"].browse(list(value)).exists()
        segments.check_access("read")
        now = datetime.now(UTC).replace(tzinfo=None)
        return fields.Domain.OR(
            segment._node_domain(segment.smart_rules, now)
            for segment in segments
            if segment.kind == "domain" and segment.smart_rules
        )


class Segment(models.Model):
    _inherit = "oducustomer.segment"

    smart_rules = fields.Json(string="Smart rules")
    observed_at = fields.Datetime(string="Last count", readonly=True, copy=False)
    audience_revision = fields.Char(
        copy=False, readonly=True, groups="base.group_system"
    )
    members = fields.Integer(string="Members", readonly=True, copy=False)
    subscribers = fields.Integer(string="Subscribed members", readonly=True, copy=False)
    history_ids = fields.One2many(
        "oducustomer.segment.history", "segment_id", readonly=True
    )
    snapshot_ids = fields.One2many(
        "oducustomer.segment.snapshot", "segment_id", readonly=True
    )

    def _validate_node(self, node, depth, references, budget):
        def text(value):
            return isinstance(value, str) and value.strip() and len(value) <= 1024

        def integer(value, low=0, high=2147483647):
            return type(value) is int and low <= value <= high

        def invalid():
            raise ValidationError(
                self.env._("Complete each smart rule and remove empty groups.")
            )

        budget[0] -= 1
        if depth > 6 or budget[0] < 0:
            raise ValidationError(
                self.env._("Use at most six levels and 64 rules or groups per segment.")
            )
        if not isinstance(node, dict) or type(node.get("negate", False)) is not bool:
            invalid()
        kind = node.get("kind")
        if not isinstance(kind, str) or (depth == 1 and kind not in GROUPS):
            invalid()
        allowed = {"kind", "negate"}
        if kind in GROUPS:
            allowed.add("children")
            children = node.get("children")
            if not isinstance(children, list) or not children:
                invalid()
            for child in children:
                self._validate_node(child, depth + 1, references, budget)
        elif kind == "segment":
            allowed.add("segment_id")
            if not integer(node.get("segment_id"), 1):
                invalid()
            references.add(node["segment_id"])
        elif kind == "email":
            allowed.update(("metric", "campaign_id", "days"))
            if not isinstance(node.get("metric"), str) or node["metric"] not in METRICS:
                invalid()
            if node["metric"] == "click" and "destination" in node:
                allowed.add("destination")
                if not text(node["destination"]):
                    invalid()
            if "campaign_id" in node:
                if not integer(node["campaign_id"], 1):
                    invalid()
                campaign = (
                    self.env["oducustomer.campaign"]
                    .browse(node["campaign_id"])
                    .exists()
                )
                if not campaign:
                    invalid()
                campaign.check_access("read")
        elif kind == "event":
            allowed.update(("name", "occurrence", "count", "days"))
            occurrence = node.get("occurrence", "at_least")
            if not text(node.get("name")) or occurrence not in (*COUNTS, "none"):
                invalid()
            if not integer(node.get("count", 1), 1, 1000000):
                invalid()
        elif kind != "attribute":
            invalid()
        if kind in ("event", "email") and not integer(node.get("days", 0), 0, 36500):
            raise ValidationError(
                self.env._("Use 0 for all time or up to 36,500 days.")
            )
        if kind == "attribute" or (kind == "event" and "key" in node):
            allowed.update(("key", "op", "value"))
            op = node.get("op")
            if not text(node.get("key")) or op not in (
                *NUMBER_OPS,
                "exists",
                "eq",
                "contains",
            ):
                invalid()
            if op != "exists" and not text(node.get("value")):
                invalid()
            if op in NUMBER_OPS:
                number = decimal_value(node["value"])
                if (
                    number is None
                    or abs(number.adjusted()) > 1000
                    or abs(number.as_tuple().exponent) > 2000
                ):
                    raise ValidationError(
                        self.env._("Enter a valid numeric threshold.")
                    )
        if node.keys() - allowed:
            invalid()

    def _smart_references(self):
        return {
            n["segment_id"] for n in walk(self.smart_rules) if n["kind"] == "segment"
        }

    @api.constrains("smart_rules", "kind")
    def _check_smart_rules(self):
        for segment in self:
            if not segment.smart_rules:
                continue
            refs = set()
            segment._validate_node(segment.smart_rules, 1, refs, [64])
            if not refs:
                continue
            targets = self.browse(sorted(refs)).exists()
            if len(targets) != len(refs):
                raise ValidationError(self.env._("Choose an existing segment."))
            targets.check_access("read")
            # Lock reference endpoints as well as edited records before following links.
            self.env.cr.execute(
                "SELECT id FROM oducustomer_segment WHERE id=ANY(%s) ORDER BY id FOR UPDATE",
                [targets.ids],
            )
            segment._check_reference_path((), [128])

    def _check_reference_path(self, path, budget):
        if self.id in path:
            raise ValidationError(
                self.env._("A segment cannot depend on itself, even indirectly.")
            )
        if len(path) >= 8:
            raise ValidationError(
                self.env._("Use at most eight linked segments in a chain.")
            )
        for node in walk(self.smart_rules):
            budget[0] -= 1
            if budget[0] < 0:
                raise ValidationError(
                    self.env._(
                        "Use at most 128 rules and groups across linked segments."
                    )
                )
            if node["kind"] == "segment":
                self.browse(node["segment_id"])._check_reference_path(
                    (*path, self.id), budget
                )

    @api.ondelete(at_uninstall=False)
    def _protect_references(self):
        candidates = self.search(
            [("smart_rules", "!=", False), ("id", "not in", self.ids)]
        )
        if any(s._smart_references().intersection(self.ids) for s in candidates):
            raise ValidationError(
                self.env._(
                    "Remove this segment from other smart rules before deleting it."
                )
            )

    def _membership_domain(self):
        domain = super()._membership_domain()
        if self.kind == "domain" and self.smart_rules:
            domain &= fields.Domain("smart_match", "in", self.ids)
        return domain

    def _membership_fields(self):
        watched = super()._membership_fields()
        if self.kind == "domain":
            for node in walk(self.smart_rules):
                if node["kind"] == "segment":
                    watched.update(self.browse(node["segment_id"])._membership_fields())
                elif node["kind"] not in GROUPS:
                    watched.add(
                        {
                            "attribute": "attributes",
                            "event": "event_ids",
                            "email": "delivery_ids",
                        }[node["kind"]]
                    )
        return watched

    def _node_domain(self, node, now):
        kind = node["kind"]
        if kind in GROUPS:
            combine = fields.Domain.AND if kind == "all" else fields.Domain.OR
            domain = combine(
                self._node_domain(child, now) for child in node["children"]
            )
        elif kind == "attribute":
            domain = _comparison("attributes", node)
        elif kind == "segment":
            domain = self.browse(node["segment_id"])._membership_domain()
        elif kind == "event":
            event = fields.Domain("name", "=", node["name"])
            event &= _time_range("create_date", node.get("days"), now)
            if node.get("key"):
                event &= _comparison("payload", node)
            occurrence = node.get("occurrence", "at_least")
            count = node.get("count", 1)
            if occurrence == "none" or (occurrence == "at_least" and count == 1):
                domain = fields.Domain(
                    "event_ids", "not any" if occurrence == "none" else "any", event
                )
            else:

                def counted(table):
                    events = self.env["oducustomer.event"]._search(event)
                    events.add_where(
                        SQL("%s = %s", events.table["profile_id"], table.id)
                    )
                    events.limit = count + 1
                    return SQL(
                        "(SELECT count(*) FROM (%s) hits) %s %s",
                        events.select(),
                        COUNTS[occurrence],
                        count,
                    )

                domain = fields.Domain.custom(to_sql=counted)
        else:
            metric = node["metric"]
            delivery = fields.Domain("journey_id", "!=", False)
            if node.get("campaign_id"):
                delivery &= fields.Domain("campaign_id", "=", node["campaign_id"])
            if metric in ("open", "click"):
                hit = fields.Domain([("kind", "=", metric), ("hits", ">", 0)])
                hit &= _time_range("last_at", node.get("days"), now)
                if node.get("destination"):
                    hit &= fields.Domain("destination", "=", node["destination"])
                delivery &= fields.Domain("state", "=", "accepted") & fields.Domain(
                    "tracker_ids", "any", hit
                )
            else:
                delivery &= fields.Domain("state", "=", metric) & _time_range(
                    "finished_at", node.get("days"), now
                )
            domain = fields.Domain("delivery_ids", "any", delivery)
        return ~domain if node.get("negate") else domain

    def action_explain(self):
        self.ensure_one()
        self.check_access("read")
        return dict(
            type="ir.actions.act_window",
            name=self.env._("Explain membership"),
            res_model="oducustomer.segment.explain",
            views=[(False, "form")],
            target="new",
            context={"default_segment_id": self.id},
        )

    def write(self, vals):
        result = super().write(vals)
        if vals.keys() - {"name"}:
            affected = self
            if vals.keys() - {"name", "profile_ids"}:
                others = self.search([("smart_rules", "!=", False)]) - self
                while linked := others.filtered(
                    lambda s: s._smart_references().intersection(affected.ids)
                ):
                    for segment in linked:
                        segment._check_reference_path((), [128])
                    affected |= linked
                    others -= linked
                if affected - self:
                    self.env["oducustomer.campaign"]._observe_segment_changes(
                        edited_segments=affected - self
                    )
                    self.env.cr.execute(
                        """UPDATE oducustomer_campaign SET scan_after=0,scan_due=NULL
                           WHERE segment_id=ANY(%s) AND trigger='segment' AND state='running'""",
                        [(affected - self).ids],
                    )
            self.env.cr.execute(
                "UPDATE oducustomer_segment SET observed_at=NULL WHERE id=ANY(%s)",
                [affected.ids],
            )
            affected.invalidate_recordset(["observed_at"], flush=False)
        return result

    def _observe_members(self, now, revision=None):
        """One worker transaction uses a single snapshot for membership and consent."""
        self.ensure_one()
        profiles = self.env["oducustomer.profile"]
        profiles.flush_model(["subscribed"])
        members = profiles._search(self._membership_domain()).select()
        [(size, subscribed, joined, left)] = self.env.execute_query(
            SQL(
                """
            WITH members AS MATERIALIZED (%s), closed AS (
                UPDATE oducustomer_segment_history h SET left_at=%s
                 WHERE h.segment_id=%s AND h.left_at IS NULL
                   AND NOT EXISTS (SELECT FROM members m WHERE m.id=h.profile_id)
                 RETURNING id
            ), added AS (
                INSERT INTO oducustomer_segment_history(segment_id,profile_id,entered_at)
                SELECT %s,m.id,%s FROM members m
                 WHERE NOT EXISTS (SELECT FROM oducustomer_segment_history h
                       WHERE h.segment_id=%s AND h.profile_id=m.id AND h.left_at IS NULL)
                 ON CONFLICT DO NOTHING RETURNING id
            )
            SELECT count(*), count(*) FILTER (WHERE p.subscribed),
                   (SELECT count(*) FROM added), (SELECT count(*) FROM closed)
              FROM members m JOIN oducustomer_profile p ON p.id=m.id
            """,
                members,
                now,
                self.id,
                self.id,
                now,
                self.id,
            )
        )
        self.env["oducustomer.segment.history"].invalidate_model(
            ["left_at"], flush=False
        )
        if (
            joined
            or left
            or size != self.members
            or subscribed != self.subscribers
            or not self.observed_at
            or self.observed_at.date() != now.date()
        ):
            self.env["oducustomer.segment.snapshot"].create(
                dict(
                    segment_id=self.id,
                    observed_at=now,
                    members=size,
                    subscribers=subscribed,
                    joined=joined,
                    departed=left,
                )
            )
        # Updating counters must never trigger the admission hooks on segment.write().
        self.env.cr.execute(
            "UPDATE oducustomer_segment SET observed_at=%s,members=%s,subscribers=%s,audience_revision=%s WHERE id=%s",
            [now, size, subscribed, revision, self.id],
        )
        self.invalidate_recordset(
            [
                "observed_at",
                "members",
                "subscribers",
                "audience_revision",
                "history_ids",
                "snapshot_ids",
            ],
            flush=False,
        )


class SegmentHistory(models.Model):
    _name = "oducustomer.segment.history"
    _description = "Observed segment membership"
    _order = "entered_at desc, id desc"
    _rec_name = "profile_id"
    _log_access = False

    profile_id = fields.Many2one(
        "oducustomer.profile", required=True, index=True, ondelete="cascade"
    )
    segment_id = fields.Many2one(
        "oducustomer.segment", required=True, index=True, ondelete="cascade"
    )
    entered_at = fields.Datetime(string="First observed", required=True)
    left_at = fields.Datetime(string="Departure observed")
    _open = models.UniqueIndex("(segment_id,profile_id) WHERE left_at IS NULL")


class SegmentSnapshot(models.Model):
    _name = "oducustomer.segment.snapshot"
    _description = "Segment size history"
    _order = "observed_at desc, id desc"
    _rec_name = "segment_id"
    _log_access = False

    segment_id = fields.Many2one(
        "oducustomer.segment", required=True, ondelete="cascade"
    )
    observed_at = fields.Datetime(required=True)
    members = fields.Integer(required=True)
    subscribers = fields.Integer(string="Subscribed members", required=True)
    joined = fields.Integer(required=True)
    departed = fields.Integer(required=True)
    _by_date = models.Index("(segment_id,observed_at DESC)")


class SegmentExplain(models.TransientModel):
    _name = "oducustomer.segment.explain"
    _description = "Explain segment membership"

    segment_id = fields.Many2one("oducustomer.segment", required=True, readonly=True)
    profile_id = fields.Many2one("oducustomer.profile", string="Contact", required=True)
    result = fields.Text(compute="_explain")

    @api.depends("segment_id", "profile_id")
    def _explain(self):
        for wizard in self:
            profile, segment = wizard.profile_id, wizard.segment_id
            if not (profile and segment):
                wizard.result = False
                continue
            profile.check_access("read")
            segment.check_access("read")
            wizard.result = wizard._explain_profile(profile, segment)

    def _explain_profile(self, profile, segment):
        now = datetime.now(UTC).replace(tzinfo=None)
        lines = []

        def explain(label, domain, depth=0):
            match = profile.search_count(
                domain & fields.Domain("id", "=", profile.id), limit=1
            )
            lines.append("    " * depth + ("✓ " if match else "✗ ") + label)

        def visit(node, depth):
            kind = node["kind"]
            if kind in GROUPS:
                label = (
                    self.env._("All rules") if kind == "all" else self.env._("Any rule")
                )
            elif kind == "segment":
                label = self.env._(
                    "Member of %s", segment.browse(node["segment_id"]).display_name
                )
            elif kind == "email":
                label = self.env._("Email activity · %s", node["metric"])
                if node.get("destination"):
                    label += " · " + node["destination"]
                if node.get("campaign_id"):
                    label += (
                        " · "
                        + self.env["oducustomer.campaign"]
                        .browse(node["campaign_id"])
                        .display_name
                    )
            else:
                label = (
                    self.env._("Profile attribute")
                    if kind == "attribute"
                    else self.env._("Event · %s", node["name"])
                )
                if node.get("key"):
                    operators = {
                        "eq": "=", "num_eq": "=", "gte": "≥", "lte": "≤", "gt": ">", "lt": "<",
                        "exists": self.env._("Exists"), "contains": self.env._("Contains"),
                    }
                    label += " · " + " ".join(
                        filter(None, (node["key"], operators[node["op"]], node.get("value")))
                    )
                if kind == "event":
                    occurrence = node.get("occurrence", "at_least")
                    label += " · " + (
                        "0"
                        if occurrence == "none"
                        else {"at_least": "≥", "at_most": "≤", "exact": "="}[occurrence]
                        + str(node.get("count", 1))
                    )
            if node.get("days"):
                label += " · " + self.env._("Last %s days", node["days"])
            if node.get("negate"):
                label = self.env._("Not (%s)", label)
            explain(label, segment._node_domain(node, now), depth)
            for child in node.get("children", []):
                visit(child, depth + 1)

        explain(self.env._("Segment membership"), segment._membership_domain())
        explain(self.env._("Email consent"), fields.Domain("subscribed", "=", True))
        explain(self.env._("Eligible for audience preview"), segment._audience_domain())
        explain(
            self.env._("Manual membership")
            if segment.kind == "manual"
            else self.env._("Other dynamic filters"),
            super(Segment, segment)._membership_domain(),
        )
        if segment.kind == "domain" and segment.smart_rules:
            visit(segment.smart_rules, 0)
        return "\n".join(lines)
