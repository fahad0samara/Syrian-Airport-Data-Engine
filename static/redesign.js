'use strict';
/* مرصد حركة الطيران المدني السوري — تطبيق صفحة واحدة، 5 وجهات.
   كل زر/فلتر حيّ: يغيّر المحتوى فوراً مع عدد نتائج مرئي. */
function escapeHtml(value){return String(value==null?'':value).replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
function safeHttpUrl(value){try{var u=new URL(String(value||''));return(u.protocol==='http:'||u.protocol==='https:')?u.href:'';}catch(e){return '';}}
var $=function(s){return document.querySelector(s);};
var $$=function(s){return Array.from(document.querySelectorAll(s));};
var NATURE={scheduled_service:'مجدولة',physical_movement:'مرصودة تجارياً',marketing_codeshare:'مشاركة تسويقية',unverified_movement:'حركة غير مؤكدة'};
var STATUS={scheduled:'مجدولة',landed:'هبطت',departed:'أقلعت',active:'جارية',cancelled:'ملغاة',diverted:'حوّلت مسارها',unknown:'غير معروفة',arrived:'وصلت'};
var AIRPORT_AR={DAM:'دمشق',ALP:'حلب',DEZ:'دير الزور',LTK:'اللاذقية',KAC:'القامشلي',PMS:'تدمر'};
var SOURCE_AR={damairport_official:'بوابة مطار دمشق (سابقاً)',alpairport_official:'بوابة مطار حلب (سابقاً)',flightradar24:'رصد تجاري',gaca_fr24_dam:'بوابة هيئة الطيران — إعادة نشر تجارية',gaca_fr24_alp:'بوابة هيئة الطيران — إعادة نشر تجارية',gaca_fr24_dez:'بوابة هيئة الطيران — إعادة نشر تجارية',aviationstack:'بيانات طيران تجارية',aviationstack_live:'بيانات طيران تجارية',official_portal:'بوابة رسمية',deirezzorairport_official:'بوابة مطار دير الزور (سابقاً)',qamishliairport_official:'بوابة مطار القامشلي',adsb_exchange:'رصد جوي تبادلي',flightaware_aeroapi:'رصد تجاري ثانٍ',opensky_network:'شبكة رصد مفتوحة',ourairports:'قاعدة بيانات مطارات مفتوحة',syria_economic_monitor:'مرصد اقتصادي سوري',syrian_eaip:'دليل الطيران السوري الإلكتروني'};
function sourceAr(s){if(!s)return 'مصدر غير مذكور';return String(s).split('+').map(function(p){return SOURCE_AR[p]||'مصدر موثّق في سجل الأدلة';}).join(' + ');}
function fmt(n){if(n==null||n===''||isNaN(Number(n)))return '—';return Number(n).toLocaleString('en-US');}
/* أسماء عربية للمدن/الدول المتصلة (من مرجع المطارات المنسّق بالمشروع) ليعمل البحث بالعربية */
var CITY_AR={ADB:'إزمير',AMM:'عمّان',AMS:'أمستردام',AUH:'أبوظبي',AYT:'أنطاليا',BER:'برلين',BGW:'بغداد',BUH:'بوخارست',CGN:'كولونيا',CPH:'كوبنهاغن',DMM:'الدمام',DOH:'الدوحة',DUS:'دوسلدورف',DXB:'دبي',EBL:'أربيل',ESB:'أنقرة',EVN:'يريفان',IST:'إسطنبول',JED:'جدة',KWI:'مدينة الكويت',MCT:'مسقط',MJI:'طرابلس',OTP:'بوخارست',RUH:'الرياض',SAW:'إسطنبول',SHJ:'الشارقة',SVO:'موسكو',TIP:'طرابلس',VIE:'فيينا'};
var COUNTRY_AR={ADB:'تركيا',AMM:'الأردن',AMS:'هولندا',AUH:'الإمارات العربية المتحدة',AYT:'تركيا',BER:'ألمانيا',BGW:'العراق',BUH:'رومانيا',CGN:'ألمانيا',CPH:'الدنمارك',DMM:'السعودية',DOH:'قطر',DUS:'ألمانيا',DXB:'الإمارات العربية المتحدة',EBL:'العراق',ESB:'تركيا',EVN:'أرمينيا',IST:'تركيا',JED:'السعودية',KWI:'الكويت',MCT:'عُمان',MJI:'ليبيا',OTP:'رومانيا',RUH:'السعودية',SAW:'تركيا',SHJ:'الإمارات العربية المتحدة',SVO:'روسيا',TIP:'ليبيا',VIE:'النمسا'};
var CITY_NAME_AR={'sharjah':'الشارقة','amman':'عمّان','istanbul':'إسطنبول','dubai':'دبي','riyadh':'الرياض','kuwait city':'مدينة الكويت','kuwait':'الكويت','abu dhabi':'أبوظبي','jeddah':'جدة','doha':'الدوحة','amsterdam':'أمستردام','dammam':'الدمام','ankara':'أنقرة','erbil':'أربيل','bucharest':'بوخارست','düsseldorf':'دوسلدورف','dusseldorf':'دوسلدورف','baghdad':'بغداد','damascus':'دمشق','berlin':'برلين','otopeni':'بوخارست','antalya':'أنطاليا','gaziemir':'إزمير','deir ez-zor':'دير الزور','köln (cologne)':'كولونيا','cologne':'كولونيا','moscow':'موسكو','vienna':'فيينا','muscat':'مسقط','tripoli':'طرابلس','yerevan':'يريفان','copenhagen':'كوبنهاغن','aleppo':'حلب','latakia':'اللاذقية','qamishli':'القامشلي','palmyra':'تدمر'};
var AIRLINE_AR={'air arabia':'العربية للطيران','flynas':'فلاي ناس طيران ناس','turkish airlines':'الخطوط الجوية التركية','royal jordanian':'الملكية الأردنية','flydubai':'فلاي دبي','fly dubai':'فلاي دبي','fly cham':'فلاي شام','syrian airlines':'الخطوط الجوية السورية','syrianair':'الخطوط الجوية السورية','syrian air':'الخطوط الجوية السورية','ajet':'أي جيت','jazeera airways':'طيران الجزيرة','qatar airways':'الخطوط الجوية القطرية','kuwait airline':'الخطوط الجوية الكويتية','kuwait airways':'الخطوط الجوية الكويتية','etihad airways':'الاتحاد للطيران','pegasus':'بيغاسوس','flyadeal':'طيران أديل','sun express':'صن إكسبريس','dan air':'دان إير','sundair':'صند إير','emirates':'طيران الإمارات','gulf air':'طيران الخليج','oman air':'الطيران العماني','saudia':'الخطوط السعودية','leav aviation':'ليف للطيران','skyway airlines':'سكاي واي'};
function normalizeSearch(v){return String(v==null?'':v).toLowerCase().replace(/[\u064b-\u065f\u0670\u0640]/g,'').replace(/[إأآ]/g,'ا').replace(/ة/g,'ه').replace(/ى/g,'ي').replace(/ؤ/g,'و').replace(/ئ/g,'ي');}
/* رسالة خطأ عربية مع زر إعادة محاولة — الفشل لا يبقى فراغاً صامتاً */
function showLoadError(el,label,retry,colspan){
  if(!el)return;
  var inner='تعذّر تحميل '+escapeHtml(label)+'. تحقق من الاتصال ثم أعد المحاولة. <button type="button" class="btn-ghost" data-retry>إعادة المحاولة</button>';
  el.innerHTML=colspan?'<tr><td colspan="'+colspan+'"><div class="empty">'+inner+'</div></td></tr>':'<div class="empty">'+inner+'</div>';
  var b=el.querySelector('[data-retry]');
  if(b&&retry)b.addEventListener('click',function(){var r=retry();if(r&&r.catch)r.catch(function(){});});
}
function timeOf(iso){if(!iso)return '—';var m=String(iso).match(/T(\d{2}:\d{2})/);return m?m[1]:String(iso).slice(11,16)||'—';}
function getJson(url){return fetch(url).then(function(r){if(!r.ok)throw new Error(r.status);return r.json();});}

var state={flights:[],flightsLoaded:false,flightsError:false,shown:30,selectedFlight:null,geoAirports:null,geoRoutes:null,mapNature:'',selectedAirport:'DAM',loaded:{},loading:{}};

/* ── التنقل ── */
function showView(name){
  $$('.view').forEach(function(v){v.classList.toggle('active',v.id==='view-'+name);});
  $$('.nav-btn').forEach(function(b){var on=b.dataset.view===name;b.classList.toggle('active',on);if(on){b.setAttribute('aria-current','page');b.scrollIntoView({block:'nearest',inline:'center'});}else b.removeAttribute('aria-current');});
  window.scrollTo({top:0,behavior:'smooth'});
  if(name==='airports')loadViewOnce('airports',loadAirportsView);
  if(name==='history')loadViewOnce('history',loadHistory);
  if(name==='method')loadViewOnce('method',loadMethod);
}
function loadViewOnce(name,loader){
  if(state.loaded[name]||state.loading[name])return;
  state.loading[name]=true;
  loader().then(function(){state.loaded[name]=true;})
    .catch(function(){/* الخطأ معروض داخل الصفحة مع إعادة محاولة؛ العودة للصفحة تعيد الجلب */})
    .then(function(){state.loading[name]=false;});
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
      +'<br>'+(f.record_nature==='scheduled_service'?'سجل مجدول — لا يثبت أن الرحلة طارت.':f.record_nature==='physical_movement'?'مرصودة تجارياً — وقت فعلي مُبلَّغ من مزود تتبع تجاري، لا تأكيداً بمستشعر مدرج.':'تصنيف محافظ — انظر المنهجية.')
      +' لقطة دورية، ليست بثاً حياً.</span>';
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
      state.flightsTruncated=(d.flights||[]).length===500&&all.length>=20000;
      state.flights=all.sort(function(a,b){return String(b.flight_date).localeCompare(String(a.flight_date));});
      state.flightsLoaded=true;
    });
  }
  return page();
}

