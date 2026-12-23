#!/usr/bin/env python3
"""Build reference/airport_reference.json from OurAirports open data.

Coordinates, English names, municipalities and ISO country codes come from the
OurAirports nightly CSV dump (https://ourairports.com/data/), which the
project releases to the public domain ("All data is released to the Public
Domain, and comes with no guarantee of accuracy or fitness for use").
Arabic names below are curated translations maintained in this repository
(review_status records that they are project-curated, not source data).

The set of airports is derived from the data itself: every connected-airport
code pair in data/processed/all_syrian_flight_events.csv plus the Syrian
registry in src/config.py. Nothing is invented: a code pair that cannot be
matched in OurAirports aborts the build loudly.

BUH/OTP identity case: the official Damascus board reported Bucharest as
IATA "BUH" / ICAO field "OTP" with the name "Aurel Vlaicu". BUH is the
Bucharest city code, OTP is the IATA code of Henri Coanda (LROP), and
Aurel Vlaicu is BBU/LRBS. The same Dan Air service appears from Aleppo as
OTP/LROP. We therefore resolve BUH/OTP to the OTP/LROP record and document
the alias; we do NOT plot Aurel Vlaicu, because the ICAO field and the
cross-airport evidence point to Henri Coanda. This is an identity decision
recorded in the reference (identity_notes), open to revision by the owner.
"""

import csv
import hashlib
import io
import json
import sys
import urllib.request
from datetime import date
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

AIRPORTS_CSV_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
COUNTRIES_CSV_URL = "https://davidmegginson.github.io/ourairports-data/countries.csv"
EVENTS_CSV = BASE_DIR / "data" / "processed" / "all_syrian_flight_events.csv"
OUTPUT = BASE_DIR / "reference" / "airport_reference.json"

# Curated Arabic names (project translations, not OurAirports data).
ARABIC = {
    "ADB": ("مطار عدنان مندريس الدولي", "إزمير", "تركيا"),
    "ALP": ("مطار حلب الدولي", "حلب", "سوريا"),
    "AMM": ("مطار الملكة علياء الدولي", "عمّان", "الأردن"),
    "AMS": ("مطار أمستردام سخيبول", "أمستردام", "هولندا"),
    "AUH": ("مطار زايد الدولي", "أبوظبي", "الإمارات العربية المتحدة"),
    "AYT": ("مطار أنطاليا", "أنطاليا", "تركيا"),
    "BER": ("مطار برلين براندنبورغ", "برلين", "ألمانيا"),
    "BGW": ("مطار بغداد الدولي", "بغداد", "العراق"),
    "CGN": ("مطار كولونيا بون", "كولونيا", "ألمانيا"),
    "CPH": ("مطار كوبنهاغن كاستروب", "كوبنهاغن", "الدنمارك"),
    "DAM": ("مطار دمشق الدولي", "دمشق", "سوريا"),
    "DEZ": ("مطار دير الزور", "دير الزور", "سوريا"),
    "DMM": ("مطار الملك فهد الدولي", "الدمام", "السعودية"),
    "DOH": ("مطار حمد الدولي", "الدوحة", "قطر"),
    "DUS": ("مطار دوسلدورف", "دوسلدورف", "ألمانيا"),
    "DXB": ("مطار دبي الدولي", "دبي", "الإمارات العربية المتحدة"),
    "EBL": ("مطار أربيل الدولي", "أربيل", "العراق"),
    "ESB": ("مطار أنقرة إيسنبوغا الدولي", "أنقرة", "تركيا"),
    "EVN": ("مطار زفارتنوتس الدولي", "يريفان", "أرمينيا"),
    "IST": ("مطار إسطنبول", "إسطنبول", "تركيا"),
    "JED": ("مطار الملك عبد العزيز الدولي", "جدة", "السعودية"),
    "KAC": ("مطار القامشلي", "القامشلي", "سوريا"),
    "KWI": ("مطار الكويت الدولي", "مدينة الكويت", "الكويت"),
    "LTK": ("مطار اللاذقية الدولي (باسل الأسد)", "اللاذقية", "سوريا"),
    "MCT": ("مطار مسقط الدولي", "مسقط", "عُمان"),
    "MJI": ("مطار معيتيقة الدولي", "طرابلس", "ليبيا"),
    "OTP": ("مطار بوخارست هنري كواندا الدولي", "بوخارست", "رومانيا"),
    "PMS": ("مطار تدمر", "تدمر", "سوريا"),
    "RUH": ("مطار الملك خالد الدولي", "الرياض", "السعودية"),
    "SAW": ("مطار إسطنبول صبيحة كوكجن الدولي", "إسطنبول", "تركيا"),
    "SHJ": ("مطار الشارقة الدولي", "الشارقة", "الإمارات العربية المتحدة"),
    "SVO": ("مطار موسكو شيريميتيفو الدولي", "موسكو", "روسيا"),
    "TIP": ("مطار طرابلس الدولي", "طرابلس", "ليبيا"),
    "VIE": ("مطار فيينا الدولي", "فيينا", "النمسا"),
}

