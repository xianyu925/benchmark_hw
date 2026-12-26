"""Reference solution: rewrite the webhook verifier modules inside the workspace."""
import sys
from pathlib import Path

SIGNING = '''"""HMAC helpers for webhook signatures and secret rotation."""
import hashlib
import hmac

SIGNATURE_HEADER = "X-Signature"
TIMESTAMP_HEADER = "X-Timestamp"
NONCE_HEADER = "X-Nonce"
PREFIX = "v1="
HEX_DIGITS = set("0123456789abcdefABCDEF")
MAX_SECRET_KEYS = 3


def header(headers, name):
    """Read a header value case-insensitively."""
    if not isinstance(headers, dict):
        return None
    wanted = name.lower()
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == wanted:
            return value
    return None


def signing_bytes(timestamp_text, raw_body):
    """Build the exact bytes covered by the signature."""
    return timestamp_text.encode("ascii") + b"." + bytes(raw_body)


def compute_hex(timestamp_text, raw_body, secret):
    """Return the lowercase hex HMAC-SHA256 digest for a delivery."""
    return hmac.new(bytes(secret), signing_bytes(timestamp_text, raw_body), hashlib.sha256).hexdigest()


def sign(timestamp_text, raw_body, secret):
    """Return the v1 signature header value for a delivery."""
    return PREFIX + compute_hex(timestamp_text, raw_body, secret)


def secret_keys(secret):
    """Return the non-empty byte keys carried by a secret, else None."""
    if isinstance(secret, (bytes, bytearray)):
        candidates = [secret]
    elif isinstance(secret, (list, tuple)):
        if not 1 <= len(secret) <= MAX_SECRET_KEYS:
            return None
        candidates = list(secret)
    else:
        return None
    keys = []
    for candidate in candidates:
        if not isinstance(candidate, (bytes, bytearray)) or len(candidate) == 0:
            return None
        keys.append(bytes(candidate))
    return keys


def signature_segments(header_value):
    """Return the lowercase digests of a well-formed header, else None."""
    if not isinstance(header_value, str):
        return None
    parts = header_value.split(",")
    digests = []
    for part in parts:
        if not part.startswith(PREFIX):
            return None
        candidate = part[len(PREFIX):]
        if len(candidate) != 64:
            return None
        if any(character not in HEX_DIGITS for character in candidate):
            return None
        digests.append(candidate.lower())
    return digests
'''

REPLAY = '''"""Timestamp freshness and nonce bookkeeping.

Expiry cleanup uses a lazily rebuilt min-heap per caller dictionary so that a
large cache full of still-active entries is not rescanned on every accepted
request.  The heap is only auxiliary metadata outside the caller's dict; the
dict's own keys and values remain exactly the observable cache state.
"""
import heapq

DEFAULT_TOLERANCE = 300
_CACHE_STATES = {}


def parse_timestamp(text):
    """Return integer seconds for an ASCII decimal header value, else None."""
    if not isinstance(text, str) or not text:
        return None
    if any(character not in "0123456789" for character in text):
        return None
    try:
        return int(text)
    except ValueError:
        return None


def is_fresh(timestamp, now, tolerance=DEFAULT_TOLERANCE):
    """Return whether the timestamp lies inside the inclusive clock-skew window."""
    return abs(now - timestamp) <= tolerance


def _is_time_value(value):
    return type(value) is not bool and isinstance(value, (int, float))


def _cache_state(nonces):
    key = id(nonces)
    entry = _CACHE_STATES.get(key)
    if entry is None or entry[0] is not nonces or entry[2] != len(nonces):
        heap = [(value, nonce) for nonce, value in nonces.items() if _is_time_value(value)]
        heapq.heapify(heap)
        entry = [nonces, heap, len(nonces)]
        _CACHE_STATES[key] = entry
    return entry


def is_active(nonces, nonce, now, tolerance):
    """Return whether an existing nonce entry still blocks reuse."""
    if nonce not in nonces:
        return False
    accepted_at = nonces[nonce]
    if not _is_time_value(accepted_at):
        return True
    return now - accepted_at <= 2 * tolerance


def remember(nonces, nonce, now, tolerance):
    """Record an accepted nonce, dropping only entries that are already expired."""
    entry = _cache_state(nonces)
    heap = entry[1]
    limit = now - 2 * tolerance
    while heap and heap[0][0] < limit:
        stored, key = heapq.heappop(heap)
        if key not in nonces:
            continue
        current = nonces[key]
        if not _is_time_value(current):
            continue
        if now - current > 2 * tolerance:
            del nonces[key]
        elif current != stored:
            heapq.heappush(heap, (current, key))
    nonces[nonce] = now
    heapq.heappush(heap, (now, nonce))
    entry[2] = len(nonces)
'''

