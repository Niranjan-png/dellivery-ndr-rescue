"""Ops login: one shared account, and a signed token that expires. No session table needed."""
import base64
import hashlib
import hmac
import time

HOURS = 12


def _sign(secret, text):
    return hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest()


def make_token(secret, user):
    body = base64.urlsafe_b64encode(f"{user}|{int(time.time()) + HOURS * 3600}".encode()).decode()
    return f"{body}.{_sign(secret, body)}"


def read_token(secret, token):
    """Returns the user name, or None if the token is forged or expired."""
    try:
        body, sig = token.split(".")
        if not secret or not hmac.compare_digest(sig, _sign(secret, body)):
            return None
        user, expires = base64.urlsafe_b64decode(body).decode().rsplit("|", 1)
        return user if int(expires) > time.time() else None
    except (ValueError, TypeError):
        return None


def same(a, b):
    return bool(b) and hmac.compare_digest(a.encode(), b.encode())
