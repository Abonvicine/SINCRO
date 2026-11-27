"use strict";
const reports = {
  balanco: ["Balanço por submercado", "balanco_submercado.xlsx", "Submercado"],
  cmo: ["Custo marginal", "cmo.xlsx", "Submercado"],
  hidro: ["Hidrelétricas", "hidro.xlsx", "UHE"],
  termicas: ["Termelétricas", "termicas.xlsx", "UTE"],
  intercambio: ["Intercâmbios", "intercambio.xlsx", "Fluxo"]
};
const metrics = {
  demanda:["Demanda","MW"], gh:["Geração hidráulica","MW"], gt:["Geração térmica","MW"],
  ren:["Geração renovável","MW"], deficit:["Déficit","MW"], curtail:["Corte de geração renovável","MW"],
  interc_net:["Intercâmbio líquido","MW"], demanda_liq:["Demanda líquida","MW"], cmo:["CMO","R$/MWh"],
  ghidro:["Geração hidráulica","MW"], volume:["Volume armazenado","hm³"],
  qtur:["Vazão turbinada","m³/s"], qvert:["Vazão vertida","m³/s"], qinc:["Vazão incremental","m³/s"],
  qmont:["Vazão de montante","m³/s"], qdesv:["Desvio","m³/s"], qbomb:["Bombeamento","m³/s"],
  quso:["Uso consultivo líquido","m³/s"], qevap:["Evaporação líquida","m³/s"],
  geracao:["Geração térmica","MW"], disponibilidade:["Disponibilidade","MW"],
  inflexibilidade:["Inflexibilidade","MW"], cvu:["Custo variável unitário","R$/MWh"], valor:["Intercâmbio","MW"]
};
const $ = id => document.getElementById(id);
const fmt = new Intl.NumberFormat("pt-BR", {maximumFractionDigits:2});
const number = x => x == null ? "—" : fmt.format(x);
const dateText = t => t.slice(8,10)+"/"+t.slice(5,7)+"/"+t.slice(0,4)+" "+t.slice(11,16);
const markets = {1:"Sudeste",2:"Sul",3:"Nordeste",4:"Norte"};
const selected = {A:null, B:null};
let report = "balanco", dataA, dataB, selectedRows = [], page = 0, generation = 0;
const pageSize = 12;
function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function options(el, items, label) {
  const previous = el.value;
  el.replaceChildren(...items.map(item => new Option(label(item),item)));
  if (items.includes(previous)) el.value = previous;
}
function study(name, available, files=null) {
  return {name,available,files,cache:new Map()};
}
async function load(s, key) {
  if (!s || !s.available.includes(key)) return null;
  if (!s.cache.has(key)) {
    const file = s.files?.get(key);
    const pending = fetch("/api/relatorio/"+key, file ? {method:"POST",body:file} : {})
      .then(async r => {if (!r.ok) throw Error(await r.text()); return r.json();});
    s.cache.set(key,pending);
    pending.catch(() => s.cache.delete(key));
  }
  return s.cache.get(key);
}
async function changeReport() {
  const token = ++generation;
  $("results").hidden = true; $("status").textContent = "Lendo resultados…";
  $("title").textContent = reports[report][0]; $("entityLabel").textContent = reports[report][2];
  document.querySelectorAll("nav button").forEach(b => b.classList.toggle("active", b.dataset.key===report));
  try {
    const [a,b] = await Promise.all([load(selected.A,report), load(selected.B,report)]);
    if (token !== generation) return;
    dataA=a; dataB=b;
    if (!a && !b) {options($("metric"),[],String);options($("entity"),[],String);throw Error("Relatório ausente. Escolha uma pasta com "+reports[report][1]+".");}
    const keys = [...new Set([...(a?.columns||[]),...(b?.columns||[])])];
    const entities = [...new Set([...Object.keys(a?.groups||{}),...Object.keys(b?.groups||{})])].sort((x,y)=>x.localeCompare(y,"pt-BR",{numeric:true}));
    options($("metric"), keys, k=>metrics[k][0]);
    options($("entity"), entities, k=>report==="balanco" || report==="cmo" ? (markets[k] || "Submercado "+k) : (report==="intercambio" ? k : reports[report][2]+" "+k));
    refresh();
  } catch (e) {if(token===generation) $("status").textContent=e.message;}
}
function refresh() {
  if (!dataA && !dataB) return;
  page=0; $("tip").hidden=true;
  const entity=$("entity").value, key=$("metric").value;
  const colA=dataA?.columns.indexOf(key) ?? -1, colB=dataB?.columns.indexOf(key) ?? -1;
  const a=colA<0 ? {} : dataA.groups[entity]||{}, b=colB<0 ? {} : dataB.groups[entity]||{};
  const times=[...new Set([...Object.keys(a),...Object.keys(b)])].sort();
  const start=$("start").value, end=$("end").value;
  selectedRows=times.filter(t=>(!start || t.slice(0,10)>=start) && (!end || t.slice(0,10)<=end)).map(t=>({
    t,x:Date.parse(t+"Z"),a:a[t]?.[colA] ?? null,b:b[t]?.[colB] ?? null
  }));
  const notes=[];
  if (selected.B && (!Object.keys(a).length || !Object.keys(b).length)) notes.push("Indicador ou entidade ausente em um dos estudos.");
  if (start && end && start>end) notes.push("A data inicial é posterior à data final.");
  else if (!selectedRows.length) notes.push("Nenhuma hora disponível no período selecionado.");
  $("status").textContent=notes.join(" "); $("results").hidden=!selectedRows.length;
  if (!selectedRows.length) return;
  const [label,unit]=metrics[key];
  $("chartTitle").textContent=label+" · "+unit;
  $("chartInfo").textContent=dateText(selectedRows[0].t)+" — "+dateText(selectedRows.at(-1).t);
  const cards=$("cards"); cards.replaceChildren();
  function stats(side) {
    const vals=selectedRows.map(r=>r[side]).filter(v=>v!=null);
    if (!vals.length) return [null,null,null];
    return [vals.reduce((a,b)=>a+b,0)/vals.length,vals.reduce((a,b)=>Math.min(a,b)),vals.reduce((a,b)=>Math.max(a,b))];
  }
  const sa=stats("a"), sb=stats("b");
  ["Média horária","Mínimo","Máximo"].forEach((name,i)=>{
    const card=node("div",null,"card");
    card.append(node("small",name+" · "+unit),node("strong",number(sa[i])));
    if(selected.B) card.append(node("small","Referência: "+number(sb[i])));
    cards.append(card);
  });
  $("legend").replaceChildren();
  for(const [side,label] of [["A","Principal"],["B","Referência"]]){
    if(!selected[side])continue;
    const el=node("span");el.append(node("i",null,side==="A"?"stroke":"stroke ref"),document.createTextNode(label));$("legend").append(el);
  }
  renderTable(); draw();
}
function renderTable(){
  const compare=Boolean(selected.B),unit=metrics[$("metric").value][1],hd=node("tr");
  ["Data e hora","Principal ("+unit+")",...(compare?["Referência ("+unit+")","Diferença A − B ("+unit+")"]:[])].forEach(x=>hd.append(node("th",x)));
  $("thead").replaceChildren(hd);
  const rows=selectedRows.slice(page*pageSize,(page+1)*pageSize).map(r=>{
    const tr=node("tr");const values=[dateText(r.t),number(r.a)];
    if(compare) values.push(number(r.b),number(r.a!=null && r.b!=null ? r.a-r.b:null));
    values.forEach(x=>tr.append(node("td",x)));return tr;
  });
  $("tbody").replaceChildren(...rows); $("count").textContent=fmt.format(selectedRows.length)+" horários";
  $("prev").disabled=page===0; $("next").disabled=(page+1)*pageSize>=selectedRows.length;
  $("page").textContent=(page+1)+" / "+Math.ceil(selectedRows.length/pageSize);
}
let xFromPixel=()=>0;
function draw(){
  if($("results").hidden || !selectedRows.length)return;
  const canvas=$("chart"),w=canvas.clientWidth,h=canvas.clientHeight,ctx=canvas.getContext("2d");
  if(!w || !h)return;
  const dpr=window.devicePixelRatio||1; canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);ctx.scale(dpr,dpr);
  const l=64,r=w-16,top=12,bot=h-30,first=selectedRows[0].x,last=selectedRows.at(-1).x;
  const x=val=>first===last?(l+r)/2:l+(r-l)*(val-first)/(last-first);
  xFromPixel=px=>first+(last-first)*Math.max(0,Math.min(1,(px-l)/(r-l)));
  let lo=Infinity,hi=-Infinity;for(const p of selectedRows)for(const v of [p.a,p.b])if(v!=null){lo=Math.min(lo,v);hi=Math.max(hi,v);}
  if(lo===Infinity)return;
  if(lo===hi){const pad=Math.max(1,Math.abs(lo)*0.05);lo-=pad;hi+=pad;}
  const y=v=>bot-(bot-top)*(v-lo)/(hi-lo);
  ctx.font="11px Segoe UI, sans-serif";ctx.fillStyle="#506a6a";ctx.textAlign="right";
  const axis=new Intl.NumberFormat("pt-BR",{notation:"compact",maximumFractionDigits:2});
  for(let i=0;i<=4;i++){const yy=top+(bot-top)*i/4;ctx.strokeStyle="#dde7e2";ctx.beginPath();ctx.moveTo(l,yy);ctx.lineTo(r,yy);ctx.stroke();ctx.fillText(axis.format(hi-(hi-lo)*i/4),l-8,yy+4);}
  const nt=Math.min(selectedRows.length,w<480?3:6);
  for(let i=0;i<nt;i++){const p=selectedRows[Math.round(i*(selectedRows.length-1)/Math.max(1,nt-1))];ctx.textAlign=i===0?"left":i===nt-1?"right":"center";ctx.fillText(dateText(p.t).slice(0,5)+" "+p.t.slice(11,16),x(p.x),bot+20);}
  for(const [side,color] of [["a","#087569"],["b","#ae5224"]]){
    ctx.strokeStyle=color;ctx.fillStyle=color;ctx.lineWidth=2;ctx.setLineDash(side==="b"?[6,3]:[]);ctx.beginPath();let previous=null;
    for(let i=0;i<selectedRows.length;i++){const p=selectedRows[i];if(p[side]==null){previous=null;continue;}
      if(previous==null || p.x-previous>3600000) ctx.moveTo(x(p.x),y(p[side])); else ctx.lineTo(x(p.x),y(p[side]));
      if(previous==null && (selectedRows[i+1]?.[side]==null || selectedRows[i+1].x-p.x>3600000))ctx.fillRect(x(p.x)-2,y(p[side])-2,4,4);
      previous=p.x;
    }
    ctx.stroke();ctx.setLineDash([]);
  }
}
$("chart").onpointermove=e=>{
  if(!selectedRows.length)return;const target=xFromPixel(e.offsetX);
  let lo=0,hi=selectedRows.length-1;while(lo<hi){const mid=(lo+hi)>>1;if(selectedRows[mid].x<target)lo=mid+1;else hi=mid;}
  const p=lo && target-selectedRows[lo-1].x<selectedRows[lo].x-target ? selectedRows[lo-1]:selectedRows[lo];
  const tip=$("tip");tip.hidden=false;tip.textContent=dateText(p.t)+"\nPrincipal: "+number(p.a)+(selected.B?"\nReferência: "+number(p.b):"");
  tip.style.left=Math.max(0,Math.min(e.offsetX+12,$("chart").clientWidth-tip.offsetWidth))+"px";tip.style.top="10px";
};
$("chart").onpointerleave=()=>$("tip").hidden=true;
new ResizeObserver(draw).observe($("chart").parentElement);
$("prev").onclick=()=>{if(page>0){page--;renderTable();}};
$("next").onclick=()=>{if((page+1)*pageSize<selectedRows.length){page++;renderTable();}};
for(const id of ["metric","entity","start","end"])$(id).onchange=refresh;
$("reset").onclick=()=>{$("start").value=$("end").value="";refresh();};
for(const side of ["A","B"]){
  $("file"+side).onchange=e=>{
    const files=[...e.target.files];e.target.value="";if(!files.length)return;
    const lookup=new Map(files.filter(f=>f.webkitRelativePath.split("/").length===2).map(f=>[f.name.toLowerCase(),f]));
    const found=new Map();for(const [key,info] of Object.entries(reports))if(lookup.has(info[1]))found.set(key,lookup.get(info[1]));
    if(!found.size){$("status").textContent="A pasta escolhida não contém relatórios horários reconhecidos.";return;}
    const name=files[0].webkitRelativePath.split("/")[0];selected[side]=study(name,[...found.keys()],found);$("name"+side).textContent=name;
    if(side==="B")$("clearB").hidden=false;
    if(!selected.A?.available.includes(report) && !selected.B?.available.includes(report))report=found.keys().next().value;
    changeReport();
  };
}
$("clearB").onclick=()=>{selected.B=null;$("nameB").textContent="Nenhuma selecionada";$("clearB").hidden=true;changeReport();};
for(const [key,info] of Object.entries(reports)){
  const button=node("button",info[0]);button.dataset.key=key;button.onclick=()=>{report=key;changeReport();};$("reports").append(button);
}
(async()=>{
  try{const r=await fetch("/api/estudo");if(!r.ok)throw Error("Falha ao abrir o estudo local.");const info=await r.json();selected.A=study(info.name,info.reports);$("nameA").textContent=info.name;if(info.reports.length)report=info.reports[0];await changeReport();}
  catch(e){$("status").textContent=e.message;}
})();
