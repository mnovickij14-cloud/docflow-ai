"use strict";
const $ = id => document.getElementById(id);
// Visual preference is local to this browser; no credentials are persisted.
function setTheme(theme, persist = false) {
 document.documentElement.dataset.theme = theme;
 const toggle = $("theme-toggle");
 toggle.textContent = theme === "dark" ? "☀" : "☾";
 const label = theme === "dark" ? "Увімкнути світлу тему" : "Увімкнути темну тему";
 toggle.setAttribute("aria-label", label);
 toggle.title = label;
 if (persist) { try { localStorage.setItem("docflow-theme", theme); } catch {} }
}
let savedTheme;
try { savedTheme = localStorage.getItem("docflow-theme"); } catch {}
setTheme(savedTheme === "light" ? "light" : "dark");
$("theme-toggle").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark", true);
const esc = x => String(x ?? "—").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const fmt = x => x == null ? "—" : Number(x).toLocaleString("uk-UA",{maximumFractionDigits:4});
let mode="demo", token="", docs=[], demos=[], current=null, page="dashboard", toastTimer;
const risk=d=>d.audit_warnings||[];
const currency=d=>esc(d.currency||"");
function notify(msg){$("toast").textContent=msg;$("toast").classList.remove("hidden");clearTimeout(toastTimer);toastTimer=setTimeout(()=>$("toast").classList.add("hidden"),5000);}
async function api(path, options={}){
 const headers={"X-App-Token":token,...(options.body?{"Content-Type":"application/json"}:{}),...options.headers};
 const r=await fetch(path,{...options,headers});
 if(!r.ok){let body;try{body=await r.json()}catch{}throw Error(typeof body?.detail==="string"?body.detail:"Не вдалося виконати запит ("+r.status+").");}return r;
}
async function json(path,options){return (await api(path,options)).json();}
const post=(path,body)=>json(path,{method:"POST",body:JSON.stringify(body)});
function showPage(name){
 page=name;document.querySelectorAll(".page").forEach(el=>el.classList.toggle("hidden",el.id!==name));document.querySelectorAll("[data-page]").forEach(el=>{const selected=el.dataset.page===name;el.classList.toggle("active",selected);if(selected)el.setAttribute("aria-current","page");else el.removeAttribute("aria-current");});
 $("breadcrumb").textContent={dashboard:"Огляд",documents:"Документи",tender:"Аналіз КП",integrations:"Інтеграції",inbox:"Вхідні",pipeline:"Воронка",vendors:"Контрагенти",tasks:"Задачі",activity:"Журнал дій",prices:"Еталонний прайс",contracts:"Аудит договору"}[name];
 window.scrollTo(0,0);
 if(name==="prices")loadPrices().catch(e=>notify(e.message));
 if(name==="integrations")loadIntegrations().catch(e=>notify(e.message));
}
function table(list){
 if(!list.length)return '<div class="empty">Документів немає. Додайте новий документ.</div>';
 return '<div class="table-wrap"><table><thead><tr><th>Документ / контрагент</th><th>Тип</th><th>Дата</th><th>Сума</th><th>Статус</th><th>Етап</th><th></th></tr></thead><tbody>'+list.map(d=>`<tr><td><div class="doc-cell"><span class="doc-icon">▤</span><div><strong>${esc(d.vendor_name)}</strong><small>${esc(d.doc_number)}</small></div></div></td><td>${esc(d.doc_type)}</td><td>${esc(d.doc_date)}</td><td><strong>${fmt(d.total_amount)}</strong> ${currency(d)}</td><td><span class="badge ${risk(d).length?'risk':'ok'}">${risk(d).length?'! '+risk(d).length+' зауваж.':'✓ Без зауважень'}</span></td><td>${stageBadge(d.id)}</td><td><button class="link-button" data-detail="${esc(d.id)}">Відкрити →</button></td></tr>`).join("")+'</tbody></table></div>';
}
function filtered(){
 const q=$("search").value.toLowerCase(), f=$("filter").value, t=$("type-filter").value, st=$("stage-filter").value, sort=$("sort-filter").value;
 const result=docs.filter(d=>(!q||docSearch(d).includes(q))&&(f==="all"||(f==="risk"?risk(d).length:!risk(d).length))&&(t==="all"||d.doc_type===t)&&(st==="all"||stageOf(d.id)===st));
 if(sort==="vendor")result.sort((a,b)=>(a.vendor_name||"").localeCompare(b.vendor_name||"","uk"));
 if(sort==="risk")result.sort((a,b)=>risk(b).length-risk(a).length);
 return result;
}
function render(){
 const flagged=docs.filter(d=>risk(d).length),currencies=[...new Set(docs.filter(d=>d.total_amount!=null).map(d=>d.currency))],sum=docs.reduce((s,d)=>s+Number(d.total_amount||0),0);
 const uah=analyticsData.currencies?.UAH||{math:"0.00",price:"0.00"};
 const metrics=[["▤","Оброблено документів",analyticsData.count??docs.length,"Усі записи в базі"],["!","Арифметичні розбіжності",fmt(uah.math)+" ₴","Виявлено · UAH"],["₴","Потенційні переплати",fmt(uah.price)+" ₴","За еталонним прайсом · UAH"],["✓","Без зауважень",docs.length-flagged.length,"У завантаженому реєстрі"]];
 $("currency-kpis").textContent=Object.entries(analyticsData.currencies||{}).filter(([c])=>c!=="UAH").map(([c,v])=>c+": арифм. "+fmt(v.math)+" · ціни "+fmt(v.price)).join(" | ");
 $("metrics").innerHTML=metrics.map(([icon,label,value,note],i)=>`<div class="metric"><div class="metric-top">${esc(label)}<span class="metric-icon ${i===2?"warn":""}">${icon}</span></div><div class="metric-value">${esc(value)}</div><small>${esc(note)}</small></div>`).join("");
 $("nav-count").textContent=docs.length;$("recent-table").innerHTML=table(docs.slice(0,5));$("full-table").innerHTML=table(filtered());
 $("audit-preview").innerHTML=flagged.length?flagged.slice(0,2).map(d=>`<div class="audit-alert"><div class="audit-vendor"><span>${esc(d.doc_number)}</span><span>Потрібна перевірка</span></div><strong>${esc(d.vendor_name)}</strong><p>${esc(risk(d)[0])}</p><button class="link-button" data-detail="${esc(d.id)}">Деталі аудиту →</button></div>`).join(""):'<div class="empty">✓ Немає виявлених зауважень</div>';
 $("tender-list").innerHTML=docs.length?docs.map(d=>`<label class="tender-option"><input type="checkbox" value="${esc(d.id)}" ${mode==="demo"?"checked":""}><div><strong>${esc(d.vendor_name)}</strong><small>${esc(d.doc_number)} · ${esc(d.doc_type)}</small><div><strong>${fmt(d.total_amount)} ${currency(d)}</strong></div><span class="badge ${risk(d).length?"risk":"ok"}">${risk(d).length?"Є зауваження":"Без зауважень"}</span></div></label>`).join(""):'<p>Спочатку обробіть документи.</p>';
 renderWorkspace();
 $("webhook-select").innerHTML=docs.map(d=>`<option value="${esc(d.id)}">${esc(d.vendor_name)} · ${esc(d.doc_number)}</option>`).join("");
}
async function load(){
 const activeMode=mode;
 const [nextDocs,nextAnalytics]=await Promise.all([json("/api/documents?mode="+mode),json("/api/analytics?mode="+mode)]);
 let nextWorkspace=mode==="demo"?demoWorkspace:null;
 if(!nextWorkspace)nextWorkspace=await json("/api/workspace?mode="+mode);
 if(mode==="demo")demoWorkspace=nextWorkspace;
 if(mode!==activeMode)return;
 docs=nextDocs; ws=nextWorkspace;analyticsData=nextAnalytics;render();
}
function openProcess(id){$("process-note").textContent=mode==="demo"?"Оберіть готовий приклад: обробка без API.":"Завантажте PDF/зображення або вставте текст.";$("demo-input").classList.toggle("hidden",mode!=="demo");$("live-input").classList.toggle("hidden",mode!=="live");$("process-error").classList.add("hidden");if(id)$("sample-select").value=id;updateSample();$("process-dialog").showModal();}
function updateSample(){$("sample-preview").textContent=demos.find(d=>d.id===$("sample-select").value)?.text||"";}
function detail(id){const d=docs.find(x=>x.id===id);if(!d)return;current=id;$("detail-title").textContent=d.vendor_name||"Документ";const fields=[["Тип",d.doc_type],["Номер",d.doc_number],["Дата",d.doc_date],["Джерело",d.source_name],["Валюта",d.currency],["Режим",d.mode.toUpperCase()]];$("detail-body").innerHTML=`<div class="detail-grid">${fields.map(([k,v])=>`<div class="detail-field"><small>${k}</small><strong>${esc(v)}</strong></div>`).join("")}</div><h2>Позиції документа</h2><div class="table-wrap"><table><thead><tr><th>Найменування</th><th>Кількість</th><th>Од.</th><th>Ціна</th><th>Сума</th></tr></thead><tbody>${d.items.map(i=>`<tr><td>${esc(i.name)}</td><td>${fmt(i.quantity)}</td><td>${esc(i.unit)}</td><td>${fmt(i.price)}</td><td>${fmt(i.total)}</td></tr>`).join("")}</tbody></table></div><div class="detail-total"><span>Сума за документом</span><strong>${fmt(d.total_amount)} ${currency(d)}</strong></div><h2>Умови</h2><p>${esc(d.terms||"Не зазначено")}</p><h2>Аудит</h2>${risk(d).length?risk(d).map(w=>`<div class="audit-alert">${esc(w)}</div>`).join(""):'<span class="badge ok">✓ Зауважень не виявлено</span>'}<p class="note">Розпізнані дані потребують перевірки перед оплатою або обліком.</p>`;renderPriceAudit(d);renderDecision(d);renderDetailWorkspace(id);if(!$("detail-dialog").open)$("detail-dialog").showModal();}
async function busy(button,action){const label=button.textContent;button.disabled=true;button.textContent="Обробка…";try{await action()}catch(e){notify(e.message)}finally{button.disabled=false;button.textContent=label;}}
async function exportExcel(id){try{const r=await api("/api/export/excel?mode="+mode+(id?"&id="+encodeURIComponent(id):""));const url=URL.createObjectURL(await r.blob());const a=document.createElement("a");a.href=url;a.download="docflow.xlsx";a.click();setTimeout(()=>URL.revokeObjectURL(url),3000);notify("Excel сформовано.");}catch(e){notify(e.message)}}
async function webhook(id){if(!id)return notify("Оберіть документ.");if(stageOf(id)==="rejected")return notify("Відхилений документ не можна передати.");const destination=$("webhook-destination").value;const target=$("webhook-destination").selectedOptions[0].textContent;if(mode==="live"&&!window.confirm("Надіслати структурований документ у "+target+"?"))return;const r=await post("/api/webhook/"+encodeURIComponent(id)+"?mode="+mode+"&destination="+encodeURIComponent(destination),{});$("webhook-result").textContent=target+" · "+(r.simulated?"SIMULATION":r.sent?"LIVE · ПРИЙНЯТО":"LIVE · НЕ ПІДТВЕРДЖЕНО")+" · HTTP "+r.status_code+"\n"+r.message+"\n\n"+JSON.stringify(r.payload,null,2);}
document.addEventListener("click",e=>{const nav=e.target.closest("[data-page]"),d=e.target.closest("[data-detail]"),s=e.target.closest("[data-sample]");if(nav)showPage(nav.dataset.page);if(d)detail(d.dataset.detail);if(s)openProcess(s.dataset.sample);if(e.target.closest(".new-doc"))openProcess();});
$("sample-select").onchange=updateSample;$("try-demo").onclick=()=>openProcess("df-003");$("all-docs").onclick=()=>showPage("documents");$("view-audit").onclick=()=>{$("filter").value="risk";$("full-table").innerHTML=table(filtered());showPage("documents");};
$("search").oninput=$("filter").onchange=$("type-filter").onchange=$("stage-filter").onchange=$("sort-filter").onchange=()=>$("full-table").innerHTML=table(filtered());
$("process-run").onclick=()=>busy($("process-run"),async()=>{let body={mode};if(mode==="demo")body.demo_id=$("sample-select").value;else{const file=$("file").files[0],text=$("raw-text").value.trim();if(Boolean(file)===Boolean(text))throw Error("Виберіть один файл або текст.");if(file){if(file.size>5*1024*1024)throw Error("Файл завеликий (до 5 МБ).");body.filename=file.name;body.file_base64=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(",")[1]);reader.onerror=reject;reader.readAsDataURL(file);});}else body.text=text;}try{const d=await post("/api/process",body);$("process-dialog").close();await load();detail(d.id);notify("Документ оброблено.");$("file").value="";$("raw-text").value="";}catch(e){$("process-error").textContent=e.message;$("process-error").classList.remove("hidden");}});
$("export-all").onclick=()=>exportExcel();$("detail-export").onclick=()=>exportExcel(current);$("detail-webhook").onclick=()=>{$("detail-dialog").close();showPage("integrations");$("webhook-select").value=current;};$("webhook-run").onclick=()=>busy($("webhook-run"),()=>webhook($("webhook-select").value));
$("compare").onclick=()=>busy($("compare"),async()=>{const ids=[...$("tender-list").querySelectorAll("input:checked")].map(e=>e.value);if(ids.length<2||ids.length>3)throw Error("Оберіть 2–3 документи.");const r=await post("/api/compare",{mode,ids});$("comparison").innerHTML=`<section class="card padded"><h2>Результат порівняння</h2><p>${r.comparable?"Однакові кошики та валюта":"Кошики або валюти відрізняються"}</p><div class="table-wrap"><table><thead><tr><th>Постачальник</th><th>Сума</th><th>Умови</th><th>Ризики</th></tr></thead><tbody>${r.rows.map(x=>`<tr><td><strong>${esc(x.vendor)}</strong><br>${esc(x.number)}</td><td>${fmt(x.total)} ${esc(x.currency)}</td><td>${esc(x.terms)}</td><td>${x.warnings.map(esc).join("<br>")||"Немає"}</td></tr>`).join("")}</tbody></table></div>${itemPrices(r.rows)}<div class="recommendation"><strong>Рекомендація</strong><br>${esc(r.recommendation)}${r.ai_analysis?"<br><br>"+esc(r.ai_analysis):""}${r.ai_warning?"<br>"+esc(r.ai_warning):""}</div></section>`;});
function itemPrices(rows){return '<details class="price-details"><summary>Ціни за позиціями</summary>'+rows.map(row=>'<h3>'+esc(row.vendor)+'</h3><div class="table-wrap"><table><thead><tr><th>Позиція</th><th>Кількість</th><th>Ціна / од.</th><th>Сума</th></tr></thead><tbody>'+row.items.map(i=>'<tr><td>'+esc(i.name)+'</td><td>'+fmt(i.quantity)+' '+esc(i.unit)+'</td><td>'+fmt(i.price)+' '+esc(row.currency)+'</td><td>'+fmt(i.total)+'</td></tr>').join("")+'</tbody></table></div>').join("")+'</details>';}
function updateMode(){resetContract();document.querySelector(".dropzone strong").textContent=mode==="demo"?"Перегляньте демо-документ":"Завантажте документ";document.querySelector(".dropzone .button").textContent=mode==="demo"?"Вибрати приклад":"Вибрати файл або текст";$("mode-label").textContent=mode.toUpperCase();$("switch-mode").textContent=mode==="demo"?"LIVE ↗":"← DEMO";$("banner").classList.toggle("hidden",mode==="live");$("comparison").replaceChildren();$("webhook-result").textContent="Виберіть документ і отримувача.";$("quick-samples").closest(".demo-quick").classList.toggle("hidden",mode==="live");}
$("settings").onclick=()=>$("access-dialog").showModal();$("switch-mode").onclick=async()=>{if(mode==="demo")$("access-dialog").showModal();else{mode="demo";token="";updateMode();await load();if(page==="prices")await loadPrices();if(page==="integrations")await loadIntegrations();}};
$("access-run").onclick=()=>busy($("access-run"),async()=>{try{const candidate=$("token").value;const data=await json("/api/documents?mode=live",{headers:{"X-App-Token":candidate}});const liveWorkspace=await json("/api/workspace?mode=live",{headers:{"X-App-Token":candidate}});const liveAnalytics=await json("/api/analytics?mode=live",{headers:{"X-App-Token":candidate}});token=candidate;mode="live";docs=data;ws=liveWorkspace;analyticsData=liveAnalytics;$("token").value="";$("access-dialog").close();updateMode();render();if(page==="prices")loadPrices().catch(e=>notify(e.message));if(page==="integrations")loadIntegrations().catch(e=>notify(e.message));notify("LIVE увімкнено.");}catch(e){$("access-error").textContent=e.message;$("access-error").classList.remove("hidden");}});
const STAGES={new:"Вхідні",review:"На перевірці",approved:"Перевірено",payment_approved:"Погоджено на оплату",rejected:"Відхилено",archived:"Архів"};
let ws={stages:{},tasks:[],activity:[]}, demoWorkspace=null;
let workspaceBusy=false;
const stageOf=id=>ws.stages[id]||"new";
const stageBadge=id=>`<span class="badge stage-badge ${stageOf(id)}">${STAGES[stageOf(id)]}</span>`;
const docById=id=>docs.find(d=>d.id===id);
const docName=id=>{const d=docById(id);return d?[d.vendor_name,d.doc_number].filter(Boolean).join(" · "):"Документ";};
const docSearch=d=>[d.vendor_name,d.doc_number,d.doc_type,d.terms,...d.items.map(i=>i.name)].filter(Boolean).join(" ").toLowerCase();
const today=()=>new Date(Date.now()-new Date().getTimezoneOffset()*60000).toISOString().slice(0,10);
const finalStage=id=>["payment_approved","rejected"].includes(stageOf(id));
const stageSelect=id=>finalStage(id)?stageBadge(id):`<select class="stage-select" data-stage-doc="${esc(id)}" aria-label="Етап документа">${Object.entries(STAGES).filter(([k])=>!["payment_approved","rejected"].includes(k)).map(([k,v])=>`<option value="${k}" ${stageOf(id)===k?"selected":""}>${v}</option>`).join("")}</select>`;
function uid(){return crypto.randomUUID?crypto.randomUUID():Date.now().toString(36)+Math.random().toString(36).slice(2);}
async function act(action){
 if(workspaceBusy)return;
 workspaceBusy=true;
 try{
  const activeMode=mode;
  if(mode==="demo"){
   const id=action.doc_id;
   let logText="",kind=action.action;
   if(kind==="stage"){if(finalStage(id)||stageOf(id)===action.stage)return;logText=STAGES[stageOf(id)]+" → "+STAGES[action.stage];ws.stages[id]=action.stage;}
   if(kind==="note")logText=action.text;
   if(kind==="task_create"){ws.tasks.push({id:uid(),doc_id:id,title:action.text,due_date:action.due_date,done:false});logText="Створено задачу: "+action.text;kind="task";}
   if(kind==="task_toggle"){const task=ws.tasks.find(t=>t.id===action.task_id&&t.doc_id===id);if(!task)return;task.done=action.done;logText=(task.done?"Виконано: ":"Відновлено: ")+task.title;kind="task";}
   ws.activity.unshift({id:uid(),doc_id:id,kind,text:logText,created_at:new Date().toISOString()});
  }else{
   const response=await post("/api/workspace/action",{...action,mode});
   if(mode!==activeMode)return;
   ws=response;
  }
  renderWorkspace();$("recent-table").innerHTML=table(docs.slice(0,5));$("full-table").innerHTML=table(filtered());
  if($("detail-dialog").open)detail(current);
  notify("Зміни збережено"+(mode==="demo"?" у DEMO-вкладці.":"."));
 }catch(e){notify(e.message);renderWorkspace();if($("detail-dialog").open)detail(current);}finally{workspaceBusy=false;}
}
function taskRow(t,link=true){return `<div class="task-row ${t.done?"done":""}"><input type="checkbox" data-task-toggle="${esc(t.id)}" data-task-doc="${esc(t.doc_id)}" aria-label="Виконати задачу" ${t.done?"checked":""}><div class="task-text"><strong>${esc(t.title)}</strong><small class="${!t.done&&t.due_date<today()?"overdue":""}">${esc(t.due_date)}${!t.done&&t.due_date<today()?" · Прострочено":""}</small></div>${link?`<button class="link-button" data-detail="${esc(t.doc_id)}">Документ →</button>`:""}</div>`;}
function activityRow(a,link=true){return `<div class="activity-row"><span class="vendor-icon">${a.kind==="note"?"✎":a.kind==="task"?"☑":a.kind==="stage"?"⇄":"✓"}</span><div class="activity-text"><strong>${esc(a.text)}</strong><small>${esc(docName(a.doc_id))} · ${esc(new Date(a.created_at).toLocaleString("uk-UA"))}</small></div>${link?`<button class="link-button" data-detail="${esc(a.doc_id)}">Відкрити →</button>`:""}</div>`;}
function renderVendors(){
 const q=$("vendor-search").value.toLowerCase(), groups=new Map();
 for(const d of docs){const name=d.vendor_name||"Не визначено",key=name.trim().toLocaleLowerCase("uk");if(!groups.has(key))groups.set(key,{name,docs:[]});groups.get(key).docs.push(d);}
 $("vendor-list").innerHTML=[...groups.values()].filter(g=>g.name.toLowerCase().includes(q)).map(g=>{
  const amounts={};for(const d of g.docs){if(d.currency&&d.total_amount!=null)amounts[d.currency]=(amounts[d.currency]||0)+Number(d.total_amount);}
  return `<article class="card vendor-card"><div class="vendor-heading"><span class="vendor-icon">♙</span><strong>${esc(g.name)}</strong></div><div class="vendor-stats"><div><small>Документи</small><strong>${g.docs.length}</strong></div><div><small>З зауваженнями</small><strong>${g.docs.filter(d=>risk(d).length).length}</strong></div></div><div class="vendor-amounts">Суми документів (не заборгованість): ${Object.entries(amounts).map(([c,v])=>esc(fmt(v)+" "+c)).join(" · ")||"—"}</div>${g.docs.map(d=>`<button class="button subtle wide" data-detail="${esc(d.id)}">${esc(d.doc_number||d.doc_type)} →</button>`).join("")}</article>`;
 }).join("")||'<div class="empty">Контрагентів не знайдено.</div>';
}
function renderTasks(){
 const f=$("task-filter").value;
 const list=ws.tasks.filter(t=>f==="all"||(f==="done"?t.done:!t.done&&(f!=="today"||t.due_date<=today()))).sort((a,b)=>a.due_date.localeCompare(b.due_date));
 let last="";
 $("task-list").innerHTML=list.map(t=>{let h=t.due_date===last?"":`<div class="task-day">${esc(t.due_date)}</div>`;last=t.due_date;return h+taskRow(t);}).join("")||'<div class="empty">Немає задач у вибраному періоді.</div>';
}
function renderWorkspace(){
 const incoming=docs.filter(d=>stageOf(d.id)==="new"||risk(d).length&&stageOf(d.id)==="review");
 const due=ws.tasks.filter(t=>!t.done&&t.due_date<=today());
 $("inbox-count").textContent=incoming.length+due.length;$("task-count").textContent=ws.tasks.filter(t=>!t.done).length;
 $("inbox-list").innerHTML=`<section class="card padded"><h2>Нові / на перевірці</h2>${incoming.map(d=>`<div class="inbox-row"><span class="badge ${risk(d).length?"risk":"stage-badge"}">${risk(d).length?"! Зауваження":"Новий"}</span><div class="inbox-text"><strong>${esc(docName(d.id))}</strong><small>${esc(risk(d)[0]||d.doc_type)}</small></div><button class="link-button" data-detail="${esc(d.id)}">Відкрити →</button></div>`).join("")||'<div class="empty">Немає нових документів.</div>'}</section><section class="card padded"><h2>Задачі до сьогодні</h2>${due.map(t=>taskRow(t)).join("")||'<div class="empty">Немає термінових задач.</div>'}</section>`;
 $("pipeline-board").innerHTML=Object.entries(STAGES).map(([k,v])=>{const items=docs.filter(d=>stageOf(d.id)===k);return `<section class="pipeline-column" data-stage="${k}"><div class="pipeline-column-head"><h2>${v}</h2><span>${items.length}</span></div>${items.map(d=>`<article class="card pipeline-item"><strong>${esc(d.vendor_name)}</strong><small>${esc(d.doc_number||d.doc_type)}</small><strong>${fmt(d.total_amount)} ${currency(d)}</strong>${risk(d).length?`<span class="badge risk">! ${risk(d).length} зауваж.</span>`:""}${stageSelect(d.id)}<button class="button subtle" data-detail="${esc(d.id)}">Відкрити →</button></article>`).join("")||'<div class="empty">Немає документів</div>'}</section>`;}).join("");
 const selection=$("task-document").value;
 $("task-document").innerHTML=docs.map(d=>`<option value="${esc(d.id)}">${esc(docName(d.id))}</option>`).join("");
 if(docs.some(d=>d.id===selection))$("task-document").value=selection;
 if(!$("task-date").value)$("task-date").value=today();
 renderVendors();renderTasks();
 $("activity-list").innerHTML=ws.activity.map(a=>activityRow(a)).join("")||'<div class="empty">Історія ще порожня.</div>';
}
function renderDetailWorkspace(id){
 $("detail-body").insertAdjacentHTML("beforeend",`<section class="detail-workspace"><h2>Робочий процес</h2><div class="actions"><span>Етап ручної перевірки:</span>${stageSelect(id)}</div><p class="note">«Перевірено» — ручний статус, не підтвердження правильності або дозволу на оплату.</p><h2>Задачі</h2>${ws.tasks.filter(t=>t.doc_id===id).map(t=>taskRow(t,false)).join("")||'<p>Задач ще немає.</p>'}<form class="task-form" id="detail-task-form"><input name="title" required maxlength="1000" placeholder="Нова задача" aria-label="Нова задача"><input name="due" type="date" value="${today()}" required aria-label="Дедлайн"><button class="button primary" type="submit">Додати</button></form><h2>Нотатки та історія</h2><form class="note-form" id="detail-note-form"><textarea name="note" required maxlength="1000" placeholder="Додати внутрішню нотатку" aria-label="Нотатка"></textarea><button class="button subtle" type="submit">Зберегти</button></form>${ws.activity.filter(a=>a.doc_id===id).map(a=>activityRow(a,false)).join("")||'<p>Історія ще порожня.</p>'}</section>`);
 $("detail-task-form").onsubmit=e=>{e.preventDefault();const f=new FormData(e.target),text=String(f.get("title")).trim();if(text)act({action:"task_create",doc_id:id,text,due_date:f.get("due")});};
 $("detail-note-form").onsubmit=e=>{e.preventDefault();const text=String(new FormData(e.target).get("note")).trim();if(text)act({action:"note",doc_id:id,text});};
}
$("vendor-search").oninput=renderVendors;$("task-filter").onchange=renderTasks;
$("task-form").onsubmit=async e=>{e.preventDefault();const text=$("task-title").value.trim(),id=$("task-document").value;if(!text||!id)return;await act({action:"task_create",doc_id:id,text,due_date:$("task-date").value});$("task-title").value="";};
document.addEventListener("change",e=>{const el=e.target;if(el.matches("[data-stage-doc]"))act({action:"stage",doc_id:el.dataset.stageDoc,stage:el.value});if(el.matches("[data-task-toggle]"))act({action:"task_toggle",doc_id:el.dataset.taskDoc,task_id:el.dataset.taskToggle,done:el.checked});});
function runGlobalSearch(){
 const q=$("global-query").value.trim().toLowerCase();
 if(!q){$("global-results").innerHTML='<p>Введіть назву, номер, позицію або задачу.</p>';return;}
 const results=[...docs.filter(d=>docSearch(d).includes(q)).map(d=>({id:d.id,title:docName(d.id),subtitle:d.doc_type})),...ws.tasks.filter(t=>t.title.toLowerCase().includes(q)).map(t=>({id:t.doc_id,title:t.title,subtitle:"Задача · "+t.due_date}))];
 $("global-results").innerHTML=results.slice(0,40).map(r=>`<div class="search-result"><div class="search-text"><strong>${esc(r.title)}</strong><small>${esc(r.subtitle)}</small></div><button class="link-button" data-search-detail="${esc(r.id)}">Відкрити →</button></div>`).join("")||'<div class="empty">Нічого не знайдено.</div>';
}
function openSearch(){if(document.querySelector("dialog[open]"))return;$("global-query").value="";runGlobalSearch();$("search-dialog").showModal();$("global-query").focus();}
$("global-search").onclick=openSearch;$("global-query").oninput=runGlobalSearch;
document.addEventListener("keydown",e=>{if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="k"){e.preventDefault();openSearch();}});
document.addEventListener("click",e=>{const btn=e.target.closest("[data-search-detail]");if(btn){$("search-dialog").close();detail(btn.dataset.searchDetail);}});
let analyticsData={count:0,currencies:{}}, referenceRows=[],demoReferenceRows=null;
function priceKey(r){return [r.name,r.vendor,r.currency,r.unit].map(v=>String(v||"").toLowerCase().trim()).join("|");}
function mergePrices(rows){const entries=new Map(referenceRows.map(r=>[priceKey(r),r]));for(const r of rows)entries.set(priceKey(r),r);referenceRows=[...entries.values()];demoReferenceRows=referenceRows;}
function renderPrices(){
 const q=$("price-search").value.toLowerCase();
 const rows=referenceRows.filter(r=>[r.name,r.vendor,r.currency].join(" ").toLowerCase().includes(q));
 $("price-table").innerHTML=rows.length?`<div class="table-wrap"><table><thead><tr><th>Товар</th><th>Постачальник</th><th>Од.</th><th>Затверджена ціна</th><th></th></tr></thead><tbody>${rows.map(r=>`<tr><td>${esc(r.name)}</td><td>${esc(r.vendor)}</td><td>${esc(r.unit||"—")}</td><td><strong>${fmt(r.price)}</strong> ${esc(r.currency)}</td><td><button class="link-button" data-price-edit="${esc(referenceRows.indexOf(r))}">Редагувати</button></td></tr>`).join("")}</tbody></table></div>`:'<div class="empty">Немає позицій. Додайте або імпортуйте прайс.</div>';
 $("price-mode-note").textContent=mode==="demo"?"DEMO: редагування лише у вкладці; не змінює базу.":"LIVE: зміни зберігаються в SQLite та застосовуються до нових документів.";
 $("price-demo-panel").classList.toggle("hidden",mode!=="demo");
}
async function loadPrices(){
 const activeMode=mode;
 const rows=mode==="demo"&&demoReferenceRows?demoReferenceRows:await json("/api/reference-prices?mode="+mode);
 if(mode!==activeMode)return;
 referenceRows=rows;if(mode==="demo")demoReferenceRows=rows;renderPrices();
}
$("price-search").oninput=renderPrices;
$("price-form").onsubmit=e=>{e.preventDefault();const button=e.target.querySelector("button");busy(button,async()=>{
 const row=Object.fromEntries(new FormData(e.target));row.currency=row.currency.toUpperCase();
 if(mode==="demo"){mergePrices([row]);renderPrices();}else{await post("/api/reference-prices",{mode,rows:[row]});await loadPrices();}
 notify("Позицію прайсу збережено.");
});};
$("price-import-form").onsubmit=e=>{e.preventDefault();busy(e.target.querySelector("button"),async()=>{
 const file=$("price-file").files[0];if(!file||file.size>5*1024*1024)throw Error("Оберіть CSV / XLSX до 5 МБ.");
 const file_base64=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result.split(",")[1]);r.onerror=reject;r.readAsDataURL(file);});
 const activeMode=mode;const result=await post("/api/reference-prices/import",{mode,filename:file.name,file_base64});
 if(mode!==activeMode)return;
 if(mode==="demo"){mergePrices(result.preview);renderPrices();}else await loadPrices();
 notify("Імпортовано "+(result.preview?.length??result.imported)+" позицій.");
});};
$("price-template").onclick=()=>{const data="name;price;currency;vendor;unit\nПапір А4;170;UAH;ТОВ Приклад;пач\n";const url=URL.createObjectURL(new Blob(["\uFEFF"+data],{type:"text/csv;charset=utf-8"}));const a=document.createElement("a");a.href=url;a.download="reference-prices.csv";a.click();setTimeout(()=>URL.revokeObjectURL(url),3000);};
document.addEventListener("click",e=>{const btn=e.target.closest("[data-price-edit]");if(btn){const r=referenceRows[Number(btn.dataset.priceEdit)];if(!r)return;for(const k of ["name","vendor","unit","price","currency"])$("price-form").elements[k].value=r[k]||"";$("price-form").elements.price.focus();}});
$("price-demo-sample").onclick=()=>{const row=referenceRows.find(r=>r.name==="Тонер картридж"&&r.vendor.includes("Нова Комплектація"));if(row){mergePrices([{...row,price:"1100"}]);renderPrices();notify("Демо-ціна змінена на 1100 грн.");}};
function priceAuditHTML(a){
 if(!a?.rows?.length)return '<p class="note">Звірка застосовується до рахунків та накладних.</p>';
 return `<div class="detail-total"><span>Потенційна переплата за прайсом</span><strong>${fmt(a.overpayment)} ${esc(a.currency)}</strong></div><p class="note">Зіставлено ${a.matched}; без надійного збігу ${a.unmatched}. Нечіткі збіги потребують підтвердження.</p><div class="table-wrap"><table><thead><tr><th>Позиція</th><th>Збіг</th><th>Еталонна ціна</th><th>Переплата</th></tr></thead><tbody>${a.rows.map(r=>`<tr><td>${esc(r.name)}</td><td>${esc(({exact:"Точний",fuzzy:"Нечіткий",unmatched:"Не знайдено",ambiguous:"Неоднозначний",incomplete:"Неповні дані"})[r.status]||r.status)}</td><td>${fmt(r.reference_price)}</td><td>${fmt(r.overpayment)} ${esc(a.currency)}</td></tr>`).join("")}</tbody></table></div>`;
}
function renderPriceAudit(d){$("detail-body").insertAdjacentHTML("beforeend",'<section class="detail-workspace"><h2>Звірка за еталонним прайсом</h2>'+priceAuditHTML(d.price_audit)+'</section>');}
$("price-preview").onclick=()=>busy($("price-preview"),async()=>{const rows=referenceRows.map(({name,price,currency,vendor,unit})=>({name,price,currency,vendor,unit}));const r=await post("/api/reference-prices/preview",{rows,demo_id:"df-003"});$("price-preview-result").innerHTML=priceAuditHTML(r)+r.warnings.map(w=>`<div class="audit-alert">${esc(w)}</div>`).join("");});
async function loadIntegrations(){
 const activeMode=mode,s=await json("/api/integrations/status?mode="+mode);if(mode!==activeMode)return;
 $("webhook-mode").textContent=mode==="demo"?"SIMULATION":"LIVE";
 $("webhook-config").textContent=mode==="demo"?"DEMO: жодних зовнішніх запитів.":"Виберіть налаштованого отримувача; інші канали не отримають дані.";
 $("telegram-status").textContent=s.telegram_configured?"TELEGRAM · НАЛАШТОВАНО":"TELEGRAM · НЕ НАЛАШТОВАНО";
 $("telegram-config").textContent=s.telegram_webhook_configured?"Режим Telegram Webhook: сервер приймає оновлення від Telegram.":"Локальний worker: python -m backend.telegram_bot. Для хмари налаштуйте Telegram Webhook.";
 $("sheets-status").textContent=s.destinations?.sheets?"GOOGLE SHEETS · НАЛАШТОВАНО":"GOOGLE SHEETS · НЕ НАЛАШТОВАНО";
 $("crm-status").textContent=s.destinations?.crm?"CRM · НАЛАШТОВАНО":"CRM · НЕ НАЛАШТОВАНО";
 $("crm-api-status").textContent=s.crm_api_configured?"API читання налаштовано.":"API читання: потрібен CRM_READ_TOKEN.";
 for(const o of $("webhook-destination").options)o.disabled=mode==="live"&&!s.destinations?.[o.value];
 if($("webhook-destination").selectedOptions[0]?.disabled){const first=[...$("webhook-destination").options].find(o=>!o.disabled);if(first)$("webhook-destination").value=first.value;}
 $("webhook-run").disabled=mode==="live"&&!Object.values(s.destinations||{}).some(Boolean);
}
// Telegram inserts into the same SQLite; refresh only the idle dashboard.
setInterval(()=>{if(mode==="live"&&!document.hidden&&!document.querySelector("dialog[open]")&&!workspaceBusy&&!decisionBusy)load().catch(()=>{});},15000);
(async()=>{try{demos=await json("/api/demo");$("sample-select").innerHTML=demos.map(d=>`<option value="${esc(d.id)}">${esc(d.title)} · ${esc(d.type)}</option>`).join("");$("quick-samples").innerHTML=demos.map((d,i)=>`<button class="sample-chip" data-sample="${esc(d.id)}">${i===2?"! Рахунок з помилкою":"КП "+(i+1)}</button>`).join("");updateMode();await load();}catch(e){notify(e.message)}})();

