"""Regression tests for the 2026-12-29 duplicate-key repair.

Live state at repair time (origin/master ad0eafaa, data/daily
85a63d6): 2,892 stored records, deduplication_uniqueness failing
with 12 duplicate keys. Roots: providers resolving IATA BB to the
phantom carrier Seaborne instead of Fly Erbil (6 duplicate legs,
10 Seaborne records in total), SyrianAir marketing vs Heston ACMI
operator on RB services (2), an invalid-format registration "XXB"
against YK-BAC with matching ICAO24 (FYC456), and 3 stored pairs
that already matched but were never re-examined existing-vs-
existing. Expected snapshot outcome: 2,892 -> 2,880 records,
physical 670 -> 662, scheduled 2,003 -> 1,999, unverified 185 and
marketing 34 unchanged, airlines 40 -> 39, quality 10/10.
"""
import copy
import sqlite3

import pytest

from src.normalizer import (
    evaluate_cross_source_match, deduplicate_with_audit,
    normalize_aviationstack, normalize_flightradar24,
    apply_phantom_carrier_exception,
)
from src.aggregator import (
    migrate_existing_duplicate_events, reconcile_monotonic_events,
    persist_all_to_database_and_exports,
)
from src.airline_names import count_unique_airlines
from src.quality_checker import run_quality_audit


def ev(**kw):
    base = {
        "event_id": kw.get("event_id", "ev_base"),
        "airport_id": kw.get("airport_id", "DAM"),
        "source": kw.get("source", "flightradar24"),
        "source_record_id": kw.get("source_record_id", "rec_1"),
        "movement_type": kw.get("movement_type", "arrival"),
        "airport_iata": kw.get("airport_id", "DAM"),
        "airport_icao": "OSDI",
        "connected_airport_iata": kw.get("connected_airport_iata", "EBL"),
        "connected_airport_icao": kw.get("connected_airport_icao", "ORER"),
        "connected_airport_name": kw.get("connected_airport_name", "Erbil"),
        "connected_country": "Iraq",
        "connected_city": "Erbil",
        "route_type": "international",
        "airline_name": kw.get("airline_name", "Fly Erbil"),
        "airline_iata": kw.get("airline_iata"),
        "airline_icao": kw.get("airline_icao"),
        "flight_number": kw.get("flight_number", "BB755"),
        "flight_date": kw.get("flight_date", "2026-12-23"),
        "local_operational_date": kw.get("flight_date", "2026-12-23"),
        "flight_status": kw.get("flight_status", "landed"),
        "scheduled_dep_time": kw.get("scheduled_dep_time", "2026-12-23T05:00:00Z"),
        "estimated_dep_time": None,
        "actual_dep_time": kw.get("actual_dep_time", "2026-12-23T04:59:20Z"),
        "scheduled_arr_time": kw.get("scheduled_arr_time", "2026-12-23T06:30:00Z"),
        "estimated_arr_time": None,
        "actual_arr_time": kw.get("actual_arr_time", "2026-12-23T06:13:19Z"),
        "raw_scheduled_dep_time": None,
        "raw_estimated_dep_time": None,
        "raw_actual_dep_time": None,
        "raw_scheduled_arr_time": None,
        "raw_estimated_arr_time": None,
        "raw_actual_arr_time": None,
        "aircraft_model": kw.get("aircraft_model", "A320"),
        "aircraft_registration": kw.get("aircraft_registration", "YI-EBL"),
        "aircraft_icao24": kw.get("aircraft_icao24", "72944C"),
        "record_nature": kw.get("record_nature", "physical_movement"),
        "operating_flight_number": kw.get(
            "operating_flight_number", kw.get("flight_number", "BB755")),
        "operating_carrier": kw.get(
            "operating_carrier", kw.get("airline_name", "Fly Erbil")),
        "observed_or_derived": "observed",
        "quality_flags": kw.get("quality_flags", "test"),
        "normalization_version": "2.1",
        "raw_json": "{}",
    }
    return base


def bb_pair():
    seaborne = ev(event_id="bbcanon", source="aviationstack+flightradar24",
                  source_record_id="as_bb755", airline_name="Seaborne",
                  airline_iata="BB", airline_icao="SBS")
    fly_erbil = ev(event_id="bbcanon_1867", source="flightradar24",
                   source_record_id="fr24_bb755", airline_name="Fly Erbil",
                   airline_icao="FBL", aircraft_model="Airbus A320-214")
    return seaborne, fly_erbil


