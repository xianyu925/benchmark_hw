"""Verify signed webhook deliveries and remember accepted nonces."""
from signing import SIGNATURE_HEADER, TIMESTAMP_HEADER, NONCE_HEADER, header, matches, sign
from replay import DEFAULT_TOLERANCE, is_fresh, remember, seen


def verify(headers, raw_body, secret, now, nonces, tolerance=DEFAULT_TOLERANCE):
    """Return True when a delivery is authentic, fresh and not replayed."""
    signature = header(headers, SIGNATURE_HEADER)
    timestamp_text = header(headers, TIMESTAMP_HEADER)
    nonce = header(headers, NONCE_HEADER)
    if signature is None or timestamp_text is None or nonce is None:
        return False
    try:
        timestamp = int(timestamp_text)
    except (TypeError, ValueError):
        return False
    if not is_fresh(timestamp, now, tolerance):
        return False
    if seen(nonces, nonce):
        return False
    if nonce:
        remember(nonces, nonce, now, tolerance)
    expected = sign(timestamp_text, raw_body, secret)
    return matches(signature, expected)
