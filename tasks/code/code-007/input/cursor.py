"""Prototype cursor helper: base64-encoded array offset."""
import base64
import json


def encode_offset(offset):
    raw = json.dumps({"offset": offset}).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_offset(cursor):
    data = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8"))
    return int(data["offset"])
