"use strict";

const coresOferta = {Renovável:"#18845c", "Térmica inflexível":"#b95e25", Hidráulica:"#205fa3", Térmica:"#aa2463", Importação:"#007e90"};
const corCMO="#6034a5";

function montarOferta(hora, disponivel, dados, terminais, fatorLegado, sub) {
  const blocos = [], avisos = new Set();
  const regional=sub!=="SIN";
  let demanda = 0, demandaCompleta = true, semPreco = 0, exportado=0, recebido=0;
  function obter(rel,id,campo){
    return rel?.groups[id]?.[hora]?.[rel.columns.indexOf(campo)] ?? null;
  }
  const precoLocal=id=>obter(dados.cmo,id,"cmo") ?? obter(dados.balanco,id,"cmo");
  const cmo=regional?precoLocal(sub):null;
  if(regional && cmo==null)avisos.add("CMO local ausente neste estágio.");
  function percorrer(chave, visitar) {
    const rel = dados[chave];
    for (const [id, serie] of Object.entries(rel.groups)) {
      if(chave==="balanco" && regional && id!==sub)continue;
      const linha = serie[hora];
      if (!linha) { avisos.add("Há entidades sem registro nesta hora."); if(chave==="balanco") demandaCompleta=false; continue; }
      visitar(id, campo => linha[rel.columns.indexOf(campo)] ?? null);
    }
  }
  function bloco(tipo, nome, mw, custo) {
    if (mw == null || !Number.isFinite(mw)) { avisos.add("Há ofertas sem quantidade calculável."); return; }
    if (mw <= 0) return;
    if (custo == null || !Number.isFinite(custo)) { semPreco += mw; return; }
    blocos.push({tipo,nome,mw,custo:custo===0?0:custo});
  }
  percorrer("balanco",(id,get)=>{
    const carga=get("demanda"), bombas=get("consumo_bombas");
    if(carga==null) demandaCompleta=false;
    else demanda+=carga+(bombas??0);
    if(bombas==null) avisos.add("Consumo das bombas ausente na carga exibida.");
    const ren=get("ren"), corte=get("curtail");
    bloco("Renovável",markets[id] || id,disponivel ? (ren==null || corte==null ? null : ren+corte) : ren,0);
  });
  percorrer("termicas",(id,get)=>{
    if(regional && dados.termicas.submercados[id]==null){avisos.add("Há UTEs sem submercado identificado.");return;}
    if(regional && String(dados.termicas.submercados[id])!==sub)return;
    const mw=get(disponivel?"disponibilidade":"geracao"), nome=plantLabel("UTE",id);
    if(mw==null){bloco("Térmica",nome,null,null);return;}
    const base=Math.max(0,Math.min(mw,get("inflexibilidade")??0));
    bloco("Térmica inflexível",nome,base,0);
    bloco("Térmica",nome,mw-base,get("cvu"));
  });
  // Relatórios antigos trazem a geração por UHE e o total hidráulico regional.
  // Se há uma única UHE compartilhada, a diferença determina sua parcela exata.
  let residual=obter(dados.balanco,sub,"gh"), compartilhadas=0;
  if(regional && !disponivel && dados.partilhas){
    for(const id of Object.keys(dados.hidro.groups)){
      const partes=dados.partilhas[id], gh=obter(dados.hidro,id,"ghidro");
      if(!partes && gh!==0){residual=null;break;}
      if(!partes?.[sub])continue;
      if(Object.keys(partes).length>1)compartilhadas++;
      else if(gh==null)residual=null;
      else if(residual!=null)residual-=gh;
    }
  }
  percorrer("hidro",(id,get)=>{
    const q=get("qtur"), gh=get("ghidro"), exata=get("fph_exata_mw");
    const rho=get("produtibilidade_mw_por_m3s") ?? (q>0 && (exata??gh)!=null ? (exata??gh)/q : null);
    const qmax=get("qmax_eng");
    let mw=disponivel ? get("capacidade_hidro_mw") ?? (qmax!=null && rho>0 ? rho*qmax : null) : gh;
    if(regional){
      const unico=dados.hidro.submercados?.[id];
      if(unico!=null){
        if(String(unico)!==sub)return;
      }else if(dados.partilhas){
        const partes=dados.partilhas[id];
        if(!partes){if(mw>0)avisos.add("Há UHEs sem submercado identificado.");return;}
        if(!partes[sub])return;
        if(Object.keys(partes).length>1 && mw!=null){
          if(!disponivel && compartilhadas===1 && residual!=null && residual>=-1e-5 && residual<=mw+1e-5){
            mw=Math.max(0,Math.min(mw,residual));
          }else{
            mw*=partes[sub];
            avisos.add("UHE compartilhada em relatório antigo: repartição estimada pela potência instalada dos grupos.");
          }
        }
      }else{
        mw=get((disponivel?"capacidade_sub_":"geracao_sub_")+sub);
        if(mw==null)return;
      }
    }
    let valor=get("agua_oportunidade_rs_hm3");
    if(!dados.hidro.columns.includes("agua_oportunidade_rs_hm3")){
      const meta=terminais.get(id), fator=meta?.fator ?? fatorLegado;
      if(meta?.valor!=null && (fator || meta.valor===0)) valor=-meta.valor*(fator||1);
    }
    bloco("Hidráulica",plantLabel("UHE",id),mw,rho>0 && valor!=null ? valor*0.0036/rho : null);
  });
  if(regional && dados.intercambio){
    for(const [fluxo,serie] of Object.entries(dados.intercambio.groups)){
      const par=fluxo.match(/^\(\s*(\d+)\s*,\s*(\d+)\s*\)$/);
      if(!par){avisos.add("Há intercâmbios com origem ou destino não identificado.");demandaCompleta=false;continue;}
      const [,origem,destino]=par;
      if(origem!==sub && destino!==sub)continue;
      const mw=serie[hora]?.[dados.intercambio.columns.indexOf("valor")];
      if(!Number.isFinite(mw)){avisos.add("Há intercâmbios sem medição neste estágio.");if(origem===sub)demandaCompleta=false;continue;}
      if(mw<=0 || origem===destino)continue;
      if(origem===sub){exportado+=mw;continue;}
      recebido+=mw;
      const preco=precoLocal(origem);
      if(preco==null)avisos.add("CMO de origem ausente: "+(markets[origem]||origem)+".");
      bloco("Importação",(markets[origem]||origem)+" → "+(markets[sub]||sub),mw,preco);
    }
    demanda+=exportado;
  }else if(regional){
    avisos.add("Relatório de intercâmbio ausente. Fluxos recebidos e enviados indisponíveis.");
    demandaCompleta=false;
  }
  blocos.sort((a,b)=>a.custo-b.custo || a.nome.localeCompare(b.nome,"pt-BR",{numeric:true}));
  let acumulado=0, marginal=null;
  for(const b of blocos){
    b.inicio=acumulado; acumulado+=b.mw; b.fim=acumulado;
    if(demandaCompleta && demanda>0 && !marginal && demanda<=acumulado) marginal=b;
  }
  if(semPreco>0) avisos.add(number(semPreco)+" MW de oferta sem preço disponível.");
  return {blocos,demanda:demandaCompleta?demanda:null,marginal,acumulado,cmo,exportado,recebido,avisos:[...avisos]};
}

