from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import SQL

from .models import BRANCH_REPORT_KINDS


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    @api.model_create_multi
    def create(self, vals_list):
        if any(
            v.get("revision")
            or v.get("published_entry_filter")
            or v.get("state", "draft") != "draft"
            for v in vals_list
        ):
            raise ValidationError(self.env._("Use Schedule to publish a revision."))
        return super().create([dict(values, revision=False, published_entry_filter=False, state="draft")
                               for values in vals_list])

    def copy(self, default=None):
        copies = super().copy(default)
        if "step_ids" not in (default or {}):
            for source, draft in zip(self, copies):
                mapping = dict(
                    zip(
                        source.step_ids.sorted("id").ids,
                        draft.step_ids.sorted("id"),
                        strict=True,
                    )
                )
                source.step_ids._restore_copy_links(mapping)
        return copies

    def _publish_workflow(self):
        steps = self.step_ids
        positions = {step.id: i for i, step in enumerate(steps)}
        reachable = {0}
        revision = []
        successors = []
        status_rules = {}
        traced = bool(
            {
                "branch",
                "until",
                "window",
                "split",
                "cohort",
                "experiment",
                "set_attributes",
                "send_event",
                "segment_update",
                "person",
                "batch",
                "query",
                "collection",
            }
            & set(steps.mapped("kind"))
        )
        traced = traced or any(
            s.kind == "email"
            and (s.send_mode != "auto" or s.email_topic_id or s.frequency_count)
            for s in steps
        )
        for i, step in enumerate(steps):
            if i not in reachable:
                raise ValidationError(
                    self.env._(
                        "Step %s is unreachable. Connect it or remove it.", i + 1
                    )
                )
            edges = step._outputs(steps[i + 1 : i + 2])
            if step.kind == "branch" or (
                step.kind == "until" and step.wait_mode == "single"
            ):
                if step.yes_id == step.no_id:
                    raise ValidationError(
                        self.env._(
                            "Choose distinct Yes and No destinations for step %s.",
                            i + 1,
                        )
                    )
                if (
                    step.kind == "branch"
                    and not step.rule_ids
                    and step.predicate == "event"
                    and not (step.branch_event or "").strip()
                ):
                    raise ValidationError(
                        self.env._("Enter a profile event for the branch.")
                    )
                if (
                    step.kind == "branch"
                    and not step.rule_ids
                    and step.predicate in ("open", "click")
                    and not self.track_engagement
                ):
                    raise ValidationError(
                        self.env._("Enable tracking for engagement branches.")
                    )
            spec = step._publish(i + 1)
            if step.kind in ("split", "cohort", "experiment"):
                step._freeze_routes(spec)
            else:
                step._freeze_conditions(spec, positions)
            # A simple linear workflow can identify its published steps without
            # enabling the per-visit history reserved for traced revisions.
            spec["label" if traced else "display_label"] = step.display_name
            if step.kind == "branch":
                spec.update(predicate=step.predicate, event=step.branch_event)
            for port, target in edges:
                dest = positions.get(target.id, -1) if target else len(steps)
                if dest <= i:
                    raise ValidationError(
                        self.env._(
                            "Step %s must connect to a later step in this campaign or to Finish.",
                            i + 1,
                        )
                    )
                spec[port] = dest
                reachable.add(dest)
            successors.append([spec[port] for port, _target in edges])
            if step.kind in ("branch", "until"):
                status_rules[i] = {
                    (rule["position"] - 1, rule["metric"])
                    for group in [spec, *spec.get("wait_paths", [])]
                    for rule in group.get("rules", [])
                    if rule["source"] == "message" and rule["metric"] in ("failed", "unknown", "skipped")
                }
            revision.append(spec)
        # Only email outcomes explicitly tested on a reachable route can release review.
        for i in reversed(range(len(steps))):
            downstream = status_rules.setdefault(i, set())
            for dest in successors[i]:
                downstream.update(status_rules.get(dest, ()))
            handled = sorted(metric for email, metric in downstream if email == i)
            if handled:
                revision[i]["handled_outcomes"] = handled
        return revision

    def action_designer(self):
        self.ensure_one()
        self.check_access("read")
        return dict(
            type="ir.actions.client",
            tag="oducustomer.workflow",
            name=self.name,
            params=dict(campaign_id=self.id),
        )

    def _published_step_name(self, i, step):
        spec = self.revision[i] if self.revision else {}
        return spec.get("label") or spec.get("display_label") or step.display_name

    def action_exit_journeys(self, step_number, reason):
        self.ensure_one()
        self.check_access("read")
        steps = self.step_ids
        labels = self.env["oducustomer.journey"]._exit_reason_labels()
        if (
            self.state == "draft"
            or type(step_number) is not int
            or not 1 <= step_number <= len(steps)
            or not isinstance(reason, str)
            or reason not in labels
        ):
            raise UserError(
                self.env._("Choose a published step and a recorded exit reason.")
            )
        name = self._published_step_name(step_number - 1, steps[step_number - 1])
        return dict(
            type="ir.actions.act_window",
            name=self.env._("%(step)s · %(reason)s", step=name, reason=labels[reason]),
            res_model="oducustomer.journey",
            views=[(self.env.ref("oducustomer.view_exit_journey_list").id, "list")],
            domain=[
                ("campaign_id", "=", self.id),
                ("exit_step", "=", step_number),
                ("state", "=", "exit"),
                ("exit_reason", "=", False if reason == "unknown" else reason),
            ],
            context=dict(
                show_entry_number=self.trigger == "segment"
                and (
                    self.segment_frequency == "each_entry" or self.exit_on_segment_leave
                ),
                show_entry_event=self.trigger == "event",
                show_entry_date=self.trigger == "date"
                and self.date_frequency == "each_date",
            ),
        )

    def workflow_graph(self):
        self.ensure_one()
        self.check_access("read")
        steps = self.step_ids
        refreshed_at, summary = False, {}
        if self.state != "draft":
            refreshed_at, summary = self.env["oducustomer.workflow.summary"]._request(
                self
            )
        counts = summary.get("waiting", {})
        exits = summary.get("exits")
        exit_reasons = summary.get("exit_reasons")
        reason_labels = self.env["oducustomer.journey"]._exit_reason_labels()
        passed = summary.get("branches", {})
        step_totals = summary.get("totals", {})
        emails = summary.get("emails", {})
        nodes = [
            dict(
                id=step.id,
                kind=step.kind,
                name=self._published_step_name(i, step),
                exited_count=exits.get(str(i + 1), 0) if exits is not None else None,
                exit_reasons=[
                    dict(key=key, label=reason_labels[key], count=count)
                    for key, count in exit_reasons.get(str(i + 1), {}).items()
                ]
                if exit_reasons is not None
                else None,
                sequence=step.sequence,
                waiting_count=counts.get(str(i + 1), 0) if refreshed_at else None,
                email_stats=emails.get(str(i + 1), {})
                if self.revision and step.kind == "email"
                else None,
                conversion_goal=(self.revision[i].get("conversion") or {}).get("event")
                if self.revision and step.kind == "email" else None,
                email_tracking=self.revision[i].get(
                    "tracking",
                    {"open": self.track_engagement, "click": self.track_engagement},
                )
                if self.revision and step.kind == "email"
                else None,
                passed_contacts=step_totals.get(str(i + 1), 0),
                passed_counts=passed.get(str(i + 1), {})
                if self.state != "draft" and (step.kind in BRANCH_REPORT_KINDS or step._branches_on_query_result())
                else None,
                locked_ports=[r._port() for r in step.route_ids if r.is_control]
                if step.kind == "experiment"
                else [],
                port_labels=step._port_labels(),
                outputs={
                    port: target.id
                    for port, target in step._outputs(steps[i + 1 : i + 2])
                },
            )
            for i, step in enumerate(steps)
        ]
        return dict(
            name=self.name,
            draft=self.state == "draft",
            trigger=self.trigger,
            trigger_event=self.trigger_event,
            nodes=nodes,
            refreshed_at=refreshed_at,
            view_id=self.env.ref("oducustomer.view_workflow_step_form").id,
            outcome_view_id=self.env.ref("oducustomer.view_email_outcome_list").id,
        )