# --- Phantom carrier: BB/EBL Seaborne -> Fly Erbil only -------------

def test_bb_seaborne_merges_with_fly_erbil_same_leg():
    seaborne, fly_erbil = bb_pair()
    res = evaluate_cross_source_match(seaborne, fly_erbil)
    assert res["can_merge"] is True
    events, _, _ = deduplicate_with_audit([dict(seaborne), dict(fly_erbil)])
    assert len(events) == 1
    # Capture dedup keeps the lead carrier; migration/ingestion
    # rename is asserted separately. No suffixed duplicate id.
    assert "_" not in events[0]["event_id"]


def test_phantom_rename_only_bb_ebl():
    seaborne, _ = bb_pair()
    assert apply_phantom_carrier_exception(seaborne) is True
    assert seaborne["airline_name"] == "Fly Erbil"
    assert seaborne["operating_carrier"] == "Fly Erbil"
    assert seaborne["airline_iata"] == "BB"
    assert seaborne["airline_icao"] == "FBL"
    assert "phantom_carrier_seaborne_renamed_fly_erbil" in seaborne["quality_flags"]

    # Same phantom name on another prefix or route: untouched.
    other_prefix = ev(flight_number="XX100", airline_name="Seaborne")
    assert apply_phantom_carrier_exception(other_prefix) is False
    assert other_prefix["airline_name"] == "Seaborne"
    other_route = ev(airline_name="Seaborne", connected_airport_iata="DXB",
                     connected_airport_icao="OMDB")
    assert apply_phantom_carrier_exception(other_route) is False
    missing_icao = ev(airline_name="Seaborne", connected_airport_icao=None)
    assert apply_phantom_carrier_exception(missing_icao) is False


def test_seaborne_still_conflicts_outside_exception():
    # BB/EBL Seaborne against a genuinely different carrier.
    seaborne, _ = bb_pair()
    turkish = ev(event_id="tk", airline_name="Turkish Airlines")
    res = evaluate_cross_source_match(seaborne, turkish)
    assert res["can_merge"] is False
    assert res["match_status"] == "CONFLICT_CARRIER"
    # Seaborne on a non-EBL route against Fly Erbil.
    seaborne_dxb = ev(airline_name="Seaborne", connected_airport_iata="DXB",
                      connected_airport_icao="OMDB")
    fly_dxb = ev(event_id="f2", connected_airport_iata="DXB",
                 connected_airport_icao="OMDB")
    res = evaluate_cross_source_match(seaborne_dxb, fly_dxb)
    assert res["match_status"] == "CONFLICT_CARRIER"


def test_ingestion_renames_phantom_carrier():
    as_records = normalize_aviationstack([{
        "flight_date": "2026-12-23", "flight_status": "landed",
        "departure": {"iata": "EBL", "icao": "ORER", "timezone": "Asia/Baghdad",
                      "scheduled": "2026-12-23T08:00:00+00:00"},
        "arrival": {"iata": "DAM", "icao": "OSDI", "timezone": "Asia/Damascus",
                    "scheduled": "2026-12-23T09:30:00+00:00"},
        "airline": {"name": "Seaborne", "iata": "BB", "icao": "SBS"},
        "flight": {"iata": "BB755"},
        "aircraft": {"registration": "YI-EBL", "icao24": "72944C"},
    }], "arrival", "DAM")
    assert as_records[0]["airline_name"] == "Fly Erbil"
    assert as_records[0]["airline_icao"] == "FBL"
    assert "Seaborne" in as_records[0]["raw_json"]

    fr_records = normalize_flightradar24([{
        "flight": {
            "identification": {"number": {"default": "BB755"}, "row": 1},
            "status": {"text": "Landed"},
            "airline": {"name": "Seaborne", "code": {"icao": "SBS"}},
            "aircraft": {"registration": "YI-EBL", "hex": "72944C",
                         "model": {"text": "Airbus A320"}},
            "airport": {"origin": {
                "code": {"iata": "EBL", "icao": "ORER"}, "name": "Erbil",
                "position": {"country": {"name": "Iraq"},
                             "region": {"city": "Erbil"}}}},
            "time": {"scheduled": {"departure": 1798000000,
                                   "arrival": 1798005400},
                     "real": {}, "estimated": {}},
        }}], "arrival", "DAM")
    assert fr_records[0]["airline_name"] == "Fly Erbil"
    assert fr_records[0]["operating_carrier"] == "Fly Erbil"


