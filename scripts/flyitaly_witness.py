#!/usr/bin/env python3
"""FlyItalyADSB second-witness sample for Damascus (OSDI) only.

One unauthenticated nightly-file call per day at most: the public
``airports.json`` (no key, no registration) is a rolling 7-day window,
so each day's derived extract is archived separately or the series is
lost.  The extract is a *partial observed sample* from a volunteer
receiver network -- never an airport total, never a coverage rate,
and never summed with this project's scheduled / commercially
observed / unconfirmed / marketing categories.

Licence separation: the derived witness files are CC BY-SA 4.0
(Flight data: FlyItalyADSB, flyitalyadsb.com) and live in their own
files under ``data/processed/flyitaly_*.json``.  They are NOT part of
the project's CC BY 4.0 derived data; see DATA_LICENSE.md.

Aleppo (OSAP) and Latakia (OSLK) absence from the source file is
recorded as ``no_witness_yet`` -- absence is not zero movements.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE_URL = "https://api.flyitalyadsb.com/api/airports.json"
WITNESS_NAME = "flyitaly_damascus_witness.json"
ARCHIVE_PREFIX = "flyitaly_archive_"
ATTRIBUTION = "Flight data: FlyItalyADSB (flyitalyadsb.com), CC BY-SA 4.0"
LICENSE = "CC BY-SA 4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
# Positive controls from the same file/query: dense airports whose
# non-zero rows prove a Damascus sample (or an Aleppo/Latakia absence)
# is a coverage fact, not a broken fetch.
CONTROL_ICAOS = ("OJAI", "LTFM")
NO_WITNESS = (
    {"icao": "OSAP", "iata": "ALP", "name_en": "Aleppo", "name_ar": "حلب"},
    {"icao": "OSLK", "iata": "LTK", "name_en": "Latakia", "name_ar": "اللاذقية"},
)


class WitnessError(RuntimeError):
    pass


def _counts(row: dict, key: str, days: list) -> list:
    values = row.get(key)
    if (not isinstance(values, list) or len(values) != len(days)
            or any(not isinstance(v, int) or isinstance(v, bool) or v < 0
                   for v in values)):
        raise WitnessError(f"{key} must be {len(days)} non-negative integers")
    return values


def build_witness(payload: dict, *, fetched_at: datetime) -> dict:
    """Validate the nightly payload and extract the Damascus sample.

    Raises WitnessError on anything that would make publishing the
    sample dishonest: no OSDI row, malformed days/counts, or a dead
    positive control (which would make absence/sparsity unmeasurable
    rather than a coverage fact)."""
    if not isinstance(payload, dict):
        raise WitnessError("payload is not a JSON object")
    days = payload.get("days")
    if (not isinstance(days, list) or not days
            or any(not isinstance(d, str) for d in days)):
        raise WitnessError("payload has no usable days list")
    for day in days:
        try:
            datetime.strptime(day, "%Y-%m-%d")
        except ValueError as exc:
            raise WitnessError(f"bad day {day!r}") from exc
    if days != sorted(set(days)):
        raise WitnessError("days are not strictly increasing")
    generated = payload.get("generated")
    if not isinstance(generated, (int, float)) or isinstance(generated, bool):
        raise WitnessError("payload has no generated timestamp")
    generated_at = datetime.fromtimestamp(generated, tz=timezone.utc)
    airports = payload.get("airports")
    if not isinstance(airports, dict) or "OSDI" not in airports:
        raise WitnessError("OSDI (Damascus) row absent from source file; "
                           "refusing to publish an empty witness as zero")
    row = airports["OSDI"]
    if row.get("country") != "SY" or row.get("iata") != "DAM":
        raise WitnessError("OSDI row identity mismatch "
                           f"(country={row.get('country')!r}, iata={row.get('iata')!r})")
    departures = _counts(row, "dep", days)
    arrivals = _counts(row, "arr", days)

    controls = {}
    for icao in CONTROL_ICAOS:
        crow = airports.get(icao)
        if not isinstance(crow, dict):
            raise WitnessError(f"positive control {icao} absent; sample unmeasurable")
        c_dep = _counts(crow, "dep", days)
        c_arr = _counts(crow, "arr", days)
        if sum(c_dep) == 0 or sum(c_arr) == 0:
            raise WitnessError(f"positive control {icao} is zero; fetch not trusted")
        controls[icao] = {
            "departures_observed_sample": sum(c_dep),
            "arrivals_observed_sample": sum(c_arr),
        }

    no_witness = []
    for airport in NO_WITNESS:
        present = airport["icao"] in airports
        no_witness.append({
            **airport,
            # Present in a future file would be a new fact to review,
            # not something this extractor silently starts publishing.
            "status": "present_in_source_needs_review" if present
                      else "no_witness_yet",
            "note_en": "No independent witness for this airport yet; "
                       "absence from the source file is not zero movements.",
            "note_ar": "لا شاهد مستقل لهذا المطار بعد؛ غيابه من ملف "
                       "المصدر ليس صفر حركة.",
        })

    method = payload.get("method") if isinstance(payload.get("method"), dict) else {}
    return {
        "dataset": "flyitaly_damascus_witness",
        "kind": "partial_observed_sample_not_airport_total",
        "airport": {"icao": "OSDI", "iata": "DAM",
                    "name_en": "Damascus", "name_ar": "دمشق"},
        "source": {
            "name": "FlyItalyADSB",
            "url": "https://flyitalyadsb.com/airports/damascus/",
            "file_url": SOURCE_URL,
            "attribution": ATTRIBUTION,
            "license": LICENSE,
            "license_url": LICENSE_URL,
            "independence_en": "Separate volunteer receiver network and "
                               "processing from Flightradar24; the same "
                               "ADS-B/MLAT broadcast signal. Network and "
                               "processing independence, not signal "
                               "independence.",
            "independence_ar": "شبكة مستقبِلات تطوعية ومعالجة منفصلتان عن "
                               "Flightradar24؛ الإشارة نفسها ADS-B/MLAT. "
                               "استقلال شبكة ومعالجة، لا استقلال إشارة.",
            "method": {k: method.get(k) for k in
                       ("ground_km", "low_km", "low_agl_ft", "source")
                       if k in method},
        },
        "generated_at": generated_at.isoformat(timespec="seconds")
                        .replace("+00:00", "Z"),
        "fetched_at": fetched_at.astimezone(timezone.utc)
                      .isoformat(timespec="seconds").replace("+00:00", "Z"),
        "period": {"start": days[0], "end": days[-1], "days": days},
        "daily": [
            {"date": day,
             "departures_observed_sample": dep,
             "arrivals_observed_sample": arr}
            for day, dep, arr in zip(days, departures, arrivals)
        ],
        # Direction-separated sample sums for the stated period only.
        # Deliberately NO combined movements total and NO coverage
        # percentage: the denominator (all Damascus movements) is
        # unknown, and arrivals are systematically under-observed.
        "departures_observed_sample": sum(departures),
        "arrivals_observed_sample": sum(arrivals),
        "arrivals_under_observed": True,
        "warnings_en": [
            "Partial observed sample from the FlyItalyADSB receiver "
            "network, not total Damascus movements.",
            "Arrivals are under-observed relative to departures in "
            "this sample; do not read the gap as a real surplus of "
            "departures.",
            "No coverage percentage is published: the true denominator "
            "is unknown.",
            "Never add this sample to scheduled, commercially "
            "observed, unconfirmed, or marketing-codeshare counts.",
        ],
        "warnings_ar": [
            "عيّنة مرصودة جزئية من شبكة مستقبِلات FlyItalyADSB، لا "
            "إجمالي حركة دمشق.",
            "الوصول ناقص الرصد قياساً بالمغادرات في هذه العيّنة؛ لا "
            "تُقرأ الفجوة فائضَ مغادرات حقيقياً.",
            "لا تُنشر نسبة تغطية: المقام الحقيقي غير معروف.",
            "لا تُجمع هذه العيّنة مع المجدول أو المرصود تجارياً أو "
            "غير المؤكد أو المشاركة التسويقية.",
        ],
        "positive_controls_same_file": controls,
        "no_witness_airports": no_witness,
        "license_notice": (
            "This file and its daily archives are derived from "
            "FlyItalyADSB data and are licensed CC BY-SA 4.0 "
            f"({ATTRIBUTION}). They are separate from this project's "
            "CC BY 4.0 derived data and must be shared alike."),
    }


def fetch_payload(url: str = SOURCE_URL, timeout: int = 60) -> dict:
    request = urllib.request.Request(
        url, headers={"User-Agent": "Syrian-Airport-Data-Engine witness "
                                    "(one nightly-file call per day)"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise WitnessError(f"source returned HTTP {response.status}")
        return json.loads(response.read().decode("utf-8"))


def write_witness(witness: dict, out_dir: Path) -> tuple[Path, Path]:
    """Write latest + dated archive.  The archive is the series: the
    source file only ever holds a rolling 7-day window."""
    out_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(witness, ensure_ascii=False, indent=1) + "\n"
    latest = out_dir / WITNESS_NAME
    archive = out_dir / f"{ARCHIVE_PREFIX}{witness['generated_at'][:10]}.json"
    for path in (latest, archive):
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    return latest, archive


def already_fetched_today(out_dir: Path, *, now: datetime) -> bool:
    """One call per day: skip if today's generated file is archived."""
    return (out_dir / f"{ARCHIVE_PREFIX}{now.date().isoformat()}.json").is_file()


def refresh(out_dir: Path, *, now: datetime | None = None,
            payload: dict | None = None) -> str:
    """Returns 'fetched', 'skipped' (already archived today)."""
    now = now or datetime.now(timezone.utc)
    if payload is None and already_fetched_today(out_dir, now=now):
        return "skipped"
    witness = build_witness(payload if payload is not None else fetch_payload(),
                            fetched_at=now)
    write_witness(witness, out_dir)
    return "fetched"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path,
                        default=ROOT / "data" / "processed")
    parser.add_argument("--input", type=Path, default=None,
                        help="read a saved airports.json instead of fetching")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s")
    try:
        payload = (json.loads(args.input.read_text(encoding="utf-8"))
                   if args.input else None)
        result = refresh(args.out_dir, payload=payload)
    except Exception as exc:  # visible failure, previous file stays dated
        print(f"flyitaly witness failed: {exc}", file=sys.stderr)
        return 1
    print(f"flyitaly witness: {result}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
