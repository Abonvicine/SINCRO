"use strict";

const caseViews = {
  execucao: "Resumo da execução", cascata: "Esquemático das usinas", custos: "Custos térmicos",
  ocorrencias: "Inviabilidades", arquivos: "Arquivos do caso", usinas: "Cadastro de usinas"
};
const mixFields = [
  ["gh","Hidráulica","#2275ae"], ["gt","Térmica","#d90050"],
  ["ren","Renovável","#16a58a"], ["interc_net","Intercâmbio líquido","#8774bb"],
  ["deficit","Déficit","#ed9c36"], ["folga_energia_adicionada","Energia adicionada","#62c4ec"],
  ["folga_energia_retirada","Energia retirada","#aa6447"]
];
const stages = {sem_folgas:"Despacho original",com_folgas:"Restrições com folgas",diagnostico_balancos:"Diagnóstico dos balanços",minimo_folgas_fisicas:"Mínimo de folgas físicas"};
const outcomes = {optimal:"Ótimo",infeasible:"Inviável",unbounded:"Ilimitado",maxTimeLimit:"Limite de tempo"};

function section(title) {
  const box=node("section",null,"panel");
  box.append(node("h2",title));
  return box;
}
function table(headers, rows) {
  const scroll=node("div",null,"scroll"), t=node("table"), head=node("thead"), body=node("tbody");
  const h=node("tr");headers.forEach(s=>h.append(node("th",s)));head.append(h);
  for(const row of rows){
    const tr=node("tr");
    row.forEach(v=>{const td=node("td");if(v instanceof Node)td.append(v);else td.textContent=v??"—";tr.append(td);});
    body.append(tr);
  }
  t.append(head,body);scroll.append(t);return scroll;
}
function statCards(items) {
  const cards=node("div",null,"cards executionCards");
  for(const [key,val] of items){
    const card=node("div",null,"card");card.append(node("small",key),node("strong",val??"—"));cards.append(card);
  }
  return cards;
}
function fileInfo(s,name){return s.inventory.find(f=>f.name.toLowerCase()===name.toLowerCase());}
function fileURL(f){return "/api/arquivo/"+encodeURIComponent(f.name);}
async function fileText(s,name) {
  const f=fileInfo(s,name);if(!f)return "";
  if(f.file)return f.file.text();
  const r=await fetch(fileURL(f));if(!r.ok)throw Error("Falha ao ler "+name);return r.text();
}
async function execution(s) {
  if(!s.cache.has("execution")){
    const pending=Promise.all([fileText(s,"inviab.log"),fileText(s,"highs.log")]).then(([raw,highs])=>{
      const events=[];
      let malformed=0;
      for(const line of raw.split(/\r?\n/).filter(s=>s.trim())){
        try{const e=JSON.parse(line);if(!e?.evento)malformed++;else events.push(e);}
        catch{malformed++;}
      }
      return {events,highs,malformed,start:events.find(e=>e.evento==="inicio"),
        summary:events.filter(e=>e.evento==="resumo").at(-1),error:events.filter(e=>e.evento==="erro").at(-1)};
    });
    s.cache.set("execution",pending);pending.catch(()=>s.cache.delete("execution"));
  }
  return s.cache.get("execution");
}
let caseSide="A";
async function showCase(key,token){
  if(key==="usinas"){
    const box=section("Usinas hidrelétricas e termelétricas"), search=node("input"), result=node("div");
    search.type="search";search.placeholder="Buscar por nome, código ou tipo";search.setAttribute("aria-label",search.placeholder);
    const normalize=s=>s.normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase();
    const render=()=>{
      const rows=Object.entries(plants).flatMap(([type,units])=>Object.entries(units).map(([code,name])=>[type,code,name||"Nome ausente"]));
      const matches=rows.filter(row=>normalize(row.join(" ")).includes(normalize(search.value.trim())));
      result.replaceChildren(node("p",number(matches.length)+" usinas"),table(["Tipo","Código","Nome cadastrado"],matches));
    };
    box.append(node("p","Fonte dos nomes usados no painel: cadastro_uhe.xlsx e cadastro_ute.xlsx da pasta Dados de Entrada do projeto."),search,result);
    $("detail").append(box);search.oninput=render;render();$("status").textContent=Object.values(catalogErrors).join(" ");return;
  }
  if(!selected.B)caseSide="A";
  const s=selected[caseSide], host=$("detail");
  if(!s)throw Error("Selecione uma pasta de resultados.");
  if(selected.B && key!=="custos"){
    const select=node("select");select.setAttribute("aria-label","Caso exibido");
    select.add(new Option("Principal · "+selected.A.name,"A"));select.add(new Option("Referência · "+selected.B.name,"B"));
    select.value=caseSide;select.onchange=()=>{caseSide=select.value;changeReport();};host.append(select);
  }
  if(key==="cascata"){
    $("caseHeading").textContent=s.name;
    await mostrarCascata(s,host,token);
    if(token!==generation)return;
  }else if(key==="custos"){
    const [a,b]=await Promise.all([load(selected.A,"termicas"),load(selected.B,"termicas")]);
    if(token!==generation)return;
    if(!a&&!b)throw Error("termicas.xlsx ausente nos casos selecionados.");
    costView(host,a,b);
  }else{
    const info=await execution(s);if(token!==generation)return;
    if(key==="execucao")summaryView(host,info);
    if(key==="ocorrencias")eventView(host,info);
    if(key==="arquivos")filesView(host,s,info);
  }
  $("status").textContent="";
}
function summaryView(host,{start,summary,error,events,highs}){
  const last=(regex)=>[...highs.matchAll(regex)].at(-1)?.[1];
  const latestStage=highs.split(/^=== .* ===\s*$/m).at(-1);
  const end=summary?.termino || latestStage.match(/^Término:\s*(\S+)/mi)?.[1];
  const state=error?"Erro":outcomes[end] || end || "Sem término registrado";
  const objective=last(/^Objetivo \(mil R\$\):\s*([\d.e+-]+)/gmi);
  const time=last(/HiGHS run time\s*:\s*([\d.]+)/gi);
  host.append(statCards([["Status do despacho",state],["Etapa final",stages[summary?.tentativa] || summary?.tentativa],
    ["Violações registradas",number(summary?.violacoes)],["Objetivo · mil R$",number(objective==null?null:Number(objective))]]));
  const details=section(start?.estudo || "Dados da execução");
  const horizon=highs.match(/Horizonte:\s*([^\r\n]+)/)?.[1];
  details.append(table(["Parâmetro","Valor"],[["Modelo",highs.match(/Solver:\s*(\S+)/)?.[1]],["Modo",start?.modo],
    ["Início",start?.inicio && new Date(start.inicio).toLocaleString("pt-BR")],["Horizonte",horizon],
    ["Tempo da última resolução HiGHS",time && number(+time)+" s"],
    ...events.filter(e=>e.evento==="custo_folgas_fisicas").map(e=>["Custo das folgas físicas (R$)",number(e.valor_rs)]),
    ...events.filter(e=>e.evento==="minimo_folgas_fisicas").map(e=>["Índice mínimo de folgas físicas",number(e.valor)])]));
  if(error)details.append(node("p",error.mensagem));
  host.append(details);
  const steps=section("Tentativas de solução"), attempts=events.filter(e=>e.evento==="tentativa");
  steps.append(attempts.length?table(["Etapa","Término"],attempts.map(e=>[stages[e.tentativa]||e.tentativa,outcomes[e.termino]||e.termino])):node("p","Nenhuma tentativa registrada em inviab.log."));
  host.append(steps);
}
function eventView(host,{events,malformed}){
  const box=section("Eventos de inviab.log"), filters=node("div",null,"filters"), kind=node("select"), search=node("input"), content=node("div");
  search.placeholder="Código, família, hora ou sentido";search.setAttribute("aria-label","Buscar evento");
  kind.setAttribute("aria-label","Tipo de evento");kind.add(new Option("Todos os eventos",""));
  [...new Set(events.map(e=>e.evento))].forEach(k=>kind.add(new Option(k,k)));
  if(events.some(e=>e.evento==="violacao"))kind.value="violacao";
  let page=0;
  function entity(e){
    if(e.COD!=null && (e.evento==="falta_minima_cabeceira" || ["balanco_hidrico","evaporacao","meta_volume"].includes(e.familia)))return plantLabel("UHE",e.COD);
    return e.COD;
  }
  function render(){
    const query=search.value.toLowerCase().trim();
    const rows=events.filter(e=>(!kind.value||e.evento===kind.value) && [...Object.values(e),entity(e)].join(" ").toLowerCase().includes(query));
    const prev=node("button","Anterior"),next=node("button","Próxima"),foot=node("footer");
    prev.disabled=!page;next.disabled=(page+1)*25>=rows.length;prev.onclick=()=>{page--;render();};next.onclick=()=>{page++;render();};
    foot.append(prev,node("span",(rows.length?page+1:0)+" / "+Math.ceil(rows.length/25)),next);
    content.replaceChildren(node("p",number(rows.length)+" eventos"+(malformed?" · "+malformed+" linhas sem estrutura JSON":"")),
      table(["Hora","Evento / família","Código","Detalhes"],rows.slice(page*25,page*25+25).map(e=>[
        e.hora||e.primeira_hora||e.inicio,e.familia||e.evento,entity(e),
        Object.entries(e).filter(([k])=>!["hora","primeira_hora","inicio","familia","evento","COD"].includes(k)).map(([k,v])=>k+" = "+(typeof v==="number"?number(v):v)).join(" · ")
      ])),foot);
  }
  kind.onchange=search.oninput=()=>{page=0;render();};filters.append(kind,search);box.append(filters,content);host.append(box);render();
}
function costView(host,a,b){
  const box=section("Custo variável por térmica"),filters=node("div",null,"filters"), detail=node("div"), cards=node("div");
  const dates=["De","Até"].map(l=>{const label=node("label",l),input=node("input");input.type="date";label.append(input);filters.append(label);return input;});
  const calc=(d)=>{
    const result=new Map(),col=d?.columns.indexOf("custo_horario")??-1;
    if(col<0)return result;
    for(const [ute,series] of Object.entries(d.groups)){
      let cost=0,count=0;
      for(const [t,vals] of Object.entries(series)){
        const day=t.slice(0,10);
        if((dates[0].value && day<dates[0].value)||(dates[1].value && day>dates[1].value)||vals[col]==null)continue;
        cost+=vals[col];count++;
      }
      if(count)result.set(ute,cost);
    }
    return result;
  };
  function render(){
    const x=calc(a),y=calc(b),sum=m=>m.size?[...m.values()].reduce((a,b)=>a+b,0):null;
    const ids=[...new Set([...x.keys(),...y.keys()])].sort((i,j)=>(x.get(j)??y.get(j))-(x.get(i)??y.get(i)));
    cards.replaceChildren(statCards([["Principal · R$",number(sum(x))],...(selected.B?[["Referência · R$",number(sum(y))]]:[]),["Térmicas no período",number(ids.length)]]));
    detail.replaceChildren(table(["UTE","Principal (R$)",...(selected.B?["Referência (R$)","Diferença (R$)"]:[])],ids.map(id=>[
      plantLabel("UTE",id),number(x.get(id)),...(selected.B?[number(y.get(id)),number(x.has(id)&&y.has(id)?x.get(id)-y.get(id):null)]:[])
    ])));
    if(!ids.length)detail.append(node("p","Nenhum custo disponível no período."));
  }
  dates.forEach(d=>d.onchange=render);box.append(node("p","Soma horária da geração de cada UTE (MWh) multiplicada pelo seu CVU (R$/MWh)."),filters,detail);
  host.append(cards,box);render();
}
function filesView(host,s,info){
  const box=section("Saídas disponíveis"),preview=section("Prévia"), body=node("div");
  preview.append(body);preview.hidden=true;
  let sequence=0;
  async function inspect(f){
    const token=++sequence;
    preview.hidden=false;preview.querySelector("h2").textContent=f.name;body.textContent="Lendo…";
    try{
      const sheet={"valor_agua.xlsx":"agua","uhe_modif.xlsx":"cadastro"}[f.name.toLowerCase()];
      if(sheet){
        const r=await fetch("/api/relatorio/"+sheet,f.file?{method:"POST",body:f.file}:{});
        if(!r.ok)throw Error(await r.text());const [header,...rows]=await r.json();
        if(sheet==="agua" && header?.includes("uhe")){
          const i=header.indexOf("uhe");rows.forEach(r=>{r[i]=plantLabel("UHE",r[i]);});
        }
        if(token===sequence)body.replaceChildren(table(header||[],rows));
      }else{
        const raw=await fileText(s,f.name);if(token===sequence)body.replaceChildren(node("pre",raw));
      }
    }catch(e){if(token===sequence)body.textContent=e.message;}
    if(token===sequence && preview.isConnected)preview.scrollIntoView({block:"nearest"});
  }
  const start=Date.parse(info.start?.inicio);
  const rows=s.inventory.map(f=>{
    const actions=node("div",null,"actions"),link=node("a","Baixar");link.download=f.name;
    if(f.file){link.href="#";link.onclick=e=>{e.preventDefault();const url=URL.createObjectURL(f.file),a=node("a");a.href=url;a.download=f.name;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);};}else link.href=fileURL(f);
    const reportKey=Object.keys(reports).find(k=>reports[k][1]===f.name.toLowerCase());
    if(reportKey||["valor_agua.xlsx","uhe_modif.xlsx"].includes(f.name.toLowerCase())||(/\.(txt|log)$/i.test(f.name)&&f.size<=8*1024**2)){
      const btn=node("button","Ver");btn.onclick=()=>{if(reportKey){report=reportKey;changeReport();}else inspect(f);};actions.append(btn);
    }
    actions.append(link);
    return [f.name,number(f.size/1024)+" KB",new Date(f.modified).toLocaleString("pt-BR"),f.modified<start?"Anterior à execução":"—",actions];
  });
  box.append(table(["Arquivo","Tamanho","Modificação","Origem temporal","Ações"],rows));host.append(box,preview);
}

