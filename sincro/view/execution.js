"use strict";

const caseViews = {
  execucao: "Resumo da execução", cascata: "Esquemático das usinas", custos: "Custos térmicos",
  fpha: "Produção hidráulica · FPHA", agua: "Valor da água terminal", curvaOferta: "Oferta e demanda", objetivo: "Função objetivo",
  ocorrencias: "Inviabilidades", arquivos: "Arquivos do caso", usinas: "Cadastro de usinas"
};
const mixFields = [
  ["injecao_sae","Injeção do SAE","#348048"], ["carga_sae","Carga do SAE","#ad731b"],
  ["consumo_bombas","Bombeamento","#806540"],
  ["gh","Hidráulica","#2275ae"], ["gt","Térmica","#d90050"],
  ["ren","Renovável","#16a58a"], ["interc_net","Intercâmbio líquido","#8774bb"],
  ["deficit","Déficit","#ed9c36"], ["folga_energia_adicionada","Energia adicionada","#62c4ec"],
  ["folga_energia_retirada","Energia retirada","#aa6447"]
];
const stages = {fisicas:"Físicas com folgas",eletricas:"Inclusão das elétricas",hidraulicas:"Inclusão das hidráulicas",pl_inicial_fisico:"PL inicial com restrições físicas",pl_inicial:"PL inicial sem restrições",sem_folgas:"Despacho sem folgas",com_folgas:"Restrições com folgas",diagnostico_balancos:"Diagnóstico dos balanços",minimo_folgas_fisicas:"Mínimo de folgas físicas"};
const outcomes = {optimal:"Ótimo",infeasible:"Inviável",unbounded:"Ilimitado",maxTimeLimit:"Limite de tempo",crossover_nao_executado:"Crossover não executado"};
stages.completo_com_folgas="PL completo com folgas";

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
    box.append(node("p","Fonte dos nomes usados no painel: cadastro_uhe.yaml e cadastro_ute.yaml da pasta sistema do projeto."),search,result);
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
  if(key==="curvaOferta"){
    $("caseHeading").textContent=s.name;
    await mostrarOferta(s,host,token);
    if(token!==generation)return;
  }else if(key==="agua"){
    $("caseHeading").textContent=s.name;
    await showWaterValue(s,host,token);
    if(token!==generation)return;
  }else if(key==="fpha" || key==="objetivo"){
    $("caseHeading").textContent=s.name;
    if(key==="fpha")await showFpha(s,host,token);
    else await showObjective(s,host,token);
    if(token!==generation)return;
  }else if(key==="cascata"){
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
async function showWaterValue(study, host, token){
  const file=fileInfo(study,"valor_agua.xlsx");
  const panel=section("Armazenamento no fim do horizonte");
  host.append(panel);
  if(!file){
    panel.append(node("p","valor_agua.xlsx ausente neste estudo."));
    return;
  }
  let inicio=study.inicio;
  const log=fileInfo(study,"inviab.log")?.file;
  if(log){
    try{
      const firstLine=(await log.slice(0,8192).text()).split("\n",1)[0];
      const event=JSON.parse(firstLine);
      if(event.evento==="inicio")inicio=event.inicio;
    }catch{/* Um log opcional incompleto não impede a leitura da planilha. */}
  }
  if(token!==generation)return;
  if(file.modified<Date.parse(inicio)){
    panel.append(node("p","Esta planilha é anterior à última execução registrada para o estudo."));
  }
  const response=await fetch("/api/relatorio/agua",file.file?{method:"POST",body:file.file}:{});
  if(!response.ok)throw Error(await response.text());
  const [header=[],...rows]=await response.json();
  if(token!==generation)return;
  if(!rows.length){panel.append(node("p","A planilha não contém resultados por UHE."));return;}
  const atual=header.includes("valor_agua_final");
  const fields=atual?["uhe","volume_final","volume_minimo","volume_maximo","volume_transito","volume_fcf","volume_meta",
    "valor_agua_final","valor_agua_transito","custo_marginal_meta"]:["uhe","volume_final","volume_meta","dual_meta","valor_agua"];
  const indices=fields.map(f=>header.indexOf(f));
  if(indices.includes(-1))throw Error("Cabeçalho incompatível em valor_agua.xlsx.");
  const unitIndex=header.indexOf("unidade_marginal");
  const units=new Set(rows.map(row=>row[unitIndex]));
  const unit=units.size===1 && rows[0][unitIndex];
  if(atual)panel.append(node("p","O valor final da água corresponde ao valor do balanço hidráulico na última hora. O custo marginal da meta é exibido quando a meta se aplica."));
  if(!unit)panel.append(node("p","A unidade monetária não está identificada de forma uniforme na planilha. Os valores são exibidos como gravados."));
  const filters=node("div",null,"filters"), label=node("label","Buscar UHE"), search=node("input");
  search.type="search";search.placeholder="Código ou nome";
  label.append(search);filters.append(label);
  const results=node("div");
  panel.append(filters,results);
  const money=unit?" ("+unit+")":"";
  const headings=atual?["UHE","Volume final (hm³)","Mínimo (hm³)","Máximo (hm³)","Em trânsito (hm³)","Volume FCF (hm³)","Meta total (hm³)",
    "Valor final da água"+money,"Valor da água em trânsito"+money,"Custo marginal da meta"+money]:["UHE","Volume final total (hm³)","Meta de volume útil (hm³)",
    unit?"Dual da meta ("+unit+")":"Dual da meta",unit?"Valor da água ("+unit+")":"Valor da água"];
  const precision=new Intl.NumberFormat("pt-BR",{maximumSignificantDigits:9});
  const normalize=s=>s.normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase();
  function render(){
    const query=normalize(search.value.trim()), matches=[];
    for(const row of rows){
      const name=plantLabel("UHE",row[indices[0]]);
      if(normalize(name).includes(query)){
        matches.push([name,...indices.slice(1).map(i=>row[i]==null?"—":precision.format(row[i]))]);
      }
    }
    results.replaceChildren(matches.length?table(headings,matches):node("p","Nenhuma UHE encontrada."));
  }
  search.oninput=render;render();
}
function solverOutput(stage){
  const starts=/^(?:Running HiGHS\b|LP (?:\S+ )?has \d+ rows\b)/gm;
  let start=0;
  for(const match of stage.matchAll(starts))start=match.index;
  const run=stage.slice(start);
  const field=regex=>run.match(regex)?.[1]?.trim();
  const size=run.match(/^LP (?:\S+ )?has (\d+) rows; (\d+) cols; (\d+) nonzeros/m);
  return [
    ["Status do PL",field(/^Model status\s*:[ \t]*(.+)$/mi)],
    ["Restrições",size?.[1]],["Variáveis",size?.[2]],["Coeficientes não nulos",size?.[3]],
    ["Objetivo do PL (mil R$)",field(/^Objective value\s*:[ \t]*(\S+)/mi)],
    ["Erro primal-dual do objetivo",field(/^P-D objective error\s*:[ \t]*(\S+)/mi)],
    ["Iterações de pontos interiores",field(/^(?:IPM|HiPO)[ \t]+iterations[ \t]*:[ \t]*(\d+)/mi)],
    ["Iterações simplex",field(/^Simplex[ \t]+iterations[ \t]*:[ \t]*(\d+)/mi)],
    ["Tempo informado pelo HiGHS (s)",field(/^HiGHS run time\s*:[ \t]*(\S+)/mi)]
  ].filter(([,v])=>v!=null);
}
function objetivoMilReais(highs){
  const match=[...highs.matchAll(/^Objetivo \((?:mil|x1000) R\$\):\s*([\d.e+-]+)/gmi)].at(-1);
  return match?Number(match[1]):null;
}
function summaryView(host,{start,summary,error,events,highs}){
  const last=(regex)=>[...highs.matchAll(regex)].at(-1)?.[1];
  const latestStage=highs.split(/^=== .* ===\s*$/m).at(-1);
  const end=summary?.termino || latestStage.match(/^Término:\s*(\S+)/mi)?.[1];
  const comFolgas=summary?.com_folgas ?? ((summary?.etapa ?? summary?.tentativa)==="com_folgas");
  const state=error?"Erro":comFolgas && end==="optimal"?"Ótimo com folgas":outcomes[end] || end || "Sem término registrado";
  const objective=objetivoMilReais(highs);
  const attempts=events.filter(e=>e.evento==="etapa" || e.evento==="tentativa");
  const finalStage=summary?.etapa ?? summary?.tentativa;
  const recorded=attempts.at(-1);
  const gap=last(/^Gap de convergência do PL:[ \t]*(\S+)/gmi) ??
    (recorded && "gap_convergencia" in recorded ? recorded.gap_convergencia ?? "Padrão do solver" : "Não registrado");
  host.append(statCards([["Status do despacho",state],["Etapa final",stages[finalStage] || finalStage],
    ["Violações registradas",number(summary?.violacoes)],["Objetivo · mil R$",number(objective==null?null:Number(objective))]]));
  const details=section(start?.estudo || "Dados da execução");
  const horizon=highs.match(/Horizonte:\s*([^\r\n]+)/)?.[1];
  details.append(table(["Parâmetro","Valor"],[["Solver",highs.match(/Solver:\s*(\S+)/)?.[1]],["Gap de convergência configurado",gap],["Modo",start?.modo],
    ["Sequência",start?.sequencia],["Início",start?.inicio && new Date(start.inicio).toLocaleString("pt-BR")],["Horizonte",horizon],
    ...events.filter(e=>e.evento==="custo_folgas_fisicas").map(e=>["Custo das folgas físicas (R$)",number(e.valor_rs)]),
    ...events.filter(e=>e.evento==="minimo_folgas_fisicas").map(e=>["Índice mínimo de folgas físicas",number(e.valor)])]));
  if(error)details.append(node("p",error.mensagem));
  host.append(details);
  const solver=section("Saída do solver"), metrics=solverOutput(latestStage);
  if(metrics.length)solver.append(table(["Último PL registrado","Valor"],metrics));
  if(highs.trim()){
    const log=node("details");
    log.append(node("summary","Últimas 80 linhas de highs.log"));
    log.addEventListener("toggle",()=>{
      if(log.open && !log.querySelector("pre"))log.append(node("pre",highs.trimEnd().split(/\r?\n/).slice(-80).join("\n")));
    });
    solver.append(log);
  }else solver.append(node("p","highs.log ausente ou vazio neste caso."));
  host.append(solver);
  const steps=section("Etapas de solução");
  steps.append(attempts.length?table(["Ordem","Etapa","Método de PL","Término"],attempts.map(e=>[e.numero??e.ciclo??"—",stages[e.etapa??e.tentativa]||e.etapa||e.tentativa,e.metodo_lp,outcomes[e.termino]||e.termino])):node("p","Nenhuma etapa registrada em inviab.log."));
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
      if(f.name.toLowerCase()==="uhe_modif.xlsx"){
        const r=await fetch("/api/relatorio/cadastro",f.file?{method:"POST",body:f.file}:{});
        if(!r.ok)throw Error(await r.text());const [header,...rows]=await r.json();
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
    const reportKey=f.name.toLowerCase()==="valor_agua.xlsx"?"agua":Object.keys(reports).find(k=>reports[k][1]===f.name.toLowerCase());
    if(reportKey||f.name.toLowerCase()==="uhe_modif.xlsx"||(/\.(txt|log)$/i.test(f.name)&&f.size<=8*1024**2)){
      const btn=node("button","Ver");btn.onclick=()=>{if(reportKey){report=reportKey;changeReport();}else inspect(f);};actions.append(btn);
    }
    actions.append(link);
    return [f.name,number(f.size/1024)+" KB",new Date(f.modified).toLocaleString("pt-BR"),f.modified<start?"Anterior à execução":"—",actions];
  });
  box.append(table(["Arquivo","Tamanho","Modificação","Origem temporal","Ações"],rows));host.append(box,preview);
}

