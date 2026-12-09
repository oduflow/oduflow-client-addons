import json
import operator
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from itertools import groupby
from zoneinfo import ZoneInfo, available_timezones

from .trace_log import scoped
from .tracking import _email_parts

from odoo import api, fields, models
from odoo.exceptions import ValidationError

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MATCH_MODES = [
    ("all", "All rules in at least one group"),
    ("any", "At least one rule in every group"),
]
ATTR_SOURCES = {"profile", "entry", "journey", "signup"}

ATTRIBUTE_COMPARISONS = [
    ("eq", "Equals"),
    ("contains", "Contains"),
    ("exists", "Exists"),
    ("num_eq", "Numerically equal to"),
    ("lt", "Less than"),
    ("lte", "Less than or equal to"),
    ("gt", "Greater than"),
    ("gte", "Greater than or equal to"),
    ("between", "Between (inclusive)"),
]
NUMERIC_TESTS = {
    "num_eq": operator.eq,
    "lt": operator.lt,
    "lte": operator.le,
    "gt": operator.gt,
    "gte": operator.ge,
}
DECIMAL_LITERAL = re.compile(
    r"[+-]?(?:[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+)(?:[eE][+-]?[0-9]+)?"
)


def decimal_value(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    text = str(value).strip()
    if not DECIMAL_LITERAL.fullmatch(text):
        return None
    try:
        return Decimal(text.replace(",", "."))
    except InvalidOperation:
        return None


def freeze_comparison(record):
    op = record.comparison
    spec = dict(op=op, value=record.value)
    if op in NUMERIC_TESTS or op == "between":
        low = decimal_value(record.value)
        if low is None:
            raise ValidationError(
                record.env._("Enter a numeric comparison value, for example 125.50.")
            )
        spec["value"] = str(low)
        if op == "between":
            high = decimal_value(record.upper_value)
            if high is None or high < low:
                raise ValidationError(
                    record.env._(
                        "Enter an upper bound greater than or equal to the lower bound."
                    )
                )
            spec["upper"] = str(high)
    elif op != "exists" and not record.value:
        raise ValidationError(record.env._("Enter the comparison value."))
    return spec


def matches_attribute(attrs, rule):
    actual = attrs.get(rule["key"]) if isinstance(attrs, dict) else None
    op = rule["op"]
    if op in NUMERIC_TESTS or op == "between":
        number = decimal_value(actual)
        if number is None:
            return False
        threshold = Decimal(rule["value"])
        if op == "between":
            return threshold <= number <= Decimal(rule["upper"])
        return NUMERIC_TESTS[op](number, threshold)
    if op == "exists":
        return actual is not None
    if not isinstance(actual, (str, int, float, bool)):
        return False
    scalar = (
        actual if isinstance(actual, str) else json.dumps(actual, ensure_ascii=False)
    )
    return scalar == rule["value"] if rule["op"] == "eq" else rule["value"] in scalar


def matches_groups(spec, match):
    group_match, combine = (all, any) if spec["match"] == "all" else (any, all)
    return combine(
        group_match(match(rule) for rule in group)
        for _, group in groupby(spec["rules"], key=lambda rule: rule["group"])
    )


def event_time_target(payload, key, offset_minutes):
    """Return a UTC scheduler second from a timestamp with an explicit zone."""
    value = payload.get(key) if isinstance(payload, dict) else None
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)",
        value,
    ):
        return None
    try:
        instant = (
            datetime.fromisoformat(value).astimezone(timezone.utc).replace(tzinfo=None)
        )
        target = instant + timedelta(minutes=offset_minutes)
        if target.microsecond:
            target = target.replace(microsecond=0) + timedelta(seconds=1)
        return target
    except (ValueError, OverflowError):
        return None


def minute_of_day(text, allow_midnight=False):
    if allow_midnight and text == "24:00":
        return 1440
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", text or ""):
        raise ValueError()
    return int(text[:2]) * 60 + int(text[3:])


@lru_cache(maxsize=1)
def window_zones():
    return frozenset(available_timezones())


