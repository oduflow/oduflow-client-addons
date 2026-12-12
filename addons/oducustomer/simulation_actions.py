"""Read-only data actions for a single simulated workflow participant."""

import hashlib
import json
from types import SimpleNamespace

from odoo import fields
from odoo.exceptions import AccessError, MissingError
from odoo.tools import email_normalize

from .journey_attributes import Journey


class SimulationActions:
    def data_action(self, step, position):
        kind = step["kind"]
        if kind in ("query", "collection"):
            return self._simulate_query(step["query"])
        if kind == "person":
            return self._simulate_person(step)
        if kind == "segment_update":
            return self._simulate_membership(step)
        if kind == "set_attributes":
            updates = self._assignment_values(step)
            if not updates:
                self.details.append(self.env._("No source values were available."))
                return "skipped"
            self._show_changes(self.journey, updates)
            self.journey.update(updates)
            return "updated"
        if kind == "send_event":
            return self._simulate_event(step)
        if kind == "batch":
            self.details.append(
                self.env._(
                    "Batch Update covers only the selected contact in this simulation."
                )
            )
            if not (self.profile.subscribed and self.in_segment(step["segment"])):
                self.details.append(
                    self.env._(
                        "The contact is unsubscribed or outside the target segment."
                    )
                )
            elif step["batch_action"] == "event":
                self._simulate_event(step)
            else:
                self._simulate_attributes(step, self.attrs)
            return "batch_done"
        raise ValueError(kind)

    def _assignment_values(self, step):
        # Use the runtime resolver against a snapshot. All rows read the state
        # on entry, even if an earlier row replaces their source attribute.
        snapshot = SimpleNamespace(
            attributes=self.journey,
            entry_event_id=SimpleNamespace(payload=self.event_payload),
            profile_id=SimpleNamespace(attributes=self.attrs),
        )
        return Journey._resolve_assignments(snapshot, step["assignments"])

    def _show_changes(self, previous, updates, removed=()):
        def display(value):
            if isinstance(value, (list, dict)):
                return self.env._("Items: %s", len(value))
            text = json.dumps(value, ensure_ascii=False)
            return text if len(text) <= 100 else text[:99] + "…"

        for key in [*updates, *removed]:
            before = display(previous[key]) if key in previous else "—"
            after = display(updates[key]) if key in updates else "—"
            self.details.append(f"{key} · {before} → {after}")

    def _simulate_person(self, step):
        if step["person_target"] == "current":
            return self._simulate_attributes(step, self.attrs)
        key = step["person_key"]
        value = self.event_payload.get(key) if step["person_target"] == "entry" else key
        if not isinstance(value, str) or not value.strip():
            self.details.append(self.env._("Missing external contact ID."))
            return "missing_person"
        if self.profile.external_id == value.strip():
            return self._simulate_attributes(step, self.attrs)
        target = self.env["oducustomer.profile"].search(
            [("external_id", "=", value.strip())], limit=1
        )
        self.details.append(
            self.env._(
                "Another contact is targeted. Its changes are excluded from this journey."
            )
        )
        if target:
            return self._simulate_attributes(step, target.attributes, participant=False)
        if step["email_source"] == "none":
            return "missing_person"
        address = step["person_email"]
        if step["email_source"] == "entry":
            address = self.event_payload.get(address)
        if not isinstance(address, str) or not email_normalize(address):
            self.details.append(
                self.env._("No valid email address for the new contact.")
            )
            return "missing_email"
        return "person_created"

    def _simulate_attributes(self, step, previous, participant=True):
        if previous is not False and not isinstance(previous, dict):
            return "invalid_attributes"
        previous = previous or {}
        updates = self._assignment_values(step)
        removed = [
            key
            for key, source in step["assignments"].items()
            if source["source"] == "remove" and key in previous
        ]
        result = previous | updates
        for key in removed:
            del result[key]
        if json.dumps(previous, sort_keys=True) == json.dumps(result, sort_keys=True):
            self.details.append(self.env._("Contact attributes are unchanged."))
            return "person_unchanged"
        if participant:
            self._show_changes(previous, updates, removed)
            self.attrs.update(updates)
            for key in removed:
                self.attrs.pop(key)
        return "person_updated"

    def _simulate_membership(self, step):
        segment = self.env["oducustomer.segment"].browse(step["segment"])
        if segment.kind != "manual":
            self.details.append(
                self.env._("Only manual segment membership can be changed.")
            )
            return "skipped"
        add = step["membership"] == "add"
        self.segments[segment.id] = add
        self.details.append(
            self.env._("Added to %s.", segment.name)
            if add
            else self.env._("Removed from %s.", segment.name)
        )
        if (
            not add
            and self.campaign.trigger == "segment"
            and self.campaign.exit_on_segment_leave
            and self.campaign.segment_id == segment
        ):
            self.exit_reason = self.env._("The contact left the entry segment.")
        return "segment_added" if add else "segment_removed"

    def _simulate_event(self, step):
        if step.get("event_profile") and step["event_profile"] != self.profile.id:
            self.details.append(
                self.env._(
                    "Event for another contact. It does not affect this journey."
                )
            )
        else:
            data = step.get("event_data")
            if data is None:
                data = self._assignment_values(step)
            self.emit(step["event_name"], data)
            self.details.append(self.env._("Simulated event: %s", step["event_name"]))
        return "emitted"

    def _simulate_query(self, query):
        steps = self.env["oducustomer.step"]
        if query.get("trigger_order"):
            # Never fall back to another order, or let a Set Attributes step
            # replace the immutable order ID from the scenario.
            order_id = self.trigger.get("id")
            if type(order_id) is not int or not 0 < order_id <= 2**31 - 1:
                order_id = 0
            query = dict(query, trigger_id=order_id)
        try:
            if query["company"] not in self.env.companies.ids:
                raise AccessError("Simulation query scope unavailable")
            if query["source"] == "event":
                rows, value = self._event_rows(steps, query)
            else:
                rows, value = self._object_rows(steps, query)
        except (AccessError, MissingError):
            self.exit_reason = self.env._(
                "The query is unavailable with the current access rights."
            )
            return "query_denied"
        updates = steps._query_attributes(query, rows, value)
        self.details.append(self.env._("Matching records returned: %s", len(rows)))
        self._show_changes(self.journey, updates)
        self.journey.update(updates)
        if query["source"] == "collection":
            self.attrs.update(updates)
        return "query_found" if rows else "query_empty"

    def _object_rows(self, steps, query):
        profile = SimpleNamespace(
            id=self.profile.id,
            partner_id=self.profile.partner_id,
            attributes=self.attrs,
        )
        event = SimpleNamespace(profile_id=profile, payload=self.event_payload)
        if query["user"] == self.env.uid:
            return steps._query_result(query, profile, event)
        # Compare bounded identities under both scopes. Never retrieve selected
        # values or order lines as the publisher on behalf of another marketer.
        steps._query_records(query)
        caller = dict(query, user=self.env.uid, fields=[*query["fields"], "id"])
        rows, value = steps._query_result(caller, profile, event)
        if not rows:
            # A hidden record and a missing record must look the same. Never
            # test an arbitrary order number/ID just under the publisher's rights.
            return rows, value
        ids_only = dict(
            query, fields=["id"], include_lines=False, include_currency=False
        )
        expected, _ = steps._query_result(ids_only, profile, event)
        if [row.pop("id") for row in rows] != [row["id"] for row in expected]:
            raise AccessError("Simulation query scope unavailable")
        return rows, value

    def _event_rows(self, steps, query):
        # Event queries include previous simulated actions and ignore records
        # later than the simulated clock. Retain the runtime's bounded sample.
        records = steps._query_records(dict(query, user=self.env.uid))
        domain = [("profile_id", "=", self.profile.id), ("create_date", "<=", self.now)]
        if query["event"]:
            domain.append(("name", "=", query["event"]))
        sample = query["order"] == "sample"
        direction = "asc" if query["order"] == "oldest" else "desc"
        matches = records.search(
            domain,
            order=f"create_date {direction}, id {direction}",
            limit=100 if sample else query["limit"],
        )
        if query["user"] != self.env.uid:
            steps._query_records(query).browse(matches.ids).check_access("read")
        candidates = matches.read(
            list(set(query["fields"]) | {"create_date"}), load=None
        )
        for index, event in enumerate(self.virtual_events, 1):
            if (
                event["at"] > self.now
                or query["event"]
                and event["name"] != query["event"]
            ):
                continue
            candidates.append(
                dict(
                    id=2**31 + index,
                    name=event["name"],
                    create_date=event["at"],
                    external_id=f"simulation-{index}",
                )
            )
        candidates.sort(
            key=lambda row: (
                fields.Datetime.to_datetime(row["create_date"]),
                row["id"],
            ),
            reverse=direction == "desc",
        )
        if sample:
            candidates = sorted(
                candidates[:100],
                key=lambda row: hashlib.sha256(
                    f"{query['seed']}/{self.profile.id}/{row['id']}".encode()
                ).digest(),
            )
        rows = []
        for record in candidates[: query["limit"]]:
            row = {key: record[key] for key in query["fields"]}
            if "create_date" in row:
                row["create_date"] = fields.Datetime.to_string(record["create_date"])
            if "external_id" in row and record["id"] > 2**31:
                self.details.append(
                    self.env._("Simulated events use temporary external IDs.")
                )
            rows.append(row)
        if query["mode"] == "first":
            return rows, rows[0][query["fields"][0]] if rows else None
        return rows, rows
