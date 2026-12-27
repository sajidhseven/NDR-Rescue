const $=id=>document.getElementById(id);
const label=s=>String(s||"").toLowerCase().replaceAll("_"," ").replaceAll("-"," ").replace(/^./,c=>c.toUpperCase());
const el=(tag,cls,value)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(value!==undefined)e.textContent=value;return e};
const fmt=t=>new Date(t*1000).toLocaleString("en-IN",{timeZone:"Asia/Kolkata",day:"2-digit",month:"short",hour:"2-digit",minute:"2-digit"});
const langs={en:"English",hi:"Hindi",hinglish:"Hinglish",ta:"Tamil"};
let selected=null, generation=0, detailGeneration=0;
async function api(path,options={}){const r=await fetch(path,{...options,headers:{"Content-Type":"application/json",...options.headers}});if(!r.ok){let e=await r.json().catch(()=>({}));throw Error(e.detail||"Request failed")}return r.json()}
function toast(s){$("toast").textContent=s;$("toast").hidden=false;setTimeout(()=>$("toast").hidden=true,3500)}
function badge(state){return el("span","badge "+(["RESOLVED","succeeded"].includes(state)?"good":["HUMAN_TAKEOVER","ACTION_RECONCILIATION","needs_review","uncertain","pending","uncertain_suppressed"].includes(state)?"warn":["OPTED_OUT","RTO_CONFIRMED","failed"].includes(state)?"bad":""),label(state))}
async function refresh(){
 const version=++generation;
 try{
 const q=new URLSearchParams();for(const id of ["awb","status","reason","language","brand"]){if($(id).value)q.set(id,$(id).value)}
 const [rows,m,h]=await Promise.all([api("/api/ops/conversations?"+q),api("/api/ops/metrics"),api("/health")]);if(version!==generation)return;
 const demo=h.mode==="demo";
 $("system").textContent=demo?"Offline demo · simulated TMS":h.tms_configured?"TMS configured":"TMS key not configured";
 $("mode-badge").textContent=demo?"OFFLINE DEMO":"SANDBOX PILOT";
 $("mode-badge").classList.toggle("demo",demo);
 $("sync").disabled=!h.tms_configured;
 $("sync").textContent=demo?"↻ Sync demo shipments":"↻ Sync TMS";
 $("mode-notice").hidden=!(demo||!h.tms_configured);
 $("mode-notice").textContent=demo
 ? "Synthetic data only. Select an open shipment (try DEMO-001), open customer chat, request a valid delivery date and slot, then confirm. All writes are simulated; no real TMS or customer contact."
 : (!h.tms_configured?"No sandbox key configured. Set TMS_API_KEY in .env and restart the application. To try the workflow offline, stop the server and run python -m scripts.demo.":"");
 $("footer").textContent=demo?"Demo metrics are calculated from synthetic conversations and simulated writes—not actual delivery outcomes.":"Rescued means a verified actionable TMS update, not proof of successful delivery. Simulated chat channel.";

 $("metrics").replaceChildren();
 const cards=[["Contacted",m.contacted,m.ingested+" NDRs ingested"],["Resolved",m.resolved,demo?"Simulated TMS outcomes":"Verified TMS outcomes"],["Actionable rescue",m.rescued_pct+"%",m.rescued+" / "+m.contacted+" contacted"],["Median resolution",m.median_minutes===null?"—":m.median_minutes+"m",demo?"Simulated decisions":"Verified decisions"],["Needs human",m.escalated,m.opt_outs+" opted out"],["Write exceptions",m.pending_writes+m.failed_writes,m.failed_writes+" failed · "+m.pending_writes+" pending"]];
 for(const [name,value,note] of cards){const c=el("div","metric");c.append(el("p","",name),el("div","value",value),el("p","note",note));$("metrics").append(c)}
 if(!selected&&rows.length)selected=(rows.find(r=>r.state==="AWAITING_CUSTOMER")||rows[0]).id;
 $("count").textContent=rows.length+" shipment conversations";$("rows").replaceChildren();$("empty").hidden=rows.length>0;
 for(const row of rows){const tr=el("tr",selected===row.id?"selected":"");tr.tabIndex=0;tr.onclick=()=>choose(row.id);tr.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();choose(row.id)}};const first=el("td");first.append(el("span","awb",row.awb),el("span","brandline",row.brand));const state=el("td");state.append(badge(row.state));tr.append(first,el("td","",label(row.reason)),el("td","",langs[row.lang]||row.lang),state,el("td","",fmt(row.updated)));$("rows").append(tr)}
 if(selected)await loadDetail(selected);
 }catch(e){toast(e.message);$("count").textContent="Unable to load queue"}
}
function choose(id){selected=id;refresh()}
async function loadDetail(id){
 const version=++detailGeneration;
 try{const d=await api("/api/ops/conversations/"+id);if(version!==detailGeneration||selected!==id)return;
 const c=d.conversation, root=$("detail");const focused=document.activeElement?.id==="manual-text";if(focused)return;
 root.replaceChildren();
 const top=el("div","detail-top");top.append(badge(c.state),el("h2","",c.awb),el("p","muted",c.brand+" · "+label(c.reason)+" · "+(langs[c.lang]||c.lang)));
 const actions=el("div","detail-buttons"),open=el("a","control secondary","Open customer chat");open.href="/chat/"+id;open.target="_blank";open.rel="noopener";actions.append(open);
 const take=el("button","","Take over");take.disabled=["HUMAN_TAKEOVER","OPTED_OUT","RESOLVED","RTO_CONFIRMED","CLOSED"].includes(c.state);take.onclick=async()=>{try{await api("/api/ops/conversations/"+id+"/takeover",{method:"POST"});toast("Human takeover enabled");refresh()}catch(e){toast(e.message)}};actions.append(take);top.append(actions);root.append(top);
 root.append(el("div","section-title","Conversation"));const chat=el("div","conversation");
 for(const m of d.messages){const b=el("div","bubble "+m.role,m.text);b.append(el("small","",label(m.role)+" · "+fmt(m.ts)));chat.append(b)}root.append(chat);chat.scrollTop=chat.scrollHeight;
 if(c.state==="HUMAN_TAKEOVER"){const f=el("form","manual"),i=el("input");i.id="manual-text";i.placeholder="Send a manual reply";i.required=true;const b=el("button","","Send");f.append(i,b);f.onsubmit=async e=>{e.preventDefault();try{await api("/api/ops/conversations/"+id+"/messages",{method:"POST",body:JSON.stringify({text:i.value})});i.value="";i.blur();loadDetail(id)}catch(e){toast(e.message)}};root.append(f)}
 root.append(el("div","section-title","TMS action status"));const ag=el("div","action-grid");if(!d.actions.length)ag.append(el("p","muted","No TMS action requested yet."));for(const a of d.actions){const b=el("div","action");b.append(badge(a.status),el("p","",label(a.kind)+" · "+a.attempts+" attempts"),el("small","muted",a.last_error||fmt(a.updated)));ag.append(b)}root.append(ag);
 root.append(el("div","section-title","Audit timeline"));const tl=el("div","timeline");for(const t of d.timeline.slice().reverse()){const n=el("div","event",label(t.kind));n.append(el("small","",t.detail+" · "+fmt(t.ts)));tl.append(n)}root.append(tl)
 }catch(e){toast(e.message)}
}
let debounce;for(const id of ["awb","status","reason","language","brand"]){$(id).addEventListener("input",()=>{clearTimeout(debounce);debounce=setTimeout(refresh,250)})}
$("refresh").onclick=refresh;$("sync").onclick=async()=>{try{const r=await api("/api/ops/sync",{method:"POST"});toast(r.status);setTimeout(refresh,1000)}catch(e){toast(e.message)}};
refresh();setInterval(refresh,6000);