@lru_cache(maxsize=4096)
def opening_minute(utc_minute, zone_name, weekdays, start, end):
    """Walking UTC minutes also covers skipped and repeated local clock readings."""
    zone = ZoneInfo(zone_name)
    for offset in range(16 * 1440):
        instant = utc_minute + timedelta(minutes=offset)
        local = instant.replace(tzinfo=timezone.utc).astimezone(zone)
        day = local.weekday()
        minute = local.hour * 60 + local.minute
        if start < end:
            allowed = day in weekdays and start <= minute < end
        else:
            allowed = (day in weekdays and minute >= start) or (
                (day - 1) % 7 in weekdays and minute < end
            )
        if allowed:
            return instant
    raise ValueError("No opening in two complete weeks for a validated weekly window")


def profile_window_zone(profile):
    attrs = profile.attributes
    value = attrs.get("timezone") if isinstance(attrs, dict) else None
    return value.strip() if isinstance(value, str) else ""


def window_passage(window, arrival, contact_zone):
    use_contact = (
        window.get("zone_source") == "contact" and contact_zone in window_zones()
    )
    zone = contact_zone if use_contact else window["zone"]
    opening = opening_minute(
        arrival.replace(second=0, microsecond=0),
        zone,
        tuple(window["days"]),
        window["start"],
        window["end"],
    )
    return zone, max(opening, arrival)


