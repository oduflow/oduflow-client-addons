"""Private, idempotent profile identification for scoped service integrations."""

import hashlib
import json

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .deploy.oducustomer_service.identify_contract import fingerprint, valid_address, valid_identify


class IdentifyGuard(models.Model):
    _name = "oducustomer.identify.guard"
    _description = "Profile identification lock"
    _log_access = False

    slot = fields.Integer(required=True)
    _one_slot = models.Constraint("UNIQUE(slot)", "Identification lock already exists.")


class IdentifyReceipt(models.Model):
    _name = "oducustomer.identify.receipt"
    _description = "Profile identification receipt"
    _log_access = False

    user_id = fields.Many2one("res.users", required=True, ondelete="restrict")
    request_key = fields.Char(required=True)
    digest = fields.Char(required=True)
    outcome = fields.Json(required=True)
    _once = models.Constraint("UNIQUE(user_id,request_key)", "Identification request already recorded.")

    @api.model
    def _apply_identify(self, rows):
        # The public batch method checks both the ingress and profile-writer
        # groups. Never pass RPC context (in particular default_* values) to sudo.
        self = self.with_context({})
        if any(not isinstance(row, dict) or set(row) - {"id", "body", "received"}
               or not isinstance(row.get("id"), str) or not 1 <= len(row["id"]) <= 200 for row in rows):
            raise ValidationError(self.env._("Invalid request batch."))
        valid = [valid_identify(row.get("body")) for row in rows]
        slots = set()
        for row, accepted in zip(rows, valid):
            if accepted:
                body = row["body"]
                identities = ["id:" + body["external_id"], f"key:{self.env.uid}:" + body["request_id"]]
                if body.get("email"):
                    identities.append("email:" + body["email"].lower())
                for identity in identities:
                    slots.add(int.from_bytes(hashlib.sha256(identity.encode()).digest()[:2], "big") % 4096)
        if slots:
            # Write a bounded set of guard rows in a deterministic order, including
            # for not-yet-created profiles. Concurrent writers at repeatable read
            # will retry on a new snapshot instead of claiming the same address.
            self.env.cr.execute("""
                INSERT INTO oducustomer_identify_guard(slot)
                SELECT slot FROM unnest(%s::integer[]) slot ORDER BY slot
                ON CONFLICT(slot) DO UPDATE SET slot=excluded.slot
            """, [sorted(slots)])
        results = []
        for row, accepted in zip(rows, valid):
            outcome = dict(status="rejected", result={"code": 400})
            if accepted:
                try:
                    with self.env.cr.savepoint():
                        outcome = self._identify_once(row["body"])
                except (ValidationError, AccessError, TypeError, ValueError):
                    outcome = dict(status="rejected", result={"code": 400})
            results.append(dict(id=row["id"], **outcome))
        return results

    def _identify_once(self, body):
        key = body["request_id"]
        digest = fingerprint(body)
        self.env.cr.execute("""
            SELECT digest,outcome FROM oducustomer_identify_receipt WHERE user_id=%s AND request_key=%s
        """, [self.env.uid, key])
        if prior := self.env.cr.fetchone():
            if prior[0] != digest:
                return dict(status="conflict", result={"code": 409})
            return prior[1]
        outcome = self._upsert_profile(body)
        self.env.cr.execute("""
            INSERT INTO oducustomer_identify_receipt(user_id,request_key,digest,outcome)
            VALUES(%s,%s,%s,%s::jsonb)
        """, [self.env.uid, key, digest, json.dumps(outcome)])
        return outcome

    def _upsert_profile(self, body):
        profiles = self.env["oducustomer.profile"].sudo()
        profiles.flush_model(["email", "external_id", "name", "attributes"])
        external = body["external_id"]
        email = body.get("email", "").lower()
        attrs = body.get("attributes", {})
        rejected = dict(status="rejected", result={"code": 422})
        if any(k.lower() in profiles._fields for k in attrs):
            return rejected
        self.env.cr.execute("""
            SELECT id,external_id,email FROM oducustomer_profile
             WHERE external_id=%s OR (%s <> '' AND lower(btrim(email))=%s)
             ORDER BY id LIMIT 2 FOR UPDATE
        """, [external, email, email])
        matches = self.env.cr.fetchall()
        if not matches:
            if not email:
                return rejected
            profiles.create(dict(
                external_id=external, email=email, name=body.get("name", external),
                attributes=attrs, subscribed=False, topic_ids=[], segment_ids=[],
            ))
            operation = "created"
        else:
            record_id, existing, address = matches[0]
            if (len(matches) != 1 or existing != external or not valid_address(address.strip())
                    or (email and email != address.strip().lower())):
                return rejected
            profile = profiles.browse(record_id)
            updates = {}
            if "name" in body and body["name"] != profile.name:
                updates["name"] = body["name"]
            if attrs:
                previous = profile.attributes
                if previous is False or previous is None:
                    previous = {}
                if not isinstance(previous, dict):
                    return rejected
                merged = previous | attrs
                if len(merged) > 1024 or len(json.dumps(merged, ensure_ascii=False).encode()) > 262144:
                    return rejected
                if fingerprint(merged) != fingerprint(previous):
                    updates["attributes"] = merged
            if updates:
                profile.write(updates)
            operation = "updated" if updates else "unchanged"
        return dict(status="applied", result={"operation": operation})