# --- Invalid-format registration: XXB is garbage, not partial ------

def fyc_pair(reg_a="XXB", hex_a="778823", reg_b="YK-BAC", hex_b="778823"):
    a = ev(event_id="fyccanon", airport_id="ALP", flight_number="FYC456",
           flight_date="2026-12-22", airline_name="Fly Cham",
           airline_icao="FYC", connected_airport_iata="EVN",
           connected_airport_icao="UDYZ",
           scheduled_dep_time="2026-12-22T18:00:00Z",
           scheduled_arr_time="2026-12-22T19:30:00Z",
           actual_dep_time="2026-12-22T18:28:03Z",
           actual_arr_time="2026-12-22T19:41:08Z",
           aircraft_registration=reg_a, aircraft_icao24=hex_a,
           source="aviationstack+flightradar24")
    b = ev(event_id="fyccanon_1945", airport_id="ALP", flight_number="FYC456",
           flight_date="2026-12-22", airline_name="Fly Cham",
           airline_icao="FYC", connected_airport_iata="EVN",
           connected_airport_icao="UDYZ",
           scheduled_dep_time="2026-12-22T18:00:00Z",
           scheduled_arr_time="2026-12-22T19:30:00Z",
           actual_dep_time="2026-12-22T18:28:03Z",
           actual_arr_time="2026-12-22T19:41:08Z",
           aircraft_registration=reg_b, aircraft_icao24=hex_b)
    return a, b


def test_invalid_registration_merges_only_with_matching_icao24():
    a, b = fyc_pair()
    assert evaluate_cross_source_match(a, b)["can_merge"] is True
    events, _, _ = deduplicate_with_audit([dict(a), dict(b)])
    assert len(events) == 1
    assert events[0]["aircraft_registration"] == "YK-BAC"

    # Different hex: garbage registration is not treated as missing.
    a, b = fyc_pair(hex_b="778824")
    res = evaluate_cross_source_match(a, b)
    assert res["can_merge"] is False
    assert res["match_status"] == "CONFLICT_REGISTRATION"

    # No hex on one side: still a conflict, no fuzzy matching.
    a, b = fyc_pair(hex_a=None)
    assert evaluate_cross_source_match(a, b)["match_status"] == \
        "CONFLICT_REGISTRATION"

    # Two different VALID registrations block even with equal hex.
    a, b = fyc_pair(reg_a="YK-BAA")
    assert evaluate_cross_source_match(a, b)["match_status"] == \
        "CONFLICT_REGISTRATION"


# --- RB ACMI: marketing and operator stay separate fields ----------

def rb_pair(conn_iata="BER", conn_icao="EDDB", flight="RB279"):
    gaca = ev(event_id="rbcanon", source="gaca_fr24_dam",
              source_record_id="gaca_rb279", flight_number=flight,
              flight_date="2026-12-29", airline_name="SyrianAir",
              airline_iata="RB", airline_icao="SYR",
              connected_airport_iata=conn_iata,
              connected_airport_icao=conn_icao,
              scheduled_dep_time="2026-12-29T09:25:00Z",
              scheduled_arr_time="2026-12-29T13:40:00Z",
              actual_dep_time=None, actual_arr_time=None,
              aircraft_registration=None, aircraft_icao24=None,
              aircraft_model=None, flight_status="scheduled",
              record_nature="scheduled_service")
    fr24 = ev(event_id="rbcanon_1713", source="flightradar24",
              source_record_id="fr24_rb279", flight_number=flight,
              flight_date="2026-12-29", airline_name="Heston Airlines",
              airline_icao="HST",
              connected_airport_iata=conn_iata,
              connected_airport_icao=conn_icao,
              scheduled_dep_time="2026-12-29T09:25:00Z",
              scheduled_arr_time="2026-12-29T13:40:00Z",
              actual_dep_time=None, actual_arr_time=None,
              aircraft_registration="LY-MHL", aircraft_icao24="503D75",
              flight_status="scheduled", record_nature="scheduled_service")
    return gaca, fr24


