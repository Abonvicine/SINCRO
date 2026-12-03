"use strict";

async function lerCascata(estudo){
  const caminhos=await fileText(estudo,"cascatas.txt");
  if(!caminhos.trim())throw Error("O arquivo cascatas.txt não está disponível neste caso.");
  const cadastro=fileInfo(estudo,"uhe_modif.xlsx");
  const resposta=cadastro
    ? await fetch("/api/relatorio/cadastro",cadastro.file?{method:"POST",body:cadastro.file}:{})
    : await fetch("/api/cadastro-uhe");
  if(!resposta.ok)throw Error(await resposta.text());
  const [campos,...linhas]=await resposta.json();
  const chave=cadastro?"UHE":"COD";
  if(![chave,"VOLMIN","VOLMAX"].every(k=>campos.includes(k)))throw Error("Cadastro sem código ou limites de volume.");
  const registros=new Map();
  for(const linha of linhas){
    const registro=Object.fromEntries(campos.map((k,i)=>[k,linha[i]]));
    registros.set(Number(registro[chave]),registro);
  }
  const usinas=new Map();
  for(const linha of caminhos.split(/\r?\n/)){
    if(!linha.trim() || /^\s*\d+:\s*$/.test(linha))continue;
    let anterior=null;
    for(const trecho of linha.split(">")){
      const par=trecho.trim().match(/^(.+?)\s*\((\d+(?:\.0+)?)\)$/);
      if(!par)throw Error("Trecho inválido em cascatas.txt: "+trecho);
      const id=Number(par[2]);
      if(!usinas.has(id)){
        const registro=registros.get(id);
        const min=registro?.VOLMIN,max=registro?.VOLMAX;
        const tipo=!Number.isFinite(min)||!Number.isFinite(max)||max<min?"indefinida":max>min?"reservatorio":"fio";
        usinas.set(id,{id,nome:par[1].trim(),tipo,min,max,registro,montantes:[],jusante:null});
      }
      const atual=usinas.get(id);
      if(anterior && anterior.jusante!==atual){
        if(anterior.jusante)throw Error("Jusantes divergentes para a UHE "+anterior.id);
        anterior.jusante=atual;atual.montantes.push(anterior);
      }
      anterior=atual;
    }
  }
  const finais=[...usinas.values()].filter(u=>!u.jusante);
  // Cada afluente ocupa uma faixa própria. O encontro dos ramos define a posição da jusante.
  for(const fim of finais){
    let faixa=0;
    function posicionar(u,distancia){
      u.fim=fim;u.distancia=distancia;
      u.montantes.sort((a,b)=>a.id-b.id).forEach(a=>posicionar(a,distancia+1));
      u.faixa=u.montantes.length?(u.montantes[0].faixa+u.montantes.at(-1).faixa)/2:faixa++;
    }
    posicionar(fim,0);
  }
  if(!usinas.size || [...usinas.values()].some(u=>!u.fim))throw Error("Cascata vazia ou com ciclo em cascatas.txt.");
  return {usinas,finais,fonte:cadastro?"uhe_modif.xlsx do caso":"sistema/cadastro_uhe.yaml atual do projeto"};
}