function renderMix(entity,start,end){
  const host=$("mix");
  host.replaceChildren(node("h2","Balanço energético"),node("small","Potência por fonte e demanda horária · MW"));
  const legend=node("div",null,"mixLegend");
  const sources=[["Principal",dataA],...(selected.B?[["Referência",dataB]]:[])];
  const fields=mixFields.filter(([key])=>sources.some(([,d])=>d?.columns.includes(key)));
  for(const [,name,color] of [...fields,["demanda","Demanda","#06234d"]]){
    const item=node("span"),marker=node("i");marker.style.background=color;item.append(marker,name);legend.append(item);
  }
  host.append(legend);
  const charts=sources.map(([name,d])=>{
    const rows=Object.entries(d?.groups[entity]||{}).filter(([t])=>(!start||t.slice(0,10)>=start)&&(!end||t.slice(0,10)<=end)).sort(([a],[b])=>a.localeCompare(b));
    return {name,points:rows.map(([t,row])=>{
      const get=k=>row[d.columns.indexOf(k)];
      let pos=0,neg=0;
      const layers=fields.map(([key])=>{
        const raw=get(key);
        if(raw==null)return null;
        const v=key==="folga_energia_retirada"?-raw:raw;
        const base=v>=0?pos:neg;if(v>=0)pos+=v;else neg+=v;
        return [base,base+v];
      });
      return {t,time:Date.parse(t+"Z"),layers,pos,neg,demand:get("demanda")};
    })};
  });
  let lo=0,hi=1,first=Infinity,last=-Infinity;
  for(const {points} of charts)for(const p of points){
    lo=Math.min(lo,p.neg,p.demand??0);hi=Math.max(hi,p.pos,p.demand??0);first=Math.min(first,p.time);last=Math.max(last,p.time);
  }
  const svg=(tag,attrs)=>{const e=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);return e;};
  const w=900,h=220,l=63,r=880,base=187;
  const x=t=>last===first?(l+r)/2:l+(r-l)*(t-first)/(last-first);
  const y=v=>base-(base-10)*(v-lo)/(hi-lo);
  for(const {name,points} of charts){
    if(charts.length>1)host.append(node("h3",name));
    if(!points.length){host.append(node("p","Sem dados de balanço para este caso e período."));continue;}
    const chart=svg("svg",{viewBox:"0 0 "+w+" "+h,role:"img","aria-label":"Balanço energético em MW · "+name});
    const label=(px,py,text,anchor)=>{const el=svg("text",{x:px,y:py,"text-anchor":anchor});el.textContent=text;chart.append(el);};
    for(let i=0;i<=4;i++){
      const v=lo+(hi-lo)*i/4;
      chart.append(svg("line",{x1:l,x2:r,y1:y(v),y2:y(v),stroke:"#dbe4ef"}));label(l-8,y(v)+4,number(Math.round(v)),"end");
    }
    // Separar lacunas do horizonte e valores ausentes em cada série.
    function segments(get,paint){
      let group=[];
      for(const p of points){
        if(group.length && (p.time-group.at(-1).time>3600000 || get(p)==null)){paint(group);group=[];}
        if(get(p)!=null)group.push(p);
      }
      if(group.length)paint(group);
    }
    fields.forEach(([, ,color],i)=>segments(p=>p.layers[i],group=>{
      if(group.length===1){
        const p=group[0],[a,b]=p.layers[i];chart.append(svg("line",{x1:x(p.time),x2:x(p.time),y1:y(a),y2:y(b),stroke:color,"stroke-width":4}));return;
      }
      const edge=(p,j)=>x(p.time).toFixed(2)+","+y(p.layers[i][j]).toFixed(2);
      chart.append(svg("polygon",{points:[...group.map(p=>edge(p,1)),...group.slice().reverse().map(p=>edge(p,0))].join(" "),fill:color}));
    }));
    segments(p=>p.demand,group=>{
      if(group.length===1){const p=group[0];chart.append(svg("circle",{cx:x(p.time),cy:y(p.demand),r:3,fill:"#06234d"}));}
      else chart.append(svg("polyline",{points:group.map(p=>x(p.time).toFixed(2)+","+y(p.demand).toFixed(2)).join(" "),stroke:"#06234d","stroke-width":2,fill:"none"}));
    });
    const n=Math.min(5,points.length);
    for(let i=0;i<n;i++){const p=points[Math.round(i*(points.length-1)/Math.max(1,n-1))];label(x(p.time),211,dateText(p.t).slice(0,5)+" "+p.t.slice(11,16),i===0?"start":i===n-1?"end":"middle");}
    host.append(chart);
  }
}
