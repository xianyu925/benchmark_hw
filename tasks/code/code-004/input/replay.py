"""Timestamp freshness and nonce bookkeeping."""

DEFAULT_TOLERANCE = 300


def is_fresh(timestamp, now, tolerance=DEFAULT_TOLERANCE):
    """Return whether the timestamp is close enough to now."""
    return now - timestamp < tolerance


def seen(nonces, nonce):
    """Return whether the nonce is already present in the cache."""
    return nonce in nonces


def remember(nonces, nonce, now, tolerance=DEFAULT_TOLERANCE):
    """Record an accepted nonce and drop entries that are no longer useful."""
    for key, accepted_at in list(nonces.items()):
        if now - accepted_at > 2 * tolerance:
            del nonces[key]
    nonces[nonce] = now