class Rule(models.Model):
    _name = "oducustomer.condition"
    _description = "Workflow condition"
    _order = "group_no, id"
    _rec_name = "source"

    step_id = fields.Many2one("oducustomer.step", index=True, ondelete="cascade")
    route_id = fields.Many2one("oducustomer.route", index=True, ondelete="cascade")
    campaign_id = fields.Many2one(
        "oducustomer.campaign", index=True, ondelete="cascade"
    )
    _one_owner = models.Constraint(
        "CHECK (num_nonnulls(step_id, route_id, campaign_id) = 1 AND (campaign_id IS NULL OR source = 'entry'))",
        "Choose one owner for each condition. Campaign entry filters use trigger event attributes.",
    )
    group_no = fields.Integer(string="Group", required=True, default=1)
    source = fields.Selection(
        [
            ("profile", "Profile attribute"),
            ("entry", "Trigger event attribute"),
            ("signup", "Signup source at entry"),
            ("journey", "Journey attribute"),
            ("event", "Profile event"),
            ("segment", "Segment"),
            ("message", "Specific email"),
        ],
        required=True,
        default="message",
    )
    key = fields.Char(string="Attribute or event")
    comparison = fields.Selection(
        ATTRIBUTE_COMPARISONS,
        default="eq",
        required=True,
    )
    value = fields.Char(string="Value")
    upper_value = fields.Char(string="Upper bound")
    segment_id = fields.Many2one("oducustomer.segment", ondelete="restrict")
    message_id = fields.Many2one(
        "oducustomer.step", string="Earlier email", ondelete="restrict"
    )
    metric = fields.Selection(
        [("accepted", "SMTP accepted"), ("open", "Opened"), ("click", "Clicked"), ("converted", "Converted"),
         ("skipped", "Skipped"), ("failed", "Failed"), ("unknown", "Unconfirmed")],
        default="click",
        required=True,
    )
    click_destination = fields.Char(string="Clicked link")
    click_options = fields.Json(compute="_compute_click_options")

    @api.depends("message_id.template_id.body", "message_id.template_id.block_ids.block_id.body",
                 "message_id.alternate_id.body", "message_id.alternate_id.block_ids.block_id.body")
    def _compute_click_options(self):
        for rule in self:
            templates = rule.message_id.template_id | rule.message_id.alternate_id
            rule.click_options = list(dict.fromkeys(
                part[1] for template in templates
                for part in _email_parts(template._composed_body(), {"open": False, "click": True})
                if isinstance(part, tuple)
            ))

    negate = fields.Boolean(string="Negate")
    description = fields.Char(compute="_describe")

    @api.depends(
        "source",
        "message_id.display_name",
        "segment_id.name",
        "key",
        "comparison",
        "value",
        "upper_value",
        "metric",
        "click_destination",
        "negate",
    )
    def _describe(self):
        for r in self:
            if r.source == "message":
                label = "%s · %s" % (
                    r.message_id.display_name or "",
                    dict(r._fields["metric"]._description_selection(self.env)).get(
                        r.metric, ""
                    ),
                )
                if r.metric == "click" and r.click_destination:
                    label = f"{label} · {r.click_destination}"
            elif r.source == "segment":
                label = r.segment_id.name or ""
            elif r.source == "event":
                label = r.key or ""
            else:
                op = dict(r._fields["comparison"]._description_selection(self.env)).get(
                    r.comparison, ""
                )
                label = " ".join(
                    filter(
                        None, [r.key, op, r.value if r.comparison != "exists" else None]
                    )
                )
                if r.comparison == "between":
                    label = self.env._("%(lower)s – %(upper)s", lower=label, upper=r.upper_value or "…")
            r.description = self.env._("Not (%s)", label) if r.negate else label

    def _owner_steps(self):
        return self.step_id | self.route_id.step_id

    def _lock_owners(self):
        steps = self._owner_steps()
        steps._lock_drafts((steps.campaign_id | self.campaign_id).ids)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._lock_owners()
        return records

    def write(self, vals):
        if any(
            field in vals and any(row[field].id != vals[field] for row in self)
            for field in ("step_id", "route_id", "campaign_id")
        ):
            raise ValidationError(
                self.env._("A condition stays with its original owner.")
            )
        self._lock_owners()
        return super().write(vals)

    def unlink(self):
        self._lock_owners()
        return super().unlink()

    def _freeze(self, positions):
        self.ensure_one()
        r = dict(
            id=self.id, group=self.group_no, source=self.source, negate=self.negate
        )
        if self.source in ATTR_SOURCES or self.source == "event":
            if not (self.key or "").strip():
                raise ValidationError(
                    self.env._("Enter the attribute key or event name.")
                )
            r["key"] = self.key.strip()
        if self.source in ATTR_SOURCES:
            r.update(freeze_comparison(self))
        elif self.source == "segment":
            if not self.segment_id:
                raise ValidationError(self.env._("Choose a segment."))
            r["segment"] = self.segment_id.id
        elif self.source == "message":
            index = positions.get(self.message_id.id)
            if (
                index is None
                or index >= positions[self._owner_steps().id]
                or self.message_id.kind != "email"
            ):
                raise ValidationError(
                    self.env._("Choose an earlier email in this campaign.")
                )
            if (
                self.metric in ("open", "click")
                and not self.message_id._email_tracking()[self.metric]
            ):
                raise ValidationError(
                    self.env._(
                        "The selected email must track the requested metric: %s.",
                        self.message_id.display_name,
                    )
                )
            if self.metric == "converted" and not (self.message_id.conversion_event or "").strip():
                raise ValidationError(self.env._("Set a conversion event on the selected email."))
            r.update(position=index + 1, metric=self.metric)
            if self.metric == "click" and self.click_destination:
                if self.click_destination not in self.click_options:
                    raise ValidationError(self.env._("Choose a tracked link from the selected email."))
                r["destination"] = self.click_destination
        return r


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    entry_rule_ids = fields.One2many("oducustomer.condition", "campaign_id", copy=True)
    entry_match = fields.Selection(
        MATCH_MODES, required=True, default="all", string="Match"
    )
    published_entry_filter = fields.Json(readonly=True, copy=False)

    def _freeze_entry_filter(self):
        if self.trigger == "event" and self.entry_rule_ids:
            return dict(
                match=self.entry_match,
                rules=[
                    r._freeze({})
                    for r in self.entry_rule_ids.sorted(
                        key=lambda r: (r.group_no, r.id)
                    )
                ],
            )
        return False

    def _accepts_event_payload(self, payload, profile=None, event_id=None):
        spec = self.published_entry_filter

        def match(rule):
            result = matches_attribute(payload, rule) != rule["negate"]
            scoped(
                "entry.rule",
                campaign=self,
                profile=profile,
                event_id=event_id,
                rule_id=rule.get("id"),
                group=rule["group"],
                op=rule["op"],
                matched=result,
            )
            return result

        return not spec or matches_groups(spec, match)


