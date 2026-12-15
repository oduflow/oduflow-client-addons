from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSimulationStoredRevision(TransactionCase):
    """Simulation against a stored revision the current publisher would not write.

    A published revision is persisted JSON. The application offers no way to
    produce the rows below, so each test edits the stored document directly,
    as ``test_preexisting_email_revision_tracking`` does for a revision from an
    earlier version. They document that the read-only simulation rejects or
    neutralizes such a document instead of following it.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = (
            cls.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="stored-revision-marketer",
                    name="Stored revision",
                    group_ids=[
                        Command.set(
                            [
                                cls.env.ref("base.group_user").id,
                                cls.env.ref("oducustomer.group_marketer").id,
                            ]
                        )
                    ],
                )
            )
        )
        cls.person = cls.env["oducustomer.profile"].create(
            dict(
                name="Mira",
                email="stored-revision@example.test",
                external_id="stored-revision",
                subscribed=True,
            )
        )
        segment = cls.env["oducustomer.segment"].create(
            dict(name="Stored revision", profile_ids=[Command.link(cls.person.id)])
        )
        template = cls.env["oducustomer.template"].create(
            dict(name="Stored", subject="Hello", body="<p>Visible offer</p>")
        )
        cls.campaign = (
            cls.env["oducustomer.campaign"]
            .create(
                dict(
                    name="Stored revision",
                    segment_id=segment.id,
                    trigger="api",
                    step_ids=[
                        Command.create(
                            dict(kind="email", template_id=template.id, sequence=n)
                        )
                        for n in range(2)
                    ],
                )
            )
            .with_user(cls.user)
        )
        cls.campaign.action_schedule()

    def store(self, expression, *params):
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE oducustomer_campaign SET revision = %s WHERE id=%%s" % expression,
            [*params, self.campaign.id],
        )
        self.campaign.invalidate_recordset(["revision"])

    def simulate(self):
        return self.campaign.workflow_simulate(self.person.id, {})

    def assertRejected(self, message):
        with self.assertRaises(ValidationError) as error:
            self.simulate()
        self.assertEqual(error.exception.args[0], message)

    def test_revision_must_cover_the_saved_steps(self):
        self.assertEqual(self.simulate()["status"], "done")
        for expression in ("revision - 1", "'[]'::jsonb", "NULL"):
            self.store(expression)
            with self.subTest(revision=expression):
                self.assertRejected("Reload the workflow and check its saved steps.")

    def test_transition_must_move_forward_within_the_revision(self):
        for target in (0, 3):
            self.store("jsonb_set(revision, '{0,next}', %s::jsonb)", str(target))
            with self.subTest(next=target):
                self.assertRejected("Invalid published workflow transition.")
        self.store("jsonb_set(revision, '{0,next}', '2'::jsonb)")
        result = self.simulate()
        self.assertEqual(result["status"], "done")
        self.assertEqual(len(result["steps"]), 1)

    def test_stored_document_markup_is_not_previewed(self):
        self.store(
            "jsonb_set(revision, '{0,body}', to_jsonb(%s::text))",
            "<head><title>Internal</title><style>p{color:red}</style></head>"
            "<script>alert(1)</script><p>Visible <b>offer</b></p>",
        )
        first, second = self.simulate()["steps"]
        self.assertEqual(first["preview"], "Visible offer")
        self.assertEqual(second["preview"], "Visible offer")
