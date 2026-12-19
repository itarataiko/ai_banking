"""HMAC signatures for approved corrections, shared by the assistant and the core banking API."""

import hashlib
import hmac
import json
from typing import Any

HEADER = "X-Approval-Signature"


def canonical(body: dict[str, Any]) -> bytes:
    return json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()


def sign(secret: str, body: dict[str, Any]) -> str:
    return hmac.new(secret.encode(), canonical(body), hashlib.sha256).hexdigest()


def verify(secret: str, body: dict[str, Any], signature: str) -> bool:
    return hmac.compare_digest(sign(secret, body), signature)