class Step(models.Model):
    _inherit = "oducustomer.step"
    rule_ids = fields.One2many("oducustomer.condition", "step_id", copy=True)
    match_mode = fields.Selection(
        MATCH_MODES,
        default="all",
        required=True,
    )
    wait_mode = fields.Selection(
        [("single", "Single condition path"), ("paths", "Ordered paths")],
        string="Wait for",
        default="single",
        required=True,
    )
    timeout_minutes = fields.Integer(string="Timeout (minutes)", default=60)
    window_zone_source = fields.Selection(
        [("fixed", "Fixed time zone"), ("contact", "Contact time zone")],
        string="Use",
        default="fixed",
        required=True,
        help="Contact time zone reads the timezone attribute from the participant’s profile.",
    )
    window_zone = fields.Selection(
        lambda self: [(z, z) for z in sorted(window_zones())],
        default=lambda self: self.env.user.tz or "UTC",
        string="Time zone",
    )
    window_start = fields.Char(default="09:00", string="Opens at")
    window_end = fields.Char(default="17:00", string="Closes at")
    mon = fields.Boolean(string="Monday", default=True)
    tue = fields.Boolean(string="Tuesday", default=True)
    wed = fields.Boolean(string="Wednesday", default=True)
    thu = fields.Boolean(string="Thursday", default=True)
    fri = fields.Boolean(string="Friday", default=True)
    sat = fields.Boolean(string="Saturday")
    sun = fields.Boolean(string="Sunday")

    earlier_email_ids = fields.Many2many(
        "oducustomer.step", compute="_compute_earlier_emails"
    )

    @api.depends(
        "sequence", "campaign_id.step_ids.sequence", "campaign_id.step_ids.kind"
    )
    def _compute_earlier_emails(self):
        for step in self:
            saved_id = step._origin.id
            step.earlier_email_ids = step.campaign_id.step_ids.filtered(
                lambda candidate: (
                    candidate.kind == "email"
                    and (
                        candidate.sequence < step.sequence
                        or (
                            candidate.sequence == step.sequence
                            and (not saved_id or candidate.id < saved_id)
                        )
                    )
                )
            )

    def _ordered_wait_paths(self):
        return self.route_ids.sorted(key=lambda route: (route.sequence, route.id))

    def _freeze_conditions(self, spec, positions):
        named_wait = self.kind == "until" and self.wait_mode == "paths"
        if self.rule_ids and not named_wait:
            spec.update(
                rules=[r._freeze(positions) for r in self.rule_ids],
                match=self.match_mode,
            )
        if self.kind == "until":
            if not 1 <= self.timeout_minutes <= 5256000:
                raise ValidationError(
                    self.env._("Choose a timeout of 1 to 5,256,000 minutes.")
                )
            if named_wait:
                routes = self._ordered_wait_paths()
                if not 1 <= len(routes) <= 19:
                    raise ValidationError(
                        self.env._("Choose 1 to 19 paths plus the timeout.")
                    )
                self._check_path_names()
                spec["wait_paths"] = [
                    route._freeze_wait_path(positions) for route in routes
                ]
            elif not self.rule_ids:
                raise ValidationError(self.env._("Add a condition to Wait Until."))
            spec["timeout_minutes"] = self.timeout_minutes
        if self.kind == "window":
            spec["window"] = self._window_config()

    def _window_config(self):
        days = [n for n, day in enumerate(DAYS) if self[day]]
        try:
            start = minute_of_day(self.window_start)
            end = minute_of_day(self.window_end, True)
            if start == end or not days or not self.window_zone:
                raise ValueError()
        except ValueError as exc:
            raise ValidationError(
                self.env._("Select days, a time zone and two different HH:MM times.")
            ) from exc
        return dict(
            days=days,
            zone=self.window_zone,
            zone_source=self.window_zone_source,
            start=start,
            end=end,
        )

    def action_preview_window(self):
        self.ensure_one()
        self.check_access("read")
        if self.kind != "window":
            raise ValidationError(self.env._("Select a Time Window step."))
        self._window_config()
        return dict(
            type="ir.actions.act_window",
            name=self.env._("Preview Time Window"),
            res_model="oducustomer.window.preview",
            views=[(False, "form")],
            target="new",
            context={"default_step_id": self.id},
        )


