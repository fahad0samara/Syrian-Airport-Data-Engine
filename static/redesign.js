// Map-first hero (Ronas-inspired): floating flight cards + detail panel
// over the self-drawn SVG route map. Data only from existing endpoints
// (/api/geo/*, /api/flights) so the static export contract is unchanged.
// Orange = selection only; record nature keeps distinct colors/patterns.
(function () {
  'use strict';
  var NATURE = {
    physical_movement: { ar: 'حركة مرصودة', cls: 'observed', color: '#7fc98a', dash: '' },
    scheduled_service: { ar: 'خدمة مجدولة', cls: 'scheduled', color: '#5189BF', dash: '' },
    marketing_codeshare: { ar: 'مشاركة تسويقية', cls: 'scheduled', color: '#c4a6e8', dash: '6 4' },
    unverified_movement: { ar: 'غير مؤكدة', cls: 'scheduled', color: '#93a3b5', dash: '2 4' }
  };
  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function timeOf(iso) {
    if (!iso) return null;
    var m = String(iso).match(/T(\d{2}:\d{2})/);
    return m ? m[1] : String(iso).slice(0, 16);
  }
  function deltaMin(sched, actual) {
    if (!sched || !actual) return null;
    var d = Math.round((Date.parse(actual) - Date.parse(sched)) / 60000);
    return isNaN(d) ? null : d;
  }
  var selectedRoute = null, routePaths = {};

  function drawMap(airports, routes) {
    var wrap = document.getElementById('hero-map');
    if (!wrap) return;
    var pts = [];
    airports.features.forEach(function (f) { pts.push(f.geometry.coordinates); });
    routes.features.forEach(function (f) {
      f.geometry.coordinates.forEach(function (c) { pts.push(c); });
    });
    var lons = pts.map(function (p) { return p[0]; }), lats = pts.map(function (p) { return p[1]; });
    var minLon = Math.min.apply(null, lons) - 2, maxLon = Math.max.apply(null, lons) + 2;
    var minLat = Math.min.apply(null, lats) - 2, maxLat = Math.max.apply(null, lats) + 2;
    var W = 1200, H = 700, PAD = 30;
    function x(lon) { return PAD + (lon - minLon) / (maxLon - minLon) * (W - 2 * PAD); }
    function y(lat) { return H - PAD - (lat - minLat) / (maxLat - minLat) * (H - 2 * PAD); }
    var NS = 'http://www.w3.org/2000/svg';
    function el(tag, attrs, text) {
      var n = document.createElementNS(NS, tag);
      Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
      if (text != null) n.textContent = text;
      return n;
    }
    var svg = el('svg', { viewBox: '0 0 ' + W + ' ' + H, preserveAspectRatio: 'xMidYMid slice',
      role: 'img', 'aria-label': 'خريطة ليلية تخطيطية لمسارات المطارات السورية' });
    svg.appendChild(el('rect', { x: 0, y: 0, width: W, height: H, fill: '#070b10' }));
    for (var lon = Math.ceil(minLon / 10) * 10; lon <= maxLon; lon += 10) {
      svg.appendChild(el('line', { x1: x(lon), y1: 0, x2: x(lon), y2: H, stroke: '#16202c', 'stroke-width': 1 }));
    }
    for (var lat = Math.ceil(minLat / 10) * 10; lat <= maxLat; lat += 10) {
      svg.appendChild(el('line', { x1: 0, y1: y(lat), x2: W, y2: y(lat), stroke: '#16202c', 'stroke-width': 1 }));
    }
    var maxCount = Math.max.apply(null, routes.features.map(function (f) {
      return f.properties.event_count || 1;
    }).concat([1]));
    routes.features.forEach(function (f) {
      var p = f.properties;
      var d = f.geometry.coordinates.map(function (c, i) {
        return (i ? 'L' : 'M') + x(c[0]).toFixed(1) + ' ' + y(c[1]).toFixed(1);
      }).join(' ');
      var w = 1 + 2.6 * Math.sqrt((p.event_count || 1) / maxCount);
      var path = el('path', { d: d, fill: 'none', stroke: '#5189BF', 'stroke-width': w.toFixed(2),
        opacity: .55, 'stroke-linecap': 'round' });
      path.dataset.route = p.route_id; path.dataset.w = w;
      routePaths[p.route_id] = path;
      svg.appendChild(path);
    });
    airports.features.forEach(function (f) {
      var p = f.properties, c = f.geometry.coordinates;
      var syrian = p.is_syrian_registry;
      svg.appendChild(el('circle', { cx: x(c[0]), cy: y(c[1]), r: syrian ? 5 : 3,
        fill: syrian ? '#DDE3E9' : '#0d1117', stroke: syrian ? '#5189BF' : '#7d8b9c',
        'stroke-width': 1.6 }));
      var label = el('text', { x: x(c[0]) + 8, y: y(c[1]) - 6, fill: '#aebdd0',
        'font-size': syrian ? 15 : 12, 'font-weight': syrian ? 700 : 400 }, p.iata_code || '');
      svg.appendChild(label);
    });
    wrap.replaceChildren(svg);
  }

  function highlight(routeId) {
    Object.keys(routePaths).forEach(function (id) {
      var path = routePaths[id], on = id === routeId;
      path.setAttribute('stroke', on ? '#ff6a2b' : '#5189BF');
      path.setAttribute('opacity', on ? '1' : '.55');
      path.setAttribute('stroke-width', on ? '3.4' : path.dataset.w);
    });
    selectedRoute = routeId;
  }

  function routeOf(f) {
    var dep = f.movement_type === 'departure';
    return {
      from: dep ? (f.airport_id || f.airport_iata) : f.connected_airport_iata,
      to: dep ? f.connected_airport_iata : (f.airport_id || f.airport_iata),
      fromCity: dep ? '' : (f.connected_city || ''),
      toCity: dep ? (f.connected_city || '') : ''
    };
  }

  function detailHtml(f) {
    var r = routeOf(f), nature = NATURE[f.record_nature] || { ar: f.record_nature || '—' };
    var dep = f.movement_type === 'departure';
    var sched = dep ? f.scheduled_dep_time : f.scheduled_arr_time;
    var est = dep ? f.estimated_dep_time : f.estimated_arr_time;
    var act = dep ? f.actual_dep_time : f.actual_arr_time;
    var rows = '';
    rows += '<div class="dp-row"><span class="lbl">مجدول</span><span class="val">' +
      esc(timeOf(sched) || '—') + '</span></div>';
    if (est) {
      rows += '<div class="dp-row"><span class="lbl">مقدّر</span><span class="val">' +
        esc(timeOf(est)) + '</span></div>';
    }
    if (f.record_nature === 'physical_movement') {
      var d = deltaMin(sched, act);
      var delta = d == null ? '' : '<span class="dp-delta ' + (d > 0 ? 'late' : 'early') + '">' +
        (d > 0 ? '+' : '') + d + ' دقيقة</span>';
      rows += '<div class="dp-row"><span class="lbl">فعلي</span><span><span class="val">' +
        esc(timeOf(act) || '—') + '</span>' + delta + '</span></div>';
    }
    var facts = [
      ['شركة الطيران', f.airline_name || f.airline_iata || '—'],
      ['رقم الرحلة', f.flight_number || '—'],
      ['التاريخ', f.flight_date || '—'],
      ['طبيعة السجل', nature.ar],
      ['الحالة كما وردت', f.flight_status || '—'],
      ['المصدر', f.source || '—']
    ];
    if (f.record_nature === 'marketing_codeshare' && f.operating_flight_number) {
      facts.push(['رحلة المشغّلة', f.operating_flight_number]);
    }
    if (f.aircraft_registration || f.aircraft_model) {
      facts.push(['الطائرة', f.aircraft_registration || f.aircraft_model]);
    }
    return '<div class="dp-kicker">تفاصيل الرحلة المختارة</div>' +
      '<div class="dp-route"><span class="dp-code">' + esc(r.from || '—') + '</span>' +
      '<span class="dp-arrow">→</span><span class="dp-code">' + esc(r.to || '—') + '</span></div>' +
      '<div class="dp-cities">' + esc(f.connected_airport_name || f.connected_city || '') +
      (f.connected_country ? ' · ' + esc(f.connected_country) : '') + '</div>' +
      '<div class="dp-times">' + rows + '</div>' +
      '<div class="dp-facts">' + facts.map(function (kv) {
        return '<div><div class="k">' + esc(kv[0]) + '</div><div class="v">' + esc(kv[1]) + '</div></div>';
      }).join('') + '</div>' +
      '<p style="font-size:11.5px;color:#93a3b5;margin-top:12px">لقطة بيانات يومية — ليست بثاً حياً. المجدول لا يعني المنفَّذ.</p>';
  }

  function cardHtml(f, i) {
    var r = routeOf(f), nature = NATURE[f.record_nature] || { ar: '—', cls: '' };
    return '<button type="button" class="flight-card" data-idx="' + i + '" aria-pressed="false">' +
      '<span class="fc-meta"><span class="fn mono">' + esc(f.flight_number || '—') + '</span>' +
      '<span>' + esc(f.airline_name || '') + '</span><span class="mono">' + esc(f.flight_date || '') + '</span></span>' +
      '<span class="fc-codes"><span class="fc-code">' + esc(r.from || '—') + '</span>' +
      '<span class="fc-line"></span><span class="fc-code">' + esc(r.to || '—') + '</span></span>' +
      '<span class="fc-cities"><span>' + esc(r.fromCity) + '</span><span>' + esc(r.toCity) + '</span></span>' +
      '<span class="fc-nature ' + nature.cls + '">' + esc(nature.ar) + '</span></button>';
  }

  function init() {
    var stack = document.getElementById('flight-stack');
    var detail = document.getElementById('flight-detail');
    if (!stack || !detail) return;
    Promise.all([
      fetch('/api/geo/airports').then(function (r) { return r.json(); }),
      fetch('/api/geo/routes?record_nature=scheduled_service').then(function (r) { return r.json(); }),
      fetch('/api/flights?limit=100').then(function (r) { return r.json(); })
    ]).then(function (res) {
      drawMap(res[0], res[1]);
      var flights = (res[2].flights || []).slice();
      flights.sort(function (a, b) {
        var rank = function (f) { return f.record_nature === 'physical_movement' ? 0 : 1; };
        return rank(a) - rank(b) || String(b.flight_date).localeCompare(String(a.flight_date));
      });
      flights = flights.slice(0, 30);
      if (!flights.length) {
        stack.innerHTML = '<div class="hero-empty">لا رحلات في النافذة الحالية.</div>';
        return;
      }
      stack.innerHTML = flights.map(cardHtml).join('');
      function select(i) {
        var f = flights[i];
        stack.querySelectorAll('.flight-card').forEach(function (c, j) {
          c.classList.toggle('selected', j === i);
          c.setAttribute('aria-pressed', j === i ? 'true' : 'false');
        });
        detail.innerHTML = detailHtml(f);
        var r = routeOf(f);
        highlight(r.from + '-' + r.to);
        if (!selectedRoute || !routePaths[selectedRoute]) highlight(r.to + '-' + r.from);
      }
      stack.querySelectorAll('.flight-card').forEach(function (c) {
        c.addEventListener('click', function () { select(Number(c.dataset.idx)); });
      });
      select(0);
      var live = document.getElementById('hero-live');
      if (live) live.innerHTML = 'أحداث مسجلة <b>' + esc(res[2].total_matching || flights.length) +
        '</b> · تحديث يومي';
    }).catch(function (err) {
      stack.innerHTML = '<div class="hero-empty">تعذّر تحميل بيانات الواجهة الرئيسية. بقية الأقسام أدناه متاحة.</div>';
      if (window.console) console.error('hero load failed', err);
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
