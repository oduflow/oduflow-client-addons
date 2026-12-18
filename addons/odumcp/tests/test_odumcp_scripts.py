import json
import socket
import time
import uuid
from datetime import timedelta

import psycopg2
from odoo import Command, fields
from odoo.addons.odumcp.models import script_runner
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools import SQL


@tagged("post_install", "-at_install")
class TestOduMcpScripts(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        category = cls.env["res.partner.category"].create({"name": "MCP Script Test"})
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Script Target",
                "email": "script-target@example.com",
                "country_id": cls.env.ref("base.us").id,
                "category_id": [Command.set(category.ids)],
            }
        )
        cls.profile = cls.env["odumcp.profile"].create(
            {
                "name": "Script Test Profile",
                "code": "script_test_profile",
                "allow_scripts": True,
            }
        )
        cls.mcp_user = cls.env["res.users"].create(
            {
                "name": "Script MCP User",
                "login": "script-mcp-user@example.com",
                "group_ids": [
                    Command.set(
                        [
                            cls.env.ref("base.group_user").id,
                            cls.env.ref("base.group_partner_manager").id,
                        ]
                    )
                ],
            }
        )
        cls.mcp_user.write({"mcp_active": True, "mcp_profile_id": cls.profile.id})
        cls.access = cls.mcp_user.sudo()
        cls.manager = cls.env["res.users"].create(
            {
                "name": "Script MCP Manager",
                "login": "script-mcp-manager@example.com",
                "group_ids": [
                    Command.set(
                        [
                            cls.env.ref("base.group_user").id,
                            cls.env.ref("odumcp.group_mcp_manager").id,
                        ]
                    )
                ],
            }
        )
        cls.approver = cls.env["res.users"].create(
            {
                "name": "Script MCP Approver",
                "login": "script-mcp-approver@example.com",
                "group_ids": [
                    Command.set(
                        [
                            cls.env.ref("base.group_user").id,
                            cls.env.ref("odumcp.group_mcp_script_approver").id,
                        ]
                    )
                ],
            }
        )
        cls.service = cls.env["odumcp.service"]
        cls.Approval = cls.env["odumcp.approval"]

    def setUp(self):
        super().setUp()
        # The dry run opens its own cursor; in test mode it shares the test transaction.
        self.enterContext(self.registry_test_mode())

    # --- helpers ------------------------------------------------------------

    def _request(self, operation, params):
        return self.service.execute_request(
            self.access,
            operation,
            params,
            "00000000-0000-4000-8000-0000000000aa",
            remote_ip="127.0.0.1",
            user_agent="odoo-test",
        )

    def _preview(self, code, key, allow_failed=False):
        payload = {"code": code, "description": "Rename the test partner"}
        if allow_failed:
            payload["allow_failed_dry_run"] = True
        return self._request(
            "changes.preview",
            {"action": "script.run", "payload": payload, "idempotency_key": key},
        )

    def _approval(self, approval_id):
        return self.Approval.search([("request_uid", "=", approval_id)])

    def _rename_code(self, suffix="!"):
        return (
            "partner = env['res.partner'].browse(%s)\n"
            "partner.write({'name': partner.name + %r})\n"
            "print('renamed to', partner.name)\n"
            "result = {'id': partner.id, 'name': partner.name}\n"
        ) % (self.partner.id, suffix)

    def _approved_plan(self, code, key):
        body, status = self._preview(code, key)
        self.assertEqual(status, 200, body)
        approval = self._approval(body["data"]["approval_id"])
        approval.with_user(self.approver).action_approve()
        return approval

    def _partner_name(self):
        self.partner.invalidate_recordset()
        return self.partner.name

    # --- profile and static checks -----------------------------------------

    def test_profile_without_allow_scripts_is_refused(self):
        self.profile.allow_scripts = False
        body, status = self._preview(self._rename_code(), "script-disabled-01")
        self.assertEqual(status, 403, body)
        self.assertEqual(body["error"]["code"], "policy_denied")
        self.assertFalse(self.Approval.search([("idempotency_key", "=", "script-disabled-01")]))
        self.assertFalse(self.profile._capabilities()["features"]["scripts"])

    def test_sandbox_refuses_imports_and_transaction_names(self):
        for index, code in enumerate(
            (
                "import os\nprint(os.getcwd())",
                "env.cr.commit()",
                "env.registry.cursor()",
                "print(env.cr._cnx)",
                "print(().__class__)",
            )
        ):
            body, status = self._preview(code, "script-sandbox-%02d" % index)
            self.assertEqual(status, 422, (code, body))
            self.assertEqual(body["error"]["code"], "invalid_script", code)
        self.assertFalse(self.Approval.search([("idempotency_key", "=like", "script-sandbox-%")]))

    # --- dry run ------------------------------------------------------------

    def test_dry_run_captures_output_and_rolls_back(self):
        original = self.partner.name
        body, status = self._preview(self._rename_code(" (dry)"), "script-dry-run-01")
        self.assertEqual(status, 200, body)
        data = body["data"]
        self.assertEqual(data["action"], "script.run")
        self.assertEqual(data["risk_level"], "critical")
        dry_run = data["diff"][0]["dry_run"]
        self.assertEqual(dry_run["state"], "ok", dry_run)
        self.assertIn("renamed to %s (dry)" % original, dry_run["output"])
        self.assertEqual(dry_run["result"], {"id": self.partner.id, "name": original + " (dry)"})
        self.assertEqual(self._partner_name(), original)
        self.assertFalse(dry_run["read_only"])
        self.assertEqual(data["state"], "pending")
        approval = self._approval(data["approval_id"])
        self.assertFalse(approval.script_read_only)
        self.assertEqual(approval.dry_run_state, "ok")
        self.assertIn("renamed to", approval.dry_run_output_html)
        self.assertIn("browse(%s)" % self.partner.id, approval.script_code_html)
        self.assertIn("<pre", approval.script_code_html)

    def test_dry_run_never_commits_even_through_sql(self):
        original = self.partner.name
        code = (
            "env['res.partner'].browse(%s).write({'name': 'Committed?'})\n"
            "env.cr.execute('SELECT 1; COMMIT')\n"
        ) % self.partner.id
        body, status = self._preview(code, "script-commit-01")
        self.assertEqual(status, 422, body)
        self.assertEqual(body["error"]["code"], "script_dry_run_failed")
        dry_run = body["error"]["data"]["dry_run"]
        self.assertEqual(dry_run["state"], "failed")
        self.assertIn("Transaction control SQL", dry_run["error"])
        self.assertEqual(self._partner_name(), original)
        self.assertFalse(self.Approval.search([("idempotency_key", "=", "script-commit-01")]))

        body, status = self._preview(code, "script-commit-02", allow_failed=True)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "pending")
        self.assertEqual(self._approval(body["data"]["approval_id"]).dry_run_state, "failed")
        self.assertEqual(self._partner_name(), original)

    def test_cursor_guard_blocks_commit_and_rollback(self):
        cr = self.registry.cursor()
        try:
            guard = script_runner._CursorGuard(cr)
            guard.install()
            with self.assertRaises(script_runner.ScriptGuardViolation):
                cr.commit()
            with self.assertRaises(script_runner.ScriptGuardViolation):
                cr.rollback()
            with self.assertRaises(script_runner.ScriptGuardViolation):
                cr.execute("/* x */ ROLLBACK")
            cr.execute('SAVEPOINT "guard_test"')
            cr.execute('ROLLBACK TO SAVEPOINT "guard_test"')
            guard.uninstall()
            self.assertNotIn("commit", cr.__dict__)
            self.assertNotIn("execute", cr.__dict__)
        finally:
            cr.rollback()
            cr.close()

    def test_dry_run_times_out(self):
        self.env["ir.config_parameter"].set_int("odumcp.script_timeout_seconds", 1)
        started = time.monotonic()
        body, status = self._preview("while True:\n    pass\n", "script-timeout-01")
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(status, 422, body)
        self.assertEqual(body["error"]["data"]["dry_run"]["state"], "timeout")

        body, status = self._preview(
            "while True:\n    try:\n        pass\n    except Exception:\n        pass\n",
            "script-timeout-02",
        )
        self.assertEqual(body["error"]["data"]["dry_run"]["state"], "timeout")

    def test_dry_run_output_is_capped(self):
        self.env["ir.config_parameter"].set_int("odumcp.script_output_max_chars", 1000)
        body, status = self._preview(
            "for i in range(500):\n    print('line', i)\n", "script-cap-01"
        )
        self.assertEqual(status, 200, body)
        dry_run = body["data"]["diff"][0]["dry_run"]
        self.assertTrue(dry_run["output_truncated"])
        self.assertEqual(len(dry_run["output"]), 1000)

    def test_dry_run_blocks_network(self):
        script_runner._install_network_guard()
        blocked = []
        script_runner._STATE.network_guard = blocked
        try:
            with self.assertRaises(ConnectionRefusedError):
                socket.create_connection(("127.0.0.1", 9), timeout=1)
        finally:
            script_runner._STATE.network_guard = None
        self.assertEqual(blocked, ["127.0.0.1:9"])

    # --- read-only scripts ---------------------------------------------------

    def _read_code(self):
        return (
            "partner = env['res.partner'].browse(%s)\n"
            "print('partner is', partner.name)\n"
            "result = {'id': partner.id, 'name': partner.name}\n"
        ) % self.partner.id

    def test_read_only_script_still_waits_for_a_script_approver(self):
        self.profile.auto_approve_low_risk = True
        body, status = self._preview(self._read_code(), "script-readonly-01")
        self.assertEqual(status, 200, body)
        data = body["data"]
        self.assertEqual(data["state"], "pending")
        self.assertIn("Approve Scripts", data["next_step"])
        self.assertTrue(data["diff"][0]["dry_run"]["read_only"])
        approval = self._approval(data["approval_id"])
        self.assertTrue(approval.script_read_only)
        self.assertFalse(approval.executed_at)
        self.assertFalse(approval.result_json)

        body, _status = self._request("changes.execute", {"approval_id": data["approval_id"]})
        self.assertNotEqual(body.get("data", {}).get("state"), "executed", body)
        self.assertFalse(approval.executed_at)
        approval.with_user(self.approver).action_approve()
        body, status = self._request("changes.execute", {"approval_id": data["approval_id"]})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "executed")
        self.assertIn("partner is %s" % self.partner.name, body["data"]["result"]["output"])

    def test_advanced_sequence_is_not_read_only(self):
        sequence = self.env["ir.sequence"].create(
            {"name": "MCP dry run", "code": "odumcp.test.dry.run", "implementation": "standard"}
        )
        code = "print(env['ir.sequence'].sudo().next_by_code('odumcp.test.dry.run'))\n"
        body, status = self._preview(code, "script-readonly-06")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["diff"][0]["dry_run"]["state"], "ok")
        self.assertFalse(body["data"]["diff"][0]["dry_run"]["read_only"])
        self.assertTrue(sequence.exists())

    def test_session_and_blocking_sql_functions_are_refused(self):
        for index, query in enumerate(
            [
                "SELECT set_config('statement_timeout', '0', true)",
                "SELECT /* x */ pg_sleep(30)",
                "SELECT PG_SLEEP_FOR('1 minute')",
                "SELECT pg_advisory_lock(1)",
            ]
        ):
            started = time.monotonic()
            body, status = self._preview(
                "env.cr.execute(%r)\n" % query, "script-sqlfn-%02d" % index
            )
            self.assertLess(time.monotonic() - started, 10)
            self.assertEqual(status, 422, body)
            dry_run = body["error"]["data"]["dry_run"]
            self.assertEqual(dry_run["state"], "failed", query)
            self.assertIn("Session control and blocking SQL", dry_run["error"])

    def test_watchdog_cancels_a_blocking_statement(self):
        cr = self.registry.cursor()
        try:
            cancel = script_runner._connection_cancel(cr)
            self.assertTrue(cancel)
            watchdog = script_runner._Watchdog(1, cancel=cancel)
            started = time.monotonic()
            raised = None
            watchdog.start()
            try:
                cr.execute("SELECT pg_sleep(30)")
            except (psycopg2.Error, script_runner.ScriptTimeout) as exc:
                raised = exc
            finally:
                script_runner._stop_watchdog(watchdog)
            self.assertIsNotNone(raised)
            self.assertLess(time.monotonic() - started, 10)
            self.assertTrue(watchdog.fired)
        finally:
            cr.rollback()
            cr.close()

    def test_script_output_is_hidden_from_auditors(self):
        body, _status = self._preview(self._read_code(), "script-auditor-01")
        approval = self._approval(body["data"]["approval_id"])
        auditor = self.env["res.users"].create(
            {
                "name": "Script MCP Auditor",
                "login": "script-mcp-auditor@example.com",
                "group_ids": [
                    Command.set(
                        [
                            self.env.ref("base.group_user").id,
                            self.env.ref("odumcp.group_mcp_auditor").id,
                        ]
                    )
                ],
            }
        )
        as_auditor = approval.with_user(auditor)
        for name in ("dry_run_output_html", "script_output_html", "diff_json", "result_json"):
            with self.assertRaises(AccessError):
                as_auditor.read([name])
        self.assertNotIn("partner is", as_auditor.diff_yaml)
        self.assertIn("hidden", as_auditor.diff_yaml)
        self.assertEqual(as_auditor.read(["dry_run_state"])[0]["dry_run_state"], "ok")
        self.assertIn("partner is", approval.with_user(self.manager).diff_yaml)
        self.assertIn("partner is", approval.with_user(self.manager).dry_run_output_html)

    def test_raw_sql_write_is_not_read_only(self):
        original = self.partner.name
        code = (
            "env.cr.execute(\"UPDATE res_partner SET name = name || '?' WHERE id = %s\", [%s])\n"
            "print('updated')\n"
        ) % ("%s", self.partner.id)
        body, status = self._preview(code, "script-readonly-03")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "pending")
        self.assertFalse(body["data"]["diff"][0]["dry_run"]["read_only"])
        self.assertEqual(self._partner_name(), original)

    def test_postcommit_callback_is_not_read_only(self):
        code = "env.cr.postcommit.add(print)\nprint('queued')\n"
        body, status = self._preview(code, "script-readonly-04")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "pending")
        self.assertFalse(body["data"]["diff"][0]["dry_run"]["read_only"])

    def test_failed_read_only_dry_run_stays_pending(self):
        code = self._read_code() + "raise UserError('Stop here')\n"
        body, status = self._preview(code, "script-readonly-05", allow_failed=True)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "pending")
        self.assertFalse(body["data"]["diff"][0]["dry_run"]["read_only"])

    # --- approval -----------------------------------------------------------

    def test_script_is_never_auto_approved(self):
        self.profile.auto_approve_low_risk = True
        original = self.partner.name
        body, status = self._preview(self._rename_code(), "script-auto-01")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "pending")
        self.assertIn("Approve Scripts", body["data"]["next_step"])
        self.assertEqual(self._partner_name(), original)

    def test_only_script_approvers_can_approve(self):
        body, status = self._preview(self._rename_code(), "script-approve-01")
        self.assertEqual(status, 200, body)
        approval = self._approval(body["data"]["approval_id"])
        with self.assertRaises(AccessError):
            approval.with_user(self.manager).action_approve()
        self.assertEqual(approval.state, "pending")
        approval.with_user(self.approver).action_approve()
        self.assertEqual(approval.state, "approved")
        self.assertEqual(approval.approved_by, self.approver)

    # --- mass approval ------------------------------------------------------

    def _plain_plan(self):
        # A non-script plan created directly: mass approval only looks at action and state.
        return self.Approval.create(
            {
                "user_id": self.mcp_user.id,
                "profile_id": self.profile.id,
                "action": "record.update",
                "model_name": "res.partner",
                "payload_json": "{}",
                "payload_hash": "hash",
                "idempotency_key": str(uuid.uuid4()),
                "risk_level": "low",
                "summary": "Plain plan next to a script",
                "expires_at": fields.Datetime.now() + timedelta(hours=1),
            }
        )

    def _script_plan(self, key):
        body, status = self._preview(self._rename_code(), key)
        self.assertEqual(status, 200, body)
        return self._approval(body["data"]["approval_id"])

    def _open_mass_wizard(self, user, selection):
        action = selection.with_user(user).action_mass_approve()
        wizard = (
            self.env["odumcp.approval.mass"]
            .with_user(user)
            .with_context(action["context"])
            .create({})
        )
        return action["context"], wizard

    def test_script_approver_can_mass_approve_scripts(self):
        first = self._script_plan("script-mass-01")
        second = self._script_plan("script-mass-02")
        context, wizard = self._open_mass_wizard(self.approver, first | second)
        self.assertEqual(set(context["default_approval_ids"][0][2]), set((first | second).ids))
        self.assertEqual(context["default_skipped_count"], 0)
        self.assertEqual(context["default_skipped_script_count"], 0)
        self.assertEqual(wizard.script_count, 2)
        wizard.action_confirm()
        self.assertEqual(first.state, "approved")
        self.assertEqual(second.state, "approved")
        self.assertEqual(first.approved_by, self.approver)

    def test_manager_cannot_mass_approve_only_scripts(self):
        approval = self._script_plan("script-mass-03")
        with self.assertRaisesRegex(AccessError, "Approve Scripts"):
            approval.with_user(self.manager).action_mass_approve()
        self.assertEqual(approval.state, "pending")

    def test_mass_approve_mixed_selection_by_manager_skips_scripts(self):
        script = self._script_plan("script-mass-04")
        plain = self._plain_plan()
        context, wizard = self._open_mass_wizard(self.manager, script | plain)
        self.assertEqual(context["default_approval_ids"][0][2], plain.ids)
        self.assertEqual(context["default_skipped_count"], 1)
        self.assertEqual(context["default_skipped_script_count"], 1)
        self.assertEqual(wizard.script_count, 0)
        wizard.action_confirm()
        self.assertEqual(plain.state, "approved")
        self.assertEqual(script.state, "pending")

    def test_mass_approve_mixed_selection_by_approver(self):
        script = self._script_plan("script-mass-05")
        plain = self._plain_plan()
        context, wizard = self._open_mass_wizard(self.approver, script | plain)
        self.assertEqual(set(context["default_approval_ids"][0][2]), set((script | plain).ids))
        self.assertEqual(wizard.eligible_count, 2)
        self.assertEqual(wizard.script_count, 1)
        wizard.action_confirm()
        self.assertEqual(script.state, "approved")
        self.assertEqual(plain.state, "approved")
        self.assertEqual(script.approved_by, self.approver)

    def test_mass_confirm_rechecks_script_rights(self):
        # A wizard built without the filter still cannot approve scripts.
        script = self._script_plan("script-mass-06")
        plain = self._plain_plan()
        (script | plain).with_user(self.manager)._mass_moderate("approve")
        self.assertEqual(script.state, "pending")
        self.assertEqual(plain.state, "approved")

    def test_manager_can_reject_a_script(self):
        body, _status = self._preview(self._rename_code(), "script-reject-01")
        approval = self._approval(body["data"]["approval_id"])
        approval.with_user(self.manager).action_reject()
        self.assertEqual(approval.state, "rejected")

    # --- execution ----------------------------------------------------------

    def test_execution_commits_changes_and_runs_once(self):
        original = self.partner.name
        approval = self._approved_plan(self._rename_code(), "script-exec-01")
        body, status = self._request("changes.execute", {"approval_id": approval.request_uid})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "executed")
        result = body["data"]["result"]
        self.assertIn("renamed to %s!" % original, result["output"])
        self.assertEqual(result["result"]["name"], original + "!")
        self.assertEqual(self._partner_name(), original + "!")
        self.assertIn("renamed to", approval.script_output_html)

        body, status = self._request("changes.execute", {"approval_id": approval.request_uid})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "executed")
        self.assertEqual(self._partner_name(), original + "!")

    def test_failed_execution_rolls_back_and_keeps_traceback(self):
        original = self.partner.name
        code = (
            self._rename_code() + "if env.context.get('odumcp_script_dry_run') is None:\n"
            "    raise UserError('Stop here')\n"
        )
        approval = self._approved_plan(code, "script-fail-01")
        body, status = self._request("changes.execute", {"approval_id": approval.request_uid})
        self.assertEqual(status, 422, body)
        self.assertEqual(body["error"]["code"], "script_failed")
        self.assertIn("renamed to", body["error"]["data"]["output"])
        self.assertIn("Stop here", body["error"]["data"]["traceback"])
        self.assertEqual(approval.state, "failed")
        stored = json.loads(approval.result_json)
        self.assertEqual(stored["state"], "failed")
        self.assertIn("Stop here", stored["traceback"])
        self.assertEqual(self._partner_name(), original)

    def test_execution_refuses_changed_code(self):
        approval = self._approved_plan(self._rename_code(), "script-sha-01")
        payload = json.loads(approval.payload_json)
        payload["code"] = payload["code"].replace("print(", "print('tampered', ")
        payload_json = self.Approval._canonical_payload(payload)

        self.env.cr.execute(
            "UPDATE odumcp_approval SET payload_json = %s, payload_hash = %s WHERE id = %s",
            [payload_json, self.Approval._payload_digest(payload_json), approval.id],
        )
        approval.invalidate_recordset()
        original = self.partner.name
        body, status = self._request("changes.execute", {"approval_id": approval.request_uid})
        self.assertEqual(status, 409, body)
        self.assertEqual(body["error"]["code"], "integrity_error")
        self.assertEqual(approval.state, "failed")
        self.assertEqual(self._partner_name(), original)

    def test_execution_refused_after_scripts_are_disabled(self):
        approval = self._approved_plan(self._rename_code(), "script-off-01")
        self.profile.allow_scripts = False
        original = self.partner.name
        body, status = self._request("changes.execute", {"approval_id": approval.request_uid})
        self.assertEqual(status, 403, body)
        self.assertEqual(approval.state, "failed")
        self.assertEqual(self._partner_name(), original)

    def test_idempotent_replay_returns_the_same_plan(self):
        first, status = self._preview(self._rename_code(), "script-replay-01")
        self.assertEqual(status, 200, first)
        second, status = self._preview(self._rename_code(), "script-replay-01")
        self.assertEqual(status, 200, second)
        self.assertEqual(first["data"]["approval_id"], second["data"]["approval_id"])

    def test_sql_object_transaction_control_is_refused(self):
        cr = self.registry.cursor()
        try:
            guard = script_runner._CursorGuard(cr)
            guard.install()
            with self.assertRaises(script_runner.ScriptGuardViolation):
                cr.execute(SQL("SELECT 1; COMMIT"))
            guard.uninstall()
        finally:
            cr.rollback()
            cr.close()