/* ── الرئيسية ── */
function flightsErrorHtml(){return '<div class="empty">تعذّر تحميل الرحلات. تحقق من الاتصال ثم أعد المحاولة. <button type="button" class="btn-ghost" data-retry-flights>إعادة المحاولة</button></div>';}
function bindFlightsRetry(box){var b=box.querySelector('[data-retry-flights]');if(b)b.addEventListener('click',function(){loadFlights();});}
function renderHeroFlights(){
  var box=$('#hero-flight-list');
  if(!state.flightsLoaded){
    box.innerHTML=state.flightsError?flightsErrorHtml():'<div class="empty">جارٍ تحميل الرحلات…</div>';
    bindFlightsRetry(box);return;
  }
  var apt=$('#hero-airport').value;
  var rows=state.flights.filter(function(f){return (!apt||f.airport_id===apt)&&f.record_nature!=='marketing_codeshare';})
    .slice().sort(function(a,b){return String(b.flight_date+' '+(b.scheduled_dep_time||b.scheduled_arr_time||'')).localeCompare(String(a.flight_date+' '+(a.scheduled_dep_time||a.scheduled_arr_time||'')));}).slice(0,6);
  box.innerHTML=rows.length?rows.map(function(f){return flightCard(f,true);}).join('')
    :'<div class="empty">لا سجلات لهذا المطار في النافذة الحالية — غياب بيانات، لا صفر رحلات.</div>';
  bindFlightCards(box);
}
function loadFlights(){
  state.flightsError=false;
  renderHeroFlights();renderFlights(false);
  return loadAllFlights().then(function(){renderHeroFlights();renderFlights(true);})
    .catch(function(){state.flightsError=true;renderHeroFlights();renderFlights(false);});
}
$('#hero-airport').addEventListener('change',renderHeroFlights);