class WorkflowContact(models.AbstractModel):
    _name = "oducustomer.workflow.contact"
    _description = "Workflow contact report"
    _rec_name = "profile_id"

    campaign_id = fields.Many2one("oducustomer.campaign", readonly=True)
    step_number = fields.Integer(readonly=True)
    profile_id = fields.Many2one("oducustomer.profile", string="Contact", readonly=True)

    def action_open_contact(self):
        self.ensure_one()
        self.check_access("read")
        return dict(
            type="ir.actions.act_window",
            res_model="oducustomer.profile",
            res_id=self.profile_id.id,
            views=[(False, "form")],
            name=self.profile_id.display_name,
        )


class WaitingContact(models.Model):
    _inherit = "oducustomer.workflow.contact"
    _name = "oducustomer.waiting.contact"
    _description = "Contact waiting at a workflow step"
    _auto = False
    _log_access = False
    _rec_name = "profile_id"
    _order = "profile_id, id"
    _depends = {
        "oducustomer.journey": [
            "campaign_id",
            "profile_id",
            "parked_step",
            "state",
            "due",
            "wait_deadline",
        ]
    }

    enrollments = fields.Integer(string="Waiting journeys", readonly=True)
    next_check = fields.Datetime(string="Next check", readonly=True)
    deadline = fields.Datetime(string="Condition deadline", readonly=True)

    @property
    def _table_sql(self):
        return SQL(
            """(
            SELECT min(id) AS id, campaign_id, parked_step AS step_number, profile_id,
                   count(*) AS enrollments, min(due) FILTER (WHERE state='waiting') AS next_check,
                   min(wait_deadline) AS deadline
              FROM oducustomer_journey
             WHERE parked_step > 0 AND state IN ('waiting','sending','draft','review','batch')
             GROUP BY campaign_id, parked_step, profile_id
        )""",
            to_flush=(
                self.env["oducustomer.journey"]._fields[f]
                for f in self._depends["oducustomer.journey"]
            ),
        )


