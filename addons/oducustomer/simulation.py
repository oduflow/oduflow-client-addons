"""One-contact rehearsal. Never call the mutating journey or delivery runners."""

import json
from datetime import timedelta
from html.parser import HTMLParser
from pathlib import Path
from random import Random
from types import SimpleNamespace

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .conditions import (
    event_time_target,
    matches_attribute,
    matches_groups,
    profile_window_zone,
    wait_decision,
    window_passage,
)
from .deploy.oducustomer_service.personalization import render_email
from .models import Journey
from .simulation_actions import SimulationActions
from .tracking import _email_parts


class _Text(HTMLParser):
    """Just the text. Previews never navigate to images, links or tracking endpoints."""

    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script", "head"}:
            self.hidden = True

    def handle_endtag(self, tag):
        if tag in {"style", "script", "head"}:
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    @api.model
    def _require_marketer(self):
        if not self.env.user.has_group("oducustomer.group_marketer"):
            raise AccessError(self.env._("Customer Marketing access required."))

    @api.model
    def workflow_use_cases(self, language=None):
        self._require_marketer()
        root = Path(__file__).parent / "doc"
        # Bundled guides are available even if Odoo has only one active language.
        lang = (self.env.lang or "en").split("_")[0] if language is None else language
        if lang in ("ru", "pl") and (root / "i18n" / lang / "use_cases.md").is_file():
            root = root / "i18n" / lang
        return (root / "use_cases.md").read_text(encoding="utf-8")

    def workflow_simulation_links(self):
        self.ensure_one()
        self._require_marketer()
        self.check_access("read")
        return {
            str(node.id): self._simulation_links(node, index)
            for index, node in enumerate(self.step_ids)
            if node.kind == "email"
        }

    def _simulation_links(self, step, index):
        if self.state == "draft":
            if not step._email_tracking()["click"]:
                return []
            versions = (step.template_id | step.alternate_id).mapped("studio_snapshot")
        else:
            spec = self.revision[index]
            if not spec.get("tracking", {}).get("click", self.track_engagement):
                return []
            versions = [spec, spec.get("experiment")]
        template = self.env["oducustomer.template"]
        return list(
            dict.fromkeys(
                link[1]
                for version in versions
                if version
                for link in template._tracking_parts(version)
                if isinstance(link, tuple)
            )
        )

    def workflow_simulate(self, profile_id, options=None):
        self.ensure_one()
        self._require_marketer()
        self.check_access("read")
        if type(profile_id) is not int or not 0 < profile_id < 2**31:
            raise ValidationError(self.env._("Choose an existing contact."))
        profile = self.env["oducustomer.profile"].browse(profile_id).exists()
        if not profile:
            raise ValidationError(self.env._("Choose an existing contact."))
        profile.check_access("read")
        simulation = Simulation(self, profile)
        simulation.configure({} if options is None else options)
        return simulation.run()