function loadHomeStats(){
  return getJson('/api/movements/stats').then(function(d){
    var codeshareTotal=d.marketing_codeshare_count!=null?d.marketing_codeshare_count:(d.airport_events_breakdown||[]).reduce(function(s,a){return s+(a.codeshare_cnt||0);},0);
    var sc=d.scheduled_status_composition||{};
    var schedNote='سجل مجدول منشور — لا يثبت الطيران'
      +((sc.cancelled||sc.diverted||sc.unknown||sc.active)
        ?' (منها ملغاة '+fmt(sc.cancelled||0)+'، محوّلة '+fmt(sc.diverted||0)+'، جارية '+fmt(sc.active||0)+'، حالة غير معروفة '+fmt(sc.unknown||0)+')':'');
    $('#hero-stats').innerHTML=
       '<div class="stat"><span class="stat-num c-obs">'+fmt(d.observed_commercially_reported_count)+'</span><span class="stat-label">حركة مرصودة تجارياً (وقت فعلي مُبلَّغ، في '+fmt(d.observed_dates_count)+' يوماً)</span></div>'
      +'<div class="stat"><span class="stat-num">'+fmt(d.scheduled_record_count)+'</span><span class="stat-label">'+escapeHtml(schedNote)+'</span></div>'
      +'<div class="stat"><span class="stat-num">'+fmt(d.unverified_record_count)+'</span><span class="stat-label">حركة غير مؤكدة'+(codeshareTotal?' (+'+fmt(codeshareTotal)+' قائمة مشاركة تسويقية لا تُعد رحلات إضافية)':'')+'</span></div>'
      +'<div class="stat"><span class="stat-num">'+fmt(d.total_unique_airlines)+'</span><span class="stat-label">شركة طيران (بعد توحيد صيغ الأسماء)</span></div>'
      +'<div class="stat"><span class="stat-num date" dir="ltr">'+escapeHtml(d.latest_observed_date||'—')+'</span><span class="stat-label">أحدث رصد</span></div>'
      +'<div class="stat"><span class="stat-num date" dir="ltr">'+escapeHtml(d.furthest_scheduled_date||'—')+'</span><span class="stat-label">أبعد جدول منشور</span></div>'
      +'<p class="note hero-split-note">إجمالي السجلات الملتقطة '+fmt(d.total_record_count)+' سجلاً — خليط مجدول ومرصود، فلا يُقرأ عددَ رحلات منفذة، ولا نسبة تنفيذ تُستنتج منه (لا مقام رسمياً كاملاً).</p>';
    var scopeEl=$('#hero-scope');
    if(scopeEl)scopeEl.textContent='النطاق الفعلي: سجلات من '+fmt((d.airports_with_records||[]).length)+' مطارات ('+(d.airports_with_records||[]).map(function(x){return AIRPORT_AR[x]||x;}).join('، ')+')، والمرصود تجارياً في '+fmt(d.observed_dates_count)+' يوماً فقط — لا ادعاء بتغطية كل رحلة أو كل مطار.';
    $('#home-coverage').innerHTML=(d.airport_events_breakdown||[]).slice().sort(function(a,b){return b.cnt-a.cnt;}).map(function(a){
      var mx=Math.max.apply(null,(d.airport_events_breakdown||[]).map(function(x){return x.operating_cnt!=null?x.operating_cnt:x.cnt;}).concat([1]));
      return '<div class="src-row"><span>'+escapeHtml(AIRPORT_AR[a.airport_id]||a.airport_id)+' <span dir="ltr">'+escapeHtml(a.airport_id)+'</span></span><span>'+fmt(a.observed_cnt||0)+' مرصودة · '+fmt(a.scheduled_cnt||0)+' مجدولة · '+fmt(a.unverified_cnt||0)+' غير مؤكدة'+(a.codeshare_cnt?' + '+fmt(a.codeshare_cnt)+' تسويقي':'')+' · '+fmt(a.operating_dates_count!=null?a.operating_dates_count:a.dates_count)+' يوم</span></div><div class="coverage-bar"><i style="width:'+Math.round(100*(a.operating_cnt!=null?a.operating_cnt:a.cnt)/mx)+'%"></i></div>';
    }).join('')+'<p class="note">مطارات بلا سجلات في النافذة لا تظهر هنا — غيابها فجوة تغطية، لا صفر.</p>';
  }).catch(function(e){
    showLoadError($('#hero-stats'),'ملخص الحركة',loadHomeStats);
    $('#home-coverage').innerHTML='<p class="note">تعذّر تحميل تغطية المطارات.</p>';
    throw e;
  });
}
function loadHomeGeo(){
  return loadGeo(state.mapNature).then(function(){drawMap($('#hero-map'),null,-85);})
    .catch(function(e){
      $('#hero-map-note').textContent='تعذّر تحميل بيانات الخريطة.';
      showLoadError($('#hero-map'),'خريطة المسارات',loadHomeGeo);
      throw e;
    });
}
function loadHome(){loadHomeStats().catch(function(){});loadHomeGeo().catch(function(){});}
function syncNatureChips(){
  $$('.chip[data-nature]').forEach(function(c){
    var on=c.dataset.nature===state.mapNature;
    c.classList.toggle('active',on);c.setAttribute('aria-pressed',on?'true':'false');
  });
}
var natureSeq=0;
function setMapNature(nature){
  var seq=++natureSeq;
  return loadGeo(nature).then(function(){
    if(seq!==natureSeq)return;
    state.mapNature=nature;syncNatureChips();
    drawMap($('#hero-map'),null,-85);
    if(state.loaded.airports||$('#view-airports').classList.contains('active'))renderRoutes();
  });
}
$$('.chip[data-nature]').forEach(function(ch){
  ch.addEventListener('click',function(){
    $$('.chip[data-nature]').forEach(function(c){c.classList.remove('active');c.setAttribute('aria-pressed','false');});
    ch.classList.add('active');ch.setAttribute('aria-pressed','true');
    var attempt=function(){return setMapNature(ch.dataset.nature);};
    attempt().catch(function(){
      syncNatureChips();
      var note=$('#hero-map-note');
      note.innerHTML='تعذّر تحميل بيانات الخريطة لهذا الفلتر — بقي الفلتر السابق مفعّلاً. <button type="button" class="btn-ghost" data-retry>إعادة المحاولة</button>';
      var b=note.querySelector('[data-retry]');
      if(b)b.addEventListener('click',function(){attempt().catch(function(){});});
    });
  });
});