class ExitContact(models.Model):
    _name = "oducustomer.exit.contact"
    _inherit = "oducustomer.workflow.contact"
    _description = "Contact who exited at a workflow step"
    _auto = False
    _log_access = False
    _order = "last_exit desc, id"
    _depends = {
        "oducustomer.journey": [
            "campaign_id",
            "profile_id",
            "exit_step",
            "exit_reason",
            "state",
            "ended_at",
        ]
    }

    reason_codes = fields.Json(readonly=True)
    reason_names = fields.Char(string="Exit reasons", compute="_compute_reason_names")
    exits = fields.Integer(string="Exits", readonly=True)

    @api.depends("reason_codes")
    @api.depends_context("lang")
    def _compute_reason_names(self):
        labels = self.env["oducustomer.journey"]._exit_reason_labels()
        for row in self:
            row.reason_names = ", ".join(
                label
                for key, label in labels.items()
                if key in (row.reason_codes or [])
            )

    last_exit = fields.Datetime(string="Last exit", readonly=True)

    @property
    def _table_sql(self):
        return SQL(
            """
            (SELECT min(id) AS id, campaign_id, profile_id, exit_step AS step_number,
                    count(*) AS exits, max(ended_at) AS last_exit,
                    jsonb_agg(DISTINCT coalesce(exit_reason, 'unknown')) AS reason_codes
               FROM oducustomer_journey WHERE state='exit' AND exit_step > 0
              GROUP BY campaign_id, exit_step, profile_id)
        """,
            to_flush=(
                self.env["oducustomer.journey"]._fields[f]
                for f in self._depends["oducustomer.journey"]
            ),
        )


