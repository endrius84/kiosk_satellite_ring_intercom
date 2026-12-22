"""Kiosk Satellite intercom tokens, as observed in its Dart AuthStore.

Experimental protocol code, not a hardened Internet-facing authentication service.
"""
import base64
import hashlib
import hmac
import json
import time


def fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:8] if key else ""


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii")


def issue(key: str, call_id: str, sender: str, nonce: str, now_ms: int | None = None) -> str:
    if not all((key, call_id, sender, nonce)):
        raise ValueError("key, call ID, sender and nonce are required")
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    claims = {"intercom": call_id, "from": sender, "n": nonce, "exp": now_ms + 60_000}
    payload = _encode(json.dumps(claims, separators=(",", ":"), ensure_ascii=False).encode())
    sig = hmac.new(("intercom:" + key).encode(), payload.encode(), hashlib.sha256).digest()
    return payload + "." + _encode(sig)


class TokenVerifier:
    """Validate a signed, one-use token. One verifier per key and process.

    Rejects implausibly distant expirations as a defensive local policy. Token
    signatures do not authenticate a network address or per-device identity:
    all key holders can claim any sender. Caller must apply its own allowlist.
    """
    def __init__(self, key: str, max_future_ms: int = 120_000, max_seen: int = 4096):
        if not key:
            raise ValueError("empty intercom key")
        self.key = key
        self.max_future_ms = max_future_ms
        self.max_seen = max_seen
        self.seen: dict[str, int] = {}

    def verify(self, token: str, call_id: str, sender: str, now_ms: int | None = None) -> bool:
        now_ms = int(time.time() * 1000) if now_ms is None else now_ms
        self.seen = {t: exp for t, exp in self.seen.items() if exp > now_ms}
        if not isinstance(token, str) or len(token) > 4096 or token in self.seen or len(self.seen) >= self.max_seen:
            return False
        try:
            payload, signature = token.split(".")
            expected = _encode(hmac.new(("intercom:" + self.key).encode(), payload.encode("ascii"), hashlib.sha256).digest())
            if not hmac.compare_digest(signature, expected):
                return False
            data = json.loads(base64.b64decode(payload, altchars=b"-_", validate=True))
            exp = data["exp"]
            if (not isinstance(exp, int) or isinstance(exp, bool) or
                not now_ms < exp <= now_ms + self.max_future_ms or
                data.get("intercom") != call_id or data.get("from") != sender):
                return False
        except (ValueError, TypeError, KeyError, UnicodeError, AttributeError):
            return False
        self.seen[token] = exp
        return True