# Source code pairs that resolve to a canonical record, with the reason.
ALIASES = {
    ("BUH", "OTP"): {
        "canonical_iata": "OTP",
        "identity_notes": (
            "Official Damascus board reported BUH (Bucharest city code) with "
            "ICAO field OTP and name 'Aurel Vlaicu' (BBU/LRBS). The same Dan "
            "Air service is reported from Aleppo as OTP/LROP (Henri Coanda). "
            "Resolved to OTP/LROP; Aurel Vlaicu is not plotted. Owner may "
            "revise this identity decision."
        ),
    },
}


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Syrian-Airport-Data-Engine reference builder"})
    with urllib.request.urlopen(req, timeout=60) as res:
        return res.read()


def main():
    from src.config import SYRIAN_AIRPORTS_REGISTRY

    pairs = set()
    with EVENTS_CSV.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            pairs.add((row["connected_airport_iata"].strip(),
                       row["connected_airport_icao"].strip()))
    syrian = {k: v for k, v in SYRIAN_AIRPORTS_REGISTRY.items() if v.get("iata_code")}
    for rec in syrian.values():
        pairs.add((rec["iata_code"], rec["icao_code"]))

    airports_raw = fetch(AIRPORTS_CSV_URL)
    countries_raw = fetch(COUNTRIES_CSV_URL)
    countries = {r["code"]: r["name"] for r in
                 csv.DictReader(io.StringIO(countries_raw.decode("utf-8")))}
    by_iata, by_icao = {}, {}
    all_rows = list(csv.DictReader(io.StringIO(airports_raw.decode("utf-8"))))
    for r in all_rows:
        if r["iata_code"]:
            by_iata.setdefault(r["iata_code"], []).append(r)
        if r["icao_code"]:
            by_icao[r["icao_code"]] = r
        if r["ident"]:
            by_icao.setdefault(r["ident"], r)

    def lookup(iata, icao):
        # Prefer an exact IATA+ICAO match, then ICAO, then unique IATA.
        cands = by_iata.get(iata, [])
        for r in cands:
            if r["icao_code"] == icao or r["ident"] == icao:
                return r
        if icao in by_icao:
            return by_icao[icao]
        if len(cands) == 1:
            return cands[0]
        # Closed airports (e.g. Tripoli TIP/HLLT) lose their iata/icao
        # fields in OurAirports but keep both codes in keywords. Match only
        # when BOTH codes appear as keyword tokens of a single record.
        for r in all_rows:
            tokens = {t.strip() for t in r["keywords"].split(",")}
            if iata in tokens and icao in tokens:
                return r
        return None

    records, unresolved = {}, []
    for iata, icao in sorted(pairs):
        alias = ALIASES.get((iata, icao))
        lookup_iata = alias["canonical_iata"] if alias else iata
        src = lookup(lookup_iata, "LROP" if alias else icao)
        if src is None:
            unresolved.append([iata, icao])
            continue
        key = src["iata_code"] or lookup_iata
        if key in records:
            records[key].setdefault("source_code_pairs", []).append([iata, icao])
            if alias:
                records[key]["aliases"] = sorted(set(
                    records[key].get("aliases", []) + [iata]))
                records[key]["identity_notes"] = alias["identity_notes"]
            continue
        name_ar, city_ar, country_ar = ARABIC.get(key, ("", "", ""))
        rec = {
            "airport_key": key,
            "iata_code": src["iata_code"] or key,
            "icao_code": src["icao_code"] or (icao if not alias else src["ident"]),
            "ourairports_type": src["type"],
            "name_en": src["name"],
            "name_ar": name_ar,
            "city_en": src["municipality"],
            "city_ar": city_ar,
            "country_iso2": src["iso_country"],
            "country_en": countries.get(src["iso_country"], ""),
            "country_ar": country_ar,
            "latitude": float(src["latitude_deg"]),
            "longitude": float(src["longitude_deg"]),
            "coordinate_system": "WGS84",
            "coordinate_role": "OurAirports airport reference point (as published)",
            "is_syrian_registry": key in syrian,
            "source_code_pairs": [[iata, icao]],
            "aliases": [iata] if alias else [],
            "identity_notes": alias["identity_notes"] if alias else "",
            "arabic_names_review_status": "project_curated_translation",
            "source": {
                "name": "OurAirports",
                "url": "https://ourairports.com/data/",
                "dataset_url": AIRPORTS_CSV_URL,
                "source_record_id": src["id"],
                "source_ident": src["ident"],
                "license": "Public domain (OurAirports terms of use); no accuracy guarantee",
            },
        }
        if key == "PMS" and src["icao_code"] != "OSPM":
            rec["identity_notes"] = (
                f"ICAO discrepancy: project registry uses OSPM, OurAirports "
                f"publishes {src['icao_code']}. Coordinates are OurAirports; "
                "owner to confirm the authoritative ICAO code."
            )
        if key in syrian:
            reg = syrian[key]
            rec["syrian_registry_coordinates"] = {
                "latitude": reg["latitude"], "longitude": reg["longitude"],
                "metadata_source": reg["metadata_source"],
            }
        records[key] = rec

    if unresolved:
        raise SystemExit(f"Unresolved code pairs (refusing to invent): {unresolved}")
    missing_ar = [k for k, v in records.items() if not v["name_ar"]]
    if missing_ar:
        raise SystemExit(f"Missing curated Arabic names: {missing_ar}")

    payload = {
        "metadata": {
            "title": "Canonical connected-airport reference",
            "generated_by": "scripts/build_airport_reference.py",
            "retrieved_at": date.today().isoformat(),
            "coordinate_source": "OurAirports nightly airports.csv",
            "coordinate_source_url": AIRPORTS_CSV_URL,
            "coordinate_license": "Public domain (OurAirports terms of use: "
                                  "'All data is released to the Public Domain, "
                                  "and comes with no guarantee of accuracy or "
                                  "fitness for use.')",
            "airports_csv_sha256": hashlib.sha256(airports_raw).hexdigest(),
            "countries_csv_sha256": hashlib.sha256(countries_raw).hexdigest(),
            "arabic_names": "Project-curated translations (not source data); "
                            "review status recorded per record.",
            "syrian_coordinates_note": "Syrian registry coordinates from "
                                       "src/config.py are kept per record as "
                                       "syrian_registry_coordinates; plotted "
                                       "points use OurAirports for one "
                                       "consistent source. Differences are "
                                       "sub-kilometre and documented, not hidden.",
            "record_count": len(records),
        },
        "airports": [records[k] for k in sorted(records)],
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    print(f"Wrote {OUTPUT} with {len(records)} records")
    for k in sorted(records):
        r = records[k]
        print(k, r["icao_code"], r["latitude"], r["longitude"], r["name_en"],
              "| pairs:", r["source_code_pairs"])


if __name__ == "__main__":
    main()
