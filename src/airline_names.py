"""Airline-name normalisation for counting distinct carriers.

Raw provider strings inflate the airline count: the same carrier
arrives as "AJet"/"Ajet", "Syrian Air"/"Syrian Airlines"/"SyrianAir",
"Fly Dubai"/"flydubai", "Kuwait Airline"/"Kuwait Airways", plus
non-airlines ("empty", "UN", blanks). Counting distinct raw strings
overstated the carrier count by roughly half. Names are normalised
(case/punctuation-insensitive, generic suffixes dropped, known
aliases folded) and non-airline placeholders excluded before any
"unique airlines" figure is published.
"""
import re

_NON_AIRLINES = {
    "", "empty", "un", "unknown", "none", "null", "n/a", "na", "-",
    "unitednations", "notavailable", "غيرمعروفة",
}

_ALIASES = {
    "syrianair": "syrian",
    "kuwaitairline": "kuwait",
}

_SUFFIXES = ("airlines", "airline", "airways", "airway", "aviation")


def normalize_airline_name(name):
    """Canonical carrier key, or None for non-airline placeholders."""
    if not name:
        return None
    key = re.sub(r"[^0-9a-z\u0600-\u06ff]+", "", str(name).strip().lower())
    if key in _NON_AIRLINES:
        return None
    key = _ALIASES.get(key, key)
    for suffix in _SUFFIXES:
        if key.endswith(suffix) and len(key) > len(suffix):
            key = key[: -len(suffix)]
            break
    key = _ALIASES.get(key, key)
    return key or None


def count_unique_airlines(names):
    """Distinct normalised carriers among raw provider name strings."""
    return len({k for k in (normalize_airline_name(n) for n in names) if k})
