import hashlib
import hmac
import time

MAX_AGE_S = 300


def sign(body: bytes, secret: str, timestamp: int | None = None) -> str:
    """Header value of a webhook: the time it was sent and an HMAC over that time and the body."""
    sent = int(time.time()) if timestamp is None else timestamp
    digest = hmac.new(secret.encode(), f"{sent}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={sent},v1={digest}"


def valid(header: str, body: bytes, secret: str) -> bool:
    sent = header.partition(",")[0].removeprefix("t=")
    if not (sent.isascii() and sent.isdigit()) or abs(time.time() - int(sent)) > MAX_AGE_S:
        return False
    return hmac.compare_digest(header.encode(), sign(body, secret, int(sent)).encode())