class BranchContact(models.Model):
    _name = "oducustomer.branch.contact"
    _inherit = "oducustomer.workflow.contact"
    _description = "Contact who passed a workflow branch"
    _auto = False
    _log_access = False
    _order = "last_passed desc, id"
    _depends = {
        "oducustomer.visit": ["journey_id", "position", "branch_port", "create_date"],
        "oducustomer.journey": ["campaign_id", "profile_id"],
    }

    branch_port = fields.Char(readonly=True)
    passages = fields.Integer(string="Passages", readonly=True)
    first_passed = fields.Datetime(string="First passed", readonly=True)
    last_passed = fields.Datetime(string="Last passed", readonly=True)

    @property
    def _table_sql(self):
        return SQL(
            """(
            SELECT min(v.id) AS id, j.campaign_id, j.profile_id, v.position AS step_number,
                   v.branch_port, count(*) AS passages, min(v.create_date) AS first_passed,
                   max(v.create_date) AS last_passed
              FROM oducustomer_visit v JOIN oducustomer_journey j ON j.id = v.journey_id
             WHERE v.branch_port IS NOT NULL
             GROUP BY j.campaign_id, j.profile_id, v.position, v.branch_port
        )""",
            to_flush=(
                self.env[m]._fields[f]
                for m, names in self._depends.items()
                for f in names
            ),
        )


class Step(models.Model):
    _inherit = "oducustomer.step"
    LINK_FIELDS = ("next_id", "yes_id", "no_id")

    label = fields.Char(string="Step name")
    predicate = fields.Selection(
        [
            ("click", "Previous email was clicked"),
            ("open", "Previous email was opened"),
            ("event", "Profile has event"),
        ],
        required=True,
        default="click",
    )
    branch_event = fields.Char(string="Event name")
    next_id = fields.Many2one(
        "oducustomer.step", string="Next step", copy=False, ondelete="restrict"
    )
    yes_id = fields.Many2one(
        "oducustomer.step", string="Yes", copy=False, ondelete="restrict"
    )
    no_id = fields.Many2one(
        "oducustomer.step", string="No", copy=False, ondelete="restrict"
    )
    finish_here = fields.Boolean(string="Finish after this step")

    @api.depends("label", "summary")
    def _compute_display_name(self):
        for step in self:
            step.display_name = step.label or step.summary

    def _branches_on_query_result(self):
        return self.kind in ("query", "collection") and self.query_branch

    def _port_labels(self):
        if self._branches_on_query_result():
            if self.kind == "collection":
                return {"query_found": self.env._("Items found"), "query_empty": self.env._("Collection empty")}
            if self.query_source == "sale":
                return {"query_found": self.env._("Order found"), "query_empty": self.env._("Order not found")}
            return {"query_found": self.env._("Records found"), "query_empty": self.env._("No records found")}
        return {route._port(): route._graph_label() for route in self.route_ids}

    def _outputs(self, following):
        if self._branches_on_query_result():
            return [("query_found", self.yes_id), ("query_empty", self.no_id)]
        if self.kind in ("split", "cohort", "experiment"):
            outputs = [(r._port(), r.target_id) for r in self.route_ids]
            if self.kind == "split":
                outputs.append(("otherwise", self.no_id))
            return outputs
        if self.kind == "until":
            if self.wait_mode == "paths":
                return [
                    (r._port(), r.target_id) for r in self._ordered_wait_paths()
                ] + [("timeout", self.no_id)]
            return [("matched", self.yes_id), ("timeout", self.no_id)]
        if self.kind == "branch":
            return [("yes", self.yes_id), ("no", self.no_id)]
        return [
            (
                "next",
                self.env[self._name] if self.finish_here else self.next_id or following,
            )
        ]

    @api.constrains("campaign_id", *LINK_FIELDS)
    def _same_campaign(self):
        for step in self:
            for field in self.LINK_FIELDS:
                target = step[field]
                if target and (
                    target == step or target.campaign_id != step.campaign_id
                ):
                    raise ValidationError(
                        self.env._("Select another step in the same campaign.")
                    )

    def _restore_copy_links(self, mapping):
        for step in self:
            copied = mapping[step.id]
            links = {f: mapping[step[f].id].id for f in self.LINK_FIELDS if step[f].id in mapping}
            if links:
                copied.write(links)
            for original, route in zip(step.route_ids.sorted("id"), copied.route_ids.sorted("id"), strict=True):
                target = mapping.get(original.target_id.id)
                route.write(dict(name=original.name, target_id=target.id if target else False))
            for rule in (copied.rule_ids | copied.route_ids.rule_ids).filtered("message_id"):
                rule.message_id = mapping.get(rule.message_id.id) or False

    def _lock_drafts(self, campaign_ids):
        # A row version serializes graph edits with publication under repeatable read.
        if not campaign_ids:
            return
        self.env.cr.execute(
            """UPDATE oducustomer_campaign SET write_date=timezone('UTC', now())
                               WHERE id = ANY(%s) AND state='draft' RETURNING id""",
            [list(campaign_ids)],
        )
        if len(self.env.cr.fetchall()) != len(campaign_ids):
            raise UserError(self.env._("Duplicate a scheduled campaign to revise it."))
        self.env["oducustomer.campaign"].browse(campaign_ids).invalidate_recordset(
            ["write_date"]
        )

    @api.model_create_multi
    def create(self, vals_list):
        default_id = self.env.context.get("default_campaign_id")
        self._lock_drafts(
            {
                v.get("campaign_id", default_id)
                for v in vals_list
                if v.get("campaign_id", default_id)
            }
        )
        return super().create(vals_list)

    def write(self, values):
        if "campaign_id" in values and any(
            s.campaign_id.id != values["campaign_id"] for s in self
        ):
            raise ValidationError(
                self.env._("A workflow step belongs to its original campaign.")
            )
        self._lock_drafts(self.campaign_id.ids)
        return super().write(values)

    def unlink(self):
        self._lock_drafts(self.campaign_id.ids)
        return super().unlink()


