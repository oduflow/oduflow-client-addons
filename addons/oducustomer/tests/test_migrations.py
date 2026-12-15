from datetime import date, datetime, timedelta
from itertools import count
from pathlib import Path

from odoo import Command
from odoo.modules.migration import VERSION_RE, exec_script
from odoo.modules.module import Manifest
from odoo.tests import TransactionCase, tagged
from odoo.tools import SQL
from odoo.tools.parse_version import parse_version

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
NOW = datetime(2024, 5, 6, 12, 0)
DAY1, DAY2, DAY3 = (date(2024, 1, day) for day in (1, 2, 3))


def noon(day):
    return datetime(day.year, day.month, day.day, 12, 0)


@tagged("post_install", "-at_install")
class TestMigrations(TransactionCase):
    """Run each upgrade script against the state its preceding version stored."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Keep the running service on the installed snapshot; this transaction
        # resolves the XML IDs to private fixtures.
        data = cls.env["ir.model.data"]
        queue = cls.env["oducustomer.tracking.queue"].create({})
        data.search(
            [("module", "=", "oducustomer"), ("name", "=", "tracking_queue")]
        ).res_id = queue.id
        config = cls.env["oducustomer.service.config"].create(
            {"public_url": "https://tracking.example.test"}
        )
        data.search(
            [("module", "=", "oducustomer"), ("name", "=", "service_config")]
        ).res_id = config.id
        cls.numbers = count(1)
        # Journeys are inserted in the shape of the old version, so publication
        # must not enroll anyone on its own.
        cls.segment = cls.env["oducustomer.segment"].create(dict(name="Legacy entry"))
        cls.template = cls.env["oducustomer.template"].create(
            dict(name="Legacy mail", subject="Hello", body="<p>Hi</p>")
        )
        cls.email = dict(kind="email", template_id=cls.template.id)
        cls.delay = dict(kind="wait", min_minutes=30, max_minutes=30)
        cls.window = dict(
            kind="window", window_zone="UTC", window_start="22:00", window_end="24:00"
        )

    # Fixtures

    def migrate(self, version, installed):
        """Execute a script the way the module upgrade does."""
        self.env.flush_all()
        exec_script(
            self.env.cr,
            installed,
            str(MIGRATIONS / version / "post-migrate.py"),
            "oducustomer",
            "post",
            version,
        )
        self.env.invalidate_all()

    def stamp(self, records, **columns):
        """Store values the current code no longer writes."""
        self.env.flush_all()
        for column, value in columns.items() if records else ():
            self.env.cr.execute(
                SQL(
                    "UPDATE %s SET %s=%s WHERE id IN %s",
                    SQL.identifier(records._table),
                    SQL.identifier(column),
                    value,
                    tuple(records.ids),
                )
            )
        self.env.invalidate_all()

    def stored(self, records, column):
        """Read a column without the ORM turning NULL into a default."""
        self.env.flush_all()
        self.env.cr.execute(
            SQL(
                "SELECT id, %s FROM %s WHERE id IN %s",
                SQL.identifier(column),
                SQL.identifier(records._table),
                tuple(records.ids),
            )
        )
        return dict(self.env.cr.fetchall())

    def assertStored(self, records, column, expected):
        """Compare a column of named records, keeping NULL apart from a value."""
        values = self.stored(self.env[next(iter(records.values()))._name].concat(records.values()), column)
        self.assertEqual({name: values[record.id] for name, record in records.items()}, expected)

    def profile(self):
        number = next(self.numbers)
        return self.env["oducustomer.profile"].create(
            dict(
                name=f"Legacy {number}",
                email=f"legacy-{number}@example.test",
                external_id=f"legacy-migration-{number}",
                subscribed=True,
            )
        )

    def campaign(self, *steps, **values):
        return self.env["oducustomer.campaign"].create(
            dict(
                dict(
                    name="Legacy",
                    segment_id=self.segment.id,
                    step_ids=[
                        Command.create(dict(step, sequence=n)) for n, step in enumerate(steps)
                    ],
                ),
                **values,
            )
        )

    def journey(self, campaign, position=0, state="waiting", **values):
        return self.env["oducustomer.journey"].create(
            dict(
                dict(
                    campaign_id=campaign.id,
                    profile_id=self.profile().id,
                    position=position,
                    state=state,
                    due=NOW,
                ),
                **values,
            )
        )

    def visit(self, journey, position, outcome="visited", **values):
        return self.env["oducustomer.visit"].create(
            dict(
                journey_id=journey.id,
                position=position,
                label=journey.campaign_id.revision[position - 1]["label"],
                outcome=outcome,
                **values,
            )
        )

    def routed(self, campaign, position, outcome="routed", **values):
        """A decision of one contact, recorded before its output was stored."""
        visit = self.visit(self.journey(campaign, position), position, outcome, **values)
        self.assertFalse(visit.branch_port)
        return visit

    def delivery(self, campaign, journey=None, **values):
        return self.env["oducustomer.delivery"].create(
            dict(
                dict(
                    campaign_id=campaign.id,
                    journey_id=journey.id if journey else False,
                    profile_id=journey.profile_id.id if journey else self.profile().id,
                    subject="Hello",
                    body="<p>Hi</p>",
                    due=NOW,
                ),
                **values,
            )
        )

    def ports(self, campaign, position):
        return {path["name"]: path["port"] for path in campaign.revision[position - 1]["routes"]}

    # Discovery

    def test_every_upgrade_script_is_reachable_and_exercised_here(self):
        current = parse_version(Manifest.for_addon("oducustomer")["version"])
        found = {}
        for folder in MIGRATIONS.iterdir():
            self.assertTrue(VERSION_RE.match(folder.name), folder.name)
            # A script above the manifest version would silently never run.
            self.assertLessEqual(parse_version(folder.name), current, folder.name)
            found[folder.name] = sorted(script.name for script in folder.iterdir() if script.suffix == ".py")
        self.assertEqual(
            found,
            dict.fromkeys(
                [
                    "20.0.1.1.0",
                    "20.0.1.2.0",
                    "20.0.1.3.0",
                    "20.0.1.4.0",
                    "20.0.1.36.0",
                    "20.0.1.39.0",
                    "20.0.1.57.0",
                    "20.0.1.59.0",
                ],
                ["post-migrate.py"],
            ),
        )

    def test_upgrade_recovers_what_the_engine_records_today(self):
        worker = (
            self.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="legacy-migration-worker",
                    name="Migration worker",
                    group_ids=[
                        Command.set(
                            [
                                self.env.ref("base.group_user").id,
                                self.env.ref("oducustomer.group_worker").id,
                            ]
                        )
                    ],
                )
            )
        )
        pro, other = self.profile(), self.profile()
        pro.attributes = {"plan": "pro"}
        self.env["oducustomer.event"].track(pro.external_id, "legacy-migration-reply", "replied")
        segment = self.env["oducustomer.segment"].create(
            dict(name="Live entry", profile_ids=[Command.set((pro | other).ids)])
        )
        c = self.campaign(
            dict(kind="branch", predicate="event", branch_event="visited"),
            dict(kind="split", split_key="plan"),
            dict(kind="cohort"),
            dict(kind="until"),
            self.email,
            segment_id=segment.id,
        )
        branch, split, cohort, reply, mail = c.step_ids
        branch.no_id = split
        split.write(
            dict(
                no_id=reply.id,
                route_ids=[Command.create(dict(name="Pro", value="pro", target_id=cohort.id))],
            )
        )
        cohort.route_ids = [
            Command.create(dict(name=name, share=50, target_id=reply.id)) for name in ("A", "B")
        ]
        reply.write(
            dict(yes_id=mail.id, rule_ids=[Command.create(dict(source="event", key="replied"))])
        )
        c.action_schedule()
        self.env["oducustomer.delivery"].with_user(worker).claim_batch()
        mailed = c.journey_ids.filtered(lambda j: j.profile_id == pro)
        waiting = c.journey_ids - mailed
        visits = c.journey_ids.visit_ids
        recorded = dict(
            branch_port=self.stored(visits, "branch_port"),
            parked_step=self.stored(c.journey_ids, "parked_step"),
        )
        # One contact took every decision up to the email, the other waits for a reply.
        self.assertEqual(
            mailed.visit_ids.mapped("branch_port"),
            ["no", self.ports(c, 2)["Pro"], self.ports(c, 3)[mailed.visit_ids[2].route_name], "matched", False],
        )
        self.assertEqual(waiting.visit_ids.mapped("branch_port"), ["no", "otherwise"])
        self.assertEqual(recorded["parked_step"], {mailed.id: 5, waiting.id: 4})
        self.assertEqual(
            (mailed.wait_event_queue_only, waiting.wait_event_queue_only), (False, True)
        )
        # The columns as an upgrade from the first version adds them.
        self.stamp(visits, branch_port=None)
        self.stamp(c.journey_ids, parked_step=None, wait_event_queue_only=None)

        for version in ("20.0.1.1.0", "20.0.1.2.0", "20.0.1.3.0", "20.0.1.4.0", "20.0.1.39.0"):
            self.migrate(version, "20.0.1.0.0")

        self.assertEqual(self.stored(visits, "branch_port"), recorded["branch_port"])
        self.assertEqual(self.stored(c.journey_ids, "parked_step"), recorded["parked_step"])
        self.assertEqual(
            (mailed.wait_event_queue_only, waiting.wait_event_queue_only), (False, True)
        )

    # 20.0.1.1.0: the step a contact is waiting at

    def test_1_1_0_parked_step_of_traced_journeys(self):
        c = self.campaign(self.delay, self.window, self.email, dict(kind="until"), self.email)
        pause, gate, first, reply, second = c.step_ids
        reply.write(
            dict(yes_id=second.id, rule_ids=[Command.create(dict(source="event", key="replied"))])
        )
        c.action_schedule()
        self.assertEqual(
            [step["kind"] for step in c.revision], ["wait", "window", "email", "until", "email"]
        )
        self.assertIn("label", c.revision[0])
        earlier, later = NOW - timedelta(hours=1), NOW + timedelta(hours=5)

        def at(position, state="waiting", visits=0, **values):
            journey = self.journey(c, position, state, **values)
            for number in range(1, visits + 1):
                waited = c.revision[number - 1]["kind"] == "until"
                self.visit(journey, number, "matched" if waited else "visited")
            self.stamp(journey, create_date=NOW - timedelta(hours=2), write_date=NOW)
            self.stamp(journey.visit_ids, create_date=earlier)
            return journey

        # The delay stored its visit and moved the cursor in one transaction.
        delayed = at(1, visits=1, due=NOW + timedelta(minutes=30))
        self.stamp(delayed.visit_ids, create_date=NOW)
        # A closed window rescheduled the journey later, without a visit.
        closed = at(1, visits=1, due=later)
        # A later write that scheduled nothing ahead is not an entry into the window.
        touched = at(1, visits=1, due=NOW - timedelta(minutes=10))
        condition = at(3, visits=3, due=NOW + timedelta(seconds=30), wait_deadline=later)
        sending = at(3, "sending", visits=3)
        self.delivery(c, sending, step_sequence=3, state="sending")
        review = at(5, "review", visits=5)
        self.delivery(c, review, step_sequence=3, state="accepted")
        self.delivery(c, review, step_sequence=5, state="failed")
        approval = at(3, "draft", visits=3)
        self.delivery(c, approval, step_sequence=3, state="draft")
        # The first email was accepted; nothing holds the contact before the next tick.
        released = at(3, visits=3)
        finished = at(5, "done", visits=5)
        left = at(1, "exit", visits=1, due=NOW + timedelta(minutes=30))
        self.stamp(left.visit_ids, create_date=NOW)
        journeys = dict(
            delayed=delayed, closed=closed, touched=touched, condition=condition,
            sending=sending, review=review, approval=approval, released=released,
            finished=finished, left=left,
        )
        self.stamp(c.journey_ids, parked_step=None)

        self.migrate("20.0.1.1.0", "20.0.1.0.0")

        self.assertStored(
            journeys,
            "parked_step",
            dict(
                delayed=1, closed=2, touched=1, condition=4, sending=3, review=5, approval=3,
                released=None, finished=None, left=None,
            ),
        )
        # The designer counts the recovered contacts on their cards.
        self.assertEqual(
            self.env["oducustomer.journey"].search_count(
                [("campaign_id", "=", c.id), ("parked_step", "=", 1)]
            ),
            2,
        )

    def test_1_1_0_condition_after_a_delay_and_batch(self):
        targets = self.env["oducustomer.segment"].create(dict(name="Legacy targets"))
        c = self.campaign(
            self.delay,
            dict(kind="until"),
            dict(
                kind="batch",
                batch_segment_id=targets.id,
                assignment_ids=[Command.create(dict(key="tier", value="gold"))],
            ),
            self.email,
        )
        pause, reply, update, mail = c.step_ids
        reply.write(
            dict(yes_id=update.id, rule_ids=[Command.create(dict(source="event", key="replied"))])
        )
        c.action_schedule()
        self.assertEqual([step["kind"] for step in c.revision], ["wait", "until", "batch", "email"])
        # The delay is the latest visit, but the condition already holds the contact.
        condition = self.journey(c, 1, wait_deadline=NOW + timedelta(hours=1))
        self.visit(condition, 1)
        batch = self.journey(c, 2, "batch")
        self.visit(batch, 1)
        self.visit(batch, 2, "matched", destination=3)
        self.stamp(c.journey_ids, parked_step=None)

        self.migrate("20.0.1.1.0", "20.0.1.0.0")

        self.assertStored(
            dict(condition=condition, batch=batch), "parked_step", dict(condition=2, batch=3)
        )

    def test_1_1_0_window_at_the_start(self):
        c = self.campaign(self.window, self.email)
        c.action_schedule()
        opening = NOW + timedelta(hours=10)
        parked = self.journey(c, due=opening)
        self.stamp(parked, create_date=NOW - timedelta(hours=1), write_date=NOW)
        # Enrolled but not processed yet: the window has not been evaluated.
        queued = self.journey(c, due=opening)
        self.stamp(queued, create_date=NOW, write_date=NOW)
        self.stamp(c.journey_ids, parked_step=None)

        self.migrate("20.0.1.1.0", "20.0.1.0.0")

        self.assertStored(
            dict(parked=parked, queued=queued), "parked_step", dict(parked=1, queued=None)
        )

    def test_1_1_0_parked_step_without_visit_history(self):
        c = self.campaign(self.delay, self.email, self.delay, self.email)
        c.action_schedule()
        # A linear workflow of delays and plain emails records no visits.
        self.assertNotIn("label", c.revision[0])
        journeys = dict(
            entered=self.journey(c, 0),
            first=self.journey(c, 1, due=NOW + timedelta(minutes=30)),
            between=self.journey(c, 2),
            second=self.journey(c, 3, due=NOW + timedelta(minutes=30)),
            sending=self.journey(c, 2, "sending"),
            finished=self.journey(c, 4, "done"),
        )
        self.delivery(c, journeys["between"], step_sequence=2, state="accepted")
        self.delivery(c, journeys["sending"], step_sequence=2, state="claimed")
        self.stamp(c.journey_ids, parked_step=None)

        self.migrate("20.0.1.1.0", "20.0.1.0.0")

        self.assertStored(
            journeys,
            "parked_step",
            dict(entered=None, first=1, between=None, second=3, sending=2, finished=None),
        )

    # 20.0.1.2.0: outputs of yes/no branches and Multi-Split

    def test_1_2_0_branch_outcomes_become_ports(self):
        c = self.campaign(dict(kind="branch", predicate="event", branch_event="visited"), self.email)
        c.step_ids[0].yes_id = c.step_ids[1]
        c.action_schedule()
        agreed = self.routed(c, 1, "yes", destination=2)
        declined = self.routed(c, 1, "no", destination=0)
        mailed = self.journey(c, 2, "sending")
        self.visit(mailed, 1, "yes", destination=2)
        sent = self.visit(mailed, 2)

        self.migrate("20.0.1.2.0", "20.0.1.1.0")

        self.assertEqual(
            (agreed | declined | mailed.visit_ids).mapped("branch_port"), ["yes", "no", "yes", False]
        )
        self.assertFalse(sent.branch_port)

    def test_1_2_0_split_paths_by_name_and_destination(self):
        c = self.campaign(dict(kind="split", split_key="plan"), self.email, self.email)
        split, first, second = c.step_ids
        split.write(
            dict(
                no_id=second.id,
                route_ids=[
                    Command.create(dict(name="Pro", value="pro", target_id=first.id)),
                    Command.create(dict(name="Team", value="team", target_id=second.id)),
                    Command.create(dict(name="All others", value="other", target_id=second.id)),
                    Command.create(dict(name="Churned", value="churned")),
                ],
            )
        )
        c.action_schedule()
        port = self.ports(c, 1)
        self.assertEqual(len(set(port.values())), 4)
        pro = self.routed(c, 1, route_name="Pro", destination=2)
        # A unique name decides even on the fallback's destination.
        team = self.routed(c, 1, route_name="Team", destination=3)
        churned = self.routed(c, 1, route_name="Churned", destination=0)
        # The fallback label as a Polish worker stored it; no published path has it.
        translated = self.routed(c, 1, route_name="Pozostali", destination=3)
        # A custom path named like the fallback, with its destination, is undecidable.
        ambiguous = self.routed(c, 1, route_name="All others", destination=3)

        self.migrate("20.0.1.2.0", "20.0.1.1.0")

        self.assertEqual(
            (pro | team | churned | translated | ambiguous).mapped("branch_port"),
            [port["Pro"], port["Team"], port["Churned"], "otherwise", False],
        )

    def test_1_2_0_split_fallback_with_its_own_destination(self):
        c = self.campaign(dict(kind="split", split_key="plan"), self.email, self.email)
        split, first, second = c.step_ids
        split.write(
            dict(
                no_id=second.id,
                route_ids=[
                    Command.create(dict(name="Pro", value="pro", target_id=first.id)),
                    Command.create(dict(name="All others", value="other", target_id=first.id)),
                ],
            )
        )
        c.action_schedule()
        port = self.ports(c, 1)
        named = self.routed(c, 1, route_name="All others", destination=2)
        fallback = self.routed(c, 1, route_name="All others", destination=3)
        pro = self.routed(c, 1, route_name="Pro", destination=2)
        finishing = self.campaign(dict(kind="split", split_key="plan"), self.email)
        finishing.step_ids[0].route_ids = [
            Command.create(dict(name="Pro", value="pro", target_id=finishing.step_ids[1].id))
        ]
        finishing.action_schedule()
        ended = self.routed(finishing, 1, route_name="All others", destination=0)
        continued = self.routed(finishing, 1, route_name="Pro", destination=2)

        self.migrate("20.0.1.2.0", "20.0.1.1.0")

        self.assertEqual(
            (named | fallback | pro).mapped("branch_port"),
            [port["All others"], "otherwise", port["Pro"]],
        )
        self.assertEqual(
            (ended | continued).mapped("branch_port"),
            ["otherwise", self.ports(finishing, 1)["Pro"]],
        )

    def test_1_2_0_leaves_other_decisions_to_later_versions(self):
        c = self.campaign(dict(kind="cohort"), self.email)
        gate, mail = c.step_ids
        gate.route_ids = [
            Command.create(dict(name=name, share=50, target_id=mail.id)) for name in ("A", "B")
        ]
        c.action_schedule()
        cohort = self.routed(c, 1, route_name="A", destination=2)

        self.migrate("20.0.1.2.0", "20.0.1.1.0")

        self.assertFalse(cohort.branch_port)

    # 20.0.1.3.0: outputs of Wait Until

    def wait_campaign(self):
        c = self.campaign(
            dict(kind="until"), dict(kind="until", wait_mode="paths"), self.email, self.email
        )
        single, paths, first, second = c.step_ids
        single.write(
            dict(
                yes_id=paths.id,
                no_id=second.id,
                rule_ids=[Command.create(dict(source="event", key="replied"))],
            )
        )
        paths.write(
            dict(
                no_id=second.id,
                route_ids=[
                    Command.create(
                        dict(
                            name="Replied",
                            sequence=1,
                            target_id=first.id,
                            rule_ids=[Command.create(dict(source="event", key="replied"))],
                        )
                    ),
                    # Named like the timeout and sharing its destination.
                    Command.create(
                        dict(
                            name="Timeout",
                            sequence=2,
                            target_id=second.id,
                            wait_kind="elapsed",
                            elapsed_minutes=30,
                        )
                    ),
                ],
            )
        )
        c.action_schedule()
        self.assertNotIn("wait_paths", c.revision[0])
        return c, {path["name"]: path["port"] for path in c.revision[1]["wait_paths"]}

    def test_1_3_0_wait_outcomes_become_ports(self):
        c, port = self.wait_campaign()
        self.assertEqual(c.revision[1]["timeout"], c.revision[1][port["Timeout"]])
        met = self.routed(c, 1, "matched", destination=2)
        expired = self.routed(c, 1, "timeout", destination=4)
        replied = self.routed(c, 2, "matched", route_name="Replied", destination=3)
        named = self.routed(c, 2, "matched", route_name="Timeout", destination=4)
        timeout = self.routed(c, 2, "timeout", destination=4)
        # A name that is not in the published revision cannot be attributed.
        unknown = self.routed(c, 2, "matched", route_name="Removed", destination=3)
        recorded = self.routed(c, 2, "timeout", destination=4)
        self.stamp(recorded, branch_port="kept")
        mailed = self.visit(self.journey(c, 3, "sending"), 3)

        self.migrate("20.0.1.3.0", "20.0.1.2.0")

        self.assertEqual(
            (met | expired | replied | named | timeout | unknown | recorded | mailed).mapped("branch_port"),
            ["matched", "timeout", port["Replied"], port["Timeout"], "timeout", False, "kept", False],
        )

    def test_1_3_0_only_reads_wait_until_visits(self):
        c = self.campaign(dict(kind="cohort"), self.email)
        gate, mail = c.step_ids
        gate.route_ids = [
            Command.create(dict(name=name, share=50, target_id=mail.id)) for name in ("A", "B")
        ]
        c.action_schedule()
        cohort = self.routed(c, 1, route_name="A", destination=2)

        self.migrate("20.0.1.3.0", "20.0.1.2.0")

        self.assertFalse(cohort.branch_port)

    # 20.0.1.4.0: outputs of cohorts and path experiments

    def test_1_4_0_cohort_paths_by_name(self):
        c = self.campaign(dict(kind="cohort"), self.email)
        gate, mail = c.step_ids
        # Both paths converge, so only the name tells them apart.
        gate.route_ids = [
            Command.create(dict(name=name, share=50, target_id=mail.id)) for name in ("A", "B")
        ]
        c.action_schedule()
        port = self.ports(c, 1)
        self.assertNotEqual(port["A"], port["B"])
        first = self.routed(c, 1, route_name="A", destination=2)
        second = self.routed(c, 1, route_name="B", destination=2)
        unknown = self.routed(c, 1, route_name="Removed", destination=2)
        recorded = self.routed(c, 1, route_name="A", destination=2)
        self.stamp(recorded, branch_port="kept")
        mailed = self.visit(self.journey(c, 2, "sending"), 2)

        self.migrate("20.0.1.4.0", "20.0.1.3.0")

        self.assertEqual(
            (first | second | unknown | recorded | mailed).mapped("branch_port"),
            [port["A"], port["B"], False, "kept", False],
        )

    def test_1_4_0_experiment_paths_by_assigned_route(self):
        c = self.campaign(
            dict(kind="experiment", label="Trial", success_event="activated", attribution_days=2),
            self.email,
        )
        gate, mail = c.step_ids
        gate.route_ids = [
            Command.create(dict(name="Holdout", sequence=10, share=50, is_control=True)),
            Command.create(dict(name="Reward", sequence=20, share=50, target_id=mail.id)),
        ]
        c.action_schedule()
        holdout, reward = gate.route_ids
        port = self.ports(c, 1)
        self.assertEqual(
            c.revision[0]["experiment_routes"], {port["Holdout"]: holdout.id, port["Reward"]: reward.id}
        )
        control = self.routed(
            c, 1, route_name="Holdout", destination=0, experiment_route_id=holdout.id
        )
        treated = self.routed(
            c, 1, route_name="Reward", destination=2, experiment_route_id=reward.id
        )
        rollout = self.routed(
            c, 1, route_name="Reward", destination=2, experiment_route_id=reward.id,
            is_rollout=True,
        )
        # Without the assignment only the published name remains.
        named = self.routed(c, 1, route_name="Holdout", destination=0)

        self.migrate("20.0.1.4.0", "20.0.1.3.0")

        self.assertEqual(
            (control | treated | rollout | named).mapped("branch_port"),
            [port["Holdout"], port["Reward"], port["Reward"], port["Holdout"]],
        )

    def test_1_4_0_leaves_split_and_wait_visits(self):
        c, _port = self.wait_campaign()
        waited = self.routed(c, 2, "matched", route_name="Replied", destination=3)
        split = self.campaign(dict(kind="split", split_key="plan"), self.email)
        split.step_ids[0].route_ids = [
            Command.create(dict(name="Pro", value="pro", target_id=split.step_ids[1].id))
        ]
        split.action_schedule()
        chosen = self.routed(split, 1, route_name="Pro", destination=2)

        self.migrate("20.0.1.4.0", "20.0.1.3.0")

        self.assertEqual((waited | chosen).mapped("branch_port"), [False, False])

    # 20.0.1.36.0: collections keep their single output

    def test_1_36_0_collections_lose_the_query_branch(self):
        catalog = self.env["oducustomer.collection"].create(dict(name="Legacy catalog"))
        collection = dict(kind="collection", collection_id=catalog.id, query_key="item")
        c = self.campaign(
            dict(kind="query", query_key="found", query_branch=True),
            dict(collection, query_branch=True),
            collection,
            dict(kind="query", query_key="other"),
            self.email,
        )
        query, flagged, plain, linear, mail = c.step_ids

        def outputs(step):
            return [port for port, _target in step._outputs(mail)]

        # The flag survived from the time this draft step was a query.
        self.assertEqual(outputs(flagged), ["query_found", "query_empty"])

        self.migrate("20.0.1.36.0", "20.0.1.35.0")

        self.assertEqual(c.step_ids.mapped("query_branch"), [True, False, False, False, False])
        self.assertEqual(outputs(query), ["query_found", "query_empty"])
        for step in (flagged, plain, linear):
            self.assertEqual(outputs(step), ["next"])

    # 20.0.1.39.0: waits that only depend on the event queue

    def test_1_39_0_marks_event_only_waits(self):
        c = self.campaign(dict(kind="until"), dict(kind="until"), self.email)
        event, attribute, mail = c.step_ids
        event.write(
            dict(
                yes_id=attribute.id,
                no_id=mail.id,
                rule_ids=[Command.create(dict(source="event", key="replied"))],
            )
        )
        attribute.write(
            dict(
                yes_id=mail.id,
                rule_ids=[Command.create(dict(source="profile", key="vip", comparison="exists"))],
            )
        )
        c.action_schedule()
        named = self.campaign(dict(kind="until", wait_mode="paths"), self.email)
        named.step_ids[0].route_ids = [
            Command.create(
                dict(
                    name="Replied",
                    sequence=1,
                    target_id=named.step_ids[1].id,
                    rule_ids=[Command.create(dict(source="event", key="replied"))],
                )
            ),
            Command.create(
                dict(
                    name="Later",
                    sequence=2,
                    target_id=named.step_ids[1].id,
                    wait_kind="elapsed",
                    elapsed_minutes=30,
                )
            ),
        ]
        named.action_schedule()
        deadline = NOW + timedelta(hours=1)
        journeys = dict(
            first=self.journey(c, 0, wait_deadline=deadline),
            second=self.journey(c, 0, wait_deadline=deadline),
            paths=self.journey(named, 0, wait_deadline=deadline),
            # Profile attributes change without an event.
            attribute=self.journey(c, 1, wait_deadline=deadline),
            # Not parked at the condition yet.
            entered=self.journey(c, 0),
            # The deadline of a contact who left is history.
            left=self.journey(c, 0, "exit", wait_deadline=deadline),
        )
        self.stamp(c.journey_ids | named.journey_ids, wait_event_queue_only=None)

        self.migrate("20.0.1.39.0", "20.0.1.38.0")

        self.assertStored(
            journeys,
            "wait_event_queue_only",
            dict(first=True, second=True, paths=True, attribute=None, entered=None, left=None),
        )

    # 20.0.1.57.0: one attempt row per known SMTP result

    def attempts(self, delivery):
        return [
            (a.number, a.started_at, a.ended_at, a.outcome, a.smtp_code, a.reason)
            for a in delivery.attempt_ids.sorted("number")
        ]

    def test_1_57_0_attempt_history_from_the_latest_result(self):
        c = self.campaign(self.email)
        c.action_schedule()
        claimed, finished = NOW, NOW + timedelta(seconds=7)
        sending = self.delivery(c, state="sending", claimed_at=claimed)
        accepted = self.delivery(
            c, state="accepted", claimed_at=claimed, finished_at=finished, smtp_retry_count=2
        )
        refused = self.delivery(
            c, state="failed", claimed_at=claimed, finished_at=finished, smtp_code=550,
            smtp_reason="5.1.1 User unknown", detail="Recipient refused",
        )
        broken = self.delivery(
            c, state="failed", claimed_at=claimed, finished_at=finished, detail="Connection reset"
        )
        blank = self.delivery(
            c, state="failed", claimed_at=claimed, finished_at=finished, detail="Connection reset"
        )
        self.stamp(blank, smtp_reason="")
        unknown = self.delivery(
            c, state="unknown", claimed_at=claimed, finished_at=finished, smtp_code=451,
            smtp_reason="4.3.0 Try again", smtp_retry_count=1,
        )
        retry = dict(smtp_retry_count=2, smtp_code=451, smtp_reason="4.7.1 Try later")
        pending = self.delivery(c, state="pending", **retry)
        # Claimed again: the timestamp belongs to the attempt that has not started.
        reclaimed = self.delivery(c, state="claimed", claimed_at=claimed, **dict(retry, smtp_code=499))
        skipped = self.delivery(c, state="skipped", detail="Unsubscribed", **dict(retry, smtp_code=400))
        untouched = (
            self.delivery(c, state="pending")
            | self.delivery(c, state="claimed", claimed_at=claimed)
            | self.delivery(c, state="skipped", detail="Unsubscribed")
            | self.delivery(c, state="draft")
            # A permanent code never schedules a retry.
            | self.delivery(c, state="pending", **dict(retry, smtp_code=500))
            | self.delivery(c, state="pending", smtp_retry_count=0, smtp_code=451)
        )
        self.assertFalse(c.delivery_ids.attempt_ids)

        self.migrate("20.0.1.57.0", "20.0.1.56.0")

        self.assertEqual(self.attempts(sending), [(1, claimed, False, "sending", 0, False)])
        self.assertEqual(self.attempts(accepted), [(3, claimed, finished, "accepted", 0, False)])
        self.assertEqual(
            self.attempts(refused), [(1, claimed, finished, "failed", 550, "5.1.1 User unknown")]
        )
        for delivery in broken | blank:
            self.assertEqual(
                self.attempts(delivery), [(1, claimed, finished, "failed", 0, "Connection reset")]
            )
        self.assertEqual(
            self.attempts(unknown), [(2, claimed, finished, "unknown", 451, "4.3.0 Try again")]
        )
        self.assertEqual(
            self.attempts(pending), [(2, False, False, "failed", 451, "4.7.1 Try later")]
        )
        self.assertEqual(
            self.attempts(reclaimed), [(2, False, False, "failed", 499, "4.7.1 Try later")]
        )
        self.assertEqual(
            self.attempts(skipped), [(2, False, False, "failed", 400, "4.7.1 Try later")]
        )
        self.assertFalse(untouched.attempt_ids)

    def test_1_57_0_keeps_recorded_attempts(self):
        c = self.campaign(self.email)
        c.action_schedule()
        started = NOW - timedelta(minutes=3)
        accepted = self.delivery(
            c, state="accepted", claimed_at=NOW, finished_at=NOW + timedelta(seconds=7)
        )
        pending = self.delivery(
            c, state="pending", smtp_retry_count=1, smtp_code=451, smtp_reason="4.7.1 Try later"
        )
        self.env["oducustomer.delivery.attempt"].create(
            [
                dict(delivery_id=accepted.id, number=1, started_at=started, ended_at=started,
                     outcome="accepted", smtp_code=250, reason="Queued"),
                dict(delivery_id=pending.id, number=1, started_at=started, ended_at=started,
                     outcome="failed", smtp_code=421, reason="4.4.5 Busy"),
            ]
        )

        # The current version already records these rows itself.
        self.migrate("20.0.1.57.0", "20.0.1.56.0")
        self.migrate("20.0.1.57.0", "20.0.1.56.0")

        self.assertEqual(self.attempts(accepted), [(1, started, started, "accepted", 250, "Queued")])
        self.assertEqual(self.attempts(pending), [(1, started, started, "failed", 421, "4.4.5 Busy")])

    # 20.0.1.59.0: the daily limit history of ramped broadcasts

    def broadcast(self, **values):
        if not self.segment.profile_ids:
            self.segment.profile_ids = [Command.link(self.profile().id)]
        broadcast = self.env["oducustomer.broadcast"].create(
            dict(
                dict(
                    name="Legacy ramp",
                    template_id=self.template.id,
                    segment_id=self.segment.id,
                    track_engagement=False,
                    daily_ramp=True,
                ),
                **values,
            )
        )
        broadcast.action_confirm()
        self.stamp(broadcast, state="sending", audience_size=3)
        return broadcast

    def attempt(self, broadcast, at, outcome="accepted", smtp_code=250):
        delivery = self.delivery(broadcast.campaign_id, state=outcome, claimed_at=at)
        self.env["oducustomer.delivery.attempt"].create(
            dict(delivery_id=delivery.id, number=1, started_at=at, outcome=outcome, smtp_code=smtp_code)
        )

    def history(self, broadcast):
        self.env.invalidate_all()
        return [
            (row.day, row.daily_limit, row.total, row.refused, row.next_limit, row.decision)
            for row in broadcast.ramp_history_ids.sorted("day")
        ]

    def forget_history(self, broadcasts):
        """The previous version kept the active day and the last decision on the broadcast."""
        broadcasts.ramp_history_ids.unlink()
        self.assertFalse(self.history(broadcasts))

    def test_1_59_0_history_of_broadcasts_in_progress(self):
        advanced, refused, unconfirmed, started = (self.broadcast() for _n in range(4))
        for broadcast in advanced | refused | unconfirmed | started:
            self.assertTrue(broadcast._reserve_send_slot(noon(DAY1)))
        self.attempt(advanced, noon(DAY1))
        self.attempt(refused, noon(DAY1), "failed", 451)
        for broadcast in advanced | refused | unconfirmed:
            self.assertTrue(broadcast._reserve_send_slot(noon(DAY2)))
        expected = [
            (advanced, [(DAY1, 500, 1, 0, 1000, "advance"), (DAY2, 1000, 0, 0, 0, "open")]),
            (refused, [(DAY1, 500, 1, 1, 500, "refusals"), (DAY2, 500, 0, 0, 0, "open")]),
            (unconfirmed, [(DAY1, 500, 0, 0, 500, "incomplete"), (DAY2, 500, 0, 0, 0, "open")]),
            (started, [(DAY1, 500, 0, 0, 0, "open")]),
        ]
        for broadcast, rows in expected:
            self.assertEqual(self.history(broadcast), rows)
        self.forget_history(advanced | refused | unconfirmed | started)

        self.migrate("20.0.1.59.0", "20.0.1.58.0")

        for broadcast, rows in expected:
            self.assertEqual(self.history(broadcast), rows)
        # Upgrading again neither duplicates nor reopens a day.
        self.migrate("20.0.1.59.0", "20.0.1.58.0")
        for broadcast, rows in expected:
            self.assertEqual(self.history(broadcast), rows)

    def test_1_59_0_history_at_the_target_limit(self):
        broadcast = self.broadcast(ramp_days=2)
        for day in (DAY1, DAY2):
            self.assertTrue(broadcast._reserve_send_slot(noon(day)))
            self.attempt(broadcast, noon(day))
        self.assertTrue(broadcast._reserve_send_slot(noon(DAY3)))
        retained = [(DAY2, 2000, 1, 0, 2000, "target"), (DAY3, 2000, 0, 0, 0, "open")]
        self.assertEqual(
            self.history(broadcast), [(DAY1, 500, 1, 0, 2000, "advance"), *retained]
        )
        self.forget_history(broadcast)

        self.migrate("20.0.1.59.0", "20.0.1.58.0")

        # Only the last decision and the active day were kept on the broadcast.
        self.assertEqual(self.history(broadcast), retained)

    def test_1_59_0_history_of_completed_and_unstarted_broadcasts(self):
        complete, single, unstarted = (self.broadcast() for _n in range(3))
        plain = self.broadcast(daily_ramp=False)
        for broadcast in complete | single:
            self.assertTrue(broadcast._reserve_send_slot(noon(DAY1)))
        self.attempt(complete, noon(DAY1))
        self.attempt(complete, noon(DAY1), "failed", 451)
        self.attempt(single, noon(DAY1))
        self.attempt(single, noon(DAY1), "failed", 421)
        self.assertTrue(complete._reserve_send_slot(noon(DAY2)))
        self.attempt(complete, noon(DAY2))
        self.assertTrue(plain._reserve_send_slot(noon(DAY1)))
        self.stamp(complete | single, state="complete")
        self.forget_history(complete | single | unstarted | plain)

        self.migrate("20.0.1.59.0", "20.0.1.58.0")

        self.assertEqual(
            self.history(complete),
            [(DAY1, 500, 2, 1, 500, "refusals"), (DAY2, 500, 1, 0, 0, "complete")],
        )
        self.assertEqual(self.history(single), [(DAY1, 500, 2, 1, 0, "complete")])
        self.assertFalse(self.history(unstarted | plain))

    def test_1_57_0_then_1_59_0_counts_the_final_day_from_deliveries(self):
        broadcast = self.broadcast()
        self.assertTrue(broadcast._reserve_send_slot(noon(DAY1)))
        campaign = broadcast.campaign_id
        self.delivery(
            campaign, state="accepted", claimed_at=noon(DAY1), finished_at=noon(DAY1)
        )
        self.delivery(
            campaign, state="failed", claimed_at=noon(DAY1), finished_at=noon(DAY1),
            smtp_code=451, smtp_reason="4.7.1 Try later", smtp_retry_count=3,
        )
        # The refusal of a retry in waiting lost its time and cannot be placed on a day.
        self.delivery(
            campaign, state="pending", smtp_code=451, smtp_reason="4.7.1 Try later", smtp_retry_count=1
        )
        self.stamp(broadcast, state="complete")
        self.forget_history(broadcast)
        self.assertFalse(campaign.delivery_ids.attempt_ids)

        self.migrate("20.0.1.57.0", "20.0.1.56.0")
        self.migrate("20.0.1.59.0", "20.0.1.58.0")

        self.assertEqual(self.history(broadcast), [(DAY1, 500, 2, 1, 0, "complete")])
