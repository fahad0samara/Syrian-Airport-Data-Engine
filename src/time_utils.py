"""Timestamp normalization helpers.

Extracted from src.api so the logic can be reused and tested without
importing the whole FastAPI application.
"""
from datetime import datetime, timezone
from typing import Optional


def normalize_timestamp_to_utc(ts_val) -> Optional[str]:
    """
    Normalizes a timestamp value (Unix seconds, Unix milliseconds, or ISO-8601 string)
    to normalized UTC ISO-8601 string: YYYY-MM-DDTHH:MM:SSZ.
    Returns None if missing, unparseable, or ambiguous (lacks timezone/offset evidence).
    """
    if ts_val is None or ts_val == "":
        return None
    s = str(ts_val).strip()
    if not s or s.lower() in ("none", "null"):
        return None
    try:
        if s.isdigit():
            v = int(s)
            if len(s) == 10:
                dt = datetime.fromtimestamp(v, tz=timezone.utc)
                return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            elif len(s) == 13:
                dt = datetime.fromtimestamp(v / 1000.0, tz=timezone.utc)
                return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            elif len(s) > 13:
                dt = datetime.fromtimestamp(v / 1000000.0, tz=timezone.utc)
                return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        elif s.replace(".", "", 1).isdigit() and s.count(".") == 1:
            v = float(s)
            if v > 1e11:
                v = v / 1000.0
            dt = datetime.fromtimestamp(v, tz=timezone.utc)
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError, OSError):
        pass
    try:
        clean_s = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean_s)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc)
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        # Naive timestamp without timezone: never infer UTC or Damascus
        # local time without source evidence.
        return None
    except ValueError:
        pass
    return None
