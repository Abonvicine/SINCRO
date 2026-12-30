"use strict";

const canais={
  bomba:{nome:"Bombeamento",cor:"#7243b5",traco:"8 4"},
  desvio:{nome:"Canal de desvio",cor:"#ae530b",traco:"3 4"}
};

async function lerLigacoes(estudo,usinas,cadastro,salva){
  let bombas={},desvios={},inicio="",fonte="";
  if(salva){
    ({bombas,desvios,inicio}=salva);
    fonte="Ligações do estudo";
  }else{
    // Pastas importadas não devem herdar as bombas do servidor local.
    if(!estudo.files){
      const r=await fetch("/api/bombas");
      if(r.ok){bombas=await r.json();fonte="Bombas do projeto atual";}
    }
    if(!fonte)fonte="Bombeamento indisponível nesta saída";
    if(cadastro || !estudo.files){
      for(const u of usinas.values()){
        const d=u.registro;
        if(d?.DESVIO)desvios[u.id]=[["",d.DESVIO,d.QDESMAX]];
      }
    }else fonte="Saída sem cadastro de ligações";
  }
  const datas=new Set([inicio]);
  for(const mudancas of Object.values(desvios))for(const [data] of mudancas)datas.add(data);
  function vigentes(data){
    const lista=[];
    function ligar(tipo,a,b,min,max,nome){
      const de=usinas.get(Number(a)),para=usinas.get(Number(b));
      if(de && para)lista.push({tipo,de,para,min,max,nome});
    }
    for(const [id,b] of Object.entries(bombas))ligar("bomba",id,b.JUSANTE,b.QMIN,b.QMAX,b.NOME);
    for(const [id,mudancas] of Object.entries(desvios)){
      const atual=mudancas.filter(m=>m[0]<=data).at(-1);
      if(atual?.[1])ligar("desvio",id,atual[1],null,atual[2]);
    }
    return lista;
  }
  return {fonte,datas:[...datas].sort(),vigentes};
}

