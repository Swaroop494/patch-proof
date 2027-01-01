"""Signed tokens: base64url(JSON claims) + "." + HMAC-SHA256 of that text."""

import base64
import hashlib
import hmac
import json
import time


class InvalidToken(Exception):
    pass


def _sign(body: str, secret: str) -> str:
    return hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()


def issue(user_id: int, secret: str, admin: bool = False, ttl_s: int = 3600) -> str:
    claims = {"sub": user_id, "admin": admin, "exp": int(time.time()) + ttl_s}
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode()
    return f"{body}.{_sign(body, secret)}"


def verify(token: str, secret: str) -> dict:
    body, _, signature = token.partition(".")
    if not hmac.compare_digest(signature.encode(), _sign(body, secret).encode()):
        raise InvalidToken("bad signature")
    claims = json.loads(base64.urlsafe_b64decode(body))
    if claims["exp"] <= time.time():
        raise InvalidToken("expired")
    return claims