function resetContract(){
 $("contract-demo-input").classList.toggle("hidden",mode!=="demo");
 $("contract-live-input").classList.toggle("hidden",mode!=="live");
 $("contract-result").replaceChildren();$("contract-file").value="";$("contract-text").value="";
 $("contract-sample").classList.add("hidden");
}
$("contract-load-demo").onclick=()=>busy($("contract-load-demo"),async()=>{
 const r=await json("/api/contract-demo");if(mode!=="demo")return;
 $("contract-sample").textContent=r.text;$("contract-sample").classList.remove("hidden");
});
$("contract-run").onclick=()=>busy($("contract-run"),async()=>{
 const activeMode=mode,body={mode};
 if(mode==="live"){
  const file=$("contract-file").files[0],text=$("contract-text").value.trim();
  if(Boolean(file)===Boolean(text))throw Error("Надайте один PDF або текст.");
  if(file){if(file.size>5*1024*1024)throw Error("Максимум 5 МБ.");body.filename=file.name;body.file_base64=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(",")[1]);reader.onerror=reject;reader.readAsDataURL(file);});}
  else body.text=text;
 }
 $("contract-result").replaceChildren();
 const report=await post("/api/audit-contract",body);if(mode!==activeMode)return;
 const counts=["High","Medium","Low"].map(x=>`<span class="badge ${x==="High"?"risk":x==="Medium"?"stage-badge review":"ok"}">${x}: ${report.risks.filter(r=>r.severity===x).length}</span>`).join(" ");
 $("contract-result").innerHTML=`<section class="card padded"><h2>Результат аудиту</h2><div class="actions">${counts}</div><p>${esc(report.summary)}</p><p class="note">${esc(report.disclaimer)}</p></section>`+report.risks.map(r=>`<article class="card padded contract-risk"><div class="actions"><span class="badge ${r.severity==="High"?"risk":r.severity==="Medium"?"stage-badge review":"ok"}">${esc(r.severity)}</span><h2>${esc(r.title)}</h2></div><h3>${r.missing_clause?"Умова не знайдена":"Цитата з договору"}</h3>${r.quote?`<blockquote>${esc(r.quote)}</blockquote>`:"<p>Цитати немає — можлива відсутність умови.</p>"}<h3>Потенційний ризик</h3><p>${esc(r.explanation)}</p><h3>Проєкт альтернативного формулювання</h3><p>${esc(r.replacement)}</p></article>`).join("");
});
let decisionBusy=false;
function renderDecision(d){
 const final=finalStage(d.id),eligible=["Рахунок","Накладна"].includes(d.doc_type);
 if(!eligible&&!final)return;
 $("detail-body").insertAdjacentHTML("beforeend",`<section class="detail-workspace"><h2>Погодження на оплату</h2><p class="note">Внутрішнє рішення, без платежу. Рахунок із зауваженнями не можна погодити.</p>${final?stageBadge(d.id):`<div class="actions"><button id="decision-approve" class="button primary" ${risk(d).length?"disabled":""}>✅ Погодити на оплату</button><button id="decision-reject" class="button subtle">❌ Відхилити (Претензія)</button></div>`}${stageOf(d.id)==="rejected"?'<div class="actions"><button id="complaint-copy" class="button subtle">Копіювати чернетку претензії</button></div><pre id="complaint-preview">Завантаження…</pre>':""}</section>`);
 if(!final){$("decision-approve").onclick=()=>decide(d,"approve");$("decision-reject").onclick=()=>decide(d,"reject");}
 if(stageOf(d.id)==="rejected"){
  const activeMode=mode,preview=$("complaint-preview"),copy=$("complaint-copy");copy.disabled=true;
  json("/api/complaint/"+encodeURIComponent(d.id)+"?mode="+mode).then(r=>{if(mode!==activeMode||!preview.isConnected)return;preview.textContent=r.text;copy.disabled=false;copy.onclick=async()=>{try{await navigator.clipboard.writeText(r.text);notify("Чернетку скопійовано. Не надіслано.");}catch{notify("Не вдалося скопіювати автоматично. Виділіть текст вручну.");}};}).catch(e=>{preview.textContent=e.message;});
 }
}
async function decide(d,decision){
 if(decisionBusy||finalStage(d.id))return;
 if(!window.confirm(decision==="approve"?"Зафіксувати внутрішнє погодження на оплату? Платіж не здійснюється.":"Відхилити документ і створити чернетку претензії? Рішення остаточне для цього запису."))return;
 decisionBusy=true;
 const activeMode=mode;
 try{
  const result=await post("/api/decision",{mode,doc_id:d.id,decision});
  if(mode!==activeMode)return;
  if(mode==="demo"){
   ws.stages[d.id]=result.stage;ws.activity.unshift({id:uid(),doc_id:d.id,kind:"decision",text:STAGES[result.stage]+" · DEMO",created_at:new Date().toISOString()});render();
  }else await load();
  if($("detail-dialog").open&&current===d.id)detail(d.id);
  notify("Рішення зафіксовано. "+(decision==="reject"?"Чернетка не надіслана.":"Платіж не здійснено."));
 }catch(e){notify(e.message);}finally{decisionBusy=false;}
}