async function lerCascata(estudo){
  const caminhos=await fileText(estudo,"cascatas.txt");
  if(!caminhos.trim())throw Error("O arquivo cascatas.txt não está disponível neste caso.");
  const cadastro=fileInfo(estudo,"uhe_modif.xlsx");
  const arquivo="ligacoes_hidraulicas.json";
  const salva=fileInfo(estudo,arquivo)?JSON.parse(await fileText(estudo,arquivo)):null;
  const registros=new Map();
  let fonte=cadastro?"uhe_modif.xlsx do caso":"sistema/cadastro_uhe.yaml atual do projeto";
  const resposta=cadastro
    ? await fetch("/api/relatorio/cadastro",cadastro.file?{method:"POST",body:cadastro.file}:{})
    : estudo.files?null:await fetch("/api/cadastro-uhe");
  if(resposta?.ok){
    const [campos,...linhas]=await resposta.json();
    const chave=cadastro?"UHE":"COD";
    if(![chave,"VOLMIN","VOLMAX"].every(k=>campos.includes(k)))throw Error("Cadastro sem código ou limites de volume.");
    for(const linha of linhas){
      const registro=Object.fromEntries(campos.map((k,i)=>[k,linha[i]]));
      registros.set(Number(registro[chave]),registro);
    }
  }else if(cadastro){
    throw Error(await resposta.text());
  }else{
    fonte=salva?.volumes?"Volumes iniciais do estudo":"Cadastro indisponível";
    for(const [id,[VOLMIN,VOLMAX]] of Object.entries(salva?.volumes||{})){
      registros.set(Number(id),{VOLMIN,VOLMAX});
    }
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
        const [min,max]=salva?.volumes?.[id]||[registro?.VOLMIN,registro?.VOLMAX];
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
  const rede=await lerLigacoes(estudo,usinas,cadastro,salva);
  return {usinas,finais,rede,fonte:cadastro?"uhe_modif.xlsx do caso":"sistema/cadastro_uhe.yaml atual do projeto"};
}

async function mostrarCascata(estudo,host,token){
  if(!estudo.cache.has("cascata")){
    const leitura=lerCascata(estudo);estudo.cache.set("cascata",leitura);
    leitura.catch(()=>estudo.cache.delete("cascata"));
  }
  const {usinas,finais,rede,fonte}=await estudo.cache.get("cascata");
  if(token!==generation)return;
  const todas=[...usinas.values()], rotulo=u=>u.nome+" ("+u.id+")";
  const box=section("Cascata hidráulica"), filtros=node("div",null,"filters cascadeFilters");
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
  const ligacoes=node("div",null,"cascadeLinks"),vigencia=node("select"),atalho=node("select");
  ficha.insertBefore(ligacoes,campos);
  for(const data of rede.datas){
    const [dia,hora]=data.split("T");
    vigencia.add(new Option(dia.split("-").reverse().join("/")+" "+hora,data));
  }
  let links=[],visiveis=new Set(Object.keys(canais));
  const resumo=l=>{
    const faixa=Number.isFinite(l.max)?(Number.isFinite(l.min)?number(l.min)+" a ":"até ")+number(l.max)+" m³/s":"";
    return [canais[l.tipo].nome,l.nome,faixa].filter(Boolean).join(" · ");
  };
  function ir(u){
    if(seletor.value!==String(u.fim.id)){seletor.value=String(u.fim.id);desenhar();}
    destacar(u,true);
  }
  function atualizar(){
    links=rede.vigentes(vigencia.value);
    atalho.replaceChildren(new Option("Localizar ligação ("+links.length+")",""));
    links.forEach((l,i)=>atalho.add(new Option(canais[l.tipo].nome+" · "+rotulo(l.de)+" → "+rotulo(l.para),i)));
    atalho.disabled=!links.length;
  }
  atualizar();
  atalho.onchange=()=>{
    if(atalho.value==="")return;
    const l=links[Number(atalho.value)];
    if(!visiveis.has(l.tipo))legenda.querySelector("[data-tipo='"+l.tipo+"']").click();
    ir(l.de);atalho.value="";
  };
  vigencia.onchange=()=>{
    const u=usinas.get(Number(busca.value));
    atualizar();desenhar();destacar(u,true);
  };
  legenda.append(node("span","→  Jusante natural"));
  for(const [tipo,c] of Object.entries(canais)){
    const botao=node("button",c.nome);
    botao.type="button";botao.dataset.tipo=tipo;botao.style.color=c.cor;
    botao.setAttribute("aria-pressed","true");
    botao.onclick=()=>{
      if(visiveis.has(tipo))visiveis.delete(tipo);else visiveis.add(tipo);
      botao.setAttribute("aria-pressed",String(visiveis.has(tipo)));
      const u=usinas.get(Number(busca.value));
      desenhar();destacar(u,true);
    };
    legenda.append(botao);
  }
  const extras=[["Transferências",atalho]];
  if(rede.datas.length>1)extras.push(["Desvios vigentes a partir de",vigencia]);
  for(const [nome,controle] of extras){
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
    ligacoes.replaceChildren();
    for(const l of links){
      if(l.de!==u && l.para!==u)continue;
      const saida=l.de===u, outra=saida?l.para:l.de;
      const btn=node("button");
      btn.type="button";btn.style.setProperty("--canal",canais[l.tipo].cor);
      btn.append(node("strong",resumo(l)),node("span",(saida?"Envia para ":"Recebe de ")+rotulo(outra)));
      btn.title="Ir para "+rotulo(outra);btn.onclick=()=>ir(outra);ligacoes.append(btn);
    }
    for(const linha of viewport.querySelectorAll("[data-ligacao]")){
      linha.classList.toggle("ativa",linha.dataset.ligacao.split(",").includes(String(u.id)));
    }
    const dados=Object.entries(u.registro||{}).map(([k,v])=>[k,typeof v==="string"?v.trim()||"—":v]);
    campos.replaceChildren(dados.length?table(["Campo","Valor cadastrado"],dados):node("p","UHE ausente no cadastro disponível."));
  }
  function desenhar(){
    const fim=usinas.get(Number(seletor.value)), grupo=todas.filter(u=>u.fim===fim);
    const prof=Math.max(...grupo.map(u=>u.distancia)), faixas=Math.max(...grupo.map(u=>u.faixa));
    const locais=links.filter(l=>visiveis.has(l.tipo) && (l.de.fim===fim || l.para.fim===fim));
    const externos=new Map(),extras=new Map();
    for(const l of locais){
      if(l.de.fim===l.para.fim)continue;
      const u=l.de.fim===fim?l.de:l.para, outra=u===l.de?l.para:l.de;
      if(!extras.has(u))extras.set(u,new Set());
      const destinos=extras.get(u);
      const novo=!destinos.has(outra);
      destinos.add(outra);
      externos.set(l,{ordem:[...destinos].indexOf(outra),novo});
    }
    const dx=242,x=u=>72+u.faixa*dx, alturas=[];
    let altura=48;
    for(let i=prof;i>=0;i--){
      alturas[i]=altura;
      const n=Math.max(0,...grupo.filter(u=>u.distancia===i).map(u=>extras.get(u)?.size||0));
      altura+=82+n*32;
    }
    const y=u=>alturas[u.distancia];
    // Separa as pontas inclusive em canais paralelos e fluxos em sentidos opostos.
    function porta(u,l){
      const sentido=k=>k.de===u?k.para:k.de;
      const altura=k=>externos.has(k)?y(u)+33+32*externos.get(k).ordem:y(sentido(k));
      const incidentes=locais.filter(k=>k.de===u||k.para===u).sort((a,b)=>altura(a)-altura(b));
      return y(u)+(incidentes.indexOf(l)-(incidentes.length-1)/2)*Math.min(11,30/Math.max(1,incidentes.length-1));
    }
    const svg=svgEl("svg",{width:(faixas+1)*dx+24,height:altura-38,role:"group","aria-label":"Cascata até "+fim.nome});
    const defs=svgEl("defs"),marker=svgEl("marker",{id:"setaJusante",viewBox:"0 0 8 8",refX:7,refY:4,markerWidth:6,markerHeight:6,orient:"auto"});
    marker.append(svgEl("path",{d:"M0 0 L8 4 L0 8 Z",fill:"#65839d"}));defs.append(marker);svg.append(defs);
    for(const u of grupo){
      const j=u.jusante;if(!j)continue;
      const a=y(u)+14,b=y(j)-14,centro=(a+b)/2;
      svg.append(svgEl("path",{d:"M "+x(u)+" "+a+" C "+x(u)+" "+centro+" "+x(j)+" "+centro+" "+x(j)+" "+b,
        fill:"none",stroke:"#65839d","stroke-width":1.5,"marker-end":"url(#setaJusante)"}));
    }
    for(const [tipo,c] of Object.entries(canais)){
      const seta=svgEl("marker",{id:"seta-"+tipo,viewBox:"0 0 8 8",refX:7,refY:4,markerWidth:5,markerHeight:5,orient:"auto"});
      seta.append(svgEl("path",{d:"M0 0 L8 4 L0 8 Z",fill:c.cor}));defs.append(seta);
    }
    for(const l of locais){
      const {de,para,tipo}=l,c=canais[tipo],recuo=tipo==="bomba"?32:56;
      const texto=resumo(l)+" · "+rotulo(de)+" → "+rotulo(para);
      let d;
      if(externos.has(l)){
        // A outra ponta pertence a uma árvore natural diferente.
        const sai=de.fim===fim,u=sai?de:para,outra=sai?para:de;
        const {ordem,novo}=externos.get(l);
        const a=x(u),h=y(u)+33+32*ordem;
        const par=locais.some(k=>k.de===para && k.para===de);
        const lateral=h+(par?(sai?6:-6):0);
        const local=(a-15)+" "+porta(u,l),fora=(a+12)+" "+lateral;
        d=sai?"M "+local+" H "+(a-recuo)+" V "+lateral+" H "+(a+12)
             :"M "+fora+" H "+(a-recuo)+" V "+porta(u,l)+" H "+(a-15);
        if(novo){
          const g=svgEl("g",{transform:"translate("+(a+26)+" "+h+")",role:"button",tabindex:0,
            "aria-label":"Abrir cascata de "+rotulo(outra),class:"externa"});
          const label=svgEl("text",{x:0,y:4});label.textContent=rotulo(outra)+" ↗";
          g.append(svgEl("rect",{x:-10,y:-12,width:177,height:24,rx:6,fill:"white",stroke:par?"#65839d":c.cor}),label);
          g.onclick=()=>ir(outra);
          g.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();ir(outra);}};
          svg.append(g);
        }
      }else{
        const a=x(de)-recuo,b=x(para)-recuo;
        const h=Math.max(y(de),y(para))-(tipo==="bomba"?27:40);
        d="M "+(x(de)-15)+" "+porta(de,l)+" H "+a+" V "+h+" H "+b+" V "+porta(para,l)+" H "+(x(para)-15);
      }
      const linha=svgEl("path",{d,fill:"none",stroke:c.cor,"stroke-dasharray":c.traco,
        "stroke-linejoin":"round","marker-end":"url(#seta-"+tipo+")","data-ligacao":[de.id,para.id]});
      const dica=svgEl("title");dica.textContent=texto;linha.append(dica);svg.append(linha);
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
  busca.onchange=()=>{const u=usinas.get(Number(busca.value));if(u)ir(u);};
  descricao.textContent=rede.fonte+". As setas indicam o sentido da água. ↗ abre outra cascata. "
    +"As formas representam o volume útil cadastrado, antes da classificação por horas de regularização.";
  box.append(filtros,legenda,layout,descricao);host.append(box);
  // Abrir na cascata da primeira UHE do cadastro, inclusive quando ela for isolada.
  const primeira=usinas.get(Math.min(...usinas.keys()));
  seletor.value=String(primeira.fim.id);desenhar();destacar(primeira,true);
}
