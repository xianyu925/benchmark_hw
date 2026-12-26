"""Offline inventory plugin, preview release 2.3.1 (API level 3)."""
NAME = "inventory"
VERSION = "2.3.1"
API_LEVEL = 3
CAPABILITIES = ("list", "reserve", "audit", "stream")


def contract():
    return {"name": NAME, "version": VERSION, "api_level": API_LEVEL,
            "capabilities": list(CAPABILITIES)}
