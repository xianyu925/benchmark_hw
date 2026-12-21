"""Offline inventory plugin, release 2.3.0 (API level 2)."""
NAME = "inventory"
VERSION = "2.3.0"
API_LEVEL = 2
CAPABILITIES = ("list", "reserve", "audit")


def contract():
    return {"name": NAME, "version": VERSION, "api_level": API_LEVEL,
            "capabilities": list(CAPABILITIES)}