async function mostrarCascata(estudo,host,token){
  if(!estudo.cache.has("cascata")){
    const leitura=lerCascata(estudo);estudo.cache.set("cascata",leitura);
    leitura.catch(()=>estudo.cache.delete("cascata"));
  }
  const {usinas,finais,fonte}=await estudo.cache.get("cascata");
  if(token!==generation)return;
  const todas=[...usinas.values()], rotulo=u=>u.nome+" ("+u.id+")";
  const box=section("Cascata hidráulica"), filtros=node("div",null,"filters");
  const seletor=node("select"), busca=node("select"), legenda=node("div",null,"cascadeLegend");
  const viewport=node("div",null,"cascadeViewport"),info=node("p"),descricao=node("small");
  const layout=node("div",null,"cascadeLayout"), ficha=node("section",null,"cascadeFicha");
  const titulo=node("h3"), origem=node("small",fonte), campos=node("div");
  ficha.append(titulo,origem,info,campos);
  layout.append(viewport,ficha);
  viewport.tabIndex=0;viewport.setAttribute("aria-label","Diagrama com rolagem horizontal e vertical");
  info.setAttribute("aria-live","polite");
  const tipos={fio:"Fio d’água",reservatorio:"Com reservatório",indefinida:"Volume não definido"};
  for(const [tipo,nome] of Object.entries(tipos)){
    if(tipo==="indefinida" && !todas.some(u=>u.tipo===tipo))continue;
    const item=node("span");item.append(node("i",null,"forma "+tipo),nome);legenda.append(item);
  }
  finais.sort((a,b)=>a.id-b.id);
  for(const fim of finais){
    const n=todas.filter(u=>u.fim===fim).length;
    seletor.add(new Option(rotulo(fim)+" · "+n+(n===1?" usina":" usinas"),fim.id));
  }
  busca.add(new Option("Selecionar por nome ou código",""));
  todas.sort((a,b)=>a.nome.localeCompare(b.nome,"pt-BR")).forEach(u=>busca.add(new Option(rotulo(u),u.id)));
  for(const [nome,controle] of [["Usina final da cascata",seletor],["Localizar usina",busca]]){
    const label=node("label",nome);label.append(controle);filtros.append(label);
  }
  const svgEl=(tag,attrs={})=>{
    const el=document.createElementNS("http://www.w3.org/2000/svg",tag);
    for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);return el;
  };
  function destacar(u,mover){
    busca.value=String(u.id);
    const grupos=viewport.querySelectorAll("g[data-uhe]");
    for(const g of grupos){
      const ativa=g.dataset.uhe===String(u.id);g.classList.toggle("selecionada",ativa);
      g.setAttribute("aria-pressed",String(ativa));
      if(ativa && mover){
        const area=viewport.getBoundingClientRect(),pos=g.getBoundingClientRect();
        viewport.scrollLeft+=pos.left-area.left-(viewport.clientWidth-pos.width)/2;
        viewport.scrollTop+=pos.top-area.top-(viewport.clientHeight-pos.height)/2;
      }
    }
    info.textContent=rotulo(u)+" · "+tipos[u.tipo]+(u.tipo==="indefinida"?"":" · Volume útil: "+number(u.max-u.min)+" hm³")
      +" · Jusante: "+(u.jusante?rotulo(u.jusante):"fim da cascata");
    titulo.textContent="Cadastro · "+rotulo(u);
    const dados=Object.entries(u.registro||{}).map(([k,v])=>[k,typeof v==="string"?v.trim()||"—":v]);
    campos.replaceChildren(dados.length?table(["Campo","Valor cadastrado"],dados):node("p","UHE ausente no cadastro disponível."));
  }
  function desenhar(){
    const fim=usinas.get(Number(seletor.value)), grupo=todas.filter(u=>u.fim===fim);
    const prof=Math.max(...grupo.map(u=>u.distancia)), faixas=Math.max(...grupo.map(u=>u.faixa));
    const dx=195,dy=74,x=u=>22+u.faixa*dx,y=u=>26+(prof-u.distancia)*dy;
    const svg=svgEl("svg",{width:(faixas+1)*dx,height:55+prof*dy,role:"group","aria-label":"Cascata até "+fim.nome});
    const defs=svgEl("defs"),marker=svgEl("marker",{id:"setaJusante",viewBox:"0 0 8 8",refX:7,refY:4,markerWidth:6,markerHeight:6,orient:"auto"});
    marker.append(svgEl("path",{d:"M0 0 L8 4 L0 8 Z",fill:"#65839d"}));defs.append(marker);svg.append(defs);
    for(const u of grupo){
      const j=u.jusante;if(!j)continue;
      const a=y(u)+14,b=y(j)-14,centro=(a+b)/2;
      svg.append(svgEl("path",{d:"M "+x(u)+" "+a+" C "+x(u)+" "+centro+" "+x(j)+" "+centro+" "+x(j)+" "+b,
        fill:"none",stroke:"#65839d","stroke-width":1.5,"marker-end":"url(#setaJusante)"}));
    }
    for(const u of grupo){
      const g=svgEl("g",{transform:"translate("+x(u)+" "+y(u)+")","data-uhe":u.id,class:u.tipo,tabindex:0,role:"button","aria-label":rotulo(u)+" · "+tipos[u.tipo]});
      const shape=u.tipo==="fio"?svgEl("circle",{r:10}):u.tipo==="reservatorio"?svgEl("polygon",{points:"-12,-9 12,-9 0,12"}):svgEl("rect",{x:-8,y:-8,width:16,height:16});
      const label=svgEl("text",{x:17,y:4});label.textContent=rotulo(u);
      g.append(shape,label);g.onclick=()=>destacar(u,false);
      g.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();destacar(u,false);}};svg.append(g);
    }
    viewport.replaceChildren(svg);viewport.scrollTo(0,0);busca.value="";info.textContent="";
  }
  seletor.onchange=()=>{desenhar();destacar(usinas.get(Number(seletor.value)),true);};
  busca.onchange=()=>{
    const u=usinas.get(Number(busca.value));if(!u)return;
    if(seletor.value!==String(u.fim.id)){seletor.value=String(u.fim.id);desenhar();}
    destacar(u,true);
  };
  descricao.textContent="As setas apontam para jusante. A classificação usa o volume útil de "+fonte+
    ": zero para fio d’água e positivo para reservatório.";
  box.append(filtros,legenda,layout,descricao);host.append(box);
  // Abrir na cascata da primeira UHE do cadastro, inclusive quando ela for isolada.
  const primeira=usinas.get(Math.min(...usinas.keys()));
  seletor.value=String(primeira.fim.id);desenhar();destacar(primeira,true);
}
