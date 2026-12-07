"""Scoped workflow diagnostics. Relay committed records over the private claim RPC."""

import json
import logging
from uuid import uuid4

from odoo import fields

LOG = logging.getLogger("oducustomer.trace")
BATCH = 250


def emit(env, event, **details):
    row = dict(
        event=event,
        trace_id=uuid4().hex,
        observed_at=fields.Datetime.now().isoformat(),
        **{k: v for k, v in details.items() if v is not None},
    )
    line = json.dumps(row, separators=(",", ":"), ensure_ascii=True)
    LOG.info("OC_TRACE %s", line)
    cr = env.cr
    key = "oducustomer.trace.pending"
    pending = cr.precommit.data.get(key)
    if pending is None:
        pending = cr.precommit.data[key] = []

        def flush():
            lines = cr.precommit.data.pop(key, [])
            if lines:
                _insert(cr, lines)

        cr.precommit.add(flush)
    pending.append(line)
    if len(pending) >= BATCH:
        _insert(cr, pending)
        pending.clear()


def _insert(cr, lines):
    cr.execute(
        "INSERT INTO oducustomer_trace (line, queued_at) SELECT item, timezone('UTC', now()) FROM unnest(%s::text[]) item",
        [lines],
    )


def scoped(
    event, *, profile=None, campaign=None, journey=None, delivery=None, **details
):
    if delivery:
        profile, campaign, journey = (
            delivery.profile_id,
            delivery.campaign_id,
            delivery.journey_id,
        )
        details.update(delivery_id=delivery.id, step=delivery.step_sequence)
    if journey:
        profile, campaign = journey.profile_id, journey.campaign_id
        details["journey_id"] = journey.id
    if not (
        (campaign and campaign.trace_enabled) or (profile and profile.trace_enabled)
    ):
        return
    emit(
        (campaign or profile).env,
        event,
        profile_id=profile.id if profile else None,
        campaign_id=campaign.id if campaign else None,
        **details,
    )