/* ── الخريطة (SVG ذاتية، بلا بلاطات) ── */
var geoSeq=0;
function loadGeo(nature){
  var seq=++geoSeq;
  var q=nature?'?record_nature='+encodeURIComponent(nature):'';
  return Promise.all([getJson('/api/geo/airports'+q),getJson('/api/geo/routes'+q)]).then(function(res){
    if(seq!==geoSeq)return; /* طلب أحدث تجاوز هذا — لا نكتب فوق حالته */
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
  var max=Math.max.apply(null,routes.map(function(f){return f.properties.operating_event_count!=null?f.properties.operating_event_count:f.properties.event_count;}).concat([1]));
  var paths=routes.slice().sort(function(a,b){return (a.properties.operating_event_count||a.properties.event_count)-(b.properties.operating_event_count||b.properties.event_count);}).map(function(f){
    var p=f.properties,coords=f.geometry.coordinates;
    var d=coords.map(function(c,i){var xy=proj(c[0],c[1]);return(i?'L':'M')+xy[0].toFixed(1)+' '+xy[1].toFixed(1);}).join(' ');
    var by=p.events_by_record_nature||{};
    var color=by.physical_movement>by.scheduled_service?'#3ecf8e':'#8fc1ee';
    var dash=by.marketing_codeshare&&!by.scheduled_service&&!by.physical_movement?' stroke-dasharray="6 5"':'';
    return '<path d="'+d+'" fill="none" stroke="'+color+'" stroke-width="'+(1.2+3.2*(p.operating_event_count!=null?p.operating_event_count:p.event_count)/max).toFixed(1)+'" stroke-opacity="0.95" stroke-linecap="round"'+dash+'><title>'+escapeHtml(p.route_id)+' — '+fmt(p.event_count)+' حدث</title></path>';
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
    if(!(sy||((p.operating_event_count!=null?p.operating_event_count:p.event_count)||0)>(onlyAirport?18:45)))return;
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
  var q=normalizeSearch($('#flight-search').value.trim());
  var apt=$('#flight-airport').value,nat=$('#flight-nature').value,dir=$('#flight-direction').value;
  var from=$('#flight-start-date').value,to=$('#flight-end-date').value;
  return state.flights.filter(function(f){
    if(apt&&f.airport_id!==apt)return false;
    if(nat&&f.record_nature!==nat)return false;
    if(dir&&f.movement_type!==dir)return false;
    if(from&&f.flight_date<from)return false;
    if(to&&f.flight_date>to)return false;
    if(q){
      var hay=normalizeSearch([f.flight_number,f.operating_flight_number,f.airline_name,AIRLINE_AR[String(f.airline_name||'').toLowerCase()],
        f.connected_city,f.connected_city_ar,CITY_AR[f.connected_airport_iata],
        CITY_NAME_AR[String(f.connected_city||'').toLowerCase()],
        f.connected_airport_iata,f.airport_id,AIRPORT_AR[f.airport_id],
        f.connected_country,COUNTRY_AR[f.connected_airport_iata]].join(' '));
      if(hay.indexOf(q)===-1)return false;
    }
    return true;
  });
}
function renderFlights(resetShown){
  if(resetShown)state.shown=30;
  var box=$('#flight-list');
  if(!state.flightsLoaded){
    $('#flight-count').textContent=state.flightsError?'تعذّر تحميل الرحلات.':'جارٍ تحميل الرحلات…';
    box.innerHTML=state.flightsError?flightsErrorHtml():'<div class="empty">جارٍ تحميل الرحلات…</div>';
    bindFlightsRetry(box);
    $('#flight-more').style.display='none';
    return;
  }
  var rows=filteredFlights();
  $('#flight-count').textContent='يعرض '+fmt(Math.min(state.shown,rows.length))+' من '+fmt(rows.length)+' سجل مطابقة (منها قوائم مشاركة تسويقية ليست رحلات إضافية)'+(rows.length!==state.flights.length?' (من أصل '+fmt(state.flights.length)+' سجل مسجل)':'')+(state.flightsTruncated?' — تنبيه: وصل التحميل حد 20,000 سجل فقد لا تكون القائمة كاملة.':'');
  box.innerHTML=rows.length?rows.slice(0,state.shown).map(function(f){return flightCard(f,false);}).join('')
    :'<div class="empty">لا رحلات مطابقة لهذه الفلاتر. جرّب توسيع التاريخ أو إلغاء فلتر — الفراغ هنا نتيجة بحث، لا ادعاء أن لا رحلات أصلاً.</div>';
  bindFlightCards(box);
  $('#flight-more').style.display=rows.length>state.shown?'block':'none';
  if(rows.length>state.shown)$('#flight-more').textContent='عرض المزيد ('+fmt(rows.length-state.shown)+' متبقية)';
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
  $('#airport-picker').innerHTML='<div class="empty">جارٍ تحميل المطارات…</div>';
  $('#airports-registry').innerHTML='جارٍ التحميل…';
  if(!state.geoRoutes)$('#routes-list').innerHTML='<div class="empty">جارٍ تحميل المسارات…</div>';
  var airportsP=getJson('/api/airports').then(function(list){
    var ORDER=['DAM','ALP','LTK','DEZ','KAC','PMS'];var sy=list.filter(function(a){return AIRPORT_AR[a.airport_id];}).sort(function(a,b){return ORDER.indexOf(a.airport_id)-ORDER.indexOf(b.airport_id);});
    $('#airport-picker').innerHTML=sy.map(function(a){
      return '<button class="apt-btn'+(a.airport_id===state.selectedAirport?' active':'')+'" aria-pressed="'+(a.airport_id===state.selectedAirport)+'" data-apt="'+escapeHtml(a.airport_id)+'"><b>'+escapeHtml(AIRPORT_AR[a.airport_id])+'</b><span dir="ltr">'+escapeHtml(a.iata_code)+' · '+escapeHtml(a.icao_code)+'</span></button>';
    }).join('');
    $$('#airport-picker .apt-btn').forEach(function(b){
      b.addEventListener('click',function(){
        state.selectedAirport=b.dataset.apt;
        $$('#airport-picker .apt-btn').forEach(function(x){x.classList.toggle('active',x===b);x.setAttribute('aria-pressed',x===b?'true':'false');});
        renderRoutes();
      });
    });
    $('#airports-registry').innerHTML=sy.map(function(a){
      var url=safeHttpUrl(a.official_portal_url);
      return '<div class="src-row"><span>'+escapeHtml(a.name_ar||'')+' — '+escapeHtml(a.city_ar||'')+'</span><span dir="ltr">'+escapeHtml(a.iata_code)+' / '+escapeHtml(a.icao_code)+'</span>'
        +(url?'<a href="'+escapeHtml(url)+'" rel="noopener">البوابة</a>':'')+'</div>';
    }).join('');
  }).catch(function(e){
    showLoadError($('#airport-picker'),'قائمة المطارات',loadAirportsView);
    $('#airports-registry').innerHTML='<p class="note">تعذّر تحميل سجل المطارات.</p>';
    throw e;
  });
  var geoP=loadGeo(state.mapNature).then(renderRoutes).catch(function(e){
    $('#routes-count').textContent='';
    showLoadError($('#routes-list'),'مسارات المطارات',loadAirportsView);
    throw e;
  });
  return Promise.all([airportsP,geoP]);
}
function renderRoutes(){
  if(!state.geoRoutes){$('#routes-list').innerHTML='<div class="empty">جارٍ تحميل المسارات…</div>';return;}
  drawMap($('#route-map'),state.selectedAirport);
  var apt=state.selectedAirport;
  var routes=(state.geoRoutes.features||[]).filter(function(f){
    return f.properties.from_airport===apt||f.properties.to_airport===apt;
  }).sort(function(a,b){return (b.properties.operating_event_count||b.properties.event_count)-(a.properties.operating_event_count||a.properties.event_count);});
  $('#routes-title').textContent='وجهات '+(AIRPORT_AR[apt]||apt);
  var natureLabel=state.mapNature?(NATURE[state.mapNature]||state.mapNature):'';
  $('#routes-count').innerHTML=(routes.length
      ?(fmt(routes.length)+' مساراً مسجلاً في النافذة الحالية'+(natureLabel?' — مفلترة بنوع «'+escapeHtml(natureLabel)+'» فقط، لا الإجمالي':''))
      :(natureLabel?'لا مسارات من نوع «'+escapeHtml(natureLabel)+'» لهذا المطار في النافذة الحالية':''))
    +(natureLabel?' <button type="button" class="btn-ghost" data-clear-nature>إلغاء فلتر طبيعة السجل</button>':'');
  var clearBtn=$('#routes-count').querySelector('[data-clear-nature]');
  if(clearBtn)clearBtn.addEventListener('click',function(){
    var attempt=function(){return setMapNature('');};
    attempt().catch(function(){
      var el=$('#routes-count');
      el.innerHTML='تعذّر إلغاء فلتر طبيعة السجل — ما يزال مفعّلاً بنوع «'+escapeHtml(natureLabel)+'». <button type="button" class="btn-ghost" data-retry>إعادة المحاولة</button>';
      var b=el.querySelector('[data-retry]');
      if(b)b.addEventListener('click',function(){attempt().catch(function(){});});
    });
  });
  $('#routes-list').innerHTML=routes.length?routes.map(function(f){
    var p=f.properties,by=p.events_by_record_nature||{};
    var other=p.from_airport===apt?p.to_airport:p.from_airport;
    var city=p.from_airport===apt?p.to_city_ar:p.from_city_ar;
    return '<article class="route-card"><div class="fc-route"><span class="fc-code">'+escapeHtml(apt)+'</span><span class="fc-line"></span><span class="fc-code">'+escapeHtml(other)+'</span></div>'
      +'<div class="fc-cities"><span>'+escapeHtml(AIRPORT_AR[apt]||apt)+'</span><span>'+escapeHtml(city||other)+'</span></div>'
      +'<div class="route-meta"><span><b>'+fmt(p.operating_event_count!=null?p.operating_event_count:p.event_count)+'</b>سجل تشغيلي</span>'
      +(by.scheduled_service?'<span class="c-sched"><b>'+fmt(by.scheduled_service)+'</b>مجدولة</span>':'')
      +(by.physical_movement?'<span class="c-obs"><b>'+fmt(by.physical_movement)+'</b>مرصودة</span>':'')
      +(by.marketing_codeshare?'<span class="c-code"><b>'+fmt(by.marketing_codeshare)+'</b>تسويقية</span>':'')
      +'</div><p class="route-dates"><span dir="ltr">'+escapeHtml(p.first_date)+' → '+escapeHtml(p.last_date)+'</span><span>'+fmt(Math.round(p.distance_km))+' كم</span></p></article>';
  }).join(''):'<div class="empty">'+(natureLabel?'لا مسارات من نوع «'+escapeHtml(natureLabel)+'» لهذا المطار — جرّب إلغاء فلتر طبيعة السجل أعلاه؛ الفراغ هنا نتيجة فلتر، لا صفر حركة.':'لا مسارات مسجلة لهذا المطار في النافذة الحالية — فجوة تغطية معلنة، لا صفر حركة.')+'</div>';
}

/* ── التاريخ والتغطية ── */
function barChart(el,rows,valueFn,labelFn,opts){
  opts=opts||{};
  if(!rows.length){el.innerHTML='<div class="empty">لا بيانات في هذه الفترة — فجوة معلنة.</div>';return;}
  var max=Math.max.apply(null,rows.map(valueFn).concat([1]));
  el.innerHTML='<div class="chart-axis"><span>'+fmt(max)+'</span><span>0</span></div><div class="chart-bars">'+rows.map(function(r,i){
    var v=valueFn(r);
    var brk=(opts.breakBefore&&opts.breakBefore(r,i))?'<div class="chart-break" title="كسر تغطية: تغيّر مزيج الالتقاط"><span>كسر تغطية</span></div>':'';
    var cls=opts.classFn?(' '+opts.classFn(r,i)):'';
    return brk+'<div class="bar'+cls+'" style="height:'+Math.max(3,100*v/max)+'%" title="'+escapeHtml(labelFn(r))+'"></div>';
  }).join('')+'</div><div class="chart-x"><span dir="ltr">'+escapeHtml(labelFn(rows[0]).split(':')[0])+'</span><span dir="ltr">'+escapeHtml(labelFn(rows[rows.length-1]).split(':')[0])+'</span></div>';
}
function loadDaily(){
  var apt=$('#daily-airport').value;
  $('#daily-chart').innerHTML='<div class="empty">جارٍ التحميل…</div>';
  /* Stacked by record nature from the comparison endpoint: a single
     mixed total bar hid that most days are scheduled listings with
     few or no observed movements. Codeshare listings are excluded
     (not extra flights); unverified shown in grey. */
  return getJson('/api/movements/comparison?airport_id='+encodeURIComponent(apt)).then(function(d){
    var byDate={};
    (d.comparison||[]).forEach(function(r){
      var day=byDate[r.flight_date]||(byDate[r.flight_date]={flight_date:r.flight_date,observed:0,scheduled:0,unverified:0});
      day.observed+=r.observed_physical_movement_count!=null?r.observed_physical_movement_count:(r.commercial_operational_event_count||0);
      day.scheduled+=r.scheduled_service_count||0;
      day.unverified+=r.unverified_movement_count!=null?r.unverified_movement_count:(r.unverified_count||0);
    });
    var rows=Object.keys(byDate).sort().map(function(k){return byDate[k];});
    var max=Math.max.apply(null,rows.map(function(r){return r.observed+r.scheduled+r.unverified;}).concat([1]));
    $('#daily-chart').innerHTML=rows.length
      ?('<div class="chart-axis"><span>'+fmt(max)+'</span><span>0</span></div><div class="chart-bars">'
        +rows.map(function(r,i){
          var total=r.observed+r.scheduled+r.unverified;
          var brk=(i>0&&((rows[i-1].observed>0)!==(r.observed>0)))?'<div class="chart-break" title="كسر تغطية: تغيّر مزيج الالتقاط"><span>كسر تغطية</span></div>':'';
          var seg=function(v,cls){return v?'<i class="bar-seg '+cls+'" style="height:'+(100*v/total)+'%"></i>':'';};
          return brk+'<div class="bar stacked" style="height:'+Math.max(3,100*total/max)+'%" title="'+escapeHtml(r.flight_date+': '+fmt(r.observed)+' مرصودة تجارياً · '+fmt(r.scheduled)+' مجدولة'+(r.unverified?' · '+fmt(r.unverified)+' غير مؤكدة':''))+'">'
            +seg(r.unverified,'seg-unv')+seg(r.scheduled,'seg-sched')+seg(r.observed,'seg-obs')+'</div>';
        }).join('')
        +'</div><div class="chart-x"><span dir="ltr">'+escapeHtml(rows[0].flight_date)+'</span><span dir="ltr">'+escapeHtml(rows[rows.length-1].flight_date)+'</span></div>')
      :'<div class="empty">لا بيانات في هذه الفترة — فجوة معلنة.</div>';
    $('#daily-note').textContent=rows.length
      ?(fmt(rows.length)+' يوماً بسجلات، من '+rows[0].flight_date+' إلى '+rows[rows.length-1].flight_date+'. كل عمود مقسوم: أخضر مرصود تجارياً، أزرق مجدول منشور، رمادي غير مؤكد — قوائم المشاركة التسويقية مستبعدة لأنها ليست رحلات إضافية. المزيج يختلف من يوم لآخر (منها أيام بلا التقاط AviationStack، الذي يُلتقط 24 يوماً في الشهر لدمشق وحلب صباحاً)؛ فتفاوت الأعمدة قد يعكس تفاوت التغطية لا تفاوت الحركة، وغياب الأخضر في يوم لا يعني أن رحلاته لم تطر، وخط «كسر تغطية» يعلّم الانتقال بين أيام فيها رصد وأيام مجدولة فقط. الأيام الغائبة من الرسم فجوات تغطية، لا أصفار.')
      :'لا أيام مسجلة لهذا المطار بعد.';
  }).catch(function(e){$('#daily-note').textContent='';showLoadError($('#daily-chart'),'السجلات اليومية الملتقطة',loadDaily);throw e;});
}
$('#daily-airport').addEventListener('change',function(){loadDaily().catch(function(){});});
function loadComparison(){
  var apt=$('#comparison-airport').value;
  $('#comparison-table-body').innerHTML='<tr><td colspan="5">جارٍ التحميل…</td></tr>';
  return getJson('/api/movements/comparison?airport_id='+encodeURIComponent(apt)).then(function(d){
    var rows=(d.comparison||[]).slice().sort(function(a,b){return String(b.flight_date).localeCompare(String(a.flight_date));});
    var csc=d.scheduled_status_composition||{};
    var cnote=$('#comparison-note');
    if(cnote&&Object.keys(csc).length)cnote.textContent='تركيبة «المجدولة» لهذا المطار ليست نقية: مجدولة الحالة '+fmt(csc.scheduled||0)+'، ملغاة '+fmt(csc.cancelled||0)+'، محوّلة '+fmt(csc.diverted||0)+'، جارية '+fmt(csc.active||0)+'، حالة غير معروفة '+fmt(csc.unknown||0)+' — فلا تُقرأ كلها رحلات ستطير. '+cnote.textContent.replace(/^تركيبة[^.]*\. /,'');
    $('#comparison-table-body').innerHTML=rows.length?rows.map(function(r){
      return '<tr><td dir="ltr">'+escapeHtml(r.flight_date)+'</td><td>'+fmt(r.observed_unique_movement_count!=null?r.observed_unique_movement_count:r.unique_event_count)+'</td><td>'+fmt(r.scheduled_service_count)+'</td><td>'+fmt(r.commercial_operational_event_count)+'</td><td>'+fmt(r.codeshare_record_count)+'</td></tr>';
    }).join(''):'<tr><td colspan="5">لا سجلات لهذا المطار في النافذة — فجوة، لا صفر.</td></tr>';
  }).catch(function(e){showLoadError($('#comparison-table-body'),'جدول المقارنة',loadComparison,5);throw e;});
}
$('#comparison-airport').addEventListener('change',function(){loadComparison().catch(function(){});});
var COVERAGE_AR={regional_aggregate:'تجميع إقليمي',no_verified_dam_data:'لا بيانات دمشق موثقة',dam_scheduled_fids:'جداول دمشق المجدولة',dam_verified_physical_movement:'حركة دمشق مرصودة',live_regional_adsb:'رصد إقليمي حي',dam_operational_records:'سجلات دمشق التشغيلية بعد نافذة التدقيق',unknown:'غير معروف'};
function loadTimelineMonthByMonth(){
  $('#timeline-month-tbody').innerHTML='<tr><td colspan="3">جارٍ التحميل…</td></tr>';
  return getJson('/api/historical-coverage/timeline').then(function(d){
    $('#timeline-note').textContent='النافذة: '+(d.total_months?fmt(d.total_months)+' شهراً':'')+' — تدقيق تاريخي ثم امتداد تشغيلي من قاعدة البيانات. التجميع الإقليمي لا يُقرأ كحركة دمشق، والشهر بلا بيانات موثقة يبقى معلناً كذلك، وقوائم المشاركة التسويقية لا تُحتسب في عدّ الشهر.';
    $('#timeline-month-tbody').innerHTML=(d.timeline||[]).map(function(r){
      return '<tr><td dir="ltr">'+escapeHtml(r.source_period)+'</td><td>'+escapeHtml(COVERAGE_AR[r.dataset_category]||'حالة موثقة في المنهجية')+'</td><td>'+fmt(r.record_count)+'</td></tr>';
    }).join('');
  }).catch(function(e){$('#timeline-note').textContent='';showLoadError($('#timeline-month-tbody'),'خط التغطية الزمني',loadTimelineMonthByMonth,3);throw e;});
}
function loadHist2024(dir){
  $('#hist2024-summary').innerHTML='<p class="note">جارٍ التحميل…</p>';
  return getJson('/api/movements/historical-2024'+(dir?'?movement_type='+encodeURIComponent(dir):'')).then(function(d){
    var rows=d.records||d.data||[];
    var comp=d.status_composition||{};
    $('#hist2024-summary').innerHTML='<p class="note">'+fmt(d.total)+' صفاً يومياً (289 يوماً × اتجاهين)، من '+escapeHtml(d.earliest_observed_date)+' إلى '+escapeHtml(d.latest_observed_date)+(dir?' — '+(dir==='arrival'?'وصول فقط':'مغادرة فقط'):'')+'. تركيبة الحالات في المجموع: هبطت '+fmt(comp.landed||0)+'، مجدولة '+fmt(comp.scheduled||0)+'، جارية '+fmt(comp.active||0)+'، غير معروفة '+fmt(comp.unknown||0)+'، محوّلة '+fmt(comp.diverted||0)+'، ملغاة '+fmt(comp.cancelled||0)+' — المجموع الشهري وحده يخفي هذه التركيبة.</p>';
    var byMonth={};
    rows.forEach(function(r){var m=String(r.flight_date).slice(0,7);byMonth[m]=(byMonth[m]||0)+(r.total_recorded_operations||0);});
    var months=Object.keys(byMonth).sort().map(function(m){return{month:m,total:byMonth[m]};});
    barChart($('#hist2024-chart'),months,function(r){return r.total;},
      function(r){return r.month+': '+r.total+' عملية مجمّعة'+(r.month==='2024-10'?' (شهر جزئي حتى 2024-10-15)':'');},
      {classFn:function(r){return r.month==='2024-10'?'bar-partial':'';}});
  }).catch(function(e){$('#hist2024-chart').innerHTML='';showLoadError($('#hist2024-summary'),'سجلات 2024',function(){return loadHist2024(dir);});throw e;});
}
$$('[data-hist]').forEach(function(b){
  b.addEventListener('click',function(){
    $$('[data-hist]').forEach(function(x){x.classList.remove('active');x.setAttribute('aria-pressed','false');});
    b.classList.add('active');b.setAttribute('aria-pressed','true');loadHist2024(b.dataset.hist).catch(function(){});
  });
});
function loadHistory(){return Promise.all([loadDaily(),loadComparison(),loadTimelineMonthByMonth(),loadHist2024('')]);}

/* ── المنهجية والبيانات ── */
var FRESH_AR={fresh:'حديث',stale:'قديم',blocked:'محجوب',empty:'فارغ',unknown:'غير معروف'};
function loadMethod(){
  $('#ingestion-summary').innerHTML='جارٍ التحميل…';
  $('#quality-summary').innerHTML='جارٍ التحميل…';
  var healthP=getJson('/api/ingestion/health').then(function(d){
    var asOf=d.data_as_of||{};
    $('#ingestion-summary').innerHTML='<p>الحالة العامة: <b>'+escapeHtml({OPERATIONAL:'يعمل',STALE:'بيانات قديمة',DEGRADED:'متعثر جزئياً'}[d.overall_status]||'انظر التفاصيل')+'</b>'
      +' · أحدث رصد: <span dir="ltr">'+escapeHtml(asOf.latest_observed_date||'—')+'</span>'
      +' · أبعد جدول منشور: <span dir="ltr">'+escapeHtml(asOf.furthest_scheduled_date||'—')+'</span>'
      +' · آخر جلب ناجح: <span dir="ltr">'+escapeHtml(String(asOf.last_successful_retrieval||'—').slice(0,16).replace('T',' '))+'</span></p>';
    var src=(d.sources_health||[]).filter(function(s){return s.last_successful_retrieval;});
    $('#sources-list').innerHTML=src.length?src.map(function(s){
      return '<div class="src-row"><span>'+escapeHtml(sourceAr(s.source_id))+'</span><span>'+escapeHtml(FRESH_AR[s.computed_freshness]||'')+' · آخر نجاح <span dir="ltr">'+escapeHtml(String(s.last_successful_retrieval).slice(0,10))+'</span></span></div>';
    }).join(''):'<p class="note">لا مصادر ناجحة مسجلة بعد.</p>';
  }).catch(function(e){
    showLoadError($('#ingestion-summary'),'حالة الجلب والمصادر',loadMethod);
    $('#sources-list').innerHTML='<p class="note">تعذّر تحميل قائمة المصادر.</p>';
    throw e;
  });
  var qualityP=getJson('/api/quality').then(function(d){
    $('#quality-summary').innerHTML='<p>اجتازت البيانات <b>'+fmt(d.passed_checks)+' من '+fmt(d.total_checks)+'</b> فحص جودة'
      +(d.failed_checks?' — و<b>'+fmt(d.failed_checks)+'</b> فحص أخفق، تفاصيله أدناه.':' — بلا إخفاقات.')+(d.not_evaluable_checks?' و'+fmt(d.not_evaluable_checks)+' فحص لا يمكن تقييمه لعدم كفاية البيانات.':'')+'</p>';
    var CHECK_AR={airport_identifiers_validity:'صحة معرّفات المطارات',no_synthetic_zeros_on_missing_dates:'لا أصفار مصنوعة للأيام الغائبة',no_speculative_passenger_or_cargo_estimates:'لا تقديرات ركاب أو شحن تخمينية',codeshare_integrity:'سلامة قوائم المشاركة التسويقية (رقم مشغّلة مميز)',flight_status_taxonomy_validity:'صحة تصنيف حالات الرحلات',route_classification_integrity:'سلامة تصنيف المسارات (محلي/دولي)',timestamp_iso8601_utc_compliance:'توافق الطوابع الزمنية مع UTC',deduplication_uniqueness:'تفرّد السجلات بعد إزالة التكرار',multi_airport_scope_isolation:'عزل نطاقات المطارات عن بعضها',damascus_layer_b_separation:'فصل طبقة دمشق اليومية ومطابقتها'};
    $('#quality-list').innerHTML=(d.checks||[]).map(function(c){
      var st=c.status||(c.passed?'passed':'failed');
      var label=st==='passed'?'اجتياز':st==='not_evaluable'?'لا يمكن التقييم (لا بيانات كافية)':'إخفاق';
      return '<div class="src-row"><span>'+escapeHtml(CHECK_AR[c.check_name]||c.check_name)+'</span><span>'+label+'</span></div>';
    }).join('');
  }).catch(function(e){
    showLoadError($('#quality-summary'),'فحوص الجودة',loadMethod);
    $('#quality-list').innerHTML='<p class="note">تعذّر تحميل تفاصيل فحوص الجودة.</p>';
    throw e;
  });
  var coverageP=getJson('/api/coverage').then(function(rows){
    $('#method-warnings').innerHTML='<p class="note">التغطية مشتقة من قاعدة البيانات التشغيلية لحظة التصدير؛ لكل مطار نطاقه وفترته ولا تُجمع السلاسل المختلفة في رقم واحد. المطارات المرصودة: '+fmt(rows.length)+'.</p>'
      +rows.slice(0,6).map(function(r){
        return '<div class="src-row"><span>'+escapeHtml(String(r.scope||'').slice(0,60))+'</span><span dir="ltr">'+escapeHtml(r.earliest_observed_date||'')+' ← '+escapeHtml(r.latest_observed_date||'')+'</span></div>';
      }).join('');
  }).catch(function(e){showLoadError($('#method-warnings'),'نطاقات المصادر',loadMethod);throw e;});
  if(window.STATIC_MODE){
    $('#export-note').textContent='في النسخة الثابتة: ملفات الوصف المرافق والمسارات والمطارات الجغرافية متاحة للتنزيل أعلاه من نفس اللقطة اليومية؛ التصدير عند الطلب بصيغ أخرى غير متاح هنا.';
  }
  return Promise.all([healthP,qualityP,coverageP]);
}
function loadDedup(){
  if(state.loaded.dedup||state.loading.dedup)return Promise.resolve();
  state.loading.dedup=true;
  $('#dedup-summary').innerHTML='جارٍ التحميل…';
  return getJson('/api/deduplication?limit=100').then(function(d){
    state.loaded.dedup=true;
    var ov=d.overlap_audit||{};
    $('#dedup-summary').innerHTML='<p class="note">ازدواج معلن لا مخفي: '+fmt(ov.scheduled_observed_same_leg_pairs||0)+' زوج مجدول+مرصود للرحلة نفسها، و'+fmt((ov.duplicate_scheduled_keys||[]).length)+' مفاتيح مجدولة مكررة'+((ov.duplicate_scheduled_keys||[]).length?' ('+ov.duplicate_scheduled_keys.map(function(x){return escapeHtml(x.flight_number)+' في '+escapeHtml(x.flight_date);}).join('، ')+')':'')+' — الأعداد الرئيسية مفصولة بطبيعة السجل فلا يُحسب أيٌّ منها رحلة إضافية في مجموع واحد.</p><p class="note">سُجّلت '+fmt(d.total_comparisons_logged)+' مقارنة مطابقة بين المصادر. الحالات الغامضة تبقى منفصلة ولا تُدمج قسراً — التكرار المحتمل معلن، لا مخفي. وتطابق سجلين من مزودين لا يُحسب تأكيداً مزدوجاً ما لم يثبت استقلال تغذيتيهما.</p>';
  }).catch(function(e){showLoadError($('#dedup-summary'),'مقارنات مطابقة المصادر',loadDedup);throw e;})
    .then(function(){state.loading.dedup=false;},function(e){state.loading.dedup=false;throw e;});
}
$('#dedup-fold').addEventListener('toggle',function(e){
  if(e.target.open)loadDedup().catch(function(){});
});
function loadFids(dir){
  var url='/api/archived-fids/summary?start_date=2026-07-05&end_date=2026-09-09'+(dir?'&direction='+encodeURIComponent(dir):'');
  $('#fids-summary').innerHTML='<p class="note">جارٍ التحميل…</p>';
  return getJson(url).then(function(d){
    var s=d.summary||{};
    $('#fids-summary').innerHTML='<p class="note">جداول شاشات عرض مؤرشفة: '+fmt(s.total_archived_fids_records)+' سجل مجدول معروض على '+fmt(s.calendar_days_covered)+' يوماً'
      +(dir?' ('+(dir==='arrival'?'وصول':'مغادرة')+')':'')+' — معلومات مجدولة مؤرشفة، ليست حركات مرصودة تجارياً.</p>';
  }).catch(function(e){showLoadError($('#fids-summary'),'جداول الشاشات المؤرشفة',function(){return loadFids(dir);});throw e;});
}
$$('[data-fids]').forEach(function(b){
  b.addEventListener('click',function(){
    $$('[data-fids]').forEach(function(x){x.classList.remove('active');x.setAttribute('aria-pressed','false');});
    b.classList.add('active');b.setAttribute('aria-pressed','true');loadFids(b.dataset.fids).catch(function(){});
  });
});
function loadArchive(){
  if(state.loaded.archive||state.loading.archive)return Promise.resolve();
  state.loading.archive=true;
  $('#archive-summary').innerHTML='جارٍ التحميل…';
  return getJson('/api/historical-archive/coverage').then(function(d){
    state.loaded.archive=true;
    var cov=d.snapshot_capture_coverage||{};
    $('#archive-summary').innerHTML='<p class="note">لقطات أرشيفية مكتشفة: '+fmt(cov.total_snapshots_discovered)+'، مسجلة: '+fmt(cov.total_snapshots_registered)+'. جداول معروضة تاريخياً، لا تأكيد حركة فعلية.</p>';
  }).catch(function(e){showLoadError($('#archive-summary'),'تغطية الأرشيف التاريخي',loadArchive);throw e;})
    .then(function(){state.loading.archive=false;},function(e){state.loading.archive=false;throw e;});
}
$('#archive-fold').addEventListener('toggle',function(e){
  if(!e.target.open)return;
  loadArchive().catch(function(){});
  loadFids('').catch(function(){});
});

/* ── إقلاع ── */
renderHeroFlights();
renderFlights(true);
loadHome();
loadFlights();