function desenharOferta(canvas, curva) {
  const w=canvas.clientWidth,h=canvas.clientHeight;
  if(!w || !h)return;
  const dpr=window.devicePixelRatio||1;
  canvas.width=w*dpr; canvas.height=h*dpr;
  const ctx=canvas.getContext("2d");ctx.scale(dpr,dpr);
  const {blocos,demanda,acumulado,marginal}=curva;
  const l=65,r=w-20,t=34,b=h-48;
  const xmax=Math.max(acumulado,demanda??0,1)*1.04;
  const ymin=Math.min(0,blocos[0]?.custo??0,curva.cmo??0), ymax=Math.max(0,blocos.at(-1)?.custo??0,curva.cmo??0);
  const range=ymax-ymin||1;
  const x=v=>l+v/xmax*(r-l), y=v=>b-(v-ymin+range*.04)/(range*1.1)*(b-t);
  function linha(x1,y1,x2,y2,cor,largura=1){
    ctx.strokeStyle=cor;ctx.lineWidth=largura;ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.stroke();
  }
  const abreviar=new Intl.NumberFormat("pt-BR",{notation:"compact",maximumFractionDigits:1});
  ctx.font="12px Segoe UI, sans-serif";ctx.fillStyle="#334d62";
  ctx.fillText("Custo (R$/MWh)",8,16);
  ctx.textAlign="right";
  for(let i=0;i<=4;i++){
    const v=ymin+range*i/4;
    linha(l,y(v),r,y(v),"#dbe5ec");ctx.fillText(abreviar.format(v),l-6,y(v)+4);
  }
  ctx.textAlign="center";
  for(let i=0;i<=4;i++){const v=xmax*i/4;ctx.fillText(abreviar.format(v),x(v),b+18);}
  ctx.fillText("Oferta acumulada (MW)",(l+r)/2,h-6);
  let anterior=null;
  for(const s of blocos){
    if(anterior!=null)linha(x(s.inicio),y(anterior),x(s.inicio),y(s.custo),coresOferta[s.tipo]);
    linha(x(s.inicio),y(s.custo),x(s.fim),y(s.custo),coresOferta[s.tipo],3);
    anterior=s.custo;
  }
  if(demanda!=null){
    ctx.setLineDash([5,4]);linha(x(demanda),t,x(demanda),b,"#bd3748",2);
    if(marginal)linha(l,y(marginal.custo),x(demanda),y(marginal.custo),"#334d62");
    ctx.setLineDash([]);ctx.fillStyle="#bd3748";ctx.textAlign= x(demanda)>w/2?"right":"left";
    ctx.fillText("Demanda",x(demanda),t-5);
    if(marginal){ctx.beginPath();ctx.arc(x(demanda),y(marginal.custo),4,0,2*Math.PI);ctx.fill();}
  }
  if(curva.cmo!=null){
    ctx.setLineDash([9,4]);linha(l,y(curva.cmo),r,y(curva.cmo),corCMO,2.5);ctx.setLineDash([]);
    ctx.fillStyle=corCMO;ctx.textAlign="right";ctx.fillText("CMO "+number(curva.cmo)+" R$/MWh",r,y(curva.cmo)-5);
  }
}

