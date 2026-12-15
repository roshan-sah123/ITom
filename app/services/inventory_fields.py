"""Validate optional source-reported inventory fields."""

import re


def source_text(value, limit):
    if not isinstance(value, str):
        return None
    value = value.strip().rstrip("\x00").strip()
    return value if value and len(value) <= limit and value.isprintable() else None


def source_email(value):
    if not isinstance(value, str):
        return None
    value = value.strip().rstrip("\x00").strip()
    if len(value) > 256 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
        return None
    return value if value.isprintable() else None


def source_device_type(*values):
    types = set()
    for value in values:
        if isinstance(value, str):
            value = value.strip().rstrip("\x00").strip().casefold()
            if value in ("server", "workstation"):
                types.add(value.title())
    return next(iter(types)) if len(types) == 1 else None