class WindowPreview(models.TransientModel):
    _name = "oducustomer.window.preview"
    _description = "Contact time window preview"

    step_id = fields.Many2one("oducustomer.step", required=True, readonly=True)
    profile_id = fields.Many2one("oducustomer.profile", string="Contact", required=True)
    arrival = fields.Datetime(
        string="Arrival at step", required=True, default=fields.Datetime.now
    )
    profile_zone = fields.Char(compute="_compute_result", string="Contact time zone")
    used_zone = fields.Char(compute="_compute_result", string="Window time zone")
    source = fields.Selection(
        [
            ("fixed", "Fixed time zone"),
            ("contact", "Contact time zone"),
            ("missing", "Fallback · missing contact zone"),
            ("invalid", "Fallback · invalid contact zone"),
        ],
        compute="_compute_result",
        string="Rule applied",
    )
    status = fields.Selection(
        [("open", "Passes on arrival"), ("wait", "Waits for the window to open")],
        compute="_compute_result",
    )
    passes_at = fields.Datetime(
        compute="_compute_result", string="Passage in your time zone"
    )
    local_time = fields.Char(
        compute="_compute_result", string="Passage in window time zone"
    )

    @api.depends("step_id", "profile_id.attributes", "arrival")
    def _compute_result(self):
        for preview in self:
            preview.profile_zone = preview.used_zone = preview.source = False
            preview.status = preview.passes_at = preview.local_time = False
            if not (preview.step_id and preview.profile_id and preview.arrival):
                continue
            window = preview.step_id._window_config()
            contact_zone = profile_window_zone(preview.profile_id)
            zone, passage = window_passage(window, preview.arrival, contact_zone)
            source = "fixed"
            if window["zone_source"] == "contact":
                if contact_zone in window_zones():
                    source = "contact"
                else:
                    attrs = preview.profile_id.attributes
                    raw = attrs.get("timezone") if isinstance(attrs, dict) else None
                    source = (
                        "missing"
                        if raw is None or (isinstance(raw, str) and not contact_zone)
                        else "invalid"
                    )
            preview.profile_zone = contact_zone
            preview.used_zone = zone
            preview.source = source
            preview.status = "open" if passage == preview.arrival else "wait"
            preview.passes_at = passage
            preview.local_time = (
                passage.replace(tzinfo=timezone.utc)
                .astimezone(ZoneInfo(zone))
                .isoformat(sep=" ")
            )


def event_queue_only(step):
    """Can this event-based wait decide without pending opens and clicks?"""
    rules = [r for path in step.get("wait_paths", [step]) for r in path.get("rules", [])]
    has_event = False
    for rule in rules:
        source = rule["source"]
        if source == "event" or (source == "message" and rule["metric"] == "converted"):
            has_event = True
        elif source in ATTR_SOURCES or source == "segment":
            continue
        elif source != "message" or rule["metric"] not in ("accepted", "failed", "skipped", "unknown"):
            return False
    return has_event


