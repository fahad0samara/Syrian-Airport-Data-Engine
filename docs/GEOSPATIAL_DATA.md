# Geospatial data: canonical airport reference, GeoJSON, route map

## Canonical reference

`reference/airport_reference.json` holds one record per airport that appears
in the data: the Syrian registry (civil airports) plus every connected
airport in `data/processed/all_syrian_flight_events.csv` — 34 records at
build time. Each record carries IATA/ICAO, English and Arabic names, city,
ISO 3166-1 alpha-2 country, WGS84 coordinates, source record id, and the
source license.

- **Coordinate source:** OurAirports nightly `airports.csv`
  (https://ourairports.com/data/), retrieved 2026-12-23; the SHA-256 of the
  exact source files is recorded in the reference metadata.
- **License:** OurAirports releases all data to the public domain ("All data
  is released to the Public Domain, and comes with no guarantee of accuracy
  or fitness for use."). Attribution is given here as courtesy.
- **Arabic names** are project-curated translations, not source data; each
  record says so (`arabic_names_review_status`).
- **Rebuild:** `python scripts/build_airport_reference.py` re-derives the
  airport set from the events CSV + Syrian registry and refuses to invent
  coordinates for unmatched code pairs.
- Syrian registry coordinates from `src/config.py` are preserved per record
  as `syrian_registry_coordinates`; plotted points use OurAirports for one
  consistent source. Differences are sub-kilometre.
- OMDM (Mezzeh military, disputed identity) is deliberately **not** in the
  reference or on the map; including it is an owner decision.

### Identity cases (documented, revisable)

- **BUH/OTP:** the Damascus board reported Bucharest as BUH (city code) with
  ICAO field OTP and the name "Aurel Vlaicu" (BBU/LRBS); the same Dan Air
  service appears from Aleppo as OTP/LROP (Henri Coandă). Resolved to
  OTP/LROP with BUH as alias; Aurel Vlaicu is not plotted.
- **PMS:** project registry ICAO `OSPM` vs OurAirports `OSPR`; recorded in
  `identity_notes`, owner to confirm the authoritative code.
- **TIP:** Tripoli International is `closed` in OurAirports (codes survive
  only in keywords); coordinates are still the published reference point.

## GeoJSON endpoints (read-only)

- `GET /api/geo/airports` (alias `.geojson`) — Point FeatureCollection.
  Airports with no events in the window carry
  `data_coverage: "no_event_data_in_window"` — absence is not zero movement.
- `GET /api/geo/routes` (alias `.geojson`) — LineString FeatureCollection of
  undirected links with `event_count`, per-`record_nature` counts (never
  merged into one meaning), movement-type counts, first/last date, and
  Haversine `distance_km`.
- Filters: `record_nature`, and `airport_id` (routes only).
- Geometry semantics: `schematic_great_circle_not_flown_track` — simplified
  great-circle arcs between reference points, **not** flown tracks.
- Unresolvable code pairs are listed in `metadata.unresolved_code_pairs`,
  never dropped silently or guessed.

Both files open directly in QGIS or any GeoJSON viewer (WGS84, `[lon, lat]`).

## Route map tab

`static/index.html` tab «خريطة المسارات», lazy-loaded on first open.
Self-drawn SVG (equirectangular projection over the data extent, graticule
only) from the local GeoJSON endpoints: no external tiles, no CDN, no CSP
change, works offline. Record nature is encoded by color **and** dash
pattern with an Arabic legend; default view is `scheduled_service` labelled
as reported/scheduled links. A keyboard-focusable companion table carries
the same numbers. All dynamic text goes through `textContent`/`escapeHtml`.

## Open decisions for the owner

1. BUH/OTP identity (Henri Coandă assumed) and PMS ICAO (OSPM vs OSPR).
2. Whether OMDM ever appears on a public map.
3. External basemap tiles later (privacy/license/dependency decision) vs
   keeping the self-drawn schematic.
4. Arabic name review sign-off per airport.
