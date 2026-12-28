// Static (GitHub Pages) mode for the dashboard.
//
// Inert on the live FastAPI server: it only activates when the export
// script injects `window.STATIC_MODE = true` (plus STATIC_META) into the
// exported copy of index.html. When active, every fetch('/api/...') is
// translated to a relative JSON file exported at build time, so the page
// works under a project sub-path such as /Syrian-Airport-Data-Engine/
// with no live API. Query strings are versioned with the export stamp so
// a browser never mixes yesterday's JSON with today's HTML.
(function () {
  'use strict';
  if (!window.STATIC_MODE) return;
  var meta = window.STATIC_META || {};
  var base = window.STATIC_BASE || '';
  var EN = document.documentElement.lang === 'en';
  function L(ar, en) { return EN ? en : ar; }
  var version = encodeURIComponent(meta.version || meta.exported_at || 'static');
  var nativeFetch = window.fetch.bind(window);
  var flightsCache = null;

  function sanitize(value) {
    return String(value).replace(/[^A-Za-z0-9._-]+/g, '_');
  }

  // Must mirror static_relpath() in scripts/export_static_site.py.
  function staticPath(pathname, params) {
    var keys = Array.from(params.keys()).sort();
    var suffix = keys.map(function (k) {
      return sanitize(k) + '-' + sanitize(params.get(k));
    }).join('__');
    return pathname.replace(/^\//, '') + (suffix ? '__' + suffix : '') + '.json';
  }

  function jsonResponse(payload) {
    return new Response(JSON.stringify(payload), {
      status: 200,
      headers: { 'Content-Type': 'application/json' }
    });
  }

  // /api/flights has free-text/date filters, so it is exported once in
  // full and filtered here, replicating src/api.py get_flights semantics.
  function filterFlights(all, params) {
    var evidenceNature = {
      commercial_status_corroborated: 'physical_movement',
      scheduled_timetable_display: 'scheduled_service',
      commercial_partner_listing: 'marketing_codeshare',
      unverified_claim: 'unverified_movement'
    };
    var rows = all.filter(function (f) {
      if (params.get('airport_id') && f.airport_id !== params.get('airport_id').toUpperCase()) return false;
      if (params.get('start_date') && f.flight_date < params.get('start_date')) return false;
      if (params.get('end_date') && f.flight_date > params.get('end_date')) return false;
      if (params.get('movement_type') && f.movement_type !== params.get('movement_type').toLowerCase()) return false;
      if (params.get('status') && f.flight_status !== params.get('status').toLowerCase()) return false;
      if (params.get('record_nature') && f.record_nature !== params.get('record_nature').toLowerCase()) return false;
      var el = params.get('evidence_level');
      if (el && evidenceNature[el] && f.record_nature !== evidenceNature[el]) return false;
      var airline = params.get('airline');
      if (airline) {
        var name = String(f.airline_name || '').toLowerCase();
        if (name.indexOf(airline.toLowerCase()) === -1 &&
            f.airline_iata !== airline.toUpperCase() &&
            f.airline_icao !== airline.toUpperCase()) return false;
      }
      return true;
    });
    var limit = parseInt(params.get('limit') || '50', 10);
    var offset = parseInt(params.get('offset') || '0', 10);
    var page = rows.slice(offset, offset + limit);
    return {
      airport_filter: params.get('airport_id') || 'all_syrian_airports',
      total: rows.length, total_matching: rows.length,
      limit: limit, offset: offset, flights: page, data: page
    };
  }

  window.fetch = function (input, init) {
    var url = typeof input === 'string' ? input : input.url;
    var parsed;
    try { parsed = new URL(url, window.location.href); } catch (e) { return nativeFetch(input, init); }
    if (parsed.pathname.indexOf('/api/') === -1) return nativeFetch(input, init);
    var apiPath = parsed.pathname.slice(parsed.pathname.indexOf('/api/'));
    if (apiPath === '/api/flights') {
      if (!flightsCache) {
        flightsCache = nativeFetch(base + 'api/flights-all.json?v=' + version)
          .then(function (r) { return r.json(); })
          .then(function (d) { return d.flights; });
      }
      return flightsCache.then(function (all) {
        return jsonResponse(filterFlights(all, parsed.searchParams));
      });
    }
    // Archived-FIDS analytics are exported for the dashboard's default
    // date range per direction; free date/airline filters cannot be
    // recomputed statically, so they are dropped (inputs are disabled
    // below and the banner says so) rather than silently faked.
    if (apiPath.indexOf('/api/archived-fids/') === 0 &&
        apiPath !== '/api/archived-fids/duplicate-candidates') {
      var kept = new URLSearchParams();
      ['start_date', 'end_date', 'direction'].forEach(function (k) {
        if (parsed.searchParams.get(k)) kept.set(k, parsed.searchParams.get(k));
      });
      if (!kept.get('start_date')) kept.set('start_date', '2026-07-05');
      if (!kept.get('end_date')) kept.set('end_date', '2026-09-09');
      return nativeFetch(base + staticPath(apiPath, kept) + '?v=' + version);
    }
    return nativeFetch(base + staticPath(apiPath, parsed.searchParams) + '?v=' + version);
  };

  function showBanner() {
    var banner = document.createElement('div');
    banner.setAttribute('role', 'note');
    banner.style.cssText = 'background:#141a22;border:1px solid #5a451c;color:#f0d9a8;' +
      'padding:10px 16px;margin:12px;border-radius:8px;font-size:14px;text-align:center';
    // Data age in plain Arabic; unknown age and stale captures are
    // warnings, not fine print. Export time is never data freshness.
    var asOf = meta.data_as_of || '';
    var ageText = '';
    var stale = false;
    if (asOf) {
      var ageMs = Date.now() - Date.parse(asOf);
      if (isFinite(ageMs) && ageMs >= 0) {
        var hours = Math.floor(ageMs / 3600000);
        ageText = EN
          ? (hours < 1 ? 'less than an hour ago'
            : hours < 48 ? hours + (hours === 1 ? ' hour ago' : ' hours ago')
            : Math.floor(hours / 24) + (Math.floor(hours / 24) === 1 ? ' day ago' : ' days ago'))
          : (hours < 1 ? 'قبل أقل من ساعة'
            : hours < 48 ? 'قبل ' + hours + ' ساعة'
            : 'قبل ' + Math.floor(hours / 24) + ' يوم');
        stale = ageMs > 14 * 3600000; // twice-daily captures + margin
      }
    }
    if (!asOf) {
      banner.textContent = L(
        'تحذير: تاريخ حداثة البيانات غير معروف في هذه اللقطة — لا تُعامل كبيانات حديثة. نسخة ثابتة ليست API حياً: الفلاتر تعمل على لقطة مُصدَّرة.',
        'Warning: the data-as-of date is unknown in this snapshot — do not treat it as current data. This is a static edition, not a live API: the filters run on an exported snapshot.');
      banner.style.borderColor = '#8a3b2e';
    } else {
      banner.textContent = EN
        ? ((stale ? 'Warning: the data is stale — last capture ' : 'Static edition of a periodic snapshot — data as of ') +
          asOf + (ageText ? ' (' + ageText + ')' : '') +
          (stale ? ', past the expected periodic capture time, so the figures do not represent today.' : '.') +
          ' Not a live API: the filters run on an exported snapshot, and the sidecar descriptions and GeoJSON files can be downloaded from Methodology & data. On-demand export and the /docs pages are not available here.')
        : ((stale ? 'تحذير: البيانات قديمة — آخر التقاط ' : 'نسخة ثابتة من لقطة دورية — البيانات حتى ') +
          asOf + (ageText ? ' (' + ageText + ')' : '') +
          (stale ? '، أي تجاوز موعد الالتقاط الدوري المتوقع؛ الأرقام لا تمثل اليوم.' : '.') +
          ' ليست API حياً: الفلاتر تعمل على لقطة مُصدَّرة، وملفات الوصف والجغرافيا متاحة للتنزيل من قسم البيانات، أما التصدير عند الطلب ووثائق /docs فغير متاحة هنا.');
      if (stale) banner.style.borderColor = '#8a3b2e';
    }
    document.body.insertBefore(banner, document.body.firstChild);
    ['fids-start-date', 'fids-end-date', 'fids-airline'].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) { el.disabled = true; el.title = L('غير متاح في النسخة الثابتة — النطاق الافتراضي فقط', 'Not available in the static edition — default range only'); }
    });
    document.querySelectorAll('button').forEach(function (b) {
      if (/downloadFids/.test(b.getAttribute('onclick') || '')) {
        b.disabled = true;
        b.title = L('التصدير عند الطلب غير متاح في النسخة الثابتة', 'On-demand export is not available in the static edition');
      }
    });
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', showBanner);
  } else { showBanner(); }
})();
