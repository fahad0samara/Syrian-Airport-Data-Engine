import time
import json
from typing import Dict, Any, List
from pathlib import Path

from src.adapters.base import BaseSourceAdapter, classify_fetch_error
from src.adapters.gaca_portal import (
    GacaPortalError, fetch_gaca_payload, gaca_airport_url,
    payload_is_stale, save_html_snapshot,
)

OFFICIAL_PORTAL_CONFIGS = {
    "DAM": {
        "source_id": "gaca_fr24_dam",
        "name": "GACA portal (FR24-republished) — Damascus",
        "url": "https://gaca.gov.sy/ar/airports/dam",
        "filename": "gaca_fr24_dam_flights_raw.json",
    },
    "ALP": {
        "source_id": "gaca_fr24_alp",
        "name": "GACA portal (FR24-republished) — Aleppo",
        "url": "https://gaca.gov.sy/ar/airports/alp",
        "filename": "gaca_fr24_alp_flights_raw.json",
    },
    "KAC": {
        "source_id": "qamishliairport_official",
        "name": "Qamishli Airport Authority",
        "url": "https://qamishliairport.gov.sy/api/flights.php",
        "filename": "qamishliairport_official_flights_raw.json",
    },
    "DEZ": {
        "source_id": "gaca_fr24_dez",
        "name": "GACA portal (FR24-republished) — Deir ez-Zor",
        "url": "https://gaca.gov.sy/ar/airports/dez",
        "filename": "gaca_fr24_dez_flights_raw.json",
    }
}

class OfficialAirportAdapter(BaseSourceAdapter):
    """
    Adapter for official Syrian Civil Aviation aerodrome public operational boards.
    Collects live operational schedules, gate statuses, and aircraft assignments.
    """
    def __init__(self, airport_id: str):
        cfg = OFFICIAL_PORTAL_CONFIGS.get(airport_id.upper(), {})
        super().__init__(
            source_id=cfg.get("source_id", f"{airport_id.lower()}airport_official"),
            provider_name=cfg.get("name", f"{airport_id} Airport Authority"),
            source_type="official_portal",
            licensing="Official airport public flight board",
            supported_airports=[airport_id.upper()],
            data_nature="scheduled_and_operational",
            default_url=cfg.get("url")
        )
        self.airport_id = airport_id.upper()
        self.filename = cfg.get("filename", f"{airport_id.lower()}airport_official_flights_raw.json")

    def fetch_and_save(self) -> Dict[str, Any]:
        """
        Polls the official airport portal, handles retries, preserves snapshots,
        and logs the ingestion run. Never fabricates missing records.
        """
        start_t = time.time()
        url = self.default_url
        status_code, content, error = self.fetch_with_retry(url, timeout=15, max_retries=3)
        duration = round(time.time() - start_t, 2)

        if status_code == 200 and content:
            try:
                if gaca_airport_url(self.airport_id):
                    # Migrated portal: flights are embedded in the
                    # GACA Next.js page, not a JSON endpoint.
                    html = content.decode("utf-8", errors="replace")
                    save_html_snapshot(html, self.airport_id)
                    data = fetch_gaca_payload(
                        self.airport_id, lambda _url: html)
                    if payload_is_stale(data):
                        # GACA flags its own data stale: EMPTY, never
                        # a success that refreshes freshness.
                        self.record_failure(
                            self.airport_id,
                            "GACA payload meta.stale=true (stale_source)",
                            status_code, duration, direction="combined")
                        return {
                            "status": "EMPTY",
                            "airport_id": self.airport_id,
                            "records_fetched": 0,
                            "http_status": status_code,
                            "duration_seconds": duration,
                            "error": "GACA payload stale",
                            "error_category": "stale_source",
                        }
                else:
                    data = json.loads(content.decode("utf-8"))
                saved_path = self.save_raw_payload(
                    filename=self.filename,
                    data=data,
                    airport_id=self.airport_id,
                    source_url=url,
                    http_status=status_code,
                    duration_seconds=duration,
                    direction="combined"
                )
                flight_count = len(data.get("flights", [])) if isinstance(data, dict) else len(data)
                if flight_count == 0:
                    # Reachable but no flight data: EMPTY, never a
                    # misleading success (see base.save_raw_payload).
                    import logging
                    logging.getLogger(__name__).warning(
                        "Official portal %s returned 200 with no flights (EMPTY)", url)
                return {
                    "status": "SUCCESS" if flight_count > 0 else "EMPTY",
                    "airport_id": self.airport_id,
                    "records_fetched": flight_count,
                    "file_saved": str(saved_path),
                    "http_status": status_code,
                    "duration_seconds": duration,
                    "error": None
                }
            except GacaPortalError as ex:
                self.record_failure(self.airport_id, str(ex), status_code, duration, direction="combined")
                return {
                    "status": "FAILED",
                    "airport_id": self.airport_id,
                    "records_fetched": 0,
                    "http_status": status_code,
                    "duration_seconds": duration,
                    "error": str(ex),
                    "error_category": ex.error_category
                }
            except Exception as ex:
                self.record_failure(self.airport_id, f"JSON parse error: {ex}", status_code, duration, direction="combined")
                return {
                    "status": "FAILED",
                    "airport_id": self.airport_id,
                    "records_fetched": 0,
                    "http_status": status_code,
                    "duration_seconds": duration,
                    "error": f"JSON parse error: {ex}",
                    "error_category": "parse_error"
                }
        else:
            category = classify_fetch_error(status_code, error)
            message = error or f"HTTP {status_code}"
            if category == "endpoint_gone":
                message += " (endpoint gone: portal migrated, /api/flights.php no longer exists)"
            self.record_failure(self.airport_id, message, status_code, duration, direction="combined")
            return {
                "status": "FAILED",
                "airport_id": self.airport_id,
                "records_fetched": 0,
                "http_status": status_code,
                "duration_seconds": duration,
                "error": message,
                "error_category": category
            }
