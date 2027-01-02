'use strict';
var EN=document.documentElement.lang==='en';
function L(ar,en){return EN?en:ar;}
function plural(n,one,many){return EN?(n===1?one:many):many;}
/* مرصد حركة الطيران المدني السوري — تطبيق صفحة واحدة، 5 وجهات.
   كل زر/فلتر حيّ: يغيّر المحتوى فوراً مع عدد نتائج مرئي. */
function escapeHtml(value){return String(value==null?'':value).replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
function safeHttpUrl(value){try{var u=new URL(String(value||''));return(u.protocol==='http:'||u.protocol==='https:')?u.href:'';}catch(e){return '';}}
var $=function(s){return document.querySelector(s);};
var $$=function(s){return Array.from(document.querySelectorAll(s));};
var NATURE=EN?{scheduled_service:'Scheduled only',physical_movement:'Commercially observed',marketing_codeshare:'Marketing codeshare',unverified_movement:'Unconfirmed'}:{scheduled_service:'مجدولة',physical_movement:'مرصودة تجارياً',marketing_codeshare:'مشاركة تسويقية',unverified_movement:'حركة غير مؤكدة'};
var STATUS=EN?{scheduled:'Scheduled',landed:'Landed',departed:'Departed',active:'In progress',cancelled:'Cancelled',diverted:'Diverted',unknown:'Unknown',arrived:'Arrived'}:{scheduled:'مجدولة',landed:'هبطت',departed:'أقلعت',active:'جارية',cancelled:'ملغاة',diverted:'حوّلت مسارها',unknown:'غير معروفة',arrived:'وصلت'};
var AIRPORT_AR={DAM:'دمشق',ALP:'حلب',DEZ:'دير الزور',LTK:'اللاذقية',KAC:'القامشلي',PMS:'تدمر'};
var AIRPORT_EN={DAM:'Damascus',ALP:'Aleppo',DEZ:'Deir ez-Zor',LTK:'Latakia',KAC:'Qamishli',PMS:'Palmyra'};
function airportName(code){return (EN?AIRPORT_EN:AIRPORT_AR)[code]||code;}
var SOURCE_AR={damairport_official:'بوابة مطار دمشق (سابقاً)',alpairport_official:'بوابة مطار حلب (سابقاً)',flightradar24:'رصد تجاري',gaca_fr24_dam:'بوابة هيئة الطيران — إعادة نشر Flightradar24',gaca_fr24_alp:'بوابة هيئة الطيران — إعادة نشر Flightradar24',gaca_fr24_dez:'بوابة هيئة الطيران — إعادة نشر Flightradar24',aviationstack:'بيانات طيران تجارية',aviationstack_live:'بيانات طيران تجارية',official_portal:'بوابة رسمية',deirezzorairport_official:'بوابة مطار دير الزور (سابقاً)',qamishliairport_official:'بوابة مطار القامشلي',adsb_exchange:'رصد جوي تبادلي',flightaware_aeroapi:'رصد تجاري ثانٍ',opensky_network:'شبكة رصد مفتوحة',ourairports:'قاعدة بيانات مطارات مفتوحة',syria_economic_monitor:'مرصد اقتصادي سوري',syrian_eaip:'دليل الطيران السوري الإلكتروني'};
var SOURCE_EN={damairport_official:'Damascus airport portal (former)',alpairport_official:'Aleppo airport portal (former)',flightradar24:'Flightradar24 (commercial tracking)',gaca_fr24_dam:'GACA portal — republishes Flightradar24 data, not an independent source',gaca_fr24_alp:'GACA portal — republishes Flightradar24 data, not an independent source',gaca_fr24_dez:'GACA portal — republishes Flightradar24 data, not an independent source',aviationstack:'AviationStack (commercial flight data; independence from Flightradar24 unproven)',aviationstack_live:'AviationStack (commercial flight data; independence from Flightradar24 unproven)',official_portal:'Official portal, as labelled in the source record',deirezzorairport_official:'Deir ez-Zor airport portal (former)',qamishliairport_official:'Qamishli airport portal',adsb_exchange:'ADS-B Exchange (community ADS-B feed)',flightaware_aeroapi:'FlightAware AeroAPI (commercial tracking)',opensky_network:'OpenSky Network (open ADS-B network)',ourairports:'OurAirports (open airport database)',syria_economic_monitor:'Syrian Economic Monitor',syrian_eaip:'Syrian electronic AIP (eAIP)'};
var CITY_EN={ADB:'Izmir',AMM:'Amman',AMS:'Amsterdam',AUH:'Abu Dhabi',AYT:'Antalya',BER:'Berlin',BGW:'Baghdad',BUH:'Bucharest',CGN:'Cologne',CPH:'Copenhagen',DMM:'Dammam',DOH:'Doha',DUS:'Düsseldorf',DXB:'Dubai',EBL:'Erbil',ESB:'Ankara',EVN:'Yerevan',IST:'Istanbul',JED:'Jeddah',KWI:'Kuwait City',MCT:'Muscat',MJI:'Tripoli',OTP:'Bucharest',RUH:'Riyadh',SAW:'Istanbul',SHJ:'Sharjah',SVO:'Moscow',TIP:'Tripoli',VIE:'Vienna',CAI:'Cairo',MED:'Medina',MUC:'Munich',ATH:'Athens',BEY:'Beirut',MRA:'Misrata',STR:'Stuttgart',VKO:'Moscow'};
function sourceAr(s){if(!s)return L('مصدر غير مذكور','Source not stated');return String(s).split('+').map(function(p){return (EN?SOURCE_EN:SOURCE_AR)[p]||L('مصدر موثّق في سجل الأدلة','Source documented in the evidence record');}).join(' + ');}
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
  var inner=L('تعذّر تحميل '+escapeHtml(label)+'. تحقق من الاتصال ثم أعد المحاولة.','Could not load '+escapeHtml(label)+'. Check your connection, then try again.')+' <button type="button" class="btn-ghost" data-retry>'+L('إعادة المحاولة','Retry')+'</button>';
  el.innerHTML=colspan?'<tr><td colspan="'+colspan+'"><div class="empty">'+inner+'</div></td></tr>':'<div class="empty">'+inner+'</div>';
  var b=el.querySelector('[data-retry]');
  if(b&&retry)b.addEventListener('click',function(){var r=retry();if(r&&r.catch)r.catch(function(){});});
}
function timeOf(iso){if(!iso)return '—';var m=String(iso).match(/T(\d{2}:\d{2})/);return m?m[1]:String(iso).slice(11,16)||'—';}
function getJson(url){return fetch(url).then(function(r){if(!r.ok)throw new Error(r.status);return r.json();});}

var state={flights:[],flightsLoaded:false,flightsError:false,shown:30,selectedFlight:null,geoAirports:null,geoRoutes:null,mapNature:'',selectedAirport:'DAM',loaded:{},loading:{}};