async function mostrarOferta(estudo,host,token){
  const [balanco,hidro,termicas,cmo,intercambio]=await Promise.all(["balanco","hidro","termicas","cmo","intercambio"].map(k=>load(estudo,k)));
  if(token!==generation)return;
  if(!balanco || !hidro || !termicas)throw Error("A curva requer balanco_submercado.xlsx, hidro.xlsx e termicas.xlsx na pasta do estudo.");
  const dados={balanco,hidro,termicas,cmo,intercambio}, terminais=new Map(), fontes=[];
  if(!termicas.submercados){
    dados.termicas={...termicas,submercados:await readInput("submercados-termicas")};
    fontes.push("Térmicas associadas pelo cadastro atual do projeto.");
  }
  if(!hidro.submercados){
    const cad=fileInfo(estudo,"uhe_modif.xlsx");
    const resp=cad?await fetch("/api/relatorio/cadastro",cad.file?{method:"POST",body:cad.file}:{}):await fetch("/api/cadastro-uhe");
    if(!resp.ok)throw Error(await resp.text());
    const [cols,...rows]=await resp.json();
    dados.partilhas={};
    for(const row of rows){
      const get=k=>row[cols.indexOf(k)], id=get(cad?"UHE":"COD"), potencias={};
      let total=0;
      for(let g=1;g<=5;g++){
        const s=get("SUB_MAQ"+g),p=get("MAQ"+g)*get("POTEF"+g);
        if(s>0 && p>0){potencias[s]=(potencias[s]||0)+p;total+=p;}
      }
      if(total>0)dados.partilhas[id]=Object.fromEntries(Object.entries(potencias).map(([s,p])=>[s,p/total]));
    }
    fontes.push(cad?"Grupos hidráulicos associados pelo cadastro do caso.":"Grupos hidráulicos associados pelo cadastro atual do projeto.");
  }
  if(token!==generation)return;
  const legado=!hidro.columns.includes("agua_oportunidade_rs_hm3"), arquivo=fileInfo(estudo,"valor_agua.xlsx");
  if(legado && arquivo){
    const resp=await fetch("/api/relatorio/agua",arquivo.file?{method:"POST",body:arquivo.file}:{});
    if(!resp.ok)throw Error(await resp.text());
    const [cab=[],...rows]=await resp.json();
    if(token!==generation)return;
    for(const row of rows){
      const unidade=row[cab.indexOf("unidade_marginal")];
      terminais.set(String(row[cab.indexOf("uhe")]),{valor:row[cab.indexOf("valor_agua")],
        fator:unidade==="R$/hm³"?1:unidade==="mil R$/hm³"?1000:null});
    }
  }
  const horas=[...new Set(Object.values(balanco.groups).flatMap(s=>Object.keys(s)))].sort();
  if(!horas.length)throw Error("O balanço não contém estágios horários.");
  const painel=section("Curva de oferta e demanda"), filtros=node("div",null,"filters");
  if(legado && arquivo && arquivo.modified < Date.parse(estudo.inicio)){
    painel.append(node("p","A planilha de valor da água é anterior à execução registrada. Confira a origem dos valores usados na aproximação."));
  }
  function seletor(rotulo,opcoes){
    const label=node("label",rotulo),select=node("select");
    for(const [texto,valor] of opcoes)select.add(new Option(texto,valor));
    label.append(select);filtros.append(label);return select;
  }
  const regioes=Object.keys(balanco.groups);
  const mercado=seletor("Submercado",[...regioes.map(s=>[markets[s]||"Submercado "+s,s]),["SIN · Todos os submercados","SIN"]]);
  const hora=seletor("Estágio horário",horas.map(t=>[dateText(t),t]));
  const modo=seletor("Oferta",[["Capacidade estimada","capacidade"],["Geração despachada","geracao"]]);
  let unidade;
  if([...terminais.values()].some(v=>v.fator==null))unidade=seletor("Unidade do arquivo de valor da água",
    [["Não identificada","0"],["R$/hm³","1"],["mil R$/hm³","1000"]]);
  const resumo=node("div"),plot=node("div",null,"plot"),canvas=node("canvas");
  canvas.setAttribute("aria-label","Curva de oferta por custo crescente e demanda do estágio. Valores na tabela.");
  plot.append(canvas);
  const legenda=node("div",null,"supplyLegend");
  for(const [tipo,cor] of Object.entries(coresOferta)){
    const item=node("span"),marca=node("i");marca.style.background=cor;item.append(marca,tipo);legenda.append(item);
  }
  const nota=node("p"),detalhe=section("Blocos em ordem de custo");
  const lista=node("div");detalhe.append(lista);
  painel.append(filtros,resumo,plot,legenda,nota);
  painel.append(node("p",legado?"Hidráulicas com dados antigos usam o valor da meta terminal como aproximação para todas as horas. A produtibilidade é calculada pela geração e pela vazão turbinada quando o relatório não a informa.":"O custo hidráulico usa a diferença de valor da água entre origem e jusante, considerando o tempo de viagem, e a produtibilidade da UHE na hora selecionada."));
  painel.append(node("p","Renováveis e térmicas inflexíveis entram a custo incremental zero. Na curva regional, os recebimentos entram pelo fluxo despachado e pelo CMO da origem na hora. A demanda inclui carga, bombeamento e exportações."));
  host.append(painel,detalhe);
  let curva;
  function atualizar(){
    curva=montarOferta(hora.value,modo.value==="capacidade",dados,terminais,Number(unidade?.value||0),mercado.value);
    const {demanda,marginal,acumulado,avisos,blocos}=curva;
    resumo.replaceChildren(statCards([["Demanda (MW)",number(demanda)],["Oferta com preço (MW)",number(acumulado)],
      ...(mercado.value==="SIN"?[]:[["Recebido (MW)",intercambio?number(curva.recebido):"—"],["Exportado (MW)",intercambio?number(curva.exportado):"—"],["CMO local (R$/MWh)",number(curva.cmo)]]),
      ["Bloco no cruzamento (R$/MWh)",marginal?number(marginal.custo):"—"]]));
    nota.textContent=[...avisos,...(!marginal && demanda>0?["A oferta com preço não alcança a demanda."]:[]),...(mercado.value==="SIN"?[]:fontes)].join(" ");
    lista.replaceChildren(table(["Fonte","Usina / submercado","Bloco (MW)","Acumulado (MW)","Custo (R$/MWh)"],
      blocos.map(b=>[b.tipo,b.nome,number(b.mw),number(b.fim),number(b.custo)])));
    desenharOferta(canvas,curva);
  }
  filtros.onchange=atualizar;atualizar();
  const observer=new ResizeObserver(()=>desenharOferta(canvas,curva));observer.observe(plot);
  const remover=new MutationObserver(()=>{if(!plot.isConnected){observer.disconnect();remover.disconnect();}});
  remover.observe(host,{childList:true});
}