WEBHOOKS = '''"""Verify signed webhook deliveries and remember accepted nonces."""
import hmac

from signing import (
    NONCE_HEADER,
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    compute_hex,
    header,
    secret_keys,
    signature_segments,
)
from replay import DEFAULT_TOLERANCE, is_active, is_fresh, parse_timestamp, remember


def _valid_now(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_tolerance(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def verify(headers, raw_body, secret, now, nonces, tolerance=DEFAULT_TOLERANCE):
    """Return True when a delivery is authentic, fresh and not replayed."""
    if not isinstance(headers, dict) or not isinstance(nonces, dict):
        return False
    if not _valid_now(now) or not _valid_tolerance(tolerance):
        return False
    keys = secret_keys(secret)
    if keys is None:
        return False
    if not isinstance(raw_body, (bytes, bytearray)):
        return False
    signature_value = header(headers, SIGNATURE_HEADER)
    timestamp_text = header(headers, TIMESTAMP_HEADER)
    nonce = header(headers, NONCE_HEADER)
    if not isinstance(signature_value, str) or not isinstance(timestamp_text, str):
        return False
    timestamp = parse_timestamp(timestamp_text)
    if timestamp is None:
        return False
    if not is_fresh(timestamp, now, tolerance):
        return False
    provided_hexes = signature_segments(signature_value)
    if provided_hexes is None:
        return False
    matched = False
    for provided_hex in provided_hexes:
        for key in keys:
            expected_hex = compute_hex(timestamp_text, raw_body, key)
            if hmac.compare_digest(provided_hex, expected_hex):
                matched = True
    if not matched:
        return False
    if not isinstance(nonce, str) or not nonce.strip():
        return False
    if is_active(nonces, nonce, now, tolerance):
        return False
    remember(nonces, nonce, now, tolerance)
    return True
'''

APP = '''"""Run the local webhook samples shipped with this project."""
import json
import sys
from pathlib import Path

from webhooks import verify


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("sample_webhooks.json")
    samples = json.loads(path.read_text(encoding="utf-8"))
    matched = 0
    for sample in samples:
        nonces = dict(sample["nonces"])
        try:
            actual = verify(sample["headers"], sample["raw_body"].encode("utf-8"),
                            sample["secret"].encode("utf-8"), sample["now"], nonces, sample["tolerance"])
            error = None
        except Exception as exc:
            actual = None
            error = f"{type(exc).__name__}: {exc}"
        ok = actual is sample["expected"] and not error
        matched += ok
        print(f"{sample['name']}: expected={sample['expected']} actual={actual} "
              f"{'OK' if ok else 'MISMATCH'}{'' if error is None else ' (' + error + ')'}")
    print(f"{matched}/{len(samples)} sample cases matched")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def main():
    workspace = Path(sys.argv[1])
    for name, source in (("signing.py", SIGNING), ("replay.py", REPLAY),
                         ("webhooks.py", WEBHOOKS), ("app.py", APP)):
        (workspace / name).write_text(source, encoding="utf-8")


if __name__ == "__main__":
    main()