/* ── التنقل ── */
var VIEWS=['home','flights','airports','history','method'];
function syncLangSwitch(name){
  var a=document.getElementById('lang-switch');
  if(a)a.href=(EN?'../':'en/')+(name&&name!=='home'?'#'+name:'');
}
function showView(name,fromHash){
  if(VIEWS.indexOf(name)===-1)name='home';
  if(!fromHash&&window.location.hash!=='#'+name){
    try{history.pushState(null,'','#'+name);}catch(e){window.location.hash=name;}
  }
  syncLangSwitch(name);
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
window.addEventListener('hashchange',function(){showView(window.location.hash.replace('#','')||'home',true);});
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
  var nature=NATURE[f.record_nature]||L('سجل','Record');
  var html='<button type="button" class="flight-card'+(state.selectedFlight===f.event_id?' selected':'')+'" data-flight="'+escapeHtml(f.event_id)+'" aria-expanded="'+(state.selectedFlight===f.event_id)+'">'
    +'<span class="fc-top"><span dir="ltr">'+(escapeHtml(f.flight_number)||'—')+'</span><span>'+escapeHtml(f.flight_date||'')+'</span></span>'
    +'<span class="fc-route"><span class="fc-code">'+escapeHtml(r.from)+'</span><span class="fc-line"></span><span class="fc-code">'+escapeHtml(r.to)+'</span></span>'
    +'<span class="fc-cities"><span>'+escapeHtml(f.movement_type==='arrival'?(CITY_EN[f.connected_airport_iata]||f.connected_city||''):(airportName(f.airport_id)||''))+'</span><span>'+escapeHtml(f.movement_type==='arrival'?(airportName(f.airport_id)||''):(CITY_EN[f.connected_airport_iata]||f.connected_city||''))+'</span></span>'
    +'<span class="fc-airline"><span>'+escapeHtml(f.airline_name||L('شركة غير مذكورة','Airline not stated'))+'</span><span class="badge '+escapeHtml(f.record_nature)+'">'+escapeHtml(nature)+'</span></span>'
    +'<span class="fc-times"><span><b>'+L('مجدول','Scheduled')+'</b><span dir="ltr">'+escapeHtml(timeOf(sched))+'</span></span>'
    +(est?'<span><b>'+L('مقدّر','Estimated')+'</b><span dir="ltr">'+escapeHtml(timeOf(est))+'</span></span>':'')
    +(f.record_nature==='physical_movement'&&act?'<span><b>'+L('فعلي','Actual')+'</b><span dir="ltr">'+escapeHtml(timeOf(act))+'</span></span>':'')
    +((STATUS[f.flight_status]&&STATUS[f.flight_status]!==nature)?'<span class="fc-status"><b>'+L('الحالة','Status')+'</b>'+escapeHtml(STATUS[f.flight_status])+'</span>':'')+'</span>';
  if(state.selectedFlight===f.event_id){
    html+='<span class="fc-detail">'+L('المصدر: ','Source: ')+escapeHtml(sourceAr(f.source))
      +(f.record_nature==='marketing_codeshare'&&f.operating_flight_number?L(' · رحلة المشغّلة: ',' · Operating flight: ')+'<span dir="ltr">'+escapeHtml(f.operating_flight_number)+'</span>':'')
      +(f.aircraft_registration?L(' · تسجيل الطائرة: ',' · Aircraft registration: ')+'<span dir="ltr">'+escapeHtml(f.aircraft_registration)+'</span>':'')
      +'<br>'+(f.record_nature==='scheduled_service'?L('سجل مجدول — لا يثبت أن الرحلة طارت.','A scheduled-only record — it does not prove the flight flew.'):f.record_nature==='physical_movement'?L('مرصودة تجارياً — وقت فعلي مُبلَّغ من مزود تتبع تجاري، لا تأكيداً بمستشعر مدرج.','Commercially observed — an actual time reported by a commercial tracking provider, not confirmation from a runway sensor.'):L('تصنيف محافظ — انظر المنهجية.','A conservative classification — see Methodology & data.'))
      +L(' لقطة دورية، ليست بثاً حياً.',' A periodic snapshot, not a live feed.')+'</span>';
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
function flightsErrorHtml(){return '<div class="empty">'+L('تعذّر تحميل الرحلات. تحقق من الاتصال ثم أعد المحاولة.','Could not load flights. Check your connection, then try again.')+' <button type="button" class="btn-ghost" data-retry-flights>'+L('إعادة المحاولة','Retry')+'</button></div>';}
function bindFlightsRetry(box){var b=box.querySelector('[data-retry-flights]');if(b)b.addEventListener('click',function(){loadFlights();});}
function renderHeroFlights(){
  var box=$('#hero-flight-list');
  if(!state.flightsLoaded){
    box.innerHTML=state.flightsError?flightsErrorHtml():'<div class="empty">'+L('جارٍ تحميل الرحلات…','Loading flights…')+'</div>';
    bindFlightsRetry(box);return;
  }
  var apt=$('#hero-airport').value;
  var rows=state.flights.filter(function(f){return (!apt||f.airport_id===apt)&&f.record_nature!=='marketing_codeshare';})
    .slice().sort(function(a,b){return String(b.flight_date+' '+(b.scheduled_dep_time||b.scheduled_arr_time||'')).localeCompare(String(a.flight_date+' '+(a.scheduled_dep_time||a.scheduled_arr_time||'')));}).slice(0,6);
  box.innerHTML=rows.length?rows.map(function(f){return flightCard(f,true);}).join('')
    :'<div class="empty">'+L('لا سجلات لهذا المطار في النافذة الحالية — غياب بيانات، لا صفر رحلات.','No records for this airport in the current window — missing data, not zero flights.')+'</div>';
  bindFlightCards(box);
}
function loadFlights(){
  state.flightsError=false;
  renderHeroFlights();renderFlights(false);
  return loadAllFlights().then(function(){
    renderHeroFlights();renderFlights(true);
    var asOf=(window.STATIC_META&&window.STATIC_META.data_as_of)||'';
    var asOfDate=String(asOf).slice(0,10);
    if(asOfDate){
      var future=state.flights.filter(function(f){return f.flight_date>asOfDate;});
      var futureUnv=future.filter(function(f){return f.record_nature==='unverified_movement';}).length;
      var el=$('#hero-quality-warning');
      if(el&&future.length&&el.dataset.future!=='1'){
        el.dataset.future='1';
        el.textContent=(el.textContent?el.textContent+' ':'')+(EN
          ?(fmt(future.length)+' captured records are dated after the data-as-of stamp (published future timetables'+(futureUnv?', including '+fmt(futureUnv)+' unconfirmed':'')+') — they are not observed traffic yet.')
          :(fmt(future.length)+' سجلاً ملتقطاً مؤرخ بعد تاريخ حداثة البيانات (جداول مستقبلية منشورة'+(futureUnv?'، منها '+fmt(futureUnv)+' غير مؤكدة':'')+') — ليست حركة مرصودة بعد.'));
      }
    }
  })
    .catch(function(){state.flightsError=true;renderHeroFlights();renderFlights(false);});
}
$('#hero-airport').addEventListener('change',renderHeroFlights);

var statsPromise=null;
function getStats(){
  if(!statsPromise)statsPromise=getJson('/api/movements/stats');
  return statsPromise;
}
var qualityPromise=null;
function getQuality(){
  if(!qualityPromise)qualityPromise=getJson('/api/quality');
  return qualityPromise;
}
function duplicateObservedLegs(rows){
  var groups={};
  (rows||[]).forEach(function(r){
    if(r.record_nature!=='physical_movement')return;
    var t=String(r.actual_dep_time||r.actual_arr_time||'').slice(0,13);
    var k=[r.airport_id,r.movement_type,r.flight_number,r.flight_date,t].join('|');
    groups[k]=(groups[k]||0)+1;
  });
  return Object.keys(groups).reduce(function(n,k){return n+Math.max(0,groups[k]-1);},0);
}
function loadQualityWarning(){
  return Promise.all([getQuality(),loadAllFlights().then(function(){return state.flights;}).catch(function(){return [];})]).then(function(res){
    var d=res[0],flights=res[1];
    var failed=(d.checks||[]).filter(function(c){return (c.status||(c.passed?'passed':'failed'))==='failed';});
    var dedup=failed.filter(function(c){return c.check_name==='deduplication_uniqueness';})[0];
    var dupLegs=dedup?duplicateObservedLegs(flights):0;
    var text='';
    if(failed.length){
      var names=failed.map(function(c){return c.check_name;}).join(', ');
      text=EN
        ?(fmt(failed.length)+' quality '+plural(failed.length,'check','checks')+' currently '+plural(failed.length,'fails','fail')+': '+names
          +(dedup?(' — '+fmt(Math.round(dedup.metric_value||0))+' duplicate keys remain, including at least '+fmt(dupLegs)+' duplicate commercially observed legs inside the observed count, so that count is inflated by duplicates'):'')
          +'; '+fmt(d.passed_checks)+' of '+fmt(d.total_checks)+' checks pass (overall status: FAILED). The counts are shown as captured, with that failure declared, not cleaned away.')
        :(fmt(failed.length)+' فحص جودة يخفق حالياً: '+names
          +(dedup?(' — تبقى '+fmt(Math.round(dedup.metric_value||0))+' مفاتيح مكررة، منها على الأقل '+fmt(dupLegs)+' أرجل مرصودة تجارياً مكررة داخل عدد المرصود نفسه فهو مضخَّم بالتكرار'):'')
          +'؛ تجتاز '+fmt(d.passed_checks)+' من '+fmt(d.total_checks)+' فحوص (الحالة العامة: FAILED). الأعداد معروضة كما التُقطت، والفشل معلن لا منظَّف.');
    }
    ['hero-quality-warning','coverage-quality-warning','comparison-quality-warning'].forEach(function(id){
      var el=document.getElementById(id);if(el)el.textContent=text;
    });
    var exp=$('#export-note');
    if(exp&&text&&exp.dataset.qualityWarned!=='1'){exp.dataset.qualityWarned='1';exp.textContent=(exp.textContent?exp.textContent+' ':'')+text;}
    return d;
  }).catch(function(){
    var el=$('#hero-quality-warning');
    if(el)el.textContent=L('تعذّر تحميل حالة فحوص الجودة — انظر قسم المنهجية والبيانات.','Could not load the quality-check status — see Methodology & data.');
  });
}
function loadHomeStats(){
  return getStats().then(function(d){
    var codeshareTotal=d.marketing_codeshare_count!=null?d.marketing_codeshare_count:(d.airport_events_breakdown||[]).reduce(function(s,a){return s+(a.codeshare_cnt||0);},0);
    var sc=d.scheduled_status_composition||{};
    var schedNote=EN
      ?('scheduled-only records — published listings, not proof of flying (of these: '+fmt(sc.scheduled||0)+' status scheduled, '+fmt(sc.cancelled||0)+' cancelled, '+fmt(sc.diverted||0)+' diverted, '+fmt(sc.active||0)+' in progress, '+fmt(sc.landed||0)+' landed, '+fmt(sc.unknown||0)+' status unknown — source status can change without the record nature being upgraded)')
      :('سجل مجدول منشور — لا يثبت الطيران (منها: حالة مجدولة '+fmt(sc.scheduled||0)+'، ملغاة '+fmt(sc.cancelled||0)+'، محوّلة '+fmt(sc.diverted||0)+'، جارية '+fmt(sc.active||0)+'، هبطت '+fmt(sc.landed||0)+'، حالة غير معروفة '+fmt(sc.unknown||0)+' — حالة المصدر قد تتغير دون ترقية طبيعة السجل)');
    $('#hero-stats').innerHTML=
       '<div class="stat"><span class="stat-num c-obs">'+fmt(d.observed_commercially_reported_count)+'</span><span class="stat-label">'+(EN?('commercially observed movements (reported actual time, on '+fmt(d.observed_dates_count)+' '+plural(d.observed_dates_count,'day','days')+')'):('حركة مرصودة تجارياً (وقت فعلي مُبلَّغ، في '+fmt(d.observed_dates_count)+' يوماً)'))+'</span></div>'
      +'<div class="stat"><span class="stat-num c-sched">'+fmt(d.scheduled_record_count)+'</span><span class="stat-label">'+escapeHtml(schedNote)+'</span></div>'
      +'<div class="stat"><span class="stat-num">'+fmt(d.unverified_record_count)+'</span><span class="stat-label">'+L('حركة غير مؤكدة','unconfirmed records')+'</span></div>'
      +'<div class="stat"><span class="stat-num">'+fmt(codeshareTotal)+'</span><span class="stat-label">'+L('قائمة مشاركة تسويقية — إدراج شريك، لا رحلات إضافية','marketing codeshare listings — partner listings, not extra flights')+'</span></div>'
      +'<div class="stat"><span class="stat-num">'+fmt(d.total_unique_airlines)+'</span><span class="stat-label">'+L('شركة طيران (بعد توحيد صيغ الأسماء)','airlines (after name variants are unified)')+'</span></div>'
      +'<div class="stat"><span class="stat-num date" dir="ltr">'+escapeHtml(d.latest_observed_date||'—')+'</span><span class="stat-label">'+L('أحدث رصد تجاري','latest commercially observed record')+'</span></div>'
      +'<div class="stat"><span class="stat-num date" dir="ltr">'+escapeHtml(d.furthest_scheduled_date||'—')+'</span><span class="stat-label">'+L('أبعد جدول منشور','furthest published timetable date')+'</span></div>'
      +'<p class="note hero-split-note">'+(EN
        ?(fmt(d.total_record_count)+' captured records in all, across the four kinds above. That total is a count of records, not flights: the four kinds must not be read as one flight total, because it mixes scheduled-only listings with commercially observed movements, and no completion rate can be derived from it — there is no complete official denominator.')
        :('إجمالي السجلات الملتقطة '+fmt(d.total_record_count)+' سجلاً عبر الأنواع الأربعة أعلاه — هذا المجموع عدّ سجلات لا رحلات: الأنواع الأربعة لا تُقرأ مجموع رحلات واحداً لأنه خليط مجدول ومرصود، ولا نسبة تنفيذ تُستنتج منه (لا مقام رسمياً كاملاً).'))+'</p>';
    var scopeEl=$('#hero-scope');
    if(scopeEl)scopeEl.textContent=EN
      ?('Actual scope: records from '+fmt((d.airports_with_records||[]).length)+' airports ('+(d.airports_with_records||[]).map(function(x){return airportName(x);}).join(', ')+'), with commercially observed records on '+fmt(d.observed_dates_count)+' '+plural(d.observed_dates_count,'day','days')+' only. No claim is made to cover every flight or every airport.')
      :('النطاق الفعلي: سجلات من '+fmt((d.airports_with_records||[]).length)+' مطارات ('+(d.airports_with_records||[]).map(function(x){return airportName(x);}).join('، ')+')، والمرصود تجارياً في '+fmt(d.observed_dates_count)+' يوماً فقط — لا ادعاء بتغطية كل رحلة أو كل مطار.');
    $('#home-coverage').innerHTML=(d.airport_events_breakdown||[]).slice().sort(function(a,b){return b.cnt-a.cnt;}).map(function(a){
      var mx=Math.max.apply(null,(d.airport_events_breakdown||[]).map(function(x){return x.operating_cnt!=null?x.operating_cnt:x.cnt;}).concat([1]));
      var days=a.operating_dates_count!=null?a.operating_dates_count:a.dates_count;
      return '<div class="src-row"><span>'+escapeHtml(airportName(a.airport_id))+' <span dir="ltr">'+escapeHtml(a.airport_id)+'</span></span><span>'+(EN
        ?(fmt(a.observed_cnt||0)+' commercially observed · '+fmt(a.scheduled_cnt||0)+' scheduled only · '+fmt(a.unverified_cnt||0)+' unconfirmed'+(a.codeshare_cnt?' + '+fmt(a.codeshare_cnt)+' codeshare':'')+' · '+fmt(days)+' '+plural(days,'day','days')+' with operating records, all kinds')
        :(fmt(a.observed_cnt||0)+' مرصودة · '+fmt(a.scheduled_cnt||0)+' مجدولة · '+fmt(a.unverified_cnt||0)+' غير مؤكدة'+(a.codeshare_cnt?' + '+fmt(a.codeshare_cnt)+' تسويقي':'')+' · '+fmt(days)+' يوم بسجلات تشغيلية، كل الطبائع'))+'</span></div><div class="coverage-bar"><i style="width:'+Math.round(100*(a.operating_cnt!=null?a.operating_cnt:a.cnt)/mx)+'%"></i></div>';
    }).join('')+'<p class="note">'+L('مطارات بلا سجلات في النافذة لا تظهر هنا — غيابها فجوة تغطية، لا صفر.','Airports with no records in this window do not appear here. Their absence is a coverage gap, not a zero.')+'</p>';
  }).catch(function(e){
    showLoadError($('#hero-stats'),L('ملخص الحركة','the movement summary'),loadHomeStats);
    $('#home-coverage').innerHTML='<p class="note">'+L('تعذّر تحميل تغطية المطارات.','Could not load airport coverage.')+'</p>';
    throw e;
  });
}
function loadHomeGeo(){
  return loadGeo(state.mapNature).then(function(){drawMap($('#hero-map'),null,EN?85:-85);})
    .catch(function(e){
      $('#hero-map-note').textContent=L('تعذّر تحميل بيانات الخريطة.','Could not load the map data.');
      showLoadError($('#hero-map'),L('خريطة المسارات','the route map'),loadHomeGeo);
      throw e;
    });
}

/* شاهد FlyItalyADSB لدمشق: عيّنة مرصودة جزئية منفصلة بصرياً وعددياً.
   لا مجموع حركات، لا نسبة تغطية، والوصول موسوم ناقص الرصد دائماً.
   عند فشل التحميل تبقى الأرقام الثابتة المؤرخة في الصفحة كما هي. */
function loadFlyItalyWitness(){
  var el=$('#flyitaly-witness-body');
  if(!el)return Promise.resolve();
  return getJson('/api/witness/flyitaly-damascus').then(function(w){
    var rows=(w.daily||[]).map(function(d){
      return '<tr><td dir="ltr">'+escapeHtml(d.date)+'</td><td>'+fmt(d.departures_observed_sample)+'</td><td>'+fmt(d.arrivals_observed_sample)+'</td></tr>';
    }).join('');
    el.innerHTML=
      '<p>'+(EN
        ?('Between <span dir="ltr">'+escapeHtml(w.period.start)+'</span> and <span dir="ltr">'+escapeHtml(w.period.end)+'</span> the volunteer FlyItalyADSB receiver network observed a partial sample at Damascus International Airport (OSDI) — not total movements, and never added to the scheduled / commercially observed / unconfirmed / marketing counts above.')
        :('بين <span dir="ltr">'+escapeHtml(w.period.start)+'</span> و<span dir="ltr">'+escapeHtml(w.period.end)+'</span> رصدت شبكة مستقبِلات FlyItalyADSB التطوعية في مطار دمشق الدولي (OSDI) عيّنة جزئية — لا إجمالي حركة، ولا تُجمع أبداً مع المجدول / المرصود تجارياً / غير المؤكد / التسويقي أعلاه.'))+'</p>'
      +'<div class="witness-counts">'
      +'<div class="witness-count"><span class="witness-num">'+fmt(w.departures_observed_sample)+'</span><span class="witness-label">'+L('مغادرة مرصودة في العيّنة خلال الفترة','observed departures in the sample over the period')+'</span></div>'
      +'<div class="witness-count"><span class="witness-num">'+fmt(w.arrivals_observed_sample)+'</span><span class="witness-label">'+L('وصول مرصود في العيّنة — ناقص الرصد، فالفجوة ليست فائض مغادرات حقيقياً','observed arrivals in the sample — under-observed, so the gap is not a real surplus of departures')+'</span></div>'
      +'</div>'
      +'<div class="table-wrap"><table class="witness-table"><thead><tr><th>'+L('اليوم','Day')+'</th><th>'+L('مغادرات مرصودة','Observed departures')+'</th><th>'+L('وصول مرصود (ناقص الرصد)','Observed arrivals (under-observed)')+'</th></tr></thead><tbody>'+rows+'</tbody></table></div>'
      +'<p class="note">'+L('لا نسبة تغطية: المقام الحقيقي (كل حركة دمشق) غير معروف. ملف المصدر الليلي مولَّد ','No coverage percentage: the true denominator (all Damascus movements) is unknown. Source nightly file generated ')
      +'<span dir="ltr">'+escapeHtml(w.generated_at)+'</span>'
      +L('، ويُجلب مرة واحدة يومياً وتُؤرشف نسخة كل يوم لأن المصدر نافذة سبعة أيام متدحرجة فقط.','; fetched once a day and archived daily because the source is only a rolling seven-day window.')
      +'</p>';
  }).catch(function(){
    /* تبقى الفقرة الثابتة المؤرخة؛ الفشل لا يحوّل العيّنة صفراً */
  });
}

function loadHome(){loadHomeStats().catch(function(){});loadQualityWarning();loadHomeGeo().catch(function(){});loadFlyItalyWitness();}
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
    drawMap($('#hero-map'),null,EN?85:-85);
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
      note.innerHTML=L('تعذّر تحميل بيانات الخريطة لهذا الفلتر — بقي الفلتر السابق مفعّلاً.','Could not load map data for this filter — the previous filter is still active.')+' <button type="button" class="btn-ghost" data-retry>'+L('إعادة المحاولة','Retry')+'</button>';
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
    var mapped=(res[1].features||[]).reduce(function(sum,f){return sum+(f.properties.event_count||0);},0);
    var note=n?(EN
      ?('The map shows '+fmt(n)+' '+plural(n,'route','routes')+(nature?' of the kind “'+NATURE[nature]+'”':'')+' — schematic arcs, not actual flight paths.')
      :('تعرض الخريطة '+fmt(n)+' مساراً'+(nature?' من نوع «'+NATURE[nature]+'»':'')+' — أقواس تخطيطية، لا مسارات طيران فعلية.'))
      :L('لا مسارات من هذا النوع في النافذة الحالية.','No routes of this kind in the current window.');
    $('#hero-map-note').textContent=note;
    if(n){
      getStats().then(function(d){
        if(seq!==geoSeq)return;
        var total=nature?((d.record_nature_breakdown||{})[nature]||0):(d.total_record_count||0);
        var excluded=total-mapped;
        if(excluded>0)$('#hero-map-note').textContent=note+(EN
          ?(' '+fmt(excluded)+' captured records of this kind are not on the map (their connected airport is not resolved in the airport reference, or the route is not drawn) — absence from the map is not absence from the data.')
          :(' و'+fmt(excluded)+' سجلاً ملتقطاً من هذا النوع غير ظاهر على الخريطة (مطاره المتصل غير محلول في مرجع المطارات أو مساره غير مرسوم) — الغياب عن الخريطة ليس غياباً عن البيانات.'));
      }).catch(function(){});
    }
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
  if(!lons.length){container.innerHTML='<div class="empty">'+L('لا مسارات لعرضها على الخريطة في النافذة الحالية.','No routes to show on the map in the current window.')+'</div>';return;}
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
    return '<path d="'+d+'" fill="none" stroke="'+color+'" stroke-width="'+(1.2+3.2*(p.operating_event_count!=null?p.operating_event_count:p.event_count)/max).toFixed(1)+'" stroke-opacity="0.95" stroke-linecap="round"'+dash+'><title>'+escapeHtml(p.route_id)+' — '+fmt(p.event_count)+' '+L('حدث',plural(p.event_count,'record','records'))+'</title></path>';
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
    pts+='<circle cx="'+xy[0].toFixed(1)+'" cy="'+xy[1].toFixed(1)+'" r="'+(sel?8:sy?6:3.5)+'" fill="'+(sy?'#e85d26':'#dde3e9')+'" stroke="#070b10" stroke-width="1.5"><title>'+escapeHtml(EN?(p.name_en||p.iata_code):(p.name_ar||p.iata_code))+'</title></circle>';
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
  container.innerHTML='<svg viewBox="0 0 '+w+' '+h+'" preserveAspectRatio="xMidYMid meet" role="img" aria-label="'+L('خريطة مسارات تخطيطية','Schematic route map')+'"><rect width="'+w+'" height="'+h+'" fill="#070b10"/>'+grid+paths+pts+labels+'</svg>';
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
        f.connected_airport_iata,f.airport_id,AIRPORT_AR[f.airport_id],AIRPORT_EN[f.airport_id],CITY_EN[f.connected_airport_iata],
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
    $('#flight-count').textContent=state.flightsError?L('تعذّر تحميل الرحلات.','Could not load flights.'):L('جارٍ تحميل الرحلات…','Loading flights…');
    box.innerHTML=state.flightsError?flightsErrorHtml():'<div class="empty">'+L('جارٍ تحميل الرحلات…','Loading flights…')+'</div>';
    bindFlightsRetry(box);
    $('#flight-more').style.display='none';
    return;
  }
  var rows=filteredFlights();
  $('#flight-count').textContent=EN
    ?('Showing '+fmt(Math.min(state.shown,rows.length))+' of '+fmt(rows.length)+' matching '+plural(rows.length,'record','records')+' (including marketing codeshare listings, which are not extra flights)'+(rows.length!==state.flights.length?' (out of '+fmt(state.flights.length)+' captured records)':'')+(state.flightsTruncated?' — note: loading stopped at the 20,000-record limit, so the list may not be complete.':''))
    :('يعرض '+fmt(Math.min(state.shown,rows.length))+' من '+fmt(rows.length)+' سجل مطابقة (منها قوائم مشاركة تسويقية ليست رحلات إضافية)'+(rows.length!==state.flights.length?' (من أصل '+fmt(state.flights.length)+' سجل مسجل)':'')+(state.flightsTruncated?' — تنبيه: وصل التحميل حد 20,000 سجل فقد لا تكون القائمة كاملة.':''));
  box.innerHTML=rows.length?rows.slice(0,state.shown).map(function(f){return flightCard(f,false);}).join('')
    :'<div class="empty">'+L('لا رحلات مطابقة لهذه الفلاتر. جرّب توسيع التاريخ أو إلغاء فلتر — الفراغ هنا نتيجة بحث، لا ادعاء أن لا رحلات أصلاً.','No flights match these filters. Try widening the dates or clearing a filter — an empty result here is a search outcome, not a claim that there are no flights at all.')+'</div>';
  bindFlightCards(box);
  $('#flight-more').style.display=rows.length>state.shown?'block':'none';
  if(rows.length>state.shown)$('#flight-more').textContent=EN?('Show more ('+fmt(rows.length-state.shown)+' remaining)'):('عرض المزيد ('+fmt(rows.length-state.shown)+' متبقية)');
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
  $('#airport-picker').innerHTML='<div class="empty">'+L('جارٍ تحميل المطارات…','Loading the airports…')+'</div>';
  $('#airports-registry').innerHTML=L('جارٍ التحميل…','Loading…');
  if(!state.geoRoutes)$('#routes-list').innerHTML='<div class="empty">'+L('جارٍ تحميل المسارات…','Loading the routes…')+'</div>';
  var airportsP=getJson('/api/airports').then(function(list){
    var ORDER=['DAM','ALP','LTK','DEZ','KAC','PMS'];var sy=list.filter(function(a){return AIRPORT_AR[a.airport_id];}).sort(function(a,b){return ORDER.indexOf(a.airport_id)-ORDER.indexOf(b.airport_id);});
    $('#airport-picker').innerHTML=sy.map(function(a){
      return '<button class="apt-btn'+(a.airport_id===state.selectedAirport?' active':'')+'" aria-pressed="'+(a.airport_id===state.selectedAirport)+'" data-apt="'+escapeHtml(a.airport_id)+'"><b>'+escapeHtml(airportName(a.airport_id))+'</b><span dir="ltr">'+escapeHtml(a.iata_code)+' · '+escapeHtml(a.icao_code)+'</span></button>';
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
      return '<div class="src-row"><span>'+escapeHtml(EN?(a.name||airportName(a.airport_id)):(a.name_ar||''))+' — '+escapeHtml(EN?(a.city||airportName(a.airport_id)):(a.city_ar||''))+'</span><span dir="ltr">'+escapeHtml(a.iata_code)+' / '+escapeHtml(a.icao_code)+'</span>'
        +(url?'<a href="'+escapeHtml(url)+'" rel="noopener">'+L('البوابة','Portal')+'</a>':'')+'</div>';
    }).join('');
  }).catch(function(e){
    showLoadError($('#airport-picker'),L('قائمة المطارات','the airport list'),loadAirportsView);
    $('#airports-registry').innerHTML='<p class="note">'+L('تعذّر تحميل سجل المطارات.','Could not load the airport register.')+'</p>';
    throw e;
  });
  var geoP=loadGeo(state.mapNature).then(renderRoutes).catch(function(e){
    $('#routes-count').textContent='';
    showLoadError($('#routes-list'),L('مسارات المطارات','the airport routes'),loadAirportsView);
    throw e;
  });
  return Promise.all([airportsP,geoP]);
}
function renderRoutes(){
  if(!state.geoRoutes){$('#routes-list').innerHTML='<div class="empty">'+L('جارٍ تحميل المسارات…','Loading the routes…')+'</div>';return;}
  drawMap($('#route-map'),state.selectedAirport);
  var apt=state.selectedAirport;
  var routes=(state.geoRoutes.features||[]).filter(function(f){
    return f.properties.from_airport===apt||f.properties.to_airport===apt;
  }).sort(function(a,b){return (b.properties.operating_event_count||b.properties.event_count)-(a.properties.operating_event_count||a.properties.event_count);});
  $('#routes-title').textContent=EN?('Destinations from '+airportName(apt)):('وجهات '+airportName(apt));
  var natureLabel=state.mapNature?(NATURE[state.mapNature]||state.mapNature):'';
  $('#routes-count').innerHTML=(routes.length
      ?(EN?(fmt(routes.length)+' '+plural(routes.length,'route','routes')+' recorded in the current window'+(natureLabel?' — filtered to “'+escapeHtml(natureLabel)+'” only, not the total':''))
          :(fmt(routes.length)+' مساراً مسجلاً في النافذة الحالية'+(natureLabel?' — مفلترة بنوع «'+escapeHtml(natureLabel)+'» فقط، لا الإجمالي':'')))
      :(natureLabel?(EN?('No routes of the kind “'+escapeHtml(natureLabel)+'” for this airport in the current window'):('لا مسارات من نوع «'+escapeHtml(natureLabel)+'» لهذا المطار في النافذة الحالية')):''))
    +(natureLabel?' <button type="button" class="btn-ghost" data-clear-nature>'+L('إلغاء فلتر طبيعة السجل','Clear the record-nature filter')+'</button>':'');
  var clearBtn=$('#routes-count').querySelector('[data-clear-nature]');
  if(clearBtn)clearBtn.addEventListener('click',function(){
    var attempt=function(){return setMapNature('');};
    attempt().catch(function(){
      var el=$('#routes-count');
      el.innerHTML=L('تعذّر إلغاء فلتر طبيعة السجل — ما يزال مفعّلاً بنوع «'+escapeHtml(natureLabel)+'».','Could not clear the record-nature filter — it is still active, set to “'+escapeHtml(natureLabel)+'”.')+' <button type="button" class="btn-ghost" data-retry>'+L('إعادة المحاولة','Retry')+'</button>';
      var b=el.querySelector('[data-retry]');
      if(b)b.addEventListener('click',function(){attempt().catch(function(){});});
    });
  });
  $('#routes-list').innerHTML=routes.length?routes.map(function(f){
    var p=f.properties,by=p.events_by_record_nature||{};
    var other=p.from_airport===apt?p.to_airport:p.from_airport;
    var city=EN?(CITY_EN[p.from_airport===apt?p.to_airport:p.from_airport]||(p.from_airport===apt?p.to_airport:p.from_airport)):(p.from_airport===apt?p.to_city_ar:p.from_city_ar);
    return '<article class="route-card"><div class="fc-route"><span class="fc-code">'+escapeHtml(apt)+'</span><span class="fc-line"></span><span class="fc-code">'+escapeHtml(other)+'</span></div>'
      +'<div class="fc-cities"><span>'+escapeHtml(airportName(apt))+'</span><span>'+escapeHtml(city||other)+'</span></div>'
      +'<div class="route-meta"><span><b>'+fmt(p.operating_event_count!=null?p.operating_event_count:p.event_count)+'</b>'+L('سجل تشغيلي','operating records')+'</span>'
      +(by.scheduled_service?'<span class="c-sched"><b>'+fmt(by.scheduled_service)+'</b>'+L('مجدولة','scheduled only')+'</span>':'')
      +(by.physical_movement?'<span class="c-obs"><b>'+fmt(by.physical_movement)+'</b>'+L('مرصودة','commercially observed')+'</span>':'')
      +(by.unverified_movement?'<span><b>'+fmt(by.unverified_movement)+'</b>'+L('غير مؤكدة','unconfirmed')+'</span>':'')
      +(by.marketing_codeshare?'<span class="c-code"><b>'+fmt(by.marketing_codeshare)+'</b>'+L('تسويقية','codeshare')+'</span>':'')
      +'</div><p class="route-dates"><span dir="ltr">'+escapeHtml(p.first_date)+' → '+escapeHtml(p.last_date)+'</span><span>'+fmt(Math.round(p.distance_km))+' '+L('كم','km')+'</span></p></article>';
  }).join(''):'<div class="empty">'+(natureLabel
    ?L('لا مسارات من نوع «'+escapeHtml(natureLabel)+'» لهذا المطار — جرّب إلغاء فلتر طبيعة السجل أعلاه؛ الفراغ هنا نتيجة فلتر، لا صفر حركة.','No routes of the kind “'+escapeHtml(natureLabel)+'” for this airport — try clearing the record-nature filter above. An empty result here is a filter outcome, not zero traffic.')
    :L('لا مسارات مسجلة لهذا المطار في النافذة الحالية — فجوة تغطية معلنة، لا صفر حركة.','No routes recorded for this airport in the current window — a declared coverage gap, not zero traffic.'))+'</div>';
}