class Journey(models.Model):
    _inherit = "oducustomer.journey"
    wait_deadline = fields.Datetime(string="Condition deadline", index="btree_not_null")
    wait_event_queue_only = fields.Boolean(readonly=True, copy=False)
    entry_event_id = fields.Many2one("oducustomer.event", ondelete="restrict")
    entry_event_ref = fields.Char(
        related="entry_event_id.external_id", string="Event ID"
    )

    def _matches_rules(self, step, cutoff=None, *, position=None, wait_page=None):
        def evaluate(rule):
            source = rule["source"]
            if cutoff and source in ("profile", "segment"):
                # Mutable profile/segment data has no historical snapshot at the deadline.
                return False
            if source == "event":
                if wait_page is not None:
                    return wait_page.has_event(self.profile_id.id, rule["key"], cutoff) != rule["negate"]
                domain = [
                    ("profile_id", "=", self.profile_id.id),
                    ("name", "=", rule["key"]),
                ]
                if cutoff:
                    domain.append(("create_date", "<=", cutoff))
                value = bool(
                    self.env["oducustomer.event"].search_count(
                        domain,
                        limit=1,
                    )
                )
            elif source == "segment":
                value = bool(
                    self.env["oducustomer.segment"]
                    .browse(rule["segment"])
                    ._audience(self.profile_id)
                )
            elif source == "message":
                metric = rule["metric"]
                domain = fields.Domain([
                    ("journey_id", "=", self.id),
                    ("step_sequence", "=", rule["position"]),
                ])
                if metric == "converted":
                    if wait_page is not None and not wait_page.may_have_conversion(self, rule["position"]):
                        return rule["negate"]
                    evidence = [("converted_at", "<=", cutoff)] if cutoff else []
                    domain &= fields.Domain("conversion_ids", "any", evidence)
                elif metric in ("open", "click"):
                    trackers = [("kind", "=", metric), ("hits", ">", 0)]
                    if rule.get("destination"):
                        trackers.append(("destination", "=", rule["destination"]))
                    if cutoff:
                        trackers.append(("first_at", "<=", cutoff))
                    domain &= fields.Domain([("state", "=", "accepted"), ("tracker_ids", "any", trackers)])
                else:
                    outcome = fields.Domain("state", "=", metric)
                    if cutoff:
                        in_time = fields.Domain("finished_at", "<=", cutoff)
                        if metric == "accepted":
                            # Historical accepted deliveries may lack a completion timestamp.
                            in_time |= fields.Domain("finished_at", "=", False)
                        outcome &= in_time
                        if metric == "unknown":
                            # A late definitive receipt can replace an earlier unconfirmed state.
                            outcome |= fields.Domain([("routed_unknown_at", "<=", cutoff), ("finished_at", ">", cutoff)])
                    domain &= outcome
                value = bool(self.env["oducustomer.delivery"].search_count(domain, limit=1))
            else:
                if source == "profile":
                    attrs = self.profile_id.attributes
                elif source == "signup":
                    attrs = (self.signup_entry or {}).get("tags")
                elif source == "entry":
                    attrs = self.entry_event_id.payload
                else:
                    attrs = self.attributes
                value = matches_attribute(attrs, rule)
            return value != rule["negate"]

        def match(rule):
            result = evaluate(rule)
            scoped(
                "node.rule",
                journey=self,
                step=position,
                port=step.get("port"),
                rule_id=rule.get("id"),
                group=rule["group"],
                source=rule["source"],
                op=rule.get("op") or rule.get("metric"),
                negate=rule.get("negate"),
                matched=result,
            )
            return result

        return matches_groups(step, match)

    def _wait_route(self, step, offset, now, *, wait_page=None):
        deadline = self.wait_deadline or now + timedelta(
            minutes=step["timeout_minutes"]
        )
        cutoff = deadline if now >= deadline else None
        next_check = deadline
        if "wait_paths" in step:
            for path in step["wait_paths"]:
                if "rules" in path:
                    next_check = min(next_check, now + timedelta(seconds=30))
                    if not self._matches_rules(path, cutoff, position=offset + 1, wait_page=wait_page):
                        continue
                else:
                    if "elapsed_minutes" in path:
                        target = deadline - timedelta(
                            minutes=step["timeout_minutes"] - path["elapsed_minutes"]
                        )
                    else:
                        target = event_time_target(
                            self.entry_event_id.payload,
                            path["time_key"],
                            path["offset_minutes"],
                        )
                    if target is None or target > deadline:
                        continue
                    if target > now:
                        next_check = min(next_check, target)
                        continue
                self.wait_deadline = False
                return path["port"], path["name"]
        else:
            if self._matches_rules(step, cutoff, position=offset + 1, wait_page=wait_page):
                self.wait_deadline = False
                return "matched", False
            next_check = min(deadline, now + timedelta(seconds=30))
        if now < deadline:
            self.write(
                dict(
                    position=offset,
                    parked_step=offset + 1,
                    wait_deadline=deadline,
                    wait_event_queue_only=event_queue_only(step),
                    due=next_check,
                )
            )
            return None
        self.wait_deadline = False
        return "timeout", False

    @api.model
    def _notify_waiters(self, *, journey=None, profile=None):
        # The next regular poll also observes segment edits and changes made while offline.
        if not journey and not profile:
            return
        domain = [
            ("state", "=", "waiting"),
            ("wait_deadline", "!=", False),
            ("due", ">", fields.Datetime.now()),
        ]
        domain.append(
            ("id", "in", journey.ids) if journey else ("profile_id", "in", profile.ids)
        )
        waiting = self.sudo().search(domain)
        if waiting:
            waiting.write({"due": fields.Datetime.now()})
            self.env["oducustomer.delivery"]._wake()

    def _window_due(self, step, now):
        window = step["window"]
        contact_zone = (
            profile_window_zone(self.profile_id)
            if window.get("zone_source") == "contact"
            else ""
        )
        return window_passage(window, now, contact_zone)[1]
