"use strict";

const $ = (q, el=document) => el.querySelector(q);
const $$ = (q, el=document) => [...el.querySelectorAll(q)];
const fmt = (n, d=2) => n === null || n === undefined || n === "" || !Number.isFinite(Number(n)) ? "—" : Number(n).toFixed(d);
const dur = value => {
  let t = Math.max(0, Math.floor(value || 0));
  const h = Math.floor(t/3600), m = Math.floor(t/60)%60, s=t%60;
  return [h,m,s].map(v=>String(v).padStart(2,"0")).join(":");
};
const ts = value => value ? String(value).slice(11,19) : "—";
const human = s => String(s||"idle").replaceAll("_"," ").toLowerCase().replace(/^./, s=>s.toUpperCase());
const isAdmin = () => me?.role === "admin";
const el = (tag, text, className) => { const e=document.createElement(tag); if(text!==undefined) e.textContent=text; if(className)e.className=className; return e; };
const text = (q, value, root=document) => { $(q,root).textContent=value; };
let me, snapshot, socket, socketRetry, toastTimer, settingsOriginal, settingsTarget, serialSignature="", historySignature="";
const views = [];

async function api(path, method="GET", body) {
  const headers = {};
  if (method !== "GET") {
    headers["X-CSRF-Token"]=me?.csrf||"";
    if (body!==undefined) headers["Content-Type"]="application/json";
  }
  const res = await fetch(path, {method, headers, body:body===undefined?undefined:JSON.stringify(body), cache:"no-store"});
  if(res.status===401){location.replace("/login");throw new Error("Please sign in");}
  let data;
  try{data=await res.json();}catch{throw new Error("Server response unavailable");}
  if(!res.ok){throw new Error(typeof data.detail==="string"?data.detail:"Request failed");}
  return data;
}
function notify(message, error=false) {
  const box=$("#toast"); box.textContent=message;box.classList.remove("hidden","error"); if(error)box.classList.add("error");
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>box.classList.add("hidden"),5500);
}
async function action(path, button, method="POST", body) {
  if(button)button.disabled=true;
  try{
    const r=await api(path,method,body);
    const msg=r.message || (r.outcomes && r.outcomes.map(v=>"Battery "+v.battery+": "+(v.message||v.error)).join("\n")) || "Command accepted";
    notify(msg,!!r.outcomes?.every(v=>v.error));
    return r;
  }catch(err){notify(err.message,true);return null;}
  finally{if(button)button.disabled=false;}
}

