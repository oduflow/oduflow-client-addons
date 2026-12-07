"""Scoped workflow diagnostics. Relay committed records over the private claim RPC."""

import json
import logging
import sys
from datetime import datetime, timezone
from uuid import uuid4

from odoo import fields


LOG = logging.getLogger("oducustomer.trace")
BATCH = 250


def emit(env, event, *, method=None, **details):
    row = dict(
        event=event,
        origin="odoo",
        method=method or sys._getframe(1).f_code.co_qualname,
        trace_id=uuid4().hex,
        observed_at=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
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


def active(record, now=None):
    return bool(
        record
        and (
            record.trace_enabled
            or (
                record.trace_until
                and record.trace_until > (now or fields.Datetime.now())
            )
        )
    )


def smtp_context(delivery):
    profile, campaign = delivery.profile_id, delivery.campaign_id
    now = fields.Datetime.now()
    if not (active(profile, now) or active(campaign, now)):
        return {}
    context = {
        "trace": dict(
            profile_id=profile.id,
            campaign_id=campaign.id,
            journey_id=delivery.journey_id.id,
            step=delivery.step_sequence,
            delivery_id=delivery.id,
        )
    }
    if not (profile.trace_enabled or campaign.trace_enabled):
        deadline = max(d for d in (profile.trace_until, campaign.trace_until) if d)
        context["trace_until"] = int(deadline.replace(tzinfo=timezone.utc).timestamp())
    return context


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
    if not (active(campaign) or active(profile)):
        return
    emit(
        (campaign or profile).env,
        event,
        method=sys._getframe(1).f_code.co_qualname,
        profile_id=profile.id if profile else None,
        campaign_id=campaign.id if campaign else None,
        **details,
    )
