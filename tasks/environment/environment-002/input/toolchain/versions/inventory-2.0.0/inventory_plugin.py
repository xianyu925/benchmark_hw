"""Offline inventory plugin, legacy release 2.0.0 (API level 1)."""
NAME = "inventory"
VERSION = "2.0.0"
API_LEVEL = 1


def contract():
    return {"name": NAME, "version": VERSION, "api_level": API_LEVEL}