class Simulation(SimulationActions):
    """The scenario owns its virtual clock, inbox and copies of mutable state."""

    _bucket = Journey._bucket

    def __init__(self, campaign, profile):
        self.campaign = campaign
        self.env = campaign.env
        self.profile = self.profile_id = profile
        self.entry = self.env["oducustomer.journey"]
        self.attrs = dict(profile.attributes or {})
        self.journey = {}
        self.segments = {}
        self.virtual_events = []
        self.first_events = {}
        self.messages = {}
        self.steps = []
        self.warnings = []
        self.details = []
        self.exit_reason = ""
        self.pause_reason = ""
        self.nodes = campaign.step_ids
        condition = self.env["oducustomer.condition"]
        self.operators = dict(
            condition._fields["comparison"]._description_selection(self.env)
        )
        self.operators.update(eq="=", num_eq="=", gt=">", gte="≥", lt="<", lte="≤")
        self.metrics = dict(
            condition._fields["metric"]._description_selection(self.env)
        )

    def configure(self, options):
        def check(value):
            if not value:
                raise ValidationError(
                    self.env._("Check the simulation inputs, dates and email steps.")
                )

        try:
            raw = json.dumps(options, allow_nan=False)
            check(len(raw) <= 65536 and "\\u0000" not in raw)
            self.now = fields.Datetime.to_datetime(
                options.get("start_at") or fields.Datetime.now()
            )
            check(1970 <= self.now.year <= 2100 and not self.now.tzinfo)
        except (ValueError, AttributeError, RecursionError, TypeError, OverflowError):
            check(False)
        check(
            isinstance(options, dict)
            and not options.keys()
            - {"start_at", "attributes", "events", "trigger", "emails"}
        )
        self.id = f"{self.campaign.id}:{self.profile.id}:{self.now}"
        for key in ("attributes", "trigger", "emails"):
            check(isinstance(options.get(key, {}), dict))
        self.attrs.update(options.get("attributes", {}))
        self.trigger = options.get("trigger", {})
        trigger = self.campaign.trigger
        self.event_payload = self.trigger if trigger == "event" else {}
        self.signup_tags = self.trigger if trigger == "form" else {}
        if trigger in ("object", "date"):
            self.warnings.append(
                self.env._(
                    "Entry is assumed. The simulation does not forecast record or date changes."
                )
            )
        if trigger == "api":
            self.journey.update(self.trigger)
        elif trigger == "object":
            self.journey.update({"object_" + k: v for k, v in self.trigger.items()})
            self.journey.update(
                object_model=self.campaign.object_model,
                object_action=self.campaign.object_action,
            )
        elif trigger == "event" and self.campaign.trigger_event:
            self.emit(self.campaign.trigger_event, self.trigger)

        def delay(item):
            minutes = item.get("minutes", 0)
            check(type(minutes) is int and 0 <= minutes <= 525600)
            return timedelta(minutes=minutes)

        events = options.get("events", [])
        check(isinstance(events, list) and len(events) <= 20)
        for event in events:
            check(
                isinstance(event, dict)
                and isinstance(event.get("name"), str)
                and 0 < len(event["name"].strip()) <= 255
                and isinstance(event.get("payload", {}), dict)
            )
            self.virtual_events.append(
                dict(
                    name=event["name"].strip(),
                    payload=event.get("payload", {}),
                    at=self.now + delay(event),
                )
            )
        self.emails = {}
        ids = {str(node.id) for node in self.nodes if node.kind == "email"}
        for step_id, mail in options.get("emails", {}).items():
            check(
                step_id in ids
                and isinstance(mail, dict)
                and mail.get("outcome")
                in ("accepted", "open", "click", "unknown", "skipped", "failed")
                and isinstance(mail.get("url", ""), str)
            )
            self.emails[int(step_id)] = dict(mail, delay=delay(mail))

    def emit(self, name, payload):
        self.virtual_events.append(
            dict(name=name, at=self.now, payload=payload, after=len(self.messages))
        )

    def _event(self, name, since=None, ordinal=0):
        """One indexed lookup per name and lower bound, including historical scenarios."""
        key = name, since
        if key not in self.first_events:
            domain = [("profile_id", "=", self.profile.id), ("name", "=", name)]
            if since:
                domain.append(("create_date", ">", since))
            self.first_events[key] = (
                self.env["oducustomer.event"]
                .search(domain, order="create_date,id", limit=1)
                .create_date
            )
        recorded = self.first_events[key]
        dates = [recorded] if recorded else []
        dates.extend(
            e["at"]
            for e in self.virtual_events
            if e["name"] == name
            and (
                not since
                or e["at"] > since
                or (e["at"] == since and ordinal and e.get("after", 0) >= ordinal)
            )
        )
        return min(dates, default=None)

    def has_event(self, name):
        first = self._event(name)
        return first is not None and first <= self.now

    def in_segment(self, segment_id):
        if segment_id in self.segments:
            return self.segments[segment_id]
        segment = self.env["oducustomer.segment"].browse(segment_id)
        if segment.kind == "manual":
            return segment in self.profile.segment_ids
        if (
            segment.kind == "domain"
            and not segment.smart_rules
            and segment._rule_domain().is_true()
        ):
            return (
                (not segment.event_name or self.has_event(segment.event_name))
                and (
                    not segment.attribute_key
                    or self.attrs.get(segment.attribute_key.strip())
                    == segment.attribute_value
                )
                and (
                    not segment.email_suffix
                    or self.profile.email.lower().endswith(segment.email_suffix.lower())
                )
            )
        self.warnings.append(
            self.env._(
                "Advanced segment rules use saved membership at the time of this check."
            )
        )
        return bool(segment._audience(self.profile))

    def _metric_date(self, rule):
        mail = self.messages.get(rule["position"])
        if not mail:
            return None
        metric = rule["metric"]
        if metric == mail["state"]:
            return mail["sent"]
        if metric == "converted" and mail["state"] == "accepted" and mail["goal"]:
            goal = mail["goal"]
            # Match the most recent eligible accepted message. A second,
            # shorter attribution window can expire before this one does.
            end = mail["sent"] + timedelta(minutes=goal["minutes"])
            when = self._event(goal["event"], mail["sent"], mail["ordinal"])
            for other in self.messages.values():
                if not when or when > end:
                    return None
                if (
                    other["ordinal"] > mail["ordinal"]
                    and other["state"] == "accepted"
                    and other["goal"]
                    and other["goal"]["event"] == goal["event"]
                    and (
                        other["sent"] < when
                        or (
                            other["sent"] == when
                            and self._event(goal["event"], when, other["ordinal"])
                            == when
                        )
                    )
                ):
                    expiry = other["sent"] + timedelta(minutes=other["goal"]["minutes"])
                    if expiry >= when:
                        when = self._event(goal["event"], expiry)
            if when and when <= end:
                return when
        if metric == mail.get("action") and (
            not rule.get("destination") or rule["destination"] == mail.get("url")
        ):
            return mail["interaction"]
        return None

    def _matches_rules(self, step, cutoff=None, *, position=None):
        def match(rule):
            source = rule["source"]
            key = rule.get("key")
            if cutoff and source in ("profile", "segment"):
                return False
            if source == "segment":
                value = self.in_segment(rule["segment"])
                label = self.env["oducustomer.segment"].browse(rule["segment"]).name
            elif source == "event":
                value = self.has_event(key)
                label = key
            elif source == "message":
                when = self._metric_date(rule)
                value = bool(when and when <= self.now)
                label = f"#{rule['position']} {self.metrics[rule['metric']]} {rule.get('destination', '')}".strip()
            else:
                attrs = {
                    "profile": self.attrs,
                    "journey": self.journey,
                    "entry": self.event_payload,
                    "signup": self.signup_tags,
                }[source]
                value = matches_attribute(attrs, rule)
                actual = attrs.get(key)
                preview = (
                    str(actual)[:100] if isinstance(actual, (str, int, float)) else "—"
                )
                expected = (rule.get("value") or "") if rule["op"] != "exists" else ""
                if "upper" in rule:
                    expected += " … " + rule["upper"]
                label = f"{source}.{key} ({preview}) {self.operators[rule['op']]} {expected}".strip()
            result = value != rule["negate"]
            if rule["negate"]:
                label = "¬ " + label
            self.details.append(("✓ " if result else "✕ ") + label)
            return result

        return matches_groups(step, match)

    def _wait(self, step):
        # Changes can only occur at one of these instants. No sleep or polling.
        arrival = self.now
        deadline = arrival + timedelta(minutes=step["timeout_minutes"])
        times = {arrival, deadline}
        for path in step.get("wait_paths", [step]):
            if "elapsed_minutes" in path:
                times.add(arrival + timedelta(minutes=path["elapsed_minutes"]))
            elif "time_key" in path:
                times.add(
                    event_time_target(
                        self.event_payload, path["time_key"], path["offset_minutes"]
                    )
                )
            for rule in path.get("rules", []):
                if rule["source"] == "message":
                    times.add(self._metric_date(rule))
                elif rule["source"] == "event":
                    times.add(self._event(rule["key"]))
                elif rule["source"] == "segment":
                    segment = self.env["oducustomer.segment"].browse(rule["segment"])
                    if segment.event_name:
                        times.add(self._event(segment.event_name))
        if self.campaign.goal_event:
            times.add(self._event(self.campaign.goal_event))
        for instant in sorted(t for t in times if t and arrival <= t <= deadline):
            self.now = instant
            self.details.clear()
            if self._goal():
                return "", self.exit_reason
            route, _ = wait_decision(
                step, instant, deadline, self.event_payload, self._matches_rules
            )
            if route:
                return route
        raise AssertionError("A wait must resolve by its deadline")

    def _named(self, step, position):
        if step["kind"] == "experiment":
            winner = self.nodes[position - 1].winner_route_id
            if winner:
                routes = step["experiment_routes"]
                previous = self.env["oducustomer.visit"].search(
                    [
                        ("experiment_route_id", "in", list(routes.values())),
                        ("journey_id.profile_id", "=", self.profile.id),
                        ("is_rollout", "=", False),
                    ],
                    limit=1,
                )
                route = previous.experiment_route_id or winner
                port = next(p for p, rid in routes.items() if rid == route.id)
                self.details.append(
                    self.env._("Existing experiment assignment.")
                    if previous
                    else self.env._("Winning path.")
                )
                return port, next(
                    p["name"] for p in step["routes"] if p["port"] == port
                )
        if step["kind"] == "cohort" and not step["sticky"]:
            self.warnings.append(
                self.env._(
                    "Random selections are examples, repeatable for the same start time."
                )
            )
        return Journey._named_path(self, step, position)

    def _limit(self, policy):
        config = self.env.ref("oducustomer.service_config").sudo()
        marketing = self.campaign._dispatch_rank() != 0
        windows = config._marketing_windows() if marketing else []
        local = policy.get("count")
        if not windows and not local:
            return ""
        # Read only reservation timestamps for this contact. Local limits
        # include transactional sends, global marketing limits exclude them.
        reservations = [
            mail["sent"]
            for mail in self.messages.values()
            if mail["state"] in ("accepted", "unknown")
        ]

        def history(limits, marketing_only):
            self.env.cr.execute(
                """
                SELECT COALESCE(claimed_at,due) AS reserved
                  FROM oducustomer_delivery
                 WHERE profile_id=%s AND (%s OR dispatch_rank <> 0)
                   AND state IN ('sending','accepted','unknown')
                   AND COALESCE(claimed_at,due) > %s AND COALESCE(claimed_at,due) <= %s
                 ORDER BY reserved DESC LIMIT %s
            """,
                [
                    self.profile.id,
                    not marketing_only,
                    self.now - max(d for n, d in limits),
                    self.now,
                    max(n for n, d in limits),
                ],
            )
            return sorted(
                reservations + [r[0] for r in self.env.cr.fetchall()], reverse=True
            )

        if local:
            interval = timedelta(hours=policy["hours"])
            times = history([(local, interval)], False)
            if len(times) >= local and times[local - 1] + interval > self.now:
                return self.env._("Email frequency limit reached.")
        if windows:
            times = history(windows, True)
            due = max(
                [self.now] + [times[n - 1] + d for n, d in windows if len(times) >= n]
            )
            if due > self.now:
                if config.marketing_overflow == "skip":
                    return self.env._("Global marketing limit reached.")
                if due > self.now + timedelta(hours=config.marketing_wait):
                    return self.env._("No marketing slot within the maximum wait.")
                self.now = due
                self.details.append(self.env._("Waited for a marketing slot."))
        return ""

    def _email(self, node, step, position, window, item):
        proxy = SimpleNamespace(attributes=self.attrs)
        if "fallback_send_hour" in step:
            schedule = self.profile._recommended_time(
                step["fallback_send_hour"], self.now, window, profile_window_zone(proxy)
            )
            self.now = schedule["due"]
            self.details.append(
                self.env._(
                    "Recommended hour %s in %s",
                    schedule["send_time_hour"],
                    schedule["send_time_zone"],
                )
            )
        snapshot = step
        if arm := step.get("experiment"):
            use_b = self._bucket(arm["seed"], self.profile.id) < arm["b_share"]
            if use_b:
                snapshot = arm
            self.details.append(self.env._("Email variant %s", "B" if use_b else "A"))
        context = SimpleNamespace(
            attributes=self.journey,
            entry_event_id=SimpleNamespace(payload=self.trigger)
            if self.campaign.trigger == "event"
            else self.env["oducustomer.event"],
        )
        selected = self.env["oducustomer.template"]._select_email(
            snapshot, proxy, context
        )
        subject, body = selected["subject"], selected["body"]
        values = Journey._email_template_values(context, subject, body, profile=proxy)
        title, html = render_email(subject, body, self.profile.name or "", values)
        plain = _Text()
        plain.feed(html)
        plain.close()
        item.update(
            subject=title[:512], preview=" ".join(" ".join(plain.parts).split())[:4000]
        )
        policy = step.get("policy", {})
        skip = ""
        if policy.get("mode") == "suppress":
            skip = self.env._("Suppressed by the email step.")
        elif policy.get("topic") and policy["topic"] not in self.profile.topic_ids.ids:
            skip = self.env._("Required email topic is not subscribed.")
        elif policy.get("mode") == "draft":
            self.pause_reason = self.env._("This email requires approval.")
            return "draft", self.pause_reason
        else:
            skip = self._limit(policy)
        request = self.emails.get(node.id, {})
        outcome = "skipped" if skip else request.get("outcome", "accepted")
        state = "accepted" if outcome in ("open", "click") else outcome
        mail = self.messages[position] = dict(
            state=state,
            sent=self.now,
            goal=step.get("conversion"),
            ordinal=len(self.messages) + 1,
        )
        if skip:
            return state, skip
        if state != "accepted":
            if state not in step.get("handled_outcomes", ()):
                if state == "skipped":
                    self.exit_reason = self.env._(
                        "The skipped email ends this journey."
                    )
                else:
                    self.pause_reason = self.env._(
                        "This result requires manual review."
                    )
            return state, {
                "failed": self.env._("Simulated failure."),
                "skipped": self.env._("Simulated skip."),
                "unknown": self.env._("Delivery unconfirmed."),
            }[state]
        if outcome != "accepted":
            tracking = step.get("tracking", {})
            urls = [
                p[1]
                for p in _email_parts(
                    body, {"click": True, "open": False}, snapshot.get("link_rules")
                )
                if isinstance(p, tuple)
            ]
            url = request.get("url") or (urls[0] if urls else "")
            if not tracking.get(outcome, self.campaign.track_engagement) or (
                outcome == "click" and url not in urls
            ):
                self.details.append(
                    self.env._(
                        "This interaction cannot be tracked on the selected email."
                    )
                )
            else:
                mail.update(
                    action=outcome, interaction=self.now + request["delay"], url=url
                )
                when = fields.Datetime.to_string(mail["interaction"])
                self.details.append(
                    self.env._("Click at %s UTC on %s", when, url)
                    if outcome == "click"
                    else self.env._("Open at %s UTC", when)
                )
        return state, self.env._("Assumed SMTP acceptance.")

    def _goal(self):
        if self.campaign.goal_event and self.has_event(self.campaign.goal_event):
            self.exit_reason = self.env._(
                "Exit event observed: %s", self.campaign.goal_event
            )
        return bool(self.exit_reason)

    def _visit(self, node, step, position, item, window):
        kind = step["kind"]
        if kind in ("cohort", "experiment", "split"):
            port, reason = self._named(step, position)
            return port, "routed", reason
        if kind == "until":
            port, name = self._wait(step)
            return (
                port,
                "matched" if name else port,
                name
                or (
                    self.env._("Deadline reached.")
                    if port == "timeout"
                    else self.env._("Wait condition met.")
                ),
            )
        if kind == "branch":
            if step.get("rules"):
                matched = self._matches_rules(step)
            elif step["predicate"] == "event":
                matched = self.has_event(step["event"])
                self.details.append(step["event"])
            else:
                previous = next(
                    (
                        p
                        for p in reversed(self.messages)
                        if self.messages[p]["state"] == "accepted"
                    ),
                    None,
                )
                when = self._metric_date(
                    dict(position=previous, metric=step["predicate"])
                )
                matched = when and when <= self.now
                self.details.append(self.metrics[step["predicate"]])
            port = "yes" if matched else "no"
            return (
                port,
                port,
                self.env._("Condition met.")
                if matched
                else self.env._("Condition not met."),
            )
        if (step.get("condition") and not self.has_event(step["condition"])) or (
            step.get("rules") and not self._matches_rules(step)
        ):
            return (
                ("" if "query_found" in step else "next"),
                "skipped",
                self.env._("Step condition not met."),
            )
        if kind == "email":
            return "next", *self._email(node, step, position, window, item)
        if kind == "wait":
            if step["minimum"] != step["maximum"]:
                self.warnings.append(
                    self.env._(
                        "Random selections are examples, repeatable for the same start time."
                    )
                )
            minutes = Random(f"{self.id}:{position}").randint(
                step["minimum"], step["maximum"]
            )
            self.now += timedelta(minutes=minutes)
            return "next", "visited", self.env._("Delay in minutes: %s", minutes)
        if kind == "window":
            zone, self.now = window_passage(
                step["window"],
                self.now,
                profile_window_zone(SimpleNamespace(attributes=self.attrs)),
            )
            return "next", "visited", self.env._("Time window in %s", zone)
        outcome = self.data_action(step, position)
        port = outcome if "query_found" in step else "next"
        reason = self.exit_reason or (
            self.details.pop(0)
            if self.details
            else self.env._("Simulated data action.")
        )
        return port, outcome, reason

    def _result(self, status, reason):
        return dict(
            status=status,
            reason=reason,
            steps=self.steps,
            warnings=list(dict.fromkeys(self.warnings)),
        )

    def run(self):
        campaign = self.campaign
        if not self.nodes:
            return self._result("blocked", self.env._("Add a workflow step first."))
        if not Journey._eligible(
            SimpleNamespace(campaign_id=campaign, profile_id=self.profile)
        ):
            return self._result(
                "blocked",
                self.env._("Missing email consent or campaign topic subscription."),
            )
        if campaign.trigger == "event":
            if not campaign.trigger_event:
                raise ValidationError(self.env._("Choose a trigger event."))
            filters = (
                campaign._freeze_entry_filter()
                if campaign.state == "draft"
                else campaign.published_entry_filter
            )
            if filters and not self._matches_rules(filters):
                self.warnings.extend(self.details)
                return self._result(
                    "blocked",
                    self.env._("Trigger event does not match the entry filter."),
                )
        if campaign.segment_id and not self.in_segment(campaign.segment_id.id):
            if campaign.trigger == "segment" and campaign.exit_on_segment_leave:
                return self._result(
                    "blocked", self.env._("The contact is outside the entry segment.")
                )
            self.warnings.append(
                self.env._(
                    "Outside the audience. This scenario assumes the contact has entered."
                )
            )
        revision = (
            campaign._publish_workflow()
            if campaign.state == "draft"
            else campaign.revision
        )
        if not revision or len(revision) != len(self.nodes):
            raise ValidationError(
                self.env._("Reload the workflow and check its saved steps.")
            )
        offset = 0
        window = None
        while offset < len(revision):
            if self._goal():
                return self._result("exit", self.exit_reason)
            node, step = self.nodes[offset], revision[offset]
            self.details = []
            item = dict(
                step_id=node.id,
                kind=step["kind"],
                at=fields.Datetime.to_string(self.now),
                label=step.get("label")
                or step.get("display_label")
                or node.display_name,
            )
            port, outcome, reason = self._visit(node, step, offset + 1, item, window)
            if (
                not self.exit_reason
                and campaign.trigger == "segment"
                and campaign.exit_on_segment_leave
                and step["kind"]
                in ("person", "batch", "send_event", "segment_update", "collection")
                and not self.in_segment(campaign.segment_id.id)
            ):
                self.exit_reason = self.env._("The contact left the entry segment.")
            item.update(
                outcome=outcome,
                reason=reason,
                details=self.details,
                port=port,
                until=fields.Datetime.to_string(self.now),
            )
            self.steps.append(item)
            if self.exit_reason or self.pause_reason:
                item["port"] = ""
                return self._result(
                    "exit" if self.exit_reason else "waiting",
                    self.exit_reason or self.pause_reason,
                )
            window = step.get("window") if outcome == "visited" else None
            following = step.get(port, offset + 1) if port else len(revision)
            if not offset < following <= len(revision):
                raise ValidationError(
                    self.env._("Invalid published workflow transition.")
                )
            offset = following
        return self._result("done", self.env._("Reached Finish."))