const hiddenMixFields = new Set();

function renderMix(entity,start,end){
  const host=$("mix");
  host.replaceChildren(node("h2","Balanço energético"),node("small","Potência por fonte e demanda horária · MW"));
  const legend=node("fieldset",null,"mixLegend mixFilters");
  legend.append(node("legend","Componentes do gráfico"));
  const sources=[["Principal",dataA],...(selected.B?[["Referência",dataB]]:[])];
  const components=[...mixFields,["demanda","Demanda","#06234d"]].filter(([key])=>sources.some(([,d])=>d?.columns.includes(key)));
  const plots=node("div");
  function redraw(){
    plots.replaceChildren();
    const visible=components.filter(([key])=>!hiddenMixFields.has(key));
    if(!visible.length){plots.append(node("p","Selecione um componente para exibir o gráfico."));return;}
    drawMix(plots,sources,entity,start,end,visible.filter(([key])=>key!=="demanda"),!hiddenMixFields.has("demanda"));
  }
  for(const [key,name,color] of components){
    const item=node("label"),check=node("input"),marker=node("i");
    check.type="checkbox";check.checked=!hiddenMixFields.has(key);
    check.onchange=()=>{
      if(check.checked)hiddenMixFields.delete(key);else hiddenMixFields.add(key);
      redraw();
    };
    marker.style.background=color;item.append(check,marker,name);legend.append(item);
  }
  host.append(legend,plots);
  redraw();
}