def test_rb_acmi_merges_keeping_marketing_and_operator_separate():
    gaca, fr24 = rb_pair()
    assert evaluate_cross_source_match(gaca, fr24)["can_merge"] is True
    events, _, _ = deduplicate_with_audit([dict(gaca), dict(fr24)])
    assert len(events) == 1
    assert events[0]["airline_name"] == "SyrianAir"
    assert events[0]["operating_carrier"] == "Heston Airlines"
    assert events[0]["airline_iata"] == "RB"
    assert events[0]["airline_icao"] == "SYR"
    assert events[0]["aircraft_registration"] == "LY-MHL"


def test_rb_acmi_exception_is_prefix_and_route_constrained():
    # Unlisted route: conflict stands.
    gaca, fr24 = rb_pair(conn_iata="JED", conn_icao="OEJN")
    assert evaluate_cross_source_match(gaca, fr24)["match_status"] == \
        "CONFLICT_CARRIER"
    # Same carrier pair on a non-RB prefix: conflict stands.
    gaca, fr24 = rb_pair(flight="PC279")
    assert evaluate_cross_source_match(gaca, fr24)["match_status"] == \
        "CONFLICT_CARRIER"
    # RB against a non-ACMI carrier: conflict stands.
    gaca, fr24 = rb_pair()
    fr24["airline_name"] = fr24["operating_carrier"] = "Pegasus Airlines"
    assert evaluate_cross_source_match(gaca, fr24)["match_status"] == \
        "CONFLICT_CARRIER"


# --- Existing-vs-existing migration over the 12 live pairs ---------

# (airport, movement, flight, date, carrier_a, carrier_b, conn_iata,
#  conn_icao, reg_a, reg_b, hex, status_a, status_b, nature_a, nature_b)
LIVE_PAIRS = [
    ("ALP", "arrival", "BB769", "2026-12-22", "Seaborne", "Fly Erbil", "EBL", "ORER", "YI-EBL", "YI-EBL", "72944C", "landed", "landed", "physical_movement", "physical_movement"),
    ("ALP", "arrival", "FYC456", "2026-12-22", "Fly Cham", "Fly Cham", "EVN", "UDYZ", "XXB", "YK-BAC", "778823", "landed", "landed", "physical_movement", "physical_movement"),
    ("ALP", "departure", "BB770", "2026-12-22", "Seaborne", "Fly Erbil", "EBL", "ORER", "YI-EBL", "YI-EBL", "72944C", "departed", "departed", "physical_movement", "physical_movement"),
    ("DAM", "arrival", "BB755", "2026-12-23", "Seaborne", "Fly Erbil", "EBL", "ORER", "YI-EBL", "YI-EBL", "72944C", "landed", "landed", "physical_movement", "physical_movement"),
    ("DAM", "arrival", "BB755", "2026-12-24", "Fly Erbil", "Fly Erbil", "EBL", "ORER", "YI-EBL", "YI-EBL", "72944C", "landed", "scheduled", "physical_movement", "scheduled_service"),
    ("DAM", "arrival", "BB755", "2026-12-26", "Seaborne", "Fly Erbil", "EBL", "ORER", "YI-EBL", "YI-EBL", "72944C", "landed", "landed", "physical_movement", "physical_movement"),
    ("DAM", "arrival", "RB273", "2026-12-23", "Heston Airlines", "Heston Airlines", "VIE", "LOWW", "LY-MHL", "LY-MHL", "503D75", "landed", "landed", "physical_movement", "physical_movement"),
    ("DAM", "arrival", "RB279", "2026-12-29", "SyrianAir", "Heston Airlines", "BER", "EDDB", None, "LY-MHL", "503D75", "scheduled", "scheduled", "scheduled_service", "scheduled_service"),
    ("DAM", "departure", "BB756", "2026-12-23", "Seaborne", "Fly Erbil", "EBL", "ORER", "YI-EBL", "YI-EBL", "72944C", "active", "departed", "scheduled_service", "physical_movement"),
    ("DAM", "departure", "BB756", "2026-12-26", "Seaborne", "Fly Erbil", "EBL", "ORER", "YI-EBL", "YI-EBL", "72944C", "departed", "departed", "physical_movement", "physical_movement"),
    ("DAM", "departure", "RB272", "2026-12-23", "Heston Airlines", "Heston Airlines", "AMS", "EHAM", "LY-MHL", "LY-MHL", "503D75", "departed", "departed", "physical_movement", "physical_movement"),
    ("DAM", "departure", "RB274", "2026-12-29", "SyrianAir", "Heston Airlines", "VIE", "LOWW", None, "LY-MHL", "503D75", "scheduled", "scheduled", "scheduled_service", "scheduled_service"),
]


