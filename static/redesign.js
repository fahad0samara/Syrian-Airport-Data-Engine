'use strict';
/* مرصد حركة الطيران المدني السوري — تطبيق صفحة واحدة، 5 وجهات.
   كل زر/فلتر حيّ: يغيّر المحتوى فوراً مع عدد نتائج مرئي. */
function escapeHtml(value){return String(value==null?'':value).replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
function safeHttpUrl(value){try{var u=new URL(String(value||''));return(u.protocol==='http:'||u.protocol==='https:')?u.href:'';}catch(e){return '';}}
var $=function(s){return document.querySelector(s);};
var $$=function(s){return Array.from(document.querySelectorAll(s));};
var NATURE={scheduled_service:'مجدولة',physical_movement:'مرصودة فعلياً',marketing_codeshare:'مشاركة تسويقية',unverified_movement:'حركة غير مؤكدة'};
var STATUS={scheduled:'مجدولة',landed:'هبطت',departed:'أقلعت',active:'جارية',cancelled:'ملغاة',diverted:'حوّلت مسارها',unknown:'غير معروفة',arrived:'وصلت'};
var AIRPORT_AR={DAM:'دمشق',ALP:'حلب',DEZ:'دير الزور',LTK:'اللاذقية',KAC:'القامشلي',PMS:'تدمر'};
var SOURCE_AR={damairport_official:'بوابة مطار دمشق (سابقاً)',alpairport_official:'بوابة مطار حلب (سابقاً)',flightradar24:'رصد تجاري',gaca_fr24_dam:'بوابة هيئة الطيران — إعادة نشر تجارية',gaca_fr24_alp:'بوابة هيئة الطيران — إعادة نشر تجارية',gaca_fr24_dez:'بوابة هيئة الطيران — إعادة نشر تجارية',aviationstack:'بيانات طيران تجارية',aviationstack_live:'بيانات طيران تجارية',official_portal:'بوابة رسمية',deirezzorairport_official:'بوابة مطار دير الزور (سابقاً)',qamishliairport_official:'بوابة مطار القامشلي',adsb_exchange:'رصد جوي تبادلي',flightaware_aeroapi:'رصد تجاري ثانٍ',opensky_network:'شبكة رصد مفتوحة',ourairports:'قاعدة بيانات مطارات مفتوحة',syria_economic_monitor:'مرصد اقتصادي سوري',syrian_eaip:'دليل الطيران السوري الإلكتروني'};
function sourceAr(s){return SOURCE_AR[s]||'مصدر موثّق في سجل الأدلة';}
function fmt(n){return Number(n||0).toLocaleString('en-US');}
function timeOf(iso){if(!iso)return '—';var m=String(iso).match(/T(\d{2}:\d{2})/);return m?m[1]:String(iso).slice(11,16)||'—';}
function getJson(url){return fetch(url).then(function(r){if(!r.ok)throw new Error(r.status);return r.json();});}

var state={flights:[],flightsLoaded:false,shown:30,selectedFlight:null,geoAirports:null,geoRoutes:null,mapNature:'',selectedAirport:'DAM',loaded:{}};

/* ── التنقل ── */
function showView(name){
  $$('.view').forEach(function(v){v.classList.toggle('active',v.id==='view-'+name);});
  $$('.nav-btn').forEach(function(b){var on=b.dataset.view===name;b.classList.toggle('active',on);if(on){b.setAttribute('aria-current','page');b.scrollIntoView({block:'nearest',inline:'center'});}else b.removeAttribute('aria-current');});
  window.scrollTo({top:0,behavior:'smooth'});
  if(name==='airports'&&!state.loaded.airports){state.loaded.airports=true;loadAirportsView();}
  if(name==='history'&&!state.loaded.history){state.loaded.history=true;loadHistory();}
  if(name==='method'&&!state.loaded.method){state.loaded.method=true;loadMethod();}
}
$$('.nav-btn').forEach(function(b){b.addEventListener('click',function(){showView(b.dataset.view);});});
$$('[data-goto]').forEach(function(b){b.addEventListener('click',function(){showView(b.dataset.goto);});});

/* ── بطاقة رحلة ── */
function flightRoute(f){
  var sy=f.airport_iata||f.airport_id, other=f.connected_airport_iata||'—';
  return f.movement_type==='arrival'?{from:other,to:sy}:{from:sy,to:other};
}
function flightCard(f,compact){
  var r=flightRoute(f);
  var sched=f.movement_type==='arrival'?f.scheduled_arr_time:f.scheduled_dep_time;
  var est=f.movement_type==='arrival'?f.estimated_arr_time:f.estimated_dep_time;
  var act=f.movement_type==='arrival'?f.actual_arr_time:f.actual_dep_time;
  var nature=NATURE[f.record_nature]||'سجل';
  var html='<button type="button" class="flight-card'+(state.selectedFlight===f.event_id?' selected':'')+'" data-flight="'+escapeHtml(f.event_id)+'" aria-expanded="'+(state.selectedFlight===f.event_id)+'">'
    +'<span class="fc-top"><span dir="ltr">'+(escapeHtml(f.flight_number)||'—')+'</span><span>'+escapeHtml(f.flight_date||'')+'</span></span>'
    +'<span class="fc-route"><span class="fc-code">'+escapeHtml(r.from)+'</span><span class="fc-line"></span><span class="fc-code">'+escapeHtml(r.to)+'</span></span>'
    +'<span class="fc-cities"><span>'+escapeHtml(f.movement_type==='arrival'?(f.connected_city||''):(AIRPORT_AR[f.airport_id]||''))+'</span><span>'+escapeHtml(f.movement_type==='arrival'?(AIRPORT_AR[f.airport_id]||''):(f.connected_city||''))+'</span></span>'
    +'<span class="fc-airline"><span>'+escapeHtml(f.airline_name||'شركة غير مذكورة')+'</span><span class="badge '+escapeHtml(f.record_nature)+'">'+escapeHtml(nature)+'</span></span>'
    +'<span class="fc-times"><span><b>مجدول</b><span dir="ltr">'+escapeHtml(timeOf(sched))+'</span></span>'
    +(est?'<span><b>مقدّر</b><span dir="ltr">'+escapeHtml(timeOf(est))+'</span></span>':'')
    +(f.record_nature==='physical_movement'&&act?'<span><b>فعلي</b><span dir="ltr">'+escapeHtml(timeOf(act))+'</span></span>':'')
    +((STATUS[f.flight_status]&&STATUS[f.flight_status]!==nature)?'<span class="fc-status"><b>الحالة</b>'+escapeHtml(STATUS[f.flight_status])+'</span>':'')+'</span>';
  if(state.selectedFlight===f.event_id){
    html+='<span class="fc-detail">المصدر: '+escapeHtml(sourceAr(f.source))
      +(f.record_nature==='marketing_codeshare'&&f.operating_flight_number?' · رحلة المشغّلة: <span dir="ltr">'+escapeHtml(f.operating_flight_number)+'</span>':'')
      +(f.aircraft_registration?' · تسجيل الطائرة: <span dir="ltr">'+escapeHtml(f.aircraft_registration)+'</span>':'')
      +'<br>'+(f.record_nature==='scheduled_service'?'سجل مجدول — لا يثبت أن الرحلة طارت.':f.record_nature==='physical_movement'?'حركة مؤكدة بوقت فعلي.':'تصنيف محافظ — انظر المنهجية.')
      +' لقطة يومية، ليست بثاً حياً.</span>';
  }
  return html+'</button>';
}
function bindFlightCards(container){
  container.querySelectorAll('[data-flight]').forEach(function(el){
    el.addEventListener('click',function(){
      state.selectedFlight=state.selectedFlight===el.dataset.flight?null:el.dataset.flight;
      renderHeroFlights();renderFlights(false);
    });
  });
}

/* ── تحميل كل الرحلات (ترقيم يعمل حياً وثابتاً) ── */
function loadAllFlights(){
  var all=[],offset=0;
  function page(){
    return getJson('/api/flights?limit=500&offset='+offset).then(function(d){
      all=all.concat(d.flights||[]);
      if((d.flights||[]).length===500&&all.length<20000){offset+=500;return page();}
      state.flights=all.sort(function(a,b){return String(b.flight_date).localeCompare(String(a.flight_date));});
      state.flightsLoaded=true;
    });
  }
  return page();
}

/* ── الرئيسية ── */
function renderHeroFlights(){
  var apt=$('#hero-airport').value;
  var rows=state.flights.filter(function(f){return !apt||f.airport_id===apt;}).slice(0,6);
  var box=$('#hero-flight-list');
  box.innerHTML=rows.length?rows.map(function(f){return flightCard(f,true);}).join('')
    :'<div class="empty">لا سجلات لهذا المطار في النافذة الحالية — غياب بيانات، لا صفر رحلات.</div>';
  bindFlightCards(box);
}
$('#hero-airport').addEventListener('change',renderHeroFlights);

function loadHome(){
  getJson('/api/movements/stats').then(function(d){
    var total=(d.airport_events_breakdown||[]).reduce(function(s,a){return s+a.cnt;},0);
    var dates=(d.airport_events_breakdown||[]).map(function(a){return a.max_date;}).sort();
    $('#hero-stats').innerHTML=
      '<div class="stat"><span class="stat-num orange">'+fmt(total)+'</span><span class="stat-label">حدث رحلة مسجل</span></div>'
      +'<div class="stat"><span class="stat-num">'+fmt(d.total_unique_airlines)+'</span><span class="stat-label">شركة طيران</span></div>'
      +'<div class="stat"><span class="stat-num date" dir="ltr">'+escapeHtml(dates[dates.length-1]||'—')+'</span><span class="stat-label">أحدث تاريخ رحلة</span></div>';
    $('#home-coverage').innerHTML=(d.airport_events_breakdown||[]).slice().sort(function(a,b){return b.cnt-a.cnt;}).map(function(a){
      var mx=Math.max.apply(null,(d.airport_events_breakdown||[]).map(function(x){return x.cnt;}).concat([1]));
      return '<div class="src-row"><span>'+escapeHtml(AIRPORT_AR[a.airport_id]||a.airport_id)+' <span dir="ltr">'+escapeHtml(a.airport_id)+'</span></span><span>'+fmt(a.cnt)+' سجل · '+fmt(a.dates_count)+' يوم</span></div><div class="coverage-bar"><i style="width:'+Math.round(100*a.cnt/mx)+'%"></i></div>';
    }).join('')+'<p class="note">مطارات بلا سجلات في النافذة لا تظهر هنا — غيابها فجوة تغطية، لا صفر.</p>';
  }).catch(function(){$('#hero-stats').innerHTML='<div class="stat"><span class="stat-label">تعذّر تحميل الملخص</span></div>';});
  loadGeo('').then(function(){drawMap($('#hero-map'),null,-85);});
}
$$('.chip[data-nature]').forEach(function(ch){
  ch.addEventListener('click',function(){
    $$('.chip[data-nature]').forEach(function(c){c.classList.remove('active');c.setAttribute('aria-pressed','false');});ch.setAttribute('aria-pressed','true');
    ch.classList.add('active');state.mapNature=ch.dataset.nature;
    loadGeo(state.mapNature).then(function(){
      drawMap($('#hero-map'),null,-85);
      if(state.loaded.airports)drawMap($('#route-map'),state.selectedAirport);
    });
  });
});

/* ── الخريطة (SVG ذاتية، بلا بلاطات) ── */
function loadGeo(nature){
  var q=nature?'?record_nature='+encodeURIComponent(nature):'';
  return Promise.all([getJson('/api/geo/airports'+q),getJson('/api/geo/routes'+q)]).then(function(res){
    state.geoAirports=res[0];state.geoRoutes=res[1];
    var n=(res[1].features||[]).length;
    $('#hero-map-note').textContent=n?('تعرض الخريطة '+fmt(n)+' مساراً'+(nature?' من نوع «'+NATURE[nature]+'»':'')+' — أقواس تخطيطية، لا مسارات طيران فعلية.'):'لا مسارات من هذا النوع في النافذة الحالية.';
  });
}
function drawMap(container,onlyAirport,shiftX){
  if(!container||!state.geoRoutes)return;
  var w=1000,h=560,pad=74;
  var routes=(state.geoRoutes.features||[]).filter(function(f){
    return !onlyAirport||f.properties.from_airport===onlyAirport||f.properties.to_airport===onlyAirport;});
  var codes={};
  routes.forEach(function(f){codes[f.properties.from_airport]=1;codes[f.properties.to_airport]=1;});
  var ptsAll=(state.geoAirports.features||[]).filter(function(f){
    return codes[f.properties.iata_code]||f.properties.is_syrian_registry;});
  var lons=[],lats=[];
  ptsAll.forEach(function(f){lons.push(f.geometry.coordinates[0]);lats.push(f.geometry.coordinates[1]);});
  routes.forEach(function(f){f.geometry.coordinates.forEach(function(c){lons.push(c[0]);lats.push(c[1]);});});
  if(!lons.length){container.innerHTML='<div class="empty">لا مسارات لعرضها على الخريطة في النافذة الحالية.</div>';return;}
  var minLon=Math.min.apply(null,lons),maxLon=Math.max.apply(null,lons);
  var minLat=Math.min.apply(null,lats),maxLat=Math.max.apply(null,lats);
  var midLat=(minLat+maxLat)/2, kx=Math.cos(midLat*Math.PI/180);
  var spanX=Math.max(4,(maxLon-minLon)*kx), spanY=Math.max(3,maxLat-minLat);
  var scale=Math.min((w-2*pad)/spanX,(h-2*pad)/spanY);
  var ox=(w-spanX*scale)/2+(shiftX||0), oy=(h-spanY*scale)/2;
  function proj(lon,lat){return[ox+(lon-minLon)*kx*scale, oy+(maxLat-lat)*scale];}
  var grid='';
  for(var lon=Math.ceil(minLon/10)*10;lon<=maxLon;lon+=10){var x=proj(lon,midLat)[0];grid+='<line x1="'+x.toFixed(1)+'" y1="0" x2="'+x.toFixed(1)+'" y2="'+h+'" stroke="#141e2a"/>';}
  for(var lat=Math.ceil(minLat/10)*10;lat<=maxLat;lat+=10){var y=proj(midLat,lat)[1];grid+='<line x1="0" y1="'+y.toFixed(1)+'" x2="'+w+'" y2="'+y.toFixed(1)+'" stroke="#141e2a"/>';}
  var max=Math.max.apply(null,routes.map(function(f){return f.properties.event_count;}).concat([1]));
  var paths=routes.slice().sort(function(a,b){return a.properties.event_count-b.properties.event_count;}).map(function(f){
    var p=f.properties,coords=f.geometry.coordinates;
    var d=coords.map(function(c,i){var xy=proj(c[0],c[1]);return(i?'L':'M')+xy[0].toFixed(1)+' '+xy[1].toFixed(1);}).join(' ');
    var by=p.events_by_record_nature||{};
    var color=by.physical_movement>by.scheduled_service?'#3ecf8e':'#8fc1ee';
    var dash=by.marketing_codeshare&&!by.scheduled_service&&!by.physical_movement?' stroke-dasharray="6 5"':'';
    return '<path d="'+d+'" fill="none" stroke="'+color+'" stroke-width="'+(1.2+3.2*p.event_count/max).toFixed(1)+'" stroke-opacity="0.95" stroke-linecap="round"'+dash+'><title>'+escapeHtml(p.route_id)+' — '+fmt(p.event_count)+' حدث</title></path>';
  }).join('');
  var placed=[];
  var sorted=ptsAll.slice().sort(function(a,b){
    var pa=a.properties,pb=b.properties;
    var sa=(pa.iata_code===onlyAirport?1000:0)+(pa.is_syrian_registry?500:0)+(pa.event_count||0);
    var sb=(pb.iata_code===onlyAirport?1000:0)+(pb.is_syrian_registry?500:0)+(pb.event_count||0);
    return sb-sa;});
  var pts='',labels='';
  sorted.forEach(function(f){
    var p=f.properties,xy=proj(f.geometry.coordinates[0],f.geometry.coordinates[1]);
    var sy=p.is_syrian_registry, sel=p.iata_code===onlyAirport;
    pts+='<circle cx="'+xy[0].toFixed(1)+'" cy="'+xy[1].toFixed(1)+'" r="'+(sel?8:sy?6:3.5)+'" fill="'+(sy?'#e85d26':'#dde3e9')+'" stroke="#070b10" stroke-width="1.5"><title>'+escapeHtml(p.name_ar||p.iata_code)+'</title></circle>';
    if(!(sy||(p.event_count||0)>(onlyAirport?18:45)))return;
    var lw=44,lh=20,offsets=[[10,-6],[-54,-6],[10,16],[-54,16],[-22,-16],[-22,26]];
    for(var i=0;i<offsets.length;i++){
      var lx=xy[0]+offsets[i][0],ly=xy[1]+offsets[i][1];
      if(lx<4||ly<16||lx+lw>w-4||ly>h-4)continue;
      var clash=placed.some(function(r){return lx<r[0]+r[2]&&lx+lw>r[0]&&ly-lh<r[1]&&ly>r[1]-lh;});
      if(clash)continue;
      placed.push([lx,ly,lw]);
      labels+='<text x="'+lx.toFixed(1)+'" y="'+ly.toFixed(1)+'" fill="'+(sel?'#ffb38a':'#dde3e9')+'" font-size="16" font-weight="700" paint-order="stroke" stroke="#070b10" stroke-width="4">'+escapeHtml(p.iata_code)+'</text>';
      break;
    }
  });
  container.innerHTML='<svg viewBox="0 0 '+w+' '+h+'" preserveAspectRatio="xMidYMid meet" role="img" aria-label="خريطة مسارات تخطيطية"><rect width="'+w+'" height="'+h+'" fill="#070b10"/>'+grid+paths+pts+labels+'</svg>';
}

/* ── الرحلات: فلاتر حية ── */
function filteredFlights(){
  var q=$('#flight-search').value.trim().toLowerCase();
  var apt=$('#flight-airport').value,nat=$('#flight-nature').value,dir=$('#flight-direction').value;
  var from=$('#flight-start-date').value,to=$('#flight-end-date').value;
  return state.flights.filter(function(f){
    if(apt&&f.airport_id!==apt)return false;
    if(nat&&f.record_nature!==nat)return false;
    if(dir&&f.movement_type!==dir)return false;
    if(from&&f.flight_date<from)return false;
    if(to&&f.flight_date>to)return false;
    if(q){
      var hay=[f.flight_number,f.airline_name,f.connected_city,f.connected_airport_iata,f.airport_id,f.connected_country].join(' ').toLowerCase();
      if(hay.indexOf(q)===-1)return false;
    }
    return true;
  });
}
function renderFlights(resetShown){
  if(resetShown)state.shown=30;
  var rows=filteredFlights();
  $('#flight-count').textContent=state.flightsLoaded
    ?('يعرض '+fmt(Math.min(state.shown,rows.length))+' من '+fmt(rows.length)+' رحلة مطابقة'+(rows.length!==state.flights.length?' (من أصل '+fmt(state.flights.length)+' مسجلة)':''))
    :'جارٍ تحميل الرحلات…';
  var box=$('#flight-list');
  box.innerHTML=rows.length?rows.slice(0,state.shown).map(function(f){return flightCard(f,false);}).join('')
    :'<div class="empty">لا رحلات مطابقة لهذه الفلاتر. جرّب توسيع التاريخ أو إلغاء فلتر — الفراغ هنا نتيجة بحث، لا ادعاء أن لا رحلات أصلاً.</div>';
  bindFlightCards(box);
  $('#flight-more').style.display=rows.length>state.shown?'block':'none';
  $('#flight-more').textContent='عرض المزيد ('+fmt(rows.length-state.shown)+' متبقية)';
}
['flight-search','flight-airport','flight-nature','flight-direction','flight-start-date','flight-end-date'].forEach(function(id){
  document.getElementById(id).addEventListener('input',function(){renderFlights(true);});
  document.getElementById(id).addEventListener('change',function(){renderFlights(true);});
});
$('#flight-reset').addEventListener('click',function(){
  ['flight-search','flight-start-date','flight-end-date'].forEach(function(id){document.getElementById(id).value='';});
  ['flight-airport','flight-nature','flight-direction'].forEach(function(id){document.getElementById(id).value='';});
  renderFlights(true);
});
$('#flight-more').addEventListener('click',function(){state.shown+=30;renderFlights(false);});

/* ── المطارات والمسارات ── */
function loadAirportsView(){
  getJson('/api/airports').then(function(list){
    var ORDER=['DAM','ALP','LTK','DEZ','KAC','PMS'];var sy=list.filter(function(a){return AIRPORT_AR[a.airport_id];}).sort(function(a,b){return ORDER.indexOf(a.airport_id)-ORDER.indexOf(b.airport_id);});
    $('#airport-picker').innerHTML=sy.map(function(a){
      return '<button class="apt-btn'+(a.airport_id===state.selectedAirport?' active':'')+'" data-apt="'+escapeHtml(a.airport_id)+'"><b>'+escapeHtml(AIRPORT_AR[a.airport_id])+'</b><span dir="ltr">'+escapeHtml(a.iata_code)+' · '+escapeHtml(a.icao_code)+'</span></button>';
    }).join('');
    $$('#airport-picker .apt-btn').forEach(function(b){
      b.addEventListener('click',function(){
        state.selectedAirport=b.dataset.apt;
        $$('#airport-picker .apt-btn').forEach(function(x){x.classList.toggle('active',x===b);});
        renderRoutes();
      });
    });
    $('#airports-registry').innerHTML=sy.map(function(a){
      var url=safeHttpUrl(a.official_portal_url);
      return '<div class="src-row"><span>'+escapeHtml(a.name_ar||'')+' — '+escapeHtml(a.city_ar||'')+'</span><span dir="ltr">'+escapeHtml(a.iata_code)+' / '+escapeHtml(a.icao_code)+'</span>'
        +(url?'<a href="'+escapeHtml(url)+'" rel="noopener">البوابة</a>':'')+'</div>';
    }).join('');
  });
  loadGeo(state.mapNature).then(renderRoutes);
}
function renderRoutes(){
  drawMap($('#route-map'),state.selectedAirport);
  var apt=state.selectedAirport;
  var routes=(state.geoRoutes.features||[]).filter(function(f){
    return f.properties.from_airport===apt||f.properties.to_airport===apt;
  }).sort(function(a,b){return b.properties.event_count-a.properties.event_count;});
  $('#routes-title').textContent='وجهات '+(AIRPORT_AR[apt]||apt);
  $('#routes-count').textContent=routes.length?(fmt(routes.length)+' مساراً مسجلاً في النافذة الحالية'):'';
  $('#routes-list').innerHTML=routes.length?routes.map(function(f){
    var p=f.properties,by=p.events_by_record_nature||{};
    var other=p.from_airport===apt?p.to_airport:p.from_airport;
    var city=p.from_airport===apt?p.to_city_ar:p.from_city_ar;
    return '<article class="route-card"><div class="fc-route"><span class="fc-code">'+escapeHtml(apt)+'</span><span class="fc-line"></span><span class="fc-code">'+escapeHtml(other)+'</span></div>'
      +'<div class="fc-cities"><span>'+escapeHtml(AIRPORT_AR[apt]||apt)+'</span><span>'+escapeHtml(city||other)+'</span></div>'
      +'<div class="route-meta"><span><b>'+fmt(p.event_count)+'</b>حدث</span>'
      +(by.scheduled_service?'<span class="c-sched"><b>'+fmt(by.scheduled_service)+'</b>مجدولة</span>':'')
      +(by.physical_movement?'<span class="c-obs"><b>'+fmt(by.physical_movement)+'</b>مرصودة</span>':'')
      +(by.marketing_codeshare?'<span class="c-code"><b>'+fmt(by.marketing_codeshare)+'</b>تسويقية</span>':'')
      +'</div><p class="route-dates"><span dir="ltr">'+escapeHtml(p.first_date)+' → '+escapeHtml(p.last_date)+'</span><span>'+fmt(Math.round(p.distance_km))+' كم</span></p></article>';
  }).join(''):'<div class="empty">لا مسارات مسجلة لهذا المطار في النافذة الحالية — فجوة تغطية معلنة، لا صفر حركة.</div>';
}

/* ── التاريخ والتغطية ── */
function barChart(el,rows,valueFn,labelFn){
  if(!rows.length){el.innerHTML='<div class="empty">لا بيانات في هذه الفترة — فجوة معلنة.</div>';return;}
  var max=Math.max.apply(null,rows.map(valueFn).concat([1]));
  el.innerHTML='<div class="chart-axis"><span>'+fmt(max)+'</span><span>0</span></div><div class="chart-bars">'+rows.map(function(r){
    var v=valueFn(r);
    return '<div class="bar" style="height:'+Math.max(3,100*v/max)+'%" title="'+escapeHtml(labelFn(r))+'"></div>';
  }).join('')+'</div><div class="chart-x"><span dir="ltr">'+escapeHtml(labelFn(rows[0]).split(':')[0])+'</span><span dir="ltr">'+escapeHtml(labelFn(rows[rows.length-1]).split(':')[0])+'</span></div>';
}
function loadDaily(){
  var apt=$('#daily-airport').value;
  getJson('/api/movements/daily?airport_id='+encodeURIComponent(apt)).then(function(d){
    var rows=(d.daily_movements||[]).slice().sort(function(a,b){return String(a.flight_date).localeCompare(String(b.flight_date));});
    barChart($('#daily-chart'),rows,function(r){return r.total_movements||0;},
      function(r){return r.flight_date+': '+r.total_movements+' حركة مسجلة';});
    $('#daily-note').textContent=rows.length
      ?(fmt(rows.length)+' يوماً بسجلات، من '+rows[0].flight_date+' إلى '+rows[rows.length-1].flight_date+'. الأيام الغائبة من الرسم فجوات تغطية، لا أصفار.')
      :'لا أيام مسجلة لهذا المطار بعد.';
  });
}
$('#daily-airport').addEventListener('change',loadDaily);
function loadComparison(){
  var apt=$('#comparison-airport').value;
  getJson('/api/movements/comparison?airport_id='+encodeURIComponent(apt)).then(function(d){
    var rows=(d.comparison||[]).slice().sort(function(a,b){return String(b.flight_date).localeCompare(String(a.flight_date));});
    $('#comparison-table-body').innerHTML=rows.length?rows.map(function(r){
      return '<tr><td dir="ltr">'+escapeHtml(r.flight_date)+'</td><td>'+fmt(r.unique_event_count)+'</td><td>'+fmt(r.scheduled_service_count)+'</td><td>'+fmt(r.commercial_operational_event_count)+'</td><td>'+fmt(r.codeshare_record_count)+'</td></tr>';
    }).join(''):'<tr><td colspan="5">لا سجلات لهذا المطار في النافذة — فجوة، لا صفر.</td></tr>';
  });
}
$('#comparison-airport').addEventListener('change',loadComparison);
var COVERAGE_AR={regional_aggregate:'تجميع إقليمي',no_verified_dam_data:'لا بيانات دمشق موثقة',dam_scheduled_fids:'جداول دمشق المجدولة',dam_verified_physical_movement:'حركة دمشق مرصودة',live_regional_adsb:'رصد إقليمي حي',unknown:'غير معروف'};
function loadTimelineMonthByMonth(){
  getJson('/api/historical-coverage/timeline').then(function(d){
    $('#timeline-note').textContent='نافذة تدقيق 34 شهراً. التجميع الإقليمي لا يُقرأ كحركة دمشق، والشهر بلا بيانات موثقة يبقى معلناً كذلك.';
    $('#timeline-month-tbody').innerHTML=(d.timeline||[]).map(function(r){
      return '<tr><td dir="ltr">'+escapeHtml(r.source_period)+'</td><td>'+escapeHtml(COVERAGE_AR[r.dataset_category]||'حالة موثقة في المنهجية')+'</td><td>'+fmt(r.record_count)+'</td></tr>';
    }).join('');
  });
}
function loadHist2024(dir){
  getJson('/api/movements/historical-2024'+(dir?'?movement_type='+encodeURIComponent(dir):'')).then(function(d){
    var rows=d.records||d.data||[];
    $('#hist2024-summary').innerHTML='<p class="note">'+fmt(d.total)+' سجلاً يومياً مجمّعاً، من '+escapeHtml(d.earliest_observed_date)+' إلى '+escapeHtml(d.latest_observed_date)+(dir?' — '+(dir==='arrival'?'وصول فقط':'مغادرة فقط'):'')+'.</p>';
    var byMonth={};
    rows.forEach(function(r){var m=String(r.flight_date).slice(0,7);byMonth[m]=(byMonth[m]||0)+(r.total_recorded_operations||0);});
    var months=Object.keys(byMonth).sort().map(function(m){return{month:m,total:byMonth[m]};});
    barChart($('#hist2024-chart'),months,function(r){return r.total;},function(r){return r.month+': '+r.total+' عملية مجمّعة';});
  });
}
$$('[data-hist]').forEach(function(b){
  b.addEventListener('click',function(){
    $$('[data-hist]').forEach(function(x){x.classList.remove('active');});
    b.classList.add('active');loadHist2024(b.dataset.hist);
  });
});
function loadHistory(){loadDaily();loadComparison();loadTimelineMonthByMonth();loadHist2024('');}

/* ── المنهجية والبيانات ── */
var FRESH_AR={fresh:'حديث',stale:'قديم',blocked:'محجوب',empty:'فارغ',unknown:'غير معروف'};
function loadMethod(){
  getJson('/api/ingestion/health').then(function(d){
    var asOf=d.data_as_of||{};
    $('#ingestion-summary').innerHTML='<p>الحالة العامة: <b>'+escapeHtml({OPERATIONAL:'يعمل',STALE:'بيانات قديمة',DEGRADED:'متعثر جزئياً'}[d.overall_status]||'انظر التفاصيل')+'</b>'
      +' · أحدث تاريخ رحلة: <span dir="ltr">'+escapeHtml(asOf.latest_flight_date||'—')+'</span>'
      +' · آخر جلب ناجح: <span dir="ltr">'+escapeHtml(String(asOf.last_successful_retrieval||'—').slice(0,16).replace('T',' '))+'</span></p>';
    var src=(d.sources_health||[]).filter(function(s){return s.last_successful_retrieval;});
    $('#sources-list').innerHTML=src.length?src.map(function(s){
      return '<div class="src-row"><span>'+escapeHtml(sourceAr(s.source_id))+'</span><span>'+escapeHtml(FRESH_AR[s.computed_freshness]||'')+' · آخر نجاح <span dir="ltr">'+escapeHtml(String(s.last_successful_retrieval).slice(0,10))+'</span></span></div>';
    }).join(''):'<p class="note">لا مصادر ناجحة مسجلة بعد.</p>';
  });
  getJson('/api/quality').then(function(d){
    $('#quality-summary').innerHTML='<p>اجتازت البيانات <b>'+fmt(d.passed_checks)+' من '+fmt(d.total_checks)+'</b> فحص جودة'
      +(d.failed_checks?' — و<b>'+fmt(d.failed_checks)+'</b> فحص لم يجتز، تفاصيله أدناه.':' — بلا إخفاقات.')+'</p>';
    var CHECK_AR={airport_identifiers_validity:'صحة معرّفات المطارات',no_synthetic_zeros_on_missing_dates:'لا أصفار مصنوعة للأيام الغائبة',no_speculative_passenger_or_cargo_estimates:'لا تقديرات ركاب أو شحن تخمينية'};
    $('#quality-list').innerHTML=(d.checks||[]).map(function(c){
      return '<div class="src-row"><span>'+escapeHtml(CHECK_AR[c.check_name]||'فحص جودة موثّق')+'</span><span>'+(c.passed?'اجتياز':'إخفاق')+'</span></div>';
    }).join('');
  });
  getJson('/api/coverage').then(function(rows){
    $('#method-warnings').innerHTML='<p class="note">لكل مصدر نطاقه وفترته؛ لا تُجمع السلاسل المختلفة في رقم واحد. المصادر الموثقة: '+fmt(rows.length)+'.</p>'
      +rows.slice(0,6).map(function(r){
        return '<div class="src-row"><span>'+escapeHtml(String(r.scope||'').slice(0,60))+'</span><span dir="ltr">'+escapeHtml(r.earliest_observed_date||'')+' ← '+escapeHtml(r.latest_observed_date||'')+'</span></div>';
      }).join('');
  }).catch(function(){});
  if(window.STATIC_MODE){
    $('#export-note').textContent='في النسخة الثابتة: روابط التصدير الحية غير متاحة — البيانات المعروضة لقطة يومية كاملة للتصفح والفلترة.';
    $$('.export-list a').forEach(function(a){a.removeAttribute('href');a.setAttribute('aria-disabled','true');a.title='غير متاح في النسخة الثابتة';});
  }
}
$('#dedup-fold').addEventListener('toggle',function(e){
  if(!e.target.open||state.loaded.dedup)return;state.loaded.dedup=true;
  getJson('/api/deduplication?limit=100').then(function(d){
    $('#dedup-summary').innerHTML='<p class="note">سُجّلت '+fmt(d.total_comparisons_logged)+' مقارنة مطابقة بين المصادر. الحالات الغامضة تبقى منفصلة ولا تُدمج قسراً — التكرار المحتمل معلن، لا مخفي.</p>';
  });
});
function loadFids(dir){
  var url='/api/archived-fids/summary?start_date=2026-07-05&end_date=2026-09-09'+(dir?'&direction='+encodeURIComponent(dir):'');
  getJson(url).then(function(d){
    var s=d.summary||{};
    $('#fids-summary').innerHTML='<p class="note">جداول شاشات عرض مؤرشفة: '+fmt(s.total_archived_fids_records)+' سجل مجدول معروض على '+fmt(s.calendar_days_covered)+' يوماً'
      +(dir?' ('+(dir==='arrival'?'وصول':'مغادرة')+')':'')+' — معلومات مجدولة مؤرشفة، ليست حركات مرصودة فعلياً.</p>';
  });
}
$$('[data-fids]').forEach(function(b){
  b.addEventListener('click',function(){
    $$('[data-fids]').forEach(function(x){x.classList.remove('active');});
    b.classList.add('active');loadFids(b.dataset.fids);
  });
});
$('#archive-fold').addEventListener('toggle',function(e){
  if(!e.target.open||state.loaded.archive)return;state.loaded.archive=true;
  getJson('/api/historical-archive/coverage').then(function(d){
    var cov=d.snapshot_capture_coverage||{};
    $('#archive-summary').innerHTML='<p class="note">لقطات أرشيفية مكتشفة: '+fmt(cov.total_snapshots_discovered)+'، مسجلة: '+fmt(cov.total_snapshots_registered)+'. جداول معروضة تاريخياً، لا تأكيد حركة فعلية.</p>';
  }).catch(function(){$('#archive-summary').innerHTML='';});
  loadFids('');
});

/* ── إقلاع ── */
loadHome();
loadAllFlights().then(function(){renderHeroFlights();renderFlights(true);})
  .catch(function(){$('#flight-count').textContent='تعذّر تحميل الرحلات — حدّث الصفحة.';});
