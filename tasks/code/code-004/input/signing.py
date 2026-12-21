"""HMAC helpers for webhook signatures."""
import hashlib
import hmac

SIGNATURE_HEADER = "X-Signature"
TIMESTAMP_HEADER = "X-Timestamp"
NONCE_HEADER = "X-Nonce"
PREFIX = "v1="


def header(headers, name):
    """Read a header value from the request headers."""
    return headers.get(name)


def payload(timestamp, raw_body):
    """Build the signed payload for a timestamp and request body."""
    return (timestamp + "." + raw_body).encode("utf-8")


def sign(timestamp, raw_body, secret):
    """Return the v1 signature header value for a request."""
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    digest = hmac.new(key, payload(timestamp, raw_body), hashlib.sha256).hexdigest()
    return PREFIX + digest


def matches(received, expected):
    """Return whether a received signature header matches the expected one."""
    return received == expected