class WorkflowCopy(models.TransientModel):
    _name = "oducustomer.workflow.copy"
    _description = "Copy workflow steps"

    source_id = fields.Many2one("oducustomer.campaign", string="From campaign", required=True, readonly=True)
    target_id = fields.Many2one("oducustomer.campaign", string="To draft", required=True)
    step_ids = fields.Many2many("oducustomer.step", string="Selected steps", readonly=True)
    review = fields.Text(string="Connections to review", compute="_compute_review")
    completed = fields.Boolean(readonly=True)

    def _fragment(self):
        ordered = self.source_id.step_ids
        selected = self.step_ids._origin
        return [
            (step, step._outputs(ordered[i + 1:i + 2]))
            for i, step in enumerate(ordered) if step in selected
        ]

    @api.depends("source_id", "step_ids")
    def _compute_review(self):
        for wizard in self:
            notes = []
            # An unsaved wizard wraps selected many2many records in virtual IDs.
            selected = wizard.step_ids._origin
            for step, edges in wizard._fragment():
                names = step._port_labels() if step._branches_on_query_result() else {route._port(): route.name for route in step.route_ids}
                for port, target in edges:
                    if target and target not in selected:
                        notes.append(self.env._("%(step)s · %(port)s → %(target)s will end at Finish.",
                                                step=step.display_name, port=names.get(port, port), target=target.display_name))
                for email in (step.rule_ids | step.route_ids.rule_ids).mapped("message_id") - selected:
                    notes.append(self.env._("%(step)s · Select a replacement for earlier email %(email)s.",
                                            step=step.display_name, email=email.display_name))
            wizard.review = "\n".join(notes)

    def action_copy(self):
        self.ensure_one()
        self.check_access("write")
        source, target = self.source_id, self.target_id
        source.check_access("read")
        target.check_access("write")
        self.step_ids.check_access("read")
        if not self.step_ids or self.step_ids.campaign_id != source or source == target:
            raise ValidationError(self.env._("Select steps from one campaign and a different destination draft."))
        self.env["oducustomer.step"]._lock_drafts(target.ids)
        if self.completed:
            return target.action_designer()
        # The target lock serializes appends and publication. Claim this wizard once for retried clicks.
        self.completed = True
        sequence = max(target.step_ids.mapped("sequence"), default=0)
        mapping = {}
        for step, edges in self._fragment():
            sequence += 10
            defaults = dict(campaign_id=target.id, sequence=sequence)
            for port, destination in edges:
                if port == "next" and (not destination or destination not in self.step_ids):
                    defaults["finish_here"] = True
            mapping[step.id] = step.copy(defaults)
        self.step_ids._restore_copy_links(mapping)
        return target.action_designer()


