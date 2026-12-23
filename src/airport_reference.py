"""Canonical connected-airport reference (enrichment layer).

Loads reference/airport_reference.json, built by
scripts/build_airport_reference.py from OurAirports open data (public
domain) plus project-curated Arabic names. This layer never modifies flight
events or counts; it only resolves codes to a documented identity/point.
Unresolvable codes return None so callers can report them, never guess.
"""

import json
from functools import lru_cache
from pathlib import Path

REFERENCE_PATH = (
    Path(__file__).resolve().parent.parent / "reference" / "airport_reference.json"
)


class AirportReference:
    def __init__(self, payload):
        self.metadata = payload.get("metadata", {})
        self.airports = payload.get("airports", [])
        self._by_key = {}
        self._by_pair = {}
        self._by_iata = {}
        self._by_icao = {}
        for rec in self.airports:
            self._validate(rec)
            key = rec["airport_key"]
            if key in self._by_key:
                raise ValueError(f"Duplicate airport_key in reference: {key}")
            self._by_key[key] = rec
            self._by_iata[rec["iata_code"]] = rec
            self._by_icao[rec["icao_code"]] = rec
            for pair in rec.get("source_code_pairs", []):
                self._by_pair[(pair[0], pair[1])] = rec
            for alias in rec.get("aliases", []):
                self._by_iata.setdefault(alias, rec)

    @staticmethod
    def _validate(rec):
        lat, lon = rec.get("latitude"), rec.get("longitude")
        if not isinstance(lat, (int, float)) or not -90 <= lat <= 90:
            raise ValueError(f"Invalid latitude for {rec.get('airport_key')}: {lat}")
        if not isinstance(lon, (int, float)) or not -180 <= lon <= 180:
            raise ValueError(f"Invalid longitude for {rec.get('airport_key')}: {lon}")
        for field in ("airport_key", "iata_code", "icao_code", "name_en",
                      "name_ar", "city_en", "city_ar", "country_iso2"):
            if not rec.get(field):
                raise ValueError(f"Missing {field} for {rec.get('airport_key')}")
        if not rec.get("source", {}).get("license"):
            raise ValueError(f"Missing source license for {rec.get('airport_key')}")

    def resolve(self, iata, icao):
        """Resolve a source code pair; exact pair first (handles BUH/OTP)."""
        iata = (iata or "").strip().upper()
        icao = (icao or "").strip().upper()
        if (iata, icao) in self._by_pair:
            return self._by_pair[(iata, icao)]
        rec = self._by_iata.get(iata)
        if rec is not None and (not icao or rec["icao_code"] == icao
                                or iata in rec.get("aliases", [])):
            return rec
        return self._by_icao.get(icao)

    def get(self, airport_key):
        return self._by_key.get((airport_key or "").strip().upper())


@lru_cache(maxsize=1)
def load_reference(path=None):
    p = Path(path) if path else REFERENCE_PATH
    return AirportReference(json.loads(p.read_text(encoding="utf-8")))