/* ── التاريخ والتغطية ── */
function barChart(el,rows,valueFn,labelFn,opts){
  opts=opts||{};
  if(!rows.length){el.innerHTML='<div class="empty">'+L('لا بيانات في هذه الفترة — فجوة معلنة.','No data in this period — a declared gap.')+'</div>';return;}
  var max=Math.max.apply(null,rows.map(valueFn).concat([1]));
  el.innerHTML=(opts.axisTitle?'<div class="chart-y-title">'+escapeHtml(opts.axisTitle)+'</div>':'')+'<div class="chart-axis"><span>'+fmt(max)+'</span><span>0</span></div><div class="chart-bars">'+rows.map(function(r,i){
    var v=valueFn(r);
    var brk=(opts.breakBefore&&opts.breakBefore(r,i))?'<div class="chart-break" title="'+L('كسر تغطية: تغيّر مزيج الالتقاط','Coverage break: the capture mix changed')+'"><span>'+L('كسر تغطية','Coverage break')+'</span></div>':'';
    var cls=opts.classFn?(' '+opts.classFn(r,i)):'';
    return brk+'<div class="bar'+cls+'" style="height:'+Math.max(3,100*v/max)+'%" title="'+escapeHtml(labelFn(r))+'"></div>';
  }).join('')+'</div><div class="chart-x"><span dir="ltr">'+escapeHtml(labelFn(rows[0]).split(':')[0])+'</span><span dir="ltr">'+escapeHtml(labelFn(rows[rows.length-1]).split(':')[0])+'</span></div>';
}
function loadDaily(){
  var apt=$('#daily-airport').value;
  $('#daily-chart').innerHTML='<div class="empty">'+L('جارٍ التحميل…','Loading…')+'</div>';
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
      ?('<div class="chart-y-title">'+L('المحور العمودي: سجلات ملتقطة في اليوم — لا رحلات','Vertical axis: captured records per day — not flights')+'</div><div class="chart-axis"><span>'+fmt(max)+'</span><span>0</span></div><div class="chart-bars">'
        +rows.map(function(r,i){
          var total=r.observed+r.scheduled+r.unverified;
          var brk=(i>0&&((rows[i-1].observed>0)!==(r.observed>0)))?'<div class="chart-break" title="'+L('كسر تغطية: تغيّر مزيج الالتقاط','Coverage break: the capture mix changed')+'"><span>'+L('كسر تغطية','Coverage break')+'</span></div>':'';
          var seg=function(v,cls){return v?'<i class="bar-seg '+cls+'" style="height:'+(100*v/total)+'%"></i>':'';};
          return brk+'<div class="bar stacked" style="height:'+Math.max(3,100*total/max)+'%" title="'+escapeHtml(EN?(r.flight_date+': '+fmt(r.observed)+' commercially observed · '+fmt(r.scheduled)+' scheduled only'+(r.unverified?' · '+fmt(r.unverified)+' unconfirmed':'')):(r.flight_date+': '+fmt(r.observed)+' مرصودة تجارياً · '+fmt(r.scheduled)+' مجدولة'+(r.unverified?' · '+fmt(r.unverified)+' غير مؤكدة':'')))+'">'
            +seg(r.unverified,'seg-unv')+seg(r.scheduled,'seg-sched')+seg(r.observed,'seg-obs')+'</div>';
        }).join('')
        +'</div><div class="chart-x"><span dir="ltr">'+escapeHtml(rows[0].flight_date)+'</span><span dir="ltr">'+escapeHtml(rows[rows.length-1].flight_date)+'</span></div>')
      :'<div class="empty">'+L('لا بيانات في هذه الفترة — فجوة معلنة.','No data in this period — a declared gap.')+'</div>';
    $('#daily-note').textContent=rows.length
      ?(EN
        ?(fmt(rows.length)+' '+plural(rows.length,'day','days')+' with records, from '+rows[0].flight_date+' to '+rows[rows.length-1].flight_date+'. Each column’s height is the sum of that day’s captured records in the three kinds shown (commercially observed + scheduled only + unconfirmed) — a total of records, not a number of flights. Marketing codeshare listings are not in that sum, because they are not extra flights. The column is split: green commercially observed, blue scheduled only (published), grey unconfirmed. The mix differs from day to day — including days with no AviationStack capture, which runs on 24 days a month for Damascus and Aleppo in a morning capture — so differences between columns may reflect differences in coverage, not differences in traffic. No green in a column does not mean that day’s flights did not fly. A “coverage break” line marks the switch between days with commercially observed records and scheduled-only days. Days missing from the chart are coverage gaps, not zeros. Columns dated after the data-as-of stamp are published future timetables, not observed traffic.')
        :(fmt(rows.length)+' يوماً بسجلات، من '+rows[0].flight_date+' إلى '+rows[rows.length-1].flight_date+'. ارتفاع كل عمود مجموع سجلات ذلك اليوم الملتقطة في الأنواع الثلاثة المعروضة (مرصودة تجارياً + مجدولة + غير مؤكدة) — مجموع سجلات، لا عدد رحلات. وقوائم المشاركة التسويقية ليست داخلة في هذا المجموع، لأنها ليست رحلات إضافية. والعمود مقسوم: أخضر مرصود تجارياً، أزرق مجدول منشور، رمادي غير مؤكد. المزيج يختلف من يوم لآخر (منها أيام بلا التقاط AviationStack، الذي يُلتقط 24 يوماً في الشهر لدمشق وحلب صباحاً)؛ فتفاوت الأعمدة قد يعكس تفاوت التغطية لا تفاوت الحركة، وغياب الأخضر في يوم لا يعني أن رحلاته لم تطر، وخط «كسر تغطية» يعلّم الانتقال بين أيام فيها رصد وأيام مجدولة فقط. الأيام الغائبة من الرسم فجوات تغطية، لا أصفار. والأعمدة المؤرخة بعد تاريخ حداثة البيانات جداول مستقبلية منشورة، لا حركة مرصودة.'))
      :L('لا أيام مسجلة لهذا المطار بعد.','No days recorded for this airport yet.');
  }).catch(function(e){$('#daily-note').textContent='';showLoadError($('#daily-chart'),L('السجلات اليومية الملتقطة','the captured daily records'),loadDaily);throw e;});
}
$('#daily-airport').addEventListener('change',function(){loadDaily().catch(function(){});});
function loadComparison(){
  var apt=$('#comparison-airport').value;
  $('#comparison-table-body').innerHTML='<tr><td colspan="5">'+L('جارٍ التحميل…','Loading…')+'</td></tr>';
  return getJson('/api/movements/comparison?airport_id='+encodeURIComponent(apt)).then(function(d){
    var rows=(d.comparison||[]).slice().sort(function(a,b){return String(b.flight_date).localeCompare(String(a.flight_date));});
    var csc=d.scheduled_status_composition||{};
    var cnote=$('#comparison-note');
    if(cnote&&!cnote.dataset.base)cnote.dataset.base=cnote.innerHTML;
    if(cnote&&!Object.keys(csc).length)cnote.innerHTML=cnote.dataset.base;
    if(cnote&&Object.keys(csc).length){cnote.innerHTML=(EN
      ?('The “scheduled only” column for this airport is not pure: '+fmt(csc.scheduled||0)+' with status scheduled, '+fmt(csc.cancelled||0)+' cancelled, '+fmt(csc.diverted||0)+' diverted, '+fmt(csc.active||0)+' in progress, '+fmt(csc.landed||0)+' landed, '+fmt(csc.unknown||0)+' status unknown — source status can change without the record nature being upgraded, so not all of them are flights that will fly. ')
      :('تركيبة «المجدولة» لهذا المطار ليست نقية: مجدولة الحالة '+fmt(csc.scheduled||0)+'، ملغاة '+fmt(csc.cancelled||0)+'، محوّلة '+fmt(csc.diverted||0)+'، جارية '+fmt(csc.active||0)+'، هبطت '+fmt(csc.landed||0)+'، حالة غير معروفة '+fmt(csc.unknown||0)+' — حالة المصدر قد تتغير دون ترقية طبيعة السجل، فلا تُقرأ كلها رحلات ستطير. '))+cnote.dataset.base;}
    $('#comparison-table-body').innerHTML=rows.length?rows.map(function(r){
      return '<tr><td dir="ltr">'+escapeHtml(r.flight_date)+'</td><td>'+fmt(r.scheduled_service_count)+'</td><td>'+(r.observed_unique_movement_count==null?'—':fmt(r.commercial_operational_event_count))+'</td><td>'+fmt(r.unverified_movement_count!=null?r.unverified_movement_count:r.unverified_count)+'</td><td>'+fmt(r.codeshare_record_count)+'</td></tr>';
    }).join(''):'<tr><td colspan="5">'+L('لا سجلات لهذا المطار في النافذة — فجوة، لا صفر.','No records for this airport in this window — a gap, not a zero.')+'</td></tr>';
  }).catch(function(e){showLoadError($('#comparison-table-body'),L('جدول المقارنة','the comparison table'),loadComparison,5);throw e;});
}
$('#comparison-airport').addEventListener('change',function(){loadComparison().catch(function(){});});
var COVERAGE_AR={regional_aggregate:'تجميع إقليمي',no_verified_dam_data:'لا بيانات دمشق موثقة',dam_scheduled_fids:'جداول دمشق المجدولة',dam_verified_physical_movement:'حركة دمشق مرصودة',live_regional_adsb:'رصد إقليمي حي',dam_operational_records:'سجلات دمشق التشغيلية بعد نافذة التدقيق',unknown:'غير معروف'};
var COVERAGE_EN={regional_aggregate:'Regional aggregate (Damascus + Aleppo + Latakia)',no_verified_dam_data:'No verified Damascus data',dam_scheduled_fids:'Damascus scheduled display boards',dam_verified_physical_movement:'Damascus commercially observed movement',live_regional_adsb:'Live regional ADS-B sample',dam_operational_records:'Damascus operational records after the audit window (Damascus only)',unknown:'Unknown'};
function loadTimelineMonthByMonth(){
  $('#timeline-month-tbody').innerHTML='<tr><td colspan="3">'+L('جارٍ التحميل…','Loading…')+'</td></tr>';
  return getJson('/api/historical-coverage/timeline').then(function(d){
    $('#timeline-note').textContent=EN
      ?('Window: '+(d.total_months?fmt(d.total_months)+' months':'')+' — a historical audit, then an operational extension from the database. Each month carries its own category beside its count: regional aggregates, archived display boards, an ADS-B sample and operational records are different things and must not be read as one series. The regional aggregate must not be read as Damascus traffic, a month with no verified data stays declared as such, and marketing codeshare listings are not counted in a month’s record count.')
      :('النافذة: '+(d.total_months?fmt(d.total_months)+' شهراً':'')+' — تدقيق تاريخي ثم امتداد تشغيلي من قاعدة البيانات. كل شهر يحمل فئته بجانب عدده: التجميع الإقليمي وجداول الشاشات المؤرشفة وعيّنة الرصد والسجلات التشغيلية أنواع مختلفة لا تُقرأ سلسلة واحدة. التجميع الإقليمي لا يُقرأ كحركة دمشق، والشهر بلا بيانات موثقة يبقى معلناً كذلك، وقوائم المشاركة التسويقية لا تُحتسب في عدّ الشهر.');
    $('#timeline-month-tbody').innerHTML=(d.timeline||[]).map(function(r){
      return '<tr><td dir="ltr">'+escapeHtml(r.source_period)+'</td><td>'+escapeHtml((EN?COVERAGE_EN:COVERAGE_AR)[r.dataset_category]||L('حالة موثقة في المنهجية','Status documented in the methodology'))+'</td><td>'+fmt(r.record_count)+'</td></tr>';
    }).join('');
  }).catch(function(e){$('#timeline-note').textContent='';showLoadError($('#timeline-month-tbody'),L('خط التغطية الزمني','the coverage timeline'),loadTimelineMonthByMonth,3);throw e;});
}
function loadHist2024(dir){
  $('#hist2024-summary').innerHTML='<p class="note">'+L('جارٍ التحميل…','Loading…')+'</p>';
  return getJson('/api/movements/historical-2024'+(dir?'?movement_type='+encodeURIComponent(dir):'')).then(function(d){
    var rows=d.records||d.data||[];
    var comp=d.status_composition||{};
    $('#hist2024-summary').innerHTML='<p class="note">'+(EN
      ?(fmt(d.total)+' daily rows, series window '+escapeHtml(d.earliest_observed_date)+' to '+escapeHtml(d.latest_observed_date)+(dir?' — '+(dir==='arrival'?'arrivals only':'departures only'):'')+'. Status composition of the total: '+fmt(comp.landed||0)+' landed, '+fmt(comp.scheduled||0)+' scheduled, '+fmt(comp.active||0)+' in progress, '+fmt(comp.unknown||0)+' unknown, '+fmt(comp.diverted||0)+' diverted, '+fmt(comp.cancelled||0)+' cancelled — the monthly total alone hides this composition.')
      :(fmt(d.total)+' صفاً يومياً، نافذة السلسلة من '+escapeHtml(d.earliest_observed_date)+' إلى '+escapeHtml(d.latest_observed_date)+(dir?' — '+(dir==='arrival'?'وصول فقط':'مغادرة فقط'):'')+'. تركيبة الحالات في المجموع: هبطت '+fmt(comp.landed||0)+'، مجدولة '+fmt(comp.scheduled||0)+'، جارية '+fmt(comp.active||0)+'، غير معروفة '+fmt(comp.unknown||0)+'، محوّلة '+fmt(comp.diverted||0)+'، ملغاة '+fmt(comp.cancelled||0)+' — المجموع الشهري وحده يخفي هذه التركيبة.'))+'</p>';
    var byMonth={};
    rows.forEach(function(r){var m=String(r.flight_date).slice(0,7);byMonth[m]=(byMonth[m]||0)+(r.total_recorded_operations||0);});
    var months=Object.keys(byMonth).sort().map(function(m){return{month:m,total:byMonth[m]};});
    barChart($('#hist2024-chart'),months,function(r){return r.total;},
      function(r){return EN?(r.month+': '+r.total+' aggregated operations'+(r.month==='2024-10'?' (partial month, to 2024-10-15)':'')):(r.month+': '+r.total+' عملية مجمّعة'+(r.month==='2024-10'?' (شهر جزئي حتى 2024-10-15)':''));},
      {axisTitle:L('المحور العمودي: عمليات مجمّعة في الشهر','Vertical axis: aggregated operations per month'),classFn:function(r){return r.month==='2024-10'?'bar-partial':'';}});
  }).catch(function(e){$('#hist2024-chart').innerHTML='';showLoadError($('#hist2024-summary'),L('سجلات 2024','the 2024 records'),function(){return loadHist2024(dir);});throw e;});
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
var FRESH_EN={fresh:'Current',stale:'Stale',blocked:'Blocked',empty:'Empty',unknown:'Unknown'};
function loadMethod(){
  $('#ingestion-summary').innerHTML=L('جارٍ التحميل…','Loading…');
  $('#quality-summary').innerHTML=L('جارٍ التحميل…','Loading…');
  var healthP=getJson('/api/ingestion/health').then(function(d){
    var asOf=d.data_as_of||{};
    $('#ingestion-summary').innerHTML='<p>'+L('الحالة العامة: ','Overall status: ')+'<b>'+escapeHtml((EN?{OPERATIONAL:'Operating',STALE:'Data stale',DEGRADED:'Partly degraded'}:{OPERATIONAL:'يعمل',STALE:'بيانات قديمة',DEGRADED:'متعثر جزئياً'})[d.overall_status]||L('انظر التفاصيل','See the details'))+'</b>'
      +L(' · أحدث رصد تجاري: ',' · Latest commercially observed record: ')+'<span dir="ltr">'+escapeHtml(asOf.latest_observed_date||'—')+'</span>'
      +L(' · أبعد جدول منشور: ',' · Furthest published timetable date: ')+'<span dir="ltr">'+escapeHtml(asOf.furthest_scheduled_date||'—')+'</span>'
      +L(' · آخر جلب ناجح: ',' · Last successful retrieval: ')+'<span dir="ltr">'+escapeHtml(String(asOf.last_successful_retrieval||'—').slice(0,16).replace('T',' '))+'</span></p>';
    var srcByLabel={};
    (d.sources_health||[]).filter(function(s){return s.last_successful_retrieval;}).forEach(function(s){
      var label=sourceAr(s.source_id);
      if(!srcByLabel[label]||String(s.last_successful_retrieval)>String(srcByLabel[label].last_successful_retrieval))srcByLabel[label]=s;
    });
    var src=Object.keys(srcByLabel).map(function(k){return srcByLabel[k];});
    $('#sources-list').innerHTML=src.length?src.map(function(s){
      var fresh=(EN?FRESH_EN:FRESH_AR)[s.computed_freshness]||'';
      return '<div class="src-row"><span>'+escapeHtml(sourceAr(s.source_id))+'</span><span>'+(fresh?escapeHtml(fresh)+L(' · آخر نجاح ',' · last success '):L('آخر نجاح ','Last success '))+'<span dir="ltr">'+escapeHtml(String(s.last_successful_retrieval).slice(0,10))+'</span></span></div>';
    }).join(''):'<p class="note">'+L('لا مصادر ناجحة مسجلة بعد.','No successful sources recorded yet.')+'</p>';
  }).catch(function(e){
    showLoadError($('#ingestion-summary'),L('حالة الجلب والمصادر','the ingestion and source status'),loadMethod);
    $('#sources-list').innerHTML='<p class="note">'+L('تعذّر تحميل قائمة المصادر.','Could not load the source list.')+'</p>';
    throw e;
  });
  var qualityP=getJson('/api/quality').then(function(d){
    var failedChecks=(d.checks||[]).filter(function(c){return (c.status||(c.passed?'passed':'failed'))==='failed';});
    var dedupCheck=failedChecks.filter(function(c){return c.check_name==='deduplication_uniqueness';})[0];
    $('#quality-summary').innerHTML='<p>'+(EN
      ?('The data passed <b>'+fmt(d.passed_checks)+' of '+fmt(d.total_checks)+'</b> quality checks'
        +(d.failed_checks?(' — and <b>'+fmt(d.failed_checks)+'</b> '+plural(d.failed_checks,'check','checks')+' failed (overall status: FAILED)'+(dedupCheck?': <code>deduplication_uniqueness</code> ('+fmt(Math.round(dedupCheck.metric_value||0))+' duplicate keys)':'')+', detailed below.'):' — with no failures.')
        +(d.not_evaluable_checks?' '+fmt(d.not_evaluable_checks)+' '+plural(d.not_evaluable_checks,'check','checks')+' cannot be evaluated for lack of sufficient data.':''))
      :('اجتازت البيانات <b>'+fmt(d.passed_checks)+' من '+fmt(d.total_checks)+'</b> فحص جودة'
        +(d.failed_checks?(' — و<b>'+fmt(d.failed_checks)+'</b> فحص أخفق (الحالة العامة: FAILED)'+(dedupCheck?': <code>deduplication_uniqueness</code> ('+fmt(Math.round(dedupCheck.metric_value||0))+' مفاتيح مكررة)':'')+'، تفاصيله أدناه.'):' — بلا إخفاقات.')
        +(d.not_evaluable_checks?' و'+fmt(d.not_evaluable_checks)+' فحص لا يمكن تقييمه لعدم كفاية البيانات.':'')))+'</p>';
    var CHECK_AR={airport_identifiers_validity:'صحة معرّفات المطارات',no_synthetic_zeros_on_missing_dates:'لا أصفار مصنوعة للأيام الغائبة',no_speculative_passenger_or_cargo_estimates:'لا تقديرات ركاب أو شحن تخمينية',codeshare_integrity:'سلامة قوائم المشاركة التسويقية (رقم مشغّلة مميز)',flight_status_taxonomy_validity:'صحة تصنيف حالات الرحلات',route_classification_integrity:'سلامة تصنيف المسارات (محلي/دولي)',timestamp_iso8601_utc_compliance:'توافق الطوابع الزمنية مع UTC',deduplication_uniqueness:'تفرّد السجلات بعد إزالة التكرار',multi_airport_scope_isolation:'عزل نطاقات المطارات عن بعضها',damascus_layer_b_separation:'فصل طبقة دمشق اليومية ومطابقتها'};
    var CHECK_EN={airport_identifiers_validity:'Airport identifiers are valid',no_synthetic_zeros_on_missing_dates:'No invented zeros for missing days',no_speculative_passenger_or_cargo_estimates:'No speculative passenger or cargo estimates',codeshare_integrity:'Marketing codeshare integrity (distinct operating flight number)',flight_status_taxonomy_validity:'Flight-status classification is valid',route_classification_integrity:'Route classification integrity (domestic/international)',timestamp_iso8601_utc_compliance:'Timestamps comply with ISO 8601 UTC',deduplication_uniqueness:'Records are unique after deduplication',multi_airport_scope_isolation:'Airport scopes are isolated from each other',damascus_layer_b_separation:'Damascus daily layer is separated and reconciled'};
    $('#quality-list').innerHTML=(d.checks||[]).map(function(c){
      var st=c.status||(c.passed?'passed':'failed');
      var label=st==='passed'?L('اجتياز','Pass'):st==='not_evaluable'?L('لا يمكن التقييم (لا بيانات كافية)','Cannot be evaluated (not enough data)'):L('إخفاق','Fail');
      return '<div class="src-row"><span>'+escapeHtml((EN?CHECK_EN:CHECK_AR)[c.check_name]||c.check_name)+(EN&&c.details?'<br><span class="note">'+escapeHtml(c.details)+'</span>':'')+'</span><span>'+label+'</span></div>';
    }).join('');
  }).catch(function(e){
    showLoadError($('#quality-summary'),L('فحوص الجودة','the quality checks'),loadMethod);
    $('#quality-list').innerHTML='<p class="note">'+L('تعذّر تحميل تفاصيل فحوص الجودة.','Could not load the quality-check details.')+'</p>';
    throw e;
  });
  var coverageP=getJson('/api/coverage').then(function(rows){
    $('#method-warnings').innerHTML='<p class="note">'+(EN
      ?('Coverage is derived from the operational database at export time. Each airport has its own scope and period, and different series are never combined into one number. Airports with records: '+fmt(rows.length)+'.')
      :('التغطية مشتقة من قاعدة البيانات التشغيلية لحظة التصدير؛ لكل مطار نطاقه وفترته ولا تُجمع السلاسل المختلفة في رقم واحد. المطارات ذات السجلات: '+fmt(rows.length)+'.'))+'</p>'
      +rows.slice(0,6).map(function(r){
        return '<div class="src-row"><span>'+escapeHtml(airportName(r.airport_id))+' <span dir="ltr">'+escapeHtml(r.airport_id||'')+'</span> — '+L('سجلات محفوظة، كل الطبائع','records held, all kinds')+'</span><span dir="ltr">'+escapeHtml(r.earliest_observed_date||'')+' '+(EN?'→':'←')+' '+escapeHtml(r.latest_observed_date||'')+'</span></div>';
      }).join('');
  }).catch(function(e){showLoadError($('#method-warnings'),L('نطاقات المصادر','the source scopes'),loadMethod);throw e;});
  if(window.STATIC_MODE){
    $('#export-note').textContent=L('في النسخة الثابتة: ملفات الوصف المرافق والمسارات والمطارات الجغرافية متاحة للتنزيل أعلاه من نفس اللقطة الدورية؛ التصدير عند الطلب بصيغ أخرى غير متاح هنا. البيانات المشتقة معروضة CC BY 4.0 مع ذكر المصدر (متنازع عليه فوق مشتقات Flightradar24)؛ البيانات الخام ليست ملك المشروع ليرخّصها.','In this static edition, the sidecar descriptions and the route and airport GeoJSON files above can be downloaded from the same periodic snapshot. On-demand export in other formats is not available here. Derived data is offered as CC BY 4.0 with attribution (contested over Flightradar24-derived data); the raw source data is not the project’s to license.');
    delete $('#export-note').dataset.qualityWarned;
    loadQualityWarning();
  }
  return Promise.all([healthP,qualityP,coverageP]);
}
function loadDedup(){
  if(state.loaded.dedup||state.loading.dedup)return Promise.resolve();
  state.loading.dedup=true;
  $('#dedup-summary').innerHTML=L('جارٍ التحميل…','Loading…');
  return getJson('/api/deduplication?limit=100').then(function(d){
    state.loaded.dedup=true;
    var ov=d.overlap_audit||{};
    getQuality().then(function(q){
      var failed=(q.checks||[]).filter(function(c){return (c.status||(c.passed?'passed':'failed'))==='failed';});
      var el=$('#dedup-summary');
      if(el&&failed.length&&el.dataset.warned!=='1'){
        el.dataset.warned='1';
        el.innerHTML+='<p class="note">'+(EN
          ?('Current known failure, stated plainly: '+failed.map(function(c){return c.check_name;}).join(', ')+' — '+fmt(q.passed_checks)+' of '+fmt(q.total_checks)+' checks pass (overall status: FAILED). Until it passes, treat exact record counts as captured counts with declared duplicates, not as a deduplicated census.')
          :('الفشل الحالي المعلن بصراحة: '+failed.map(function(c){return c.check_name;}).join('، ')+' — تجتاز '+fmt(q.passed_checks)+' من '+fmt(q.total_checks)+' فحوص (الحالة العامة: FAILED). حتى ينجح، عالِج الأعداد الدقيقة كأعداد ملتقطة بتكرار معلن، لا تعداداً منزوع التكرار.'))+'</p>';
      }
    }).catch(function(){});
    $('#dedup-summary').innerHTML='<p class="note">'+(EN
      ?('Declared overlap, not hidden overlap: '+fmt(ov.scheduled_observed_same_leg_pairs||0)+' scheduled-only + commercially observed pairs for the same leg, and '+fmt((ov.duplicate_scheduled_keys||[]).length)+' duplicate scheduled keys'+((ov.duplicate_scheduled_keys||[]).length?' ('+ov.duplicate_scheduled_keys.map(function(x){return escapeHtml(x.flight_number)+' on '+escapeHtml(x.flight_date);}).join(', ')+')':'')+'. The four headline counts are separated by record nature, so none of these is counted as an extra flight in a flight total — the only total shown is a count of records, not flights.')
      :('ازدواج معلن لا مخفي: '+fmt(ov.scheduled_observed_same_leg_pairs||0)+' زوج مجدول+مرصود للرحلة نفسها، و'+fmt((ov.duplicate_scheduled_keys||[]).length)+' مفاتيح مجدولة مكررة'+((ov.duplicate_scheduled_keys||[]).length?' ('+ov.duplicate_scheduled_keys.map(function(x){return escapeHtml(x.flight_number)+' في '+escapeHtml(x.flight_date);}).join('، ')+')':'')+' — الأعداد الرئيسية مفصولة بطبيعة السجل فلا يُحسب أيٌّ منها رحلة إضافية في مجموع واحد.'))+'</p><p class="note">'+(EN
      ?(fmt(d.total_comparisons_logged)+' source-matching comparisons have been logged. Ambiguous cases stay separate and are never force-merged: possible duplication is declared, not hidden. A match between two providers’ records is not counted as double confirmation unless their feeds are proven independent.')
      :('سُجّلت '+fmt(d.total_comparisons_logged)+' مقارنة مطابقة بين المصادر. الحالات الغامضة تبقى منفصلة ولا تُدمج قسراً — التكرار المحتمل معلن، لا مخفي. وتطابق سجلين من مزودين لا يُحسب تأكيداً مزدوجاً ما لم يثبت استقلال تغذيتيهما.'))+'</p>';
  }).catch(function(e){showLoadError($('#dedup-summary'),L('مقارنات مطابقة المصادر','the source-matching comparisons'),loadDedup);throw e;})
    .then(function(){state.loading.dedup=false;},function(e){state.loading.dedup=false;throw e;});
}
$('#dedup-fold').addEventListener('toggle',function(e){
  if(e.target.open)loadDedup().catch(function(){});
});
function loadFids(dir){
  var url='/api/archived-fids/summary?start_date=2026-07-05&end_date=2026-09-09'+(dir?'&direction='+encodeURIComponent(dir):'');
  $('#fids-summary').innerHTML='<p class="note">'+L('جارٍ التحميل…','Loading…')+'</p>';
  return getJson(url).then(function(d){
    var s=d.summary||{};
    $('#fids-summary').innerHTML='<p class="note">'+(EN
      ?('Archived display-board timetables: '+fmt(s.total_archived_fids_records)+' displayed scheduled records over '+fmt(s.calendar_days_covered)+' '+plural(s.calendar_days_covered,'day','days')+(dir?' ('+(dir==='arrival'?'arrivals':'departures')+')':'')+' — archived scheduled information, not commercially observed movements.')
      :('جداول شاشات عرض مؤرشفة: '+fmt(s.total_archived_fids_records)+' سجل مجدول معروض على '+fmt(s.calendar_days_covered)+' يوماً'+(dir?' ('+(dir==='arrival'?'وصول':'مغادرة')+')':'')+' — معلومات مجدولة مؤرشفة، ليست حركات مرصودة تجارياً.'))+'</p>';
  }).catch(function(e){showLoadError($('#fids-summary'),L('جداول الشاشات المؤرشفة','the archived display boards'),function(){return loadFids(dir);});throw e;});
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
  $('#archive-summary').innerHTML=L('جارٍ التحميل…','Loading…');
  return getJson('/api/historical-archive/coverage').then(function(d){
    state.loaded.archive=true;
    var cov=d.snapshot_capture_coverage||{};
    $('#archive-summary').innerHTML='<p class="note">'+(EN
      ?('Archive snapshots discovered: '+fmt(cov.total_snapshots_discovered)+'; registered: '+fmt(cov.total_snapshots_registered)+'. Historically displayed timetables — not confirmation that any flight actually moved.')
      :('لقطات أرشيفية مكتشفة: '+fmt(cov.total_snapshots_discovered)+'، مسجلة: '+fmt(cov.total_snapshots_registered)+'. جداول معروضة تاريخياً، لا تأكيد حركة فعلية.'))+'</p>';
  }).catch(function(e){showLoadError($('#archive-summary'),L('تغطية الأرشيف التاريخي','the historical archive coverage'),loadArchive);throw e;})
    .then(function(){state.loading.archive=false;},function(e){state.loading.archive=false;throw e;});
}
$('#archive-fold').addEventListener('toggle',function(e){
  if(!e.target.open)return;
  loadArchive().catch(function(){});
  loadFids('').catch(function(){});
});

/* ── إقلاع ── */
showView(window.location.hash.replace('#','')||'home',true);
renderHeroFlights();
renderFlights(true);
loadHome();
loadFlights();