def live_fixture():
    rows = []
    for i, (apt, mov, flight, date, carr_a, carr_b, ci, cc, reg_a, reg_b,
            hexv, st_a, st_b, nat_a, nat_b) in enumerate(LIVE_PAIRS):
        dep = f"{date}T05:00:00Z"
        arr = f"{date}T06:30:00Z"
        if mov == "departure":
            dep, arr = f"{date}T07:30:00Z", f"{date}T09:00:00Z"
        common = dict(airport_id=apt, movement_type=mov, flight_number=flight,
                      flight_date=date, connected_airport_iata=ci,
                      connected_airport_icao=cc, scheduled_dep_time=dep,
                      scheduled_arr_time=arr,
                      actual_dep_time=dep if st_a in ("departed", "landed", "active") else None,
                      actual_arr_time=arr if st_a == "landed" else None,
                      aircraft_icao24=hexv)
        rows.append(ev(event_id=f"canon{i:02d}", airline_name=carr_a,
                       aircraft_registration=reg_a, flight_status=st_a,
                       record_nature=nat_a,
                       source="aviationstack+flightradar24", **common))
        rows.append(ev(event_id=f"canon{i:02d}_{1700 + i}",
                       airline_name=carr_b, aircraft_registration=reg_b,
                       flight_status=st_b, record_nature=nat_b,
                       actual_dep_time=dep if st_b in ("departed", "landed") else None,
                       actual_arr_time=arr if st_b == "landed" else None,
                       **{k: v for k, v in common.items()
                          if k not in ("actual_dep_time", "actual_arr_time")}))
    # 4 scheduled Seaborne records with no duplicate counterpart.
    for j, (flight, date) in enumerate([
            ("BB769", "2026-12-29"), ("BB770", "2026-12-29"),
            ("BB755", "2026-12-30"), ("BB756", "2026-12-30")]):
        rows.append(ev(event_id=f"single{j}", flight_number=flight,
                       flight_date=date, airline_name="Seaborne",
                       airline_iata="BB", airline_icao="SBS",
                       aircraft_registration=None, aircraft_icao24=None,
                       flight_status="scheduled",
                       record_nature="scheduled_service",
                       actual_dep_time=None, actual_arr_time=None))
    return rows


def test_migration_merges_twelve_pairs_and_renames_all_seaborne():
    rows = live_fixture()
    airlines_before = count_unique_airlines([r["airline_name"] for r in rows])
    out, audit, absorbed = migrate_existing_duplicate_events(copy.deepcopy(rows))

    assert len(rows) == 28
    assert len(out) == 16
    assert len(absorbed) == 12
    assert all("_" in absorbed_id for absorbed_id in absorbed)
    assert not any("_" in e["event_id"] for e in out)
    # All 10 Seaborne records renamed (6 in pairs + 4 singles);
    # airline count drops by exactly the phantom carrier.
    assert not any(e["airline_name"] == "Seaborne" for e in out)
    assert count_unique_airlines([e["airline_name"] for e in out]) == \
        airlines_before - 1
    # Nature split: 8 physical + 4 scheduled duplicates absorbed.
    from collections import Counter
    before = Counter(r["record_nature"] for r in rows)
    after = Counter(e["record_nature"] for e in out)
    assert before["physical_movement"] - after["physical_movement"] == 8
    assert before["scheduled_service"] - after["scheduled_service"] == 4
    # Audit trail: one merge entry per absorbed pair, named rule.
    merges = [a for a in audit if a["resolution_status"] == "MERGED_VERIFIED"]
    assert len(merges) == 12
    assert all(a["matching_rule"].startswith("EXISTING_DUPLICATE_MIGRATION:")
               for a in audit)
    # Canonical rows carry the absorbed id as a permanent flag.
    for absorbed_id, canonical_id in absorbed.items():
        canonical = next(e for e in out if e["event_id"] == canonical_id)
        assert f"existing_duplicate_absorbed_{absorbed_id}" in \
            canonical["quality_flags"]
    # RB canonicals keep marketing/operator separate; FYC tail fixed.
    rb279 = next(e for e in out if e["flight_number"] == "RB279")
    assert rb279["airline_name"] == "SyrianAir"
    assert rb279["operating_carrier"] == "Heston Airlines"
    fyc = next(e for e in out if e["flight_number"] == "FYC456")
    assert fyc["aircraft_registration"] == "YK-BAC"
    # Uniqueness gate passes on the migrated population.
    quality = run_quality_audit(out, [], [], all_daily_movements=[],
                                persist=False)
    check = next(c for c in quality["checks"]
                 if c["check_name"] == "deduplication_uniqueness")
    assert check["status"] == "passed"

    # Idempotent: second pass merges and renames nothing.
    out2, audit2, absorbed2 = migrate_existing_duplicate_events(
        copy.deepcopy(out))
    assert out2 == out
    assert absorbed2 == {}
    assert not any(a["resolution_status"] == "MERGED_VERIFIED"
                   for a in audit2)


