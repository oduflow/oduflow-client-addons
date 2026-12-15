"""One strict JSON contract for the public intake and the private Odoo worker."""

import hashlib
import json
import math
import re

FIELDS = {"request_id", "external_id", "email", "name", "attributes"}
PRIVATE = re.compile(
    r"token|password|passwd|passphrase|secret|credential|session|authorization|bearer|"
    r"(api|private|access)[_-]?key|consent|subscri|opt[_-]?(in|out)", re.I,
)
RESERVED = {
    "name", "email", "external_id", "id", "attributes", "partner_id", "topic_ids",
    "segment_ids", "delivery_ids", "event_ids", "constructor", "prototype",
}


def fingerprint(body):
    encoded = json.dumps(body, separators=(",", ":"), sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def _text(value, length):
    return (isinstance(value, str) and 0 < len(value) <= length and value == value.strip()
            and value.isprintable())


def valid_address(address):
    if not _text(address, 254) or not address.isascii():
        return False
    local, _, domain = address.lower().partition("@")
    return bool(
        re.fullmatch(r"[a-z0-9._+-]{1,64}", local) and ".." not in local
        and not local.startswith(".") and not local.endswith(".")
        and re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*example\.test", domain)
    )


def valid_identify(body):
    if not isinstance(body, dict) or body.keys() - FIELDS:
        return False
    if not all(_text(body.get(k), 200) for k in ("request_id", "external_id")):
        return False
    if "name" in body and not _text(body["name"], 200):
        return False
    if "email" in body and not valid_address(body["email"]):
        return False
    attrs = body.get("attributes", {})
    if not isinstance(attrs, dict) or not (attrs or body.get("email") or body.get("name")):
        return False
    remaining = 256

    def valid(value, depth):
        nonlocal remaining
        remaining -= 1
        if depth > 6 or remaining < 0:
            return False
        if isinstance(value, dict):
            return len(value) <= 64 and all(
                isinstance(k, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", k)
                and k.lower() not in RESERVED and not PRIVATE.search(k) and valid(v, depth + 1)
                for k, v in value.items()
            )
        if isinstance(value, list):
            return len(value) <= 64 and all(valid(v, depth + 1) for v in value)
        if isinstance(value, str):
            return len(value) <= 4096 and "\x00" not in value and not re.search(r"[\ud800-\udfff]", value)
        if type(value) is int:
            return abs(value) < 2**53
        return value is None or type(value) is bool or (type(value) is float and math.isfinite(value))

    return valid(attrs, 0) and len(json.dumps(body, ensure_ascii=False).encode()) <= 32768