class Journey(models.Model):
    _inherit = "oducustomer.journey"
    visit_ids = fields.One2many(
        "oducustomer.visit", "journey_id", string="Workflow path"
    )

    has_named_routes = fields.Boolean(compute="_compute_has_named_routes")

    has_emitted_events = fields.Boolean(compute="_compute_has_emitted_events")

    @api.depends("visit_ids.emitted_event_id")
    def _compute_has_emitted_events(self):
        for journey in self:
            journey.has_emitted_events = bool(journey.visit_ids.emitted_event_id)

    @api.depends("visit_ids.route_name")
    def _compute_has_named_routes(self):
        for journey in self:
            journey.has_named_routes = any(journey.visit_ids.mapped("route_name"))

    @api.model
    def _exit_reason_labels(self):
        labels = dict(self._fields["exit_reason"]._description_selection(self.env))
        labels["unknown"] = self.env._("Reason not recorded")
        return labels

    exit_step_display = fields.Char(
        string="Exited at step", compute="_compute_exit_step_display"
    )

    @api.depends("exit_step", "campaign_id.revision")
    def _compute_exit_step_display(self):
        for journey in self:
            number = journey.exit_step
            campaign = journey.campaign_id
            steps = campaign.step_ids
            journey.exit_step_display = (
                f"{number} · {campaign._published_step_name(number - 1, steps[number - 1])}"
                if 0 < number <= len(steps)
                else False
            )

    def action_path(self):
        self.ensure_one()
        self.check_access("read")
        return dict(
            type="ir.actions.act_window",
            name=self.env._("Participant path"),
            res_model=self._name,
            res_id=self.id,
            views=[(self.env.ref("oducustomer.view_journey_path_form").id, "form")],
            target="new",
        )

    def _branch_matches(self, step, events):
        if step["predicate"] == "event":
            return step["event"] in events
        previous = self.env["oducustomer.delivery"].search(
            [("journey_id", "=", self.id), ("state", "=", "accepted")],
            order="step_sequence desc, id desc",
            limit=1,
        )
        return bool(
            previous
            and self.env["oducustomer.tracker"].search_count(
                [
                    ("delivery_id", "=", previous.id),
                    ("kind", "=", step["predicate"]),
                    ("hits", ">", 0),
                ],
                limit=1,
            )
        )


class Visit(models.Model):
    _name = "oducustomer.visit"
    _description = "Workflow path entry"
    _order = "position, id"

    journey_id = fields.Many2one(
        "oducustomer.journey", required=True, index=True, ondelete="cascade"
    )
    position = fields.Integer(string="Step", required=True)
    label = fields.Char(string="Step name", required=True)
    outcome = fields.Selection(
        [
            ("visited", "Visited"),
            ("updated", "Attributes set"),
            ("batch_done", "Batch completed"),
            ("query_empty", "No matching objects"),
            ("query_found", "Query result saved"),
            ("query_denied", "Object query access unavailable"),
            ("person_created", "Profile created"),
            ("person_updated", "Profile updated"),
            ("person_unchanged", "Profile unchanged"),
            ("missing_person", "Profile or external ID missing"),
            ("missing_email", "Missing or invalid creation email"),
            ("invalid_attributes", "Profile attributes are not an object"),
            ("segment_added", "Included in segment"),
            ("segment_removed", "Excluded from segment"),
            ("emitted", "Event recorded"),
            ("skipped", "Skipped"),
            ("yes", "Yes"),
            ("no", "No"),
            ("matched", "Condition met"),
            ("timeout", "Timed out"),
            ("routed", "Path selected"),
        ],
        required=True,
    )
    emitted_event_id = fields.Many2one(
        "oducustomer.event", string="Recorded event", ondelete="restrict"
    )
    branch_port = fields.Char(string="Published branch output", readonly=True)
    _branch_visits = models.Index(
        "(journey_id, position, branch_port) WHERE branch_port IS NOT NULL"
    )
    route_name = fields.Char(string="Selected path")
    destination = fields.Integer(string="Next step")
    _one_visit = models.Constraint(
        "UNIQUE(journey_id, position)", "This step has already been visited."
    )