def test_migration_keeps_distinct_legs_separate_with_named_reasons():
    # Live distinct legs sharing a flight number and date:
    # PC771 (185m apart), XY377 (70m), KU551 (130m),
    # FYC821 (125m), FYC822 (120m).
    cases = [
        ("PC771", "ALP", "departure", "SAW", "LTFJ", "Pegasus",
         "2026-12-22T05:25:00Z", "2026-12-22T08:30:00Z",
         "SPLIT_DISTINCT_LEG"),
        ("XY377", "DAM", "arrival", "RUH", "OERK", "flynas",
         "2026-12-22T12:00:00Z", "2026-12-22T13:10:00Z",
         "POTENTIAL_MATCH_AMBIGUOUS_DELTA"),
        ("KU551", "DAM", "arrival", "KWI", "OKKK", "Kuwait Airways",
         "2026-10-09T08:30:00Z", "2026-10-09T10:40:00Z",
         "POTENTIAL_MATCH_AMBIGUOUS_DELTA"),
        ("FYC821", "DAM", "departure", "MED", "OEMA", "Fly Cham",
         "2026-12-30T04:50:00Z", "2026-12-30T06:55:00Z",
         "POTENTIAL_MATCH_AMBIGUOUS_DELTA"),
        ("FYC822", "DAM", "arrival", "MED", "OEMA", "Fly Cham",
         "2026-12-30T10:10:00Z", "2026-12-30T12:10:00Z",
         "POTENTIAL_MATCH_AMBIGUOUS_DELTA"),
    ]
    for flight, apt, mov, ci, cc, carrier, t_a, t_b, reason in cases:
        date = t_a[:10]
        sched = "scheduled_arr_time" if mov == "arrival" else "scheduled_dep_time"
        rows = [
            ev(event_id=f"{flight}a", airport_id=apt, movement_type=mov,
               flight_number=flight, flight_date=date, airline_name=carrier,
               connected_airport_iata=ci, connected_airport_icao=cc,
               aircraft_registration=None, aircraft_icao24=None,
               actual_dep_time=None, actual_arr_time=None,
               flight_status="scheduled", record_nature="scheduled_service",
               **{sched: t_a}),
            ev(event_id=f"{flight}b", airport_id=apt, movement_type=mov,
               flight_number=flight, flight_date=date, airline_name=carrier,
               connected_airport_iata=ci, connected_airport_icao=cc,
               aircraft_registration=None, aircraft_icao24=None,
               actual_dep_time=None, actual_arr_time=None,
               flight_status="scheduled", record_nature="scheduled_service",
               **{sched: t_b}),
        ]
        out, audit, absorbed = migrate_existing_duplicate_events(rows)
        assert len(out) == 2, flight
        assert absorbed == {}, flight
        assert len(audit) == 1, flight
        assert audit[0]["matching_rule"] == \
            f"EXISTING_DUPLICATE_MIGRATION:{reason}", flight
        assert audit[0]["resolution_status"] != "MERGED_VERIFIED", flight


