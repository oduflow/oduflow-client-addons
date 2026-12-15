from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    # The previous version retained only the active day and its preceding decision.
    for b in env["oducustomer.broadcast"].search([("daily_ramp", "=", True), ("ramp_day", "!=", False)]):
        if sample := b.ramp_sample:
            stage = b.ramp_stage - 1 if sample["decision"] == "advance" else b.ramp_stage
            b._save_ramp_day(sample["day"], b._stage_limit(stage), total=sample["total"],
                             refused=sample["refused"], next_limit=b.ramp_limit, decision=sample["decision"])
        if b.state == "complete":
            b._finish_ramp_history()
        else:
            b._save_ramp_day(b.ramp_day, b.ramp_limit, decision="open")