function drawMix(host,sources,entity,start,end,fields,showDemand){
  const charts=sources.map(([name,d])=>{
    const rows=Object.entries(d?.groups[entity]||{}).filter(([t])=>(!start||t.slice(0,10)>=start)&&(!end||t.slice(0,10)<=end)).sort(([a],[b])=>a.localeCompare(b));
    return {name,points:rows.map(([t,row])=>{
      const get=k=>row[d.columns.indexOf(k)];
      let pos=0,neg=0;
      const layers=fields.map(([key])=>{
        const raw=get(key);
        if(raw==null)return null;
        const consumo=["folga_energia_retirada","carga_sae","consumo_bombas"].includes(key);
        const v=consumo?-raw:raw;
        const base=v>=0?pos:neg;if(v>=0)pos+=v;else neg+=v;
        return [base,base+v];
      });
      return {t,time:Date.parse(t+"Z"),layers,pos,neg,demand:showDemand?get("demanda"):null};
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

async function showObjective(s,host,token){
  const info=await execution(s);
  const exact=info.events.filter(e=>e.evento==="parcelas_objetivo").at(-1);
  let amounts=exact;
  if(!exact){
    const [thermal,balance]=await Promise.all([load(s,"termicas"),load(s,"balanco")]);
    const sumColumn=(data,key)=>{
      const index=data?.columns.indexOf(key)??-1;
      if(index<0)return null;
      let total=0,count=0;
      for(const group of Object.values(data.groups))for(const row of Object.values(group)){
        if(row[index]==null)return null;
        total+=row[index];count++;
      }
      return count?total:null;
    };
    const objective=objetivoMilReais(info.highs);
    amounts={termica:sumColumn(thermal,"custo_horario"),deficit:sumColumn(balance,"deficit")===0?0:null,
      total:objective==null?null:objective*1000,
      folgas_fisicas:info.events.filter(e=>e.evento==="custo_folgas_fisicas").at(-1)?.valor_rs};
  }
  if(token!==generation)return;
  const penalidades=[["Vertimento","vertimento"],["Turbinamento","turbinamento"],
    ["Vertimento pela turbina (equivalente)","vertimento_turbina"],["Desvios","desvio"],
    ["Movimentação SAE","movimentacao_sae"],["Intercâmbios","intercambio"],["Corte renovável","corte_renovavel"],
    ["Folgas das restrições operativas","folgas_operativas"],["Folgas físicas","folgas_fisicas"]];
  const pen=exact?penalidades.reduce((s,[,k])=>s+(amounts[k]??0),0):null;
  const money=v=>v==null?"—":number(v/1000);
  const percent=new Intl.NumberFormat("pt-BR",{style:"percent",maximumFractionDigits:4});
  const share=v=>v==null||!amounts.total?"—":percent.format(v/amounts.total);
  host.append(statCards([["Objetivo · mil R$",money(amounts.total)],["Térmicas · mil R$",money(amounts.termica)],
    ["Déficit · mil R$",money(amounts.deficit)],["Penalidades · mil R$",money(pen)]]));
  const panel=section("Composição do objetivo");
  const parts=[["Geração térmica",amounts.termica],["Contratos líquidos",amounts.contratos || 0],["Déficit",amounts.deficit],["Penalidades",pen],["Custo futuro (FCF)",amounts.custo_futuro]];
  panel.append(table(["Parcela","Valor (mil R$)","Participação"],parts.map(([k,v])=>[k,money(v),share(v)])));
  if(exact)panel.append(node("p","Diferença entre o objetivo do solver e a soma das parcelas: "+
    money(amounts.total-parts.reduce((sum,[,v])=>sum+v,0))+" mil R$."));
  else panel.append(node("p","Esta execução não registrou a decomposição completa. Os traços indicam valores indisponíveis."));
  const detail=section("Detalhamento das penalidades");
  detail.append(table(["Origem","Valor (mil R$)"],penalidades.map(([nome,k])=>[nome,money(amounts[k])])));
  host.append(panel,detail);
}

function plotFpha(times,group,columns){
  const fields=[["fpha_envoltoria_mw","Teto FPHA","#d90050","7 3"],["fph_exata_mw","FPH exata","#087761","3 3"],["ghidro","Despacho","#165c85",""]];
  const wrap=node("div"),legend=node("div",null,"mixLegend");
  const svg=(tag,attrs)=>{
    const e=document.createElementNS("http://www.w3.org/2000/svg",tag);
    for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);
    return e;
  };
  const chart=svg("svg",{viewBox:"0 0 840 180",role:"img","aria-label":"Geração despachada, produção exata e teto FPHA em MW"});
  chart.classList.add("fphaPlot");
  const first=Date.parse(times[0]+"Z"),last=Date.parse(times.at(-1)+"Z");
  const x=t=>first===last?430:64+750*(Date.parse(t+"Z")-first)/(last-first);
  const hi=Math.max(1,...times.flatMap(t=>fields.map(([key])=>group[t][columns.indexOf(key)]??0)));
  const y=v=>145-132*v/hi;
  function label(px,py,text,anchor){
    const e=svg("text",{x:px,y:py,"text-anchor":anchor});e.textContent=text;chart.append(e);
  }
  for(let i=0;i<4;i++){
    const v=i*hi/3;chart.append(svg("line",{x1:64,x2:814,y1:y(v),y2:y(v),stroke:"#dde6ee"}));
    label(56,y(v)+4,number(v),"end");
  }
  for(const [key,name,color,dash] of fields){
    const item=node("span"),mark=node("i");mark.style.background=color;item.append(mark,name);legend.append(item);
    const col=columns.indexOf(key);let path="",previous=null;
    for(const t of times){
      const v=group[t][col];if(v==null){previous=null;continue;}
      const time=Date.parse(t+"Z");
      path+=(previous===null||time-previous>3600000?"M":"L")+x(t)+","+y(v)+" ";
      chart.append(svg("circle",{cx:x(t),cy:y(v),r:2,fill:color}));previous=time;
    }
    chart.append(svg("path",{d:path,fill:"none",stroke:color,"stroke-width":2,"stroke-dasharray":dash}));
  }
  for(const t of times.filter((_,i)=>i===0||i===times.length-1||i%6===0))label(x(t),167,t.slice(11,16),"middle");
  wrap.append(legend,chart);return wrap;
}

async function showFpha(s,host,token){
  const series=await load(s,"fpha");
  const hourly=Boolean(series?.columns.includes("fpha_envoltoria_mw"));
  let cuts={},source="";
  if(hourly && fileInfo(s,"cortes_fpha_estudo.json")){
    cuts=JSON.parse(await fileText(s,"cortes_fpha_estudo.json"));source="Cortes usados neste estudo";
  }else{
    const r=await fetch("/api/cortes-fpha-projeto");
    if(r.ok){cuts=(await r.json()).usinas;source="Cortes atuais do projeto · sistema/cortes_fpha.json";}
  }
  if(token!==generation)return;
  if(!hourly)host.append(node("p","O estudo selecionado não contém séries horárias da FPHA."));
  const ids=[...new Set([...Object.keys(cuts),...Object.keys(series?.groups||{})])].sort((a,b)=>Number(a)-Number(b));
  if(!ids.length){host.append(node("p","Nenhum corte de hiperplano disponível."));return;}
  const filters=node("div",null,"filters"),units=node("select"),label=node("label","Usina hidrelétrica");
  options(units,ids,k=>plantLabel("UHE",k));label.append(units);filters.append(label);
  const day=node("select"),dayLabel=node("label","Dia de operação");dayLabel.append(day);
  if(hourly)filters.append(dayLabel);
  const content=node("div");host.append(filters,content);
  function render(){
    const id=units.value,c=cuts[id],group=series?.groups[id]||{};
    content.replaceChildren();
    if(hourly){
      const stamps=Object.keys(group).sort();
      options(day,[...new Set(stamps.map(t=>t.slice(0,10)))],k=>k.split("-").reverse().join("/"));
      const times=stamps.filter(t=>t.startsWith(day.value));
      const col=k=>series.columns.indexOf(k);
      const cols=["ghidro","fph_exata_mw","fpha_envoltoria_mw","desvio_envoltoria_mw","qtur","qlateral_fpha_m3s"];
      const box=section("Produção no ponto de operação");
      if(times.length){
        box.append(plotFpha(times,group,series.columns),table(["Hora","Despacho (MW)","FPH exata (MW)","Teto FPHA (MW)","Teto − exata (MW)","Turbinamento (m³/s)","Vazão lateral (m³/s)"],
          times.map(t=>[t.slice(11,16),...cols.map(k=>number(group[t][col(k)]))])));
      }else box.append(node("p","Sem dados horários para esta UHE."));
      content.append(box);
    }
    const panel=section("Hiperplanos");
    if(c){
      panel.append(node("p",source),statCards([["Cortes",number(c.planos.length)],["Fator de ajuste α",new Intl.NumberFormat("pt-BR",{maximumFractionDigits:6}).format(c.alfa)],
        ["Erro na grade (RMSE) · MW",number(c.rmse_grade_mw)],["Turbinamento máximo da grade · m³/s",number(c.qmax_grade)]]));
      const coef=new Intl.NumberFormat("pt-BR",{maximumSignificantDigits:7});
      panel.append(table(["Corte","Constante (MW)","Volume (MW/hm³)","Turbinamento (MW por m³/s)","Lateral (MW por m³/s)"],
        c.planos.map((row,i)=>[i+1,...row.map(x=>coef.format(x))])));
    }else panel.append(node("p","Nenhum hiperplano disponível para esta UHE."));
    content.append(panel);
  }
  day.onchange=units.onchange=render;render();
}