def test_migration_strict_gates_block_near_misses():
    seaborne, fly_erbil = bb_pair()

    def kept_separate(mutator, reason):
        a, b = dict(seaborne), dict(fly_erbil)
        mutator(a, b)
        out, audit, absorbed = migrate_existing_duplicate_events([a, b])
        assert len(out) == 2
        assert absorbed == {}
        assert audit[0]["matching_rule"] == \
            f"EXISTING_DUPLICATE_MIGRATION:{reason}"

    # Scheduled 30m apart: capture matching would merge (<=60m),
    # the strict migration gate does not.
    kept_separate(lambda a, b: b.update(
        scheduled_arr_time="2026-12-23T07:00:00Z"), "SCHEDULED_DIFF_GT_15M")
    # Actual times 47m apart with identical schedule.
    kept_separate(lambda a, b: b.update(
        actual_arr_time="2026-12-23T07:00:00Z"), "ACTUAL_DIFF_GT_15M")
    # Cancelled against landed never merges.
    kept_separate(lambda a, b: b.update(flight_status="cancelled"),
                  "STATUS_CONFLICT_CANCELLED_VS_OPERATED")
    # Missing connected ICAO: identity not proven.
    kept_separate(lambda a, b: b.update(connected_airport_icao=None),
                  "MISSING_CONNECTED_AIRPORT_ICAO")
    # Carrier conflict outside the exception table is audited by name.
    kept_separate(lambda a, b: b.update(
        airline_name="Turkish Airlines", operating_carrier="Turkish Airlines"),
        "CONFLICT_CARRIER")
    # Two valid registrations conflict by name.
    kept_separate(lambda a, b: b.update(aircraft_registration="YI-EBM"),
                  "CONFLICT_REGISTRATION")
    # Marketing listings are retained, never absorbed.
    kept_separate(lambda a, b: b.update(record_nature="marketing_codeshare"),
                  "MARKETING_CODESHARE_RETAINED")


# --- Persistence: evidence rebind, absorbed-row removal, captures --

@pytest.fixture()
def isolated_persist(tmp_path, monkeypatch):
    import src.database as database
    import src.aggregator as aggregator
    import src.config as config
    db_file = tmp_path / "dedup.db"
    for module in (database, aggregator, config):
        monkeypatch.setattr(module, "DB_PATH", db_file, raising=False)
    monkeypatch.setattr(aggregator, "PROCESSED_DATA_DIR", tmp_path / "processed")
    monkeypatch.setattr(aggregator, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(aggregator, "RAW_DATA_DIR", tmp_path / "raw")
    (tmp_path / "raw").mkdir()
    database.init_db(drop_existing=True)
    return db_file


def _insert_event(conn, e):
    cols = [c[1] for c in conn.execute("PRAGMA table_info(flight_events)")]
    values = {c: e.get(c) for c in cols}
    conn.execute(
        f"INSERT INTO flight_events ({', '.join(cols)}) "
        f"VALUES ({', '.join('?' * len(cols))})",
        [values[c] for c in cols])


def test_persist_rebinds_evidence_and_removes_only_absorbed_row(isolated_persist):
    db_file = isolated_persist
    seaborne, fly_erbil = bb_pair()
    unrelated = ev(event_id="unrelated1", flight_number="RJ435",
                   airline_name="Royal Jordanian",
                   connected_airport_iata="AMM",
                   connected_airport_icao="OJAI",
                   aircraft_registration="JY-RAL", aircraft_icao24="74482C")
    conn = sqlite3.connect(db_file)
    # Recreate the legacy evidence schema (with the UNIQUE
    # constraint) to prove the rebind migration preserves rows
    # that collide under it.
    conn.executescript("""
        DROP TABLE event_evidence;
        CREATE TABLE event_evidence (
            evidence_id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL,
            source_name TEXT NOT NULL,
            source_record_id TEXT,
            evidence_type TEXT NOT NULL,
            observed_value TEXT NOT NULL,
            raw_timestamp TEXT,
            observed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            snapshot_path TEXT,
            snapshot_sha256 TEXT,
            validity_status TEXT NOT NULL DEFAULT 'valid',
            retraction_reason TEXT,
            superseded_by TEXT,
            UNIQUE(event_id, source_name, evidence_type, observed_value)
        );
    """)
    for e in (seaborne, fly_erbil, unrelated):
        _insert_event(conn, e)
    evidence = [
        ("ev_canon_reg", "bbcanon", "flightradar24", "as_bb755",
         "aircraft_registration", "YI-EBL"),
        # Exact duplicate observation under the suffixed id:
        # collides with the canonical row under the legacy UNIQUE.
        ("ev_suff_reg", "bbcanon_1867", "flightradar24", "fr24_bb755",
         "aircraft_registration", "YI-EBL"),
        ("ev_suff_td", "bbcanon_1867", "flightradar24", "fr24_bb755",
         "adsb_touchdown", "2026-12-23T06:13:19Z"),
        ("ev_unrelated", "unrelated1", "flightradar24", "rec_u",
         "aircraft_registration", "JY-RAL"),
    ]
    conn.executemany(
        "INSERT INTO event_evidence (evidence_id, event_id, source_name, "
        "source_record_id, evidence_type, observed_value) "
        "VALUES (?, ?, ?, ?, ?, ?)", evidence)
    conn.commit()
    conn.close()

    persist_all_to_database_and_exports([], [], [], [], [])

    conn = sqlite3.connect(db_file)
    ids = {r[0] for r in conn.execute("SELECT event_id FROM flight_events")}
    assert ids == {"bbcanon", "unrelated1"}
    canonical = conn.execute(
        "SELECT airline_name, operating_carrier FROM flight_events "
        "WHERE event_id='bbcanon'").fetchone()
    assert canonical == ("Fly Erbil", "Fly Erbil")
    # Every seeded evidence row survives; suffixed rows rebound.
    rows = conn.execute(
        "SELECT evidence_id, event_id FROM event_evidence "
        "WHERE evidence_id LIKE 'ev_%' ORDER BY evidence_id").fetchall()
    assert ("ev_suff_reg", "bbcanon") in rows
    assert ("ev_suff_td", "bbcanon") in rows
    assert ("ev_canon_reg", "bbcanon") in rows
    assert ("ev_unrelated", "unrelated1") in rows
    assert conn.execute(
        "SELECT count(*) FROM event_evidence "
        "WHERE event_id LIKE '%\\_%' ESCAPE '\\'").fetchone()[0] == 0
    # Audit trail persisted with the merge entry.
    audit = conn.execute(
        "SELECT matching_rule, resolution_status FROM deduplication_audit"
    ).fetchall()
    assert ("EXISTING_DUPLICATE_MIGRATION:STRICT_IDENTITY_CONFIRMED",
            "MERGED_VERIFIED") in audit
    # Immutability triggers restored after the rebind.
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "UPDATE event_evidence SET observed_value='X' "
            "WHERE evidence_id='ev_suff_reg'")
    conn.rollback()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "DELETE FROM event_evidence WHERE evidence_id='ev_suff_reg'")
    conn.rollback()
    conn.close()

    # Second publish is idempotent: same rows, no new absorption.
    persist_all_to_database_and_exports([], [], [], [], [])
    conn = sqlite3.connect(db_file)
    assert {r[0] for r in conn.execute("SELECT event_id FROM flight_events")} \
        == {"bbcanon", "unrelated1"}
    assert conn.execute(
        "SELECT count(*) FROM event_evidence "
        "WHERE event_id LIKE '%\\_%' ESCAPE '\\'").fetchone()[0] == 0
    conn.close()