const chartDefs = [
  {field:"voltage_V",selector:".chart-v",color:"#0d7e83",unit:"V"},
  {field:"current_A",selector:".chart-i",color:"#bd6b1b",unit:"A"},
  {field:"net_energy_Wh",selector:".chart-e",color:"#5967ad",unit:"Wh"},
  {field:"net_capacity_mAh",selector:".chart-q",color:"#15835d",unit:"mAh"}
];
function timelinePlugin(view) {
  return {id:"sessionTimeline",beforeDatasetsDraw(chart) {
    if(!chart.chartArea)return;
    const {ctx,chartArea: a,scales:{x}}=chart;ctx.save();
    ctx.beginPath();ctx.rect(a.left,a.top,a.right-a.left,a.bottom-a.top);ctx.clip();
    for(const r of view.relaxations||[]){
      let left=x.getPixelForValue(r.from),right=x.getPixelForValue(r.open?view.duration:r.to);
      ctx.fillStyle=r.phase==="charge_relax"?"rgba(89,103,173,.095)":"rgba(49,140,175,.095)";
      ctx.fillRect(left,a.top,right-left,a.bottom-a.top);
    }
    for(const m of view.markers||[]){
      let px=x.getPixelForValue(m.x);
      if(px<a.left||px>a.right)continue;
      ctx.strokeStyle=m.event==="cycle_complete"?"rgba(12,108,111,.65)":"rgba(111,132,155,.38)";
      ctx.setLineDash(m.event==="cycle_complete"?[]:[3,3]);ctx.lineWidth=m.event==="cycle_complete"?1.3:1;
      ctx.beginPath();ctx.moveTo(px,a.top);ctx.lineTo(px,a.bottom);ctx.stroke();
    }
    ctx.restore();
  },afterDraw(chart){
    if(chart.data.datasets[0].data.length)return;
    const {ctx,chartArea:a}=chart;if(!a)return;
    ctx.save();ctx.fillStyle="#8292a4";ctx.font="12px system-ui,sans-serif";ctx.textAlign="center";
    ctx.fillText(view.selected?"Waiting for measurements":"No session selected",(a.left+a.right)/2,(a.top+a.bottom)/2);ctx.restore();
  }};
}
function createChart(view, def) {
  const canvas=$(def.selector,view.root);
  const chart=new Chart(canvas,{type:"line",plugins:[timelinePlugin(view)],
    data:{datasets:[{data:[],borderColor:def.color,borderWidth:1.5,pointRadius:0,pointHoverRadius:4,backgroundColor:def.color,spanGaps:false,tension:0}]},
    options:{animation:false,parsing:false,normalized:true,responsive:true,maintainAspectRatio:false,
      interaction:{intersect:false,mode:"nearest",axis:"x"},
      scales:{x:{type:"linear",min:0,max:1,grid:{color:"#eef2f6"},ticks:{color:"#76899b",maxTicksLimit:7,callback:v=>dur(v)}},
      y:{grid:{color:"#eef2f6"},ticks:{color:"#76899b",maxTicksLimit:4}}},
      plugins:{legend:{display:false},tooltip:{callbacks:{title:items=>items.length?"Elapsed "+dur(items[0].parsed.x):"",label:item=>fmt(item.parsed.y,def.field==="net_energy_Wh"?6:3)+" "+def.unit}}},
      layout:{padding:{right:5}}}});
  installPanZoom(view,chart,canvas);
  return chart;
}
function applyDomain(view, start, end) {
  const lo=Math.max(0,start),hi=Math.max(lo+.001,end);
  view.domain=[lo,hi];
  for(const chart of view.charts){
    chart.options.scales.x.min=lo;chart.options.scales.x.max=hi;
    chart.update("none");
  }
}
function clampDomain(view, lo, hi) {
  let span=Math.max(1,hi-lo),duration=Math.max(1,view.duration);
  span=Math.min(span,duration);lo=Math.max(0,Math.min(lo,duration-span));
  return [lo,lo+span];
}
function installPanZoom(view, chart, canvas) {
  let drag=null, wheelTimer=null;
  canvas.addEventListener("wheel",e=>{
    if(!view.selected||view.duration<1)return;e.preventDefault();
    let [lo,hi]=view.domain,span=hi-lo,x=chart.scales.x;
    const pivot=x.getValueForPixel(e.offsetX);
    const factor=Math.exp(Math.max(-2,Math.min(2,e.deltaY*.002)));
    const range=clampDomain(view,pivot-(pivot-lo)*factor,pivot+(hi-pivot)*factor);
    view.custom=range;applyDomain(view,...range);
    clearTimeout(wheelTimer);wheelTimer=setTimeout(()=>loadPlot(view,true),180);
  },{passive:false});
  canvas.addEventListener("pointerdown",e=>{
    if(e.button!==0||!view.selected||view.duration<1)return;
    drag={x:e.clientX,range:[...view.domain],id:e.pointerId,moved:false};
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener("pointermove",e=>{
    if(!drag)return;
    const dx=e.clientX-drag.x;if(Math.abs(dx)>3)drag.moved=true;if(!drag.moved)return;
    const span=drag.range[1]-drag.range[0],width=Math.max(1,chart.chartArea.right-chart.chartArea.left);
    view.custom=clampDomain(view,drag.range[0]-dx/width*span,drag.range[1]-dx/width*span);
    applyDomain(view,...view.custom);
  });
  const end=()=>{if(drag?.moved)loadPlot(view,true);drag=null;};
  canvas.addEventListener("pointerup",end);canvas.addEventListener("pointercancel",end);
}
function clearPlot(view) {
  view.markers=[];view.relaxations=[];view.duration=0;view.pointSeq=0;view.eventSeq=0;
  for(const chart of view.charts)chart.data.datasets[0].data=[];
  applyDomain(view,0,1);text(".chart-caption","No session selected",view.root);
}
function selectedInfo(view) {return view.data?.sessions?.find(s=>s.id===view.selected);}
async function loadPlot(view, force=false) {
  const sid=view.selected;
  if(!sid){clearPlot(view);return;}
  if(view.loading&&!force)return;
  const generation=++view.plotGeneration;view.loading=true;
  const q=new URLSearchParams();
  if(view.custom){q.set("start",view.custom[0]);q.set("end",view.custom[1]);}
  else q.set("window",$(".window-select",view.root).value);
  try{
    const p=await api("/api/sessions/"+encodeURIComponent(sid)+"/plot?"+q);
    if(generation!==view.plotGeneration||sid!==view.selected)return;
    view.duration=p.duration;view.pointSeq=p.point_seq;view.eventSeq=p.event_seq;view.markers=p.markers;view.relaxations=p.relaxations;
    for(let i=0;i<chartDefs.length;i++)view.charts[i].data.datasets[0].data=p.series[chartDefs[i].field]||[];
    applyDomain(view,p.start,Math.max(p.start+1,p.end));
    text(".chart-caption","Elapsed "+dur(p.start)+" – "+dur(p.end),view.root);
  }catch(err){if(generation===view.plotGeneration)notify(err.message,true);}
  finally{if(generation===view.plotGeneration)view.loading=false;}
}
function appendLive(view,s) {
  if(view.selected!==s.id||view.custom||view.loading||s.closed)return;
  if(s.event_seq>view.eventSeq){loadPlot(view);return;}
  const points=s.recent_points.filter(p=>p.seq>view.pointSeq);
  if(!points.length)return;
  if(points[0].seq>view.pointSeq+1){loadPlot(view);return;}
  view.duration=s.elapsed_s;
  const win=Number($(".window-select",view.root).value),lo=win?Math.max(0,view.duration-win):0;
  for(let i=0;i<view.charts.length;i++){
    const series=view.charts[i].data.datasets[0].data, field=chartDefs[i].field;
    for(const p of points){
      if(p[field]!==null&&p[field]!==undefined)series.push({x:p.elapsed_s,y:p[field]});
    }
    if(lo>0){while(series.length&&series[0].x<lo)series.shift();}
    if(series.length>2100){loadPlot(view);return;}
  }
  view.pointSeq=points.at(-1).seq;applyDomain(view,lo,Math.max(lo+1,view.duration));
  text(".chart-caption","Elapsed "+dur(lo)+" – "+dur(view.duration),view.root);
}
function queryDownloads(view) {
  const paths=[[".download-cap","/download/capacity.csv"],[".download-serial","/download/serial.csv"],[".download-zip","/zip"]];
  for(const [q,suffix] of paths){
    const a=$(q,view.root);
    if(view.selected){a.href="/api/sessions/"+encodeURIComponent(view.selected)+suffix;a.removeAttribute("aria-disabled");}
    else{a.removeAttribute("href");a.setAttribute("aria-disabled","true");}
  }
  $(".show-results",view.root).disabled=!view.selected;
}
async function loadCycles(view,before=null){
  if(!view.selected)return;
  const sid=view.selected, req=++view.cycleGeneration;
  try{
    const d=await api("/api/sessions/"+encodeURIComponent(sid)+"/cycles"+(before===null?"":"?before="+before));
    if(req!==view.cycleGeneration||sid!==view.selected)return;
    const b=$(".cycles-body",view.root);b.replaceChildren();
    for(const r of d.cycles){
      const row=el("tr");[r.cycle,fmt(r.capacity_charge_mAh,3),fmt(r.capacity_discharge_mAh,3),fmt(r.energy_charge_Wh,6),fmt(r.energy_discharge_Wh,6),fmt(r.efficiency_pct,3),fmt(r.energy_efficiency_pct,3)].forEach(v=>row.append(el("td",v)));
      b.append(row);
    }
    if(!d.cycles.length){const td=el("td","No completed measurement cycles","empty-row");td.colSpan=7;const tr=el("tr");tr.append(td);b.append(tr);}
    text(".initial-result",d.initial?"Preparatory charge: "+fmt(d.initial.capacity_charge_mAh,3)+" mAh · "+fmt(d.initial.energy_charge_Wh,6)+" Wh (excluded from means)":"Preparatory charge not completed",view.root);
    view.before=d.cycles.length?Number(d.cycles.at(-1).cycle):null;
    view.onOlder=before!==null;
    $(".older-results",view.root).disabled=!view.before||view.before<=1;
  }catch(e){notify(e.message,true);}
}
function chooseSession(view,id,reset=true){
  view.selected=id||"";view.custom=null;view.plotGeneration++;view.loading=false;view.cycleGeneration++;view.before=null;view.onOlder=false;
  $(".session-select",view.root).value=view.selected;
  if(reset)$(".window-select",view.root).value=selectedInfo(view)?.closed?"0":"900";
  clearPlot(view);queryDownloads(view);loadPlot(view,true);
  if(!$(".cycle-results",view.root).classList.contains("hidden"))loadCycles(view);
}
function createView(n) {
  const root=$("#channel-template").content.firstElementChild.cloneNode(true);text(".channel-title","Battery "+n,root);
  $("#channels").append(root);
  const view={n,root,selected:"",custom:null,domain:[0,1],duration:0,markers:[],relaxations:[],pointSeq:0,eventSeq:0,
    plotGeneration:0,cycleGeneration:0,loading:false,lastSession:null,lastClosed:false,signature:null,resultSignature:"",data:null,before:null};
  view.charts=chartDefs.map(d=>createChart(view,d));
  $(".session-select",root).addEventListener("change",e=>chooseSession(view,e.target.value));
  $(".window-select",root).addEventListener("change",()=>{view.custom=null;loadPlot(view,true);});
  const input=$(".live-current",root);
  input.addEventListener("input",()=>{input.dataset.dirty="1";});
  root.addEventListener("click",async e=>{
    const button=e.target.closest("button[data-action]");if(!button)return;
    const a=button.dataset.action;
    if(a==="reset"){view.custom=null;loadPlot(view,true);return;}
    if(a==="results"){
      const section=$(".cycle-results",root);section.classList.toggle("hidden");
      button.textContent=section.classList.contains("hidden")?"Cycle results":"Hide results";
      if(!section.classList.contains("hidden"))loadCycles(view);return;
    }
    if(a==="older"){if(view.before)loadCycles(view,view.before);return;}
    if(a==="latest"){loadCycles(view);return;}
    if(!isAdmin())return;
    if(a==="settings"){openBattery(view);return;}
    if(a==="current"){
      if(!input.checkValidity()||input.value===""||!Number.isInteger(Number(input.value))){notify("Current must be an integer from 0 to 3000 mA",true);return;}
      const r=await action("/api/config/battery/"+n,button,"PUT",{normal_current_mA:Number(input.value)});
      if(r)delete input.dataset.dirty;return;
    }
    if(a==="info"){const r=await action("/api/info/"+n,button);if(r)$(".firmware",root).open=true;return;}
    const path=a==="retry"?"/api/retry-stop/":"/api/"+a+"/";
    await action(path+n,button);
  });
  if(!isAdmin())$$(".admin-only",root).forEach(v=>v.classList.add("hidden"));
  queryDownloads(view);return view;
}
function formatPhaseResult(p){if(!p)return "—";const charge=p.capacity_charge_mAh!==undefined;return (charge?"Charge ":"Discharge ")+fmt(charge?p.capacity_charge_mAh:p.capacity_discharge_mAh,3)+" mAh · "+fmt(charge?p.energy_charge_Wh:p.energy_discharge_Wh,6)+" Wh";}
const pair = (a,b,d=3) => (a===undefined&&b===undefined?"—":fmt(a,d)+" / "+fmt(b,d)+" %");
function renderChannel(view,c){
  const root=view.root,s=c.session;
  view.data=c;
  text(".chemistry",(c.info.bat_type||"Not reported")+" · configured "+c.defaults.chemistry,root);
  const sp=$(".state-pill",root),ss=$(".session-pill",root);
  sp.className="state-pill";ss.className="session-pill";
  sp.textContent=c.stopping?"Stopping":c.unconfirmed?"STOP_UNCONFIRMED":c.stale?"STALE DATA":c.state;
  if(c.unconfirmed)sp.classList.add("error");else if(c.stale)sp.classList.add("stale");else if(["CHARGE","PRE_DIS"].includes(c.state))sp.classList.add("active");else if(c.state.includes("RELAX"))sp.classList.add("relax");
  ss.textContent=s?human(s.status):"Idle";if(s&&!s.closed)ss.classList.add("active");if(s?.status==="error")ss.classList.add("error");
  const err=$(".channel-error",root);err.textContent=c.error||((s?.status==="error")?"Session ended: "+human(s.reason):"");err.classList.toggle("hidden",!err.textContent);
  text(".voltage",fmt(c.voltage,3),root);text(".current",fmt(c.current,3),root);text(".pwm",c.pwm??"—",root);
  text(".pwm-max",c.info.pwm_max?" / "+c.info.pwm_max:"",root);
  text(".freshness",c.last_timestamp?(c.stale?"STALE DATA · ":"")+"Last sample "+ts(c.last_timestamp)+" ("+fmt(c.age,1)+" s ago)":"No measurement yet",root);
  $(".freshness",root).title=c.last_timestamp||"";
  text(".phase",s&&!s.closed?human(s.phase):"Idle",root);text(".cycle",s?(s.cycle===0?"0 · Preparation":s.cycle+" / "+(s.params.num_cycles||"∞")):"—",root);
  text(".elapsed",dur(s?.elapsed_s),root);text(".relax",s?.relax_remaining_s>0?dur(Math.ceil(s.relax_remaining_s)):"—",root);
  text(".setpoint",(s&&!s.closed?s.setpoint:c.defaults.normal_current_mA)+" mA",root);
  const live=$(".live-current",root);
  if(document.activeElement!==live&&!live.dataset.dirty)live.value=s&&!s.closed?s.setpoint:c.defaults.normal_current_mA;
  $(".start",root).disabled=!c.ready;$(".stop",root).disabled=!s||s.closed||c.stopping;
  $(".apply-current",root).disabled=c.stopping||snapshot.shutdown||(s&&!s.closed&&snapshot.fault!==null);
  $(".retry",root).classList.toggle("hidden",!c.unconfirmed);$(".retry",root).disabled=c.stopping;
  text(".last-phase",formatPhaseResult(s?.last_phase),root);
  text(".netq",s?fmt(s.net_capacity_mAh,3)+" mAh":"—",root);text(".nete",s?fmt(s.net_energy_Wh,6)+" Wh":"—",root);
  text(".last-eff",s?.latest_cycle?pair(s.latest_cycle.efficiency_pct,s.latest_cycle.energy_efficiency_pct):"—",root);
  const avg=s?.averages||{};
  text(".avg-charge",s?.completed_cycles?fmt(avg.capacity_charge_mAh,3)+" mAh · "+fmt(avg.energy_charge_Wh,6)+" Wh":"—",root);
  text(".avg-discharge",s?.completed_cycles?fmt(avg.capacity_discharge_mAh,3)+" mAh · "+fmt(avg.energy_discharge_Wh,6)+" Wh":"—",root);
  text(".avg-eff",s?.completed_cycles?pair(avg.efficiency_pct,avg.energy_efficiency_pct):"—",root);
  const thresholds=$(".thresholds",root);thresholds.replaceChildren();
  for(const k of ["max_lim_voltage","min_lim_voltage","cycle_max_voltage","cycle_min_voltage","pwm_max"]){
    thresholds.append(el("dt",k),el("dd",c.info[k]===undefined?"N/A":String(c.info[k])+(k==="pwm_max"?"":" V")));
  }
  const sig=c.sessions.map(v=>v.id+":"+v.status).join("|");
  if(sig!==view.signature){
    view.signature=sig;const select=$(".session-select",root);select.replaceChildren();
    if(!c.sessions.length)select.append(new Option("No session",""));
    for(const item of c.sessions)select.append(new Option(item.id+" · "+human(item.status),item.id));
    select.value=view.selected;
  }
  if(s&&s.id!==view.lastSession){
    view.lastSession=s.id;view.lastClosed=s.closed;chooseSession(view,s.id);
  }else if(view.selected&&s?.id===view.selected){
    if(s.closed&&!view.lastClosed){view.lastClosed=true;view.custom=null;$(".window-select",root).value="0";loadPlot(view,true);}
    else appendLive(view,s);
  }
  const resultSig=s?.id+":"+s?.completed_cycles+":"+Boolean(s?.initial)+":"+s?.status;
  if(resultSig!==view.resultSignature){
    view.resultSignature=resultSig;
    if(view.selected===s?.id&&!view.onOlder&&!$(".cycle-results",root).classList.contains("hidden"))loadCycles(view);
  }
}
function renderSerial(force=false){
  if(!snapshot)return;
  const filter=$("#serial-filter").value,rows=snapshot.serial[filter]||[];
  const sig=filter+":"+rows.map(r=>r.seq+":"+r.batnum).join(",");
  if(!force&&sig===serialSignature)return;
  serialSignature=sig;
  const log=$("#serial-log"),follow=log.scrollHeight-log.scrollTop-log.clientHeight<25, old=log.scrollTop;
  log.replaceChildren();
  if(!rows.length)log.append(el("div","No serial records to display","log-empty"));
  for(const row of rows){
    const line=el("div",undefined,"log-line"),time=el("span",ts(row.timestamp),"log-ts");time.title=row.timestamp;
    line.append(time,el("span",row.direction,row.direction==="TX"?"log-tx":"log-rx"),el("span",row.batnum??"—","log-bat"),el("span",row.raw));
    log.append(line);
  }
  if(follow||force)log.scrollTop=log.scrollHeight;else log.scrollTop=old;
}
function renderHistory(rows){
  const sig=rows.map(r=>r.timestamp+r.session_id+r.kind+r.cycle).join("|");if(sig===historySignature&&$("#history-body").children.length)return;historySignature=sig;
  const body=$("#history-body");body.replaceChildren();
  if(!rows.length){const td=el("td","No completed phase or session results yet","empty-row");td.colSpan=13;const tr=el("tr");tr.append(td);body.append(tr);return;}
  for(const r of rows){
    const row=el("tr"),time=el("td",ts(r.timestamp));time.title=r.timestamp;
    row.append(time);
    [r.session_id,r.batnum,r.cycle,human(r.kind),fmt(r.capacity_charge_mAh,3),fmt(r.capacity_discharge_mAh,3),fmt(r.energy_charge_Wh,6),fmt(r.energy_discharge_Wh,6),fmt(r.efficiency_pct,3),fmt(r.energy_efficiency_pct,3),dur(r.duration_s),r.note||""].forEach(v=>row.append(el("td",v)));
    body.append(row);
  }
}
function render(s){
  snapshot=s;
  text("#connection-status",human(s.status));text("#port-label",s.port+" @ "+s.baudrate+" · Web "+s.web_port);text("#version","v"+s.version);
  text("#run-label",s.log_dir||"Current application run");
  $("#connection-dot").className="status-dot "+(s.status==="READY"?"ready":["DISCONNECTED","DEGRADED","SHUTTING_DOWN"].includes(s.status)?"error":"");
  const alert=$("#alert");
  const msg=s.global_log_error?"Mandatory serial log failed. New sessions disabled.":s.fault||s.status==="RECONNECTING"||s.status==="DISCONNECTED"?"Serial unavailable. Arduino may continue operating independently. Reconnection does not resume sessions."
    :s.channels.some(c=>c.unconfirmed)&&s.status!=="INITIALIZING"&&s.status!=="CONNECTING"?"One or more channels have an unconfirmed stop. Check hardware and use Retry stop before starting.":"";
  alert.textContent=msg;alert.classList.toggle("hidden",!msg);
  $("#shutdown-tools").classList.toggle("hidden",!s.shutdown||s.channels.every(c=>!c.unconfirmed));$("#force-exit").disabled=s.channels.some(c=>c.stopping);
  $("#estop").disabled=s.estop;$("#start-all").disabled=!s.channels.some(c=>c.ready);$("#stop-all").disabled=!s.channels.some(c=>c.session&&!c.session.closed);
  s.channels.forEach((c,n)=>renderChannel(views[n],c));renderSerial();renderHistory(s.history);
}
function wsConnect(){
  clearTimeout(socketRetry);
  socket=new WebSocket((location.protocol==="https:"?"wss:":"ws:")+"//"+location.host+"/ws");
  socket.onopen=()=>{text("#ws-status","Dashboard connected");$("#ws-status").classList.add("connected");};
  socket.onmessage=e=>{try{render(JSON.parse(e.data));}catch(err){console.error(err);}};
  socket.onclose=async()=>{
    $("#ws-status").classList.remove("connected");text("#ws-status","Dashboard reconnecting…");
    try{await api("/api/me");}catch{return;}
    socketRetry=setTimeout(wsConnect,1500);
  };
  socket.onerror=()=>socket.close();
}

const globalFields=[["port","Serial port","text"],["baudrate","Baud rate","integer",1],["web_host","Web bind address","text"],["web_port","Web port","integer",1,65535],["logs_dir","Logs directory","text"],["reconnect_interval_s","Reconnect interval (s)","number",.001],["serial_ready_delay_s","Readiness delay (s)","number",0]];
const batteryFields=[["chemistry","Chemistry","select"],["normal_current_mA","Current (mA)","integer",0,3000],["num_cycles","Measurement cycles (0 = unlimited)","integer",0],["relax_after_charge_s","Charge relaxation (s)","number",0],["relax_after_discharge_s","Discharge relaxation (s)","number",0],["timeout_charge_s","Charge timeout (s)","number",.001],["timeout_discharge_s","Discharge timeout (s)","number",.001]];
function settingsFields(fields,values,ports=[]){
  const target=$("#settings-fields");target.replaceChildren();
  for(const [key,title,type,min,max] of fields){
    const label=el("label",title);let input;
    if(type==="select"){input=el("select");["LION","SOD","NMC","TI","FER"].forEach(v=>input.append(new Option(v,v)));}
    else{
      input=el("input");input.type=type==="text"?"text":"number";
      if(type!=="text"){input.step=type==="integer"?"1":"any";if(min!==undefined)input.min=min;if(max!==undefined)input.max=max;}
      if(key==="port"){const list=el("datalist");list.id="port-options";for(const item of ports){const opt=el("option");opt.value=item.device;opt.label=item.description;list.append(opt);}input.setAttribute("list",list.id);target.append(list);}
    }
    input.name=key;input.value=values[key];input.required=true;input.dataset.type=type;
    label.append(input);target.append(label);
  }
}
function openBattery(view){
  const c=view.data;settingsTarget="/api/config/battery/"+c.batnum;settingsOriginal={...c.defaults};
  text("#settings-title","Battery "+c.batnum+" settings");
  text("#settings-note",c.session&&!c.session.closed?"Current applies immediately after confirmation. All other changes apply to the next session.":"Settings apply to the next session.");
  settingsFields(batteryFields,settingsOriginal);text("#settings-error","");$("#settings-modal").showModal();
}
async function openGlobal(){
  try{
    const [cfg,ports]=await Promise.all([api("/api/config"),api("/api/ports").catch(()=>[])]);
    settingsTarget="/api/config/global";settingsOriginal={...cfg.saved};
    const pending=globalFields.filter(([k])=>cfg.saved[k]!==cfg.applied[k]).map(([,title])=>title);
    text("#settings-title","Application settings");
    text("#settings-note",pending.length?"Restart required for: "+pending.join(", ")+".":"Changes take effect after a manual application restart.");
    settingsFields(globalFields,settingsOriginal,ports);text("#settings-error","");$("#settings-modal").showModal();
  }catch(e){notify(e.message,true);}
}
$("#settings-form").addEventListener("submit",async e=>{
  e.preventDefault();const changes={};
  for(const input of $$("#settings-fields input,#settings-fields select")){
    let value=["number","integer"].includes(input.dataset.type)?Number(input.value):input.value;
    if(value!==settingsOriginal[input.name])changes[input.name]=value;
  }
  if(!Object.keys(changes).length){$("#settings-modal").close();return;}
  $("#settings-save").disabled=true;text("#settings-error","");
  try{const r=await api(settingsTarget,"PUT",changes);$("#settings-modal").close();notify(r.message);}
  catch(err){text("#settings-error",err.message);}
  finally{$("#settings-save").disabled=false;}
});
$("#settings-close").addEventListener("click",()=>$("#settings-modal").close());
$("#settings-cancel").addEventListener("click",()=>$("#settings-modal").close());
$("#serial-filter").addEventListener("change",()=>renderSerial(true));
$("#start-all").addEventListener("click",e=>action("/api/start/all",e.currentTarget));
$("#stop-all").addEventListener("click",e=>action("/api/stop/all",e.currentTarget));
$("#estop").addEventListener("click",e=>action("/api/emergency",e.currentTarget));
$("#global-settings").addEventListener("click",openGlobal);
$("#logout").addEventListener("click",async()=>{try{await api("/api/logout","POST");location.replace("/login");}catch(e){notify(e.message,true);}});
$("#force-exit").addEventListener("click",e=>{
  const answer=window.prompt("WARNING: Arduino may continue charging/discharging. Type FORCE EXIT to confirm.");
  if(answer==="FORCE EXIT")action("/api/force-exit",e.currentTarget,"POST",{confirm:answer});
});
(async()=>{
  try{
    me=await api("/api/me");
    text("#identity",me.username+" · "+human(me.role));text("#version","v"+me.version);
    if(!isAdmin())$$(".admin-only").forEach(x=>x.classList.add("hidden"));
    for(let n=0;n<3;n++)views.push(createView(n));
    render(await api("/api/state"));wsConnect();
  }catch(err){notify(err.message,true);}
})();
