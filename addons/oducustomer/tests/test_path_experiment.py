from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from ..path_experiment import required_margin


@tagged("post_install", "-at_install")
class TestPathExperiment(TransactionCase):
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
        worker = (
            cls.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="path-experiment-worker",
                    name="Experiment worker",
                    group_ids=[
                        Command.set(
                            [
                                cls.env.ref("base.group_user").id,
                                cls.env.ref("oducustomer.group_worker").id,
                            ]
                        )
                    ],
                )
            )
        )
        cls.delivery = cls.env["oducustomer.delivery"].with_user(worker)
        cls.template = cls.env["oducustomer.template"].create(
            dict(name="Experiment mail", subject="Hello", body="<p>Hi</p>")
        )

    def experiment(self, people=0, **values):
        profiles = self.env["oducustomer.profile"].create(
            [
                dict(
                    name=f"Path {index}",
                    email=f"path-experiment-{index}@example.test",
                    external_id=f"path-experiment-{index}",
                    subscribed=True,
                )
                for index in range(people)
            ]
        )
        segment = self.env["oducustomer.segment"].create(
            dict(name="Path experiment", profile_ids=[Command.set(profiles.ids)])
        )
        campaign = self.env["oducustomer.campaign"].create(
            dict(
                name="Path experiment",
                segment_id=segment.id,
                step_ids=[
                    Command.create(
                        dict(
                            dict(
                                kind="experiment",
                                label="Activation trial",
                                success_event="activated",
                                attribution_days=2,
                                sequence=0,
                            ),
                            **values,
                        )
                    ),
                    Command.create(
                        dict(kind="email", template_id=self.template.id, sequence=1)
                    ),
                ],
            )
        )
        gate, mail = campaign.step_ids
        gate.route_ids = [
            Command.create(dict(name="Holdout", sequence=10, share=50, is_control=True)),
            Command.create(dict(name="Reward", sequence=20, share=50, target_id=mail.id)),
        ]
        return campaign, profiles

    def decide(self, holdout, reward, converted, minimum):
        """Run a matured automatic experiment and return its step."""
        now = fields.Datetime.now()
        campaign, people = self.experiment(
            holdout + reward,
            winner_mode="auto",
            minimum_profiles=minimum,
            enrollment_end=now + timedelta(days=1),
        )
        gate = campaign.step_ids[0]
        campaign.action_schedule()
        with patch.object(
            type(campaign.journey_ids),
            "_bucket",
            lambda journey, seed, member: 0 if member in people[:holdout].ids else 99,
        ):
            self.delivery.claim_batch()
        # Advance only this experiment's synthetic timeline.
        exposure = now - timedelta(days=4)
        campaign.journey_ids.visit_ids.filtered("experiment_route_id").exposed_at = (
            exposure
        )
        self.env.cr.execute(
            "UPDATE oducustomer_step SET enrollment_end=%s WHERE id=%s",
            [now - timedelta(days=1), gate.id],
        )
        for profile in people[holdout : holdout + converted]:
            reference = "converted-" + profile.external_id
            self.env["oducustomer.event"].track(
                profile.external_id, reference, "activated"
            )
            self.env.cr.execute(
                "UPDATE oducustomer_event SET create_date=%s WHERE external_id=%s",
                [exposure + timedelta(hours=1), reference],
            )
        self.env.invalidate_all()
        self.delivery.refresh_segments()
        self.assertFalse(gate.evaluated_at)
        self.delivery.refresh_segments()
        self.env.invalidate_all()
        self.assertTrue(gate.evaluated_at)
        return gate

    def test_decision_record_for_an_automatic_winner(self):
        gate = self.decide(holdout=4, reward=4, converted=4, minimum=4)
        holdout, reward = gate.route_ids
        self.assertEqual(gate.winner_route_id, reward)
        self.assertFalse(gate.winner_uid)
        self.assertEqual(gate.decision_evidence["result"], "winner")
        self.assertEqual(
            gate.decision_summary.splitlines(),
            [
                "The winning conversion rate cleared the required margin against every other path.",
                "Holdout · 0 of 4 converted (0.00%)",
                "Reward · 4 of 4 converted (100.00%)",
                "Reward vs Holdout · lead 100.00 pp · required > %.2f pp"
                % (100 * required_margin(4, 4, 2)),
            ],
        )
        results = gate.campaign_id.path_result_ids
        self.assertEqual(results.mapped("auto_state"), ["closed", "winner"])
        action = results[1].action_decision_details()
        self.assertEqual(
            (action["res_model"], action["res_id"], action["target"]),
            ("oducustomer.step", gate.id, "new"),
        )
        self.assertEqual(
            action["views"],
            [(self.env.ref("oducustomer.view_experiment_decision").id, "form")],
        )

    def test_decision_record_without_a_clear_leader(self):
        gate = self.decide(holdout=1, reward=1, converted=0, minimum=1)
        self.assertFalse(gate.winner_route_id)
        self.assertEqual(
            gate.decision_summary.splitlines(),
            [
                "The leading conversion rate did not clear the required margin against every other path.",
                "Holdout · 0 of 1 converted (0.00%)",
                "Reward · 0 of 1 converted (0.00%)",
                "Holdout vs Reward · lead 0.00 pp · required > %.2f pp"
                % (100 * required_margin(1, 1, 2)),
            ],
        )
        self.assertEqual(
            gate.campaign_id.path_result_ids.mapped("auto_state"), ["none", "none"]
        )

    def test_decision_record_for_a_short_sample(self):
        gate = self.decide(holdout=0, reward=1, converted=1, minimum=1)
        self.assertFalse(gate.winner_route_id)
        self.assertEqual(
            gate.decision_summary.splitlines(),
            [
                "At least one path fell short of the minimum sample.",
                "Holdout · 0 of 0 converted (—)",
                "Reward · 1 of 1 converted (100.00%)",
            ],
        )

    def test_evaluator_and_winner_fields_are_not_user_editable(self):
        campaign, _ = self.experiment()
        gate = campaign.step_ids[0]
        self.assertFalse(gate.decision_summary)
        now = fields.Datetime.now()
        for field, value, message in [
            ("check_after", now, "The experiment evaluator records the decision."),
            ("evaluated_at", now, "The experiment evaluator records the decision."),
            (
                "decision_evidence",
                {"result": "winner", "paths": {}},
                "The experiment evaluator records the decision.",
            ),
            (
                "winner_route_id",
                gate.route_ids[1].id,
                "Choose a winner from the published results.",
            ),
            ("winner_uid", self.env.uid, "Choose a winner from the published results."),
            ("winner_at", now, "Choose a winner from the published results."),
        ]:
            with self.subTest(field=field), self.assertRaises(
                ValidationError
            ) as error, self.env.cr.savepoint():
                gate.write({field: value})
            self.assertEqual(error.exception.args[0], message)
        self.env.invalidate_all()
        self.assertFalse(gate.winner_route_id or gate.evaluated_at)
        # Clearing the empty fields records no decision.
        gate.write(
            dict(
                check_after=False,
                evaluated_at=False,
                decision_evidence=False,
                winner_route_id=False,
                winner_uid=False,
                winner_at=False,
            )
        )
        self.assertFalse(gate.decision_summary)

    def test_holdout_has_no_destination(self):
        campaign, _ = self.experiment()
        gate, mail = campaign.step_ids
        routes = self.env["oducustomer.route"]
        treatment = routes.new(dict(step_id=gate.id, name="New", target_id=mail.id))
        treatment._onchange_is_control()
        self.assertEqual(treatment.target_id, mail)
        treatment.is_control = True
        treatment._onchange_is_control()
        self.assertFalse(treatment.target_id)

    def test_campaign_reports_automatic_experiments(self):
        campaign, _ = self.experiment()
        self.assertFalse(campaign.has_automatic_experiments)
        campaign.step_ids[0].winner_mode = "auto"
        self.assertTrue(campaign.has_automatic_experiments)
        campaign.step_ids[0].kind = "cohort"
        self.assertFalse(campaign.has_automatic_experiments)

    def test_winner_requires_a_published_experiment_path(self):
        campaign, _ = self.experiment()
        draft_route = campaign.step_ids[0].route_ids[1]
        row = self.env["oducustomer.path.result"].browse(draft_route.id)
        with self.assertRaises(UserError) as error:
            row.action_choose_winner()
        self.assertEqual(
            error.exception.args[0], "Choose a path in a published experiment."
        )
        campaign.action_schedule()
        row.invalidate_recordset()
        row.action_choose_winner()
        self.assertEqual(campaign.step_ids[0].winner_route_id, draft_route)