def test_two_captures_do_not_recreate_suffixed_duplicate(isolated_persist):
    db_file = isolated_persist
    for _cycle in range(2):
        seaborne, fly_erbil = bb_pair()
        # Ingestion rename + capture dedup merge the pair; the
        # canonical id is the generated (unsuffixed) one.
        apply_phantom_carrier_exception(seaborne)
        seaborne["event_id"] = fly_erbil["event_id"] = "bbgenerated"
        captured, _, _ = deduplicate_with_audit([seaborne, fly_erbil])
        assert len(captured) == 1
        persist_all_to_database_and_exports(captured, [], [], [], [])
        conn = sqlite3.connect(db_file)
        ids = [r[0] for r in conn.execute(
            "SELECT event_id FROM flight_events WHERE flight_number='BB755'")]
        assert ids == ["bbgenerated"]
        assert conn.execute(
            "SELECT count(*) FROM event_evidence "
            "WHERE event_id LIKE '%\\_%' ESCAPE '\\'").fetchone()[0] == 0
        conn.close()


def test_reconcile_incoming_garbage_registration_keeps_valid_tail():
    existing = [ev(event_id="fyccanon", airport_id="ALP",
                   flight_number="FYC456", flight_date="2026-12-22",
                   airline_name="Fly Cham", connected_airport_iata="EVN",
                   connected_airport_icao="UDYZ",
                   scheduled_arr_time="2026-12-22T19:30:00Z",
                   aircraft_registration="YK-BAC", aircraft_icao24="778823")]
    incoming = [dict(existing[0], event_id="incoming1",
                     aircraft_registration="XXB", source="aviationstack")]
    out = reconcile_monotonic_events(incoming, copy.deepcopy(existing))
    assert len(out) == 1
    assert out[0]["aircraft_registration"] == "YK-BAC"
