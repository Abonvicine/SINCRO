"use strict";

const coresOferta = {Renovável:"#18845c", "Térmica inflexível":"#b95e25", "Térmica fora do mérito":"#8494a8", Hidráulica:"#205fa3", Térmica:"#aa2463", Importação:"#007e90"};
const corCMO="#6034a5";

function montarOferta(hora, disponivel, dados, terminais, fatorLegado, sub, classificarRestricao = true, tipoProd = "fisica") {
  const TOL_CVU = 0.01; // R$/MWh
  const TOL_PROD = 1e-8; // MW/(m³/s), apenas para precificação
  const TOL_Q = 1e-6; // m³/s, evita razões com turbinamento residual
  const hidroSemPreco = [];
  let termicaRestricao = 0;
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
  function bloco(tipo, nome, mw, custo, cvu = null, prod = null) {
    if (mw == null || !Number.isFinite(mw)) { avisos.add("Há ofertas sem quantidade calculável."); return; }
    if (mw <= 0) return;
    if (custo == null || !Number.isFinite(custo)) { semPreco += mw; return; }
    blocos.push({tipo,nome,mw,custo:custo===0?0:custo,cvu,prod});
  }
  percorrer("balanco",(id,get)=>{
    const carga=get("demanda"), bombas=get("consumo_bombas");
    if(carga==null) demandaCompleta=false;
    else demanda+=carga+(bombas??0)-(get("despacho_sae")??0);
    if(bombas==null) avisos.add("Consumo das bombas ausente na carga exibida.");
    const ren=get("ren"), corte=get("curtail");
    bloco("Renovável",markets[id] || id,disponivel ? (ren==null || corte==null ? null : ren+corte) : ren,0);
  });
  percorrer("termicas",(id,get)=>{
    if(regional && dados.termicas.submercados[id]==null){avisos.add("Há UTEs sem submercado identificado.");return;}
    if(regional && String(dados.termicas.submercados[id])!==sub)return;
    const mw=get(disponivel?"disponibilidade":"geracao"), nome=plantLabel("UTE",id);
    if(mw==null){bloco("Térmica",nome,null,null);return;}
    const cvu = get("cvu");
    const geracao = get("geracao");
    const inflex = Math.max(0, get("inflexibilidade") ?? 0);
    const base = Math.min(Math.max(0, mw), inflex);
    const flex = Math.max(0, mw - base);
    const mercadoUte = dados.termicas.submercados[id];
    const cmoUte = mercadoUte == null ? null : precoLocal(String(mercadoUte));

    let porRestricao = 0;
    if (classificarRestricao && flex > 0) {
      if (!Number.isFinite(cmoUte) || !Number.isFinite(cvu) || !Number.isFinite(geracao)) {
        avisos.add("Classificação térmica incompleta: há UTEs sem CMO local, CVU ou geração.");
      } else if (cvu > cmoUte + TOL_CVU) {
        // Somente a geração efetiva acima da inflexibilidade é reclassificada.
        // A capacidade ainda não despachada continua ao CVU.
        porRestricao = Math.min(flex, Math.max(0, geracao - inflex));
      }
    }

    termicaRestricao += porRestricao;
    bloco("Térmica inflexível", nome, base, 0, cvu);
    bloco("Térmica fora do mérito", nome, porRestricao, 0, cvu);
    bloco("Térmica", nome, flex - porRestricao, cvu, cvu);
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
    // A escolha da produtibilidade modifica somente o preço, não a capacidade.
    const fisicaRel = get("produtibilidade_mw_por_m3s");
    const fisica = Number.isFinite(fisicaRel) ? fisicaRel :
      (Number.isFinite(q) && q > TOL_Q && Number.isFinite(exata) ? exata / q : null);
    const media = Number.isFinite(q) && q > TOL_Q && Number.isFinite(gh) ? gh / q : null;
    const marginal = get("produtibilidade_marginal_fpha");
    // Compatibilidade explícita com relatórios legados, apenas no modo físico.
    const fisicaLegada = fisica == null && Number.isFinite(media) ? media : null;
    const rhoFisica = fisica ?? fisicaLegada;
    const rho = tipoProd === "marginal" ? marginal : tipoProd === "media" ? media : rhoFisica;
    const fonte = tipoProd === "marginal" ? "Marginal do modelo" :
      tipoProd === "media" ? "Geração / turbinamento" :
      fisicaLegada != null ? "Média (aproximação legada)" : "Física / coeficiente constante";
    const qmax=get("qmax_eng");
    let mw=disponivel ? get("capacidade_hidro_mw") ?? (qmax!=null && rhoFisica>0 ? rhoFisica*qmax : null) : gh;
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
    const nome = plantLabel("UHE",id);
    if (Number.isFinite(mw) && mw > 0 && tipoProd === "fisica" && fisicaLegada != null) {
      avisos.add("Relatório legado: a média do despacho foi usada como aproximação física onde não havia produtibilidade física.");
    }
    const prod = {fisica:rhoFisica, media, marginal, usada:rho, fonte, valor};
    const custo = Number.isFinite(rho) && rho > TOL_PROD && Number.isFinite(valor)
      ? valor * 0.0036 / rho : null;
    if (Number.isFinite(mw) && mw > 0 && !Number.isFinite(custo)) {
      const motivo = !Number.isFinite(rho) ? "Produtibilidade indisponível" :
        rho <= TOL_PROD ? "Produtibilidade não positiva ou próxima de zero" : "Valor da água indisponível ou custo não finito";
      hidroSemPreco.push({tipo:"Hidráulica", nome, mw, prod, motivo});
    }
    bloco("Hidráulica", nome, mw, custo, null, prod);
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
  if (!marginal && demandaCompleta && demanda > 0 && blocos.length &&
      demanda > acumulado && demanda - acumulado <= 1e-3) {
    marginal = blocos.at(-1);
  }
  if(semPreco>0) avisos.add(number(semPreco)+" MW de oferta sem preço disponível; o cruzamento considera apenas a oferta precificada.");
  if(hidroSemPreco.length) avisos.add(hidroSemPreco.length+" bloco(s) hidráulico(s) sem preço: consulte a tabela de diagnóstico.");
  return {blocos,demanda:demandaCompleta?demanda:null,marginal,acumulado,cmo,exportado,recebido,termicaRestricao,semPreco,hidroSemPreco,avisos:[...avisos]};
}


function desenharOferta(canvas, curva, escala = "auto") {

  const w = canvas.clientWidth;
  const h = canvas.clientHeight;

  if (!w || !h) return;

  const dpr = window.devicePixelRatio || 1;

  canvas.width = w * dpr;
  canvas.height = h * dpr;

  const ctx = canvas.getContext("2d");

  ctx.scale(dpr, dpr);

  const {blocos, demanda, acumulado, marginal} = curva;

  const l = 65;
  const r = w - 20;
  const t = 34;
  const b = h - 48;

  const xmax = Math.max(acumulado, demanda ?? 0, 1) * 1.04;

  // Limites originais dos custos.

  let ymin = Math.min(
    0,
    blocos[0]?.custo ?? 0,
    curva.cmo ?? 0
  );

  let ymax = Math.max(
    0,
    blocos.at(-1)?.custo ?? 0,
    curva.cmo ?? 0
  );

  // Escala automática com foco na região marginal.

  if (escala === "auto") {

    const referencia = Math.max(
      100,
      Math.abs(curva.cmo ?? marginal?.custo ?? 0)
    );

    ymin = Math.max(ymin, -referencia);
    ymax = Math.min(ymax, 2 * referencia);
  }

  if (ymax <= ymin) {
    ymax = ymin + 1;
  }

  // Transformação logarítmica simétrica.
  // Preserva custos positivos, negativos e nulos.

  const baseLog = 100;

  const transformar = v =>
    escala === "symlog"
      ? Math.sign(v) * Math.log1p(Math.abs(v) / baseLog)
      : v;

  const inversa = v =>
    escala === "symlog"
      ? Math.sign(v) * baseLog * Math.expm1(Math.abs(v))
      : v;

  const minimo = transformar(ymin);
  const maximo = transformar(ymax);
  const range = maximo - minimo || 1;

  const x = v => l + v / xmax * (r - l);

  const y = v => {

    const limitado = Math.max(
      ymin,
      Math.min(ymax, v)
    );

    return b - (
      transformar(limitado) - minimo + range * 0.04
    ) / (range * 1.1) * (b - t);
  };

  function linha(x1, y1, x2, y2, cor, largura = 1) {

    ctx.strokeStyle = cor;
    ctx.lineWidth = largura;

    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
  }

  const abreviar = new Intl.NumberFormat("pt-BR", {
    notation: "compact",
    maximumFractionDigits: 1
  });

  // Eixo vertical.

  ctx.font = "12px Segoe UI, sans-serif";
  ctx.fillStyle = "#334d62";

  ctx.fillText(
    escala === "symlog"
      ? "Custo (R$/MWh) · Escala logarítmica simétrica"
      : "Custo (R$/MWh)",
    8,
    16
  );

  ctx.textAlign = "right";

  for (let i = 0; i <= 4; i++) {

    const v = inversa(minimo + range * i / 4);

    linha(l, y(v), r, y(v), "#dbe5ec");

    ctx.fillText(
      abreviar.format(v),
      l - 6,
      y(v) + 4
    );
  }

  // Eixo horizontal.

  ctx.textAlign = "center";

  for (let i = 0; i <= 4; i++) {

    const v = xmax * i / 4;

    ctx.fillText(
      abreviar.format(v),
      x(v),
      b + 18
    );
  }

  ctx.fillText(
    "Oferta acumulada (MW)",
    (l + r) / 2,
    h - 6
  );

  // Curva de oferta.

  let anterior = null;
  let abaixoEscala = 0;
  let acimaEscala = 0;

  for (const s of blocos) {

    const abaixo = s.custo < ymin;
    const acima = s.custo > ymax;
    const foraEscala = abaixo || acima;

    if (abaixo) abaixoEscala++;
    if (acima) acimaEscala++;

    if (anterior != null) {

      linha(
        x(s.inicio),
        y(anterior),
        x(s.inicio),
        y(s.custo),
        coresOferta[s.tipo]
      );
    }

    // Ofertas fora da escala são representadas
    // por segmentos tracejados.

    ctx.setLineDash(foraEscala ? [4, 3] : []);

    linha(
      x(s.inicio),
      y(s.custo),
      x(s.fim),
      y(s.custo),
      coresOferta[s.tipo],
      3
    );

    ctx.setLineDash([]);

    anterior = s.custo;
  }

  // Representação da demanda.

  if (demanda != null) {

    ctx.setLineDash([5, 4]);

    linha(
      x(demanda),
      t,
      x(demanda),
      b,
      "#bd3748",
      2
    );

    if (marginal) {

      linha(
        l,
        y(marginal.custo),
        x(demanda),
        y(marginal.custo),
        "#334d62"
      );
    }

    ctx.setLineDash([]);

    ctx.fillStyle = "#bd3748";
    ctx.textAlign = x(demanda) > w / 2 ? "right" : "left";

    ctx.fillText("Demanda", x(demanda), t - 5);

    if (marginal) {

      ctx.beginPath();

      ctx.arc(
        x(demanda),
        y(marginal.custo),
        4,
        0,
        2 * Math.PI
      );

      ctx.fill();
    }
  }

  // Representação do CMO.

  if (curva.cmo != null) {

    ctx.setLineDash([9, 4]);

    linha(
      l,
      y(curva.cmo),
      r,
      y(curva.cmo),
      corCMO,
      2.5
    );

    ctx.setLineDash([]);

    ctx.fillStyle = corCMO;
    ctx.textAlign = "right";

    ctx.fillText(
      "CMO " + number(curva.cmo) + " R$/MWh",
      r,
      y(curva.cmo) - 5
    );
  }

  // Aviso de truncamento exclusivamente visual.

  if (acimaEscala || abaixoEscala) {

    ctx.font = "11px Segoe UI, sans-serif";
    ctx.fillStyle = "#64748b";
    ctx.textAlign = "right";

    const aviso = [];

    if (acimaEscala) {
      aviso.push(acimaEscala + " acima");
    }

    if (abaixoEscala) {
      aviso.push(abaixoEscala + " abaixo");
    }

    ctx.fillText(
      "Blocos fora da escala: " + aviso.join(" · "),
      r,
      16
    );
  }
};




async function mostrarOferta(estudo, host, token) {

  const [balanco, hidro, termicas, cmo, intercambio] =
    await Promise.all(
      ["balanco", "hidro", "termicas", "cmo", "intercambio"]
        .map(k => load(estudo, k))
    );

  if (token !== generation) return;

  if (!balanco || !hidro || !termicas) {

    throw Error(
      "A curva requer balanco_submercado.xlsx, " +
      "hidro.xlsx e termicas.xlsx na pasta do estudo."
    );
  }

  const dados = {
    balanco,
    hidro,
    termicas,
    cmo,
    intercambio
  };

  const terminais = new Map();
  const fontes = [];

  // Identificação dos submercados térmicos.

  if (!termicas.submercados) {

    dados.termicas = {
      ...termicas,
      submercados: await readInput("submercados-termicas")
    };

    fontes.push(
      "Térmicas associadas pelo cadastro atual do projeto."
    );
  }

  // Identificação dos submercados hidráulicos.

  if (!hidro.submercados) {

    const cad = fileInfo(estudo, "uhe_modif.xlsx");

    const resp = cad
      ? await fetch(
          "/api/relatorio/cadastro",
          cad.file
            ? {method: "POST", body: cad.file}
            : {}
        )
      : await fetch("/api/cadastro-uhe");

    if (!resp.ok) {
      throw Error(await resp.text());
    }

    const [cols, ...rows] = await resp.json();

    dados.partilhas = {};

    for (const row of rows) {

      const get = k => row[cols.indexOf(k)];
      const id = get(cad ? "UHE" : "COD");
      const potencias = {};

      let total = 0;

      for (let g = 1; g <= 5; g++) {

        const s = get("SUB_MAQ" + g);
        const p = get("MAQ" + g) * get("POTEF" + g);

        if (s > 0 && p > 0) {

          potencias[s] = (potencias[s] || 0) + p;
          total += p;
        }
      }

      if (total > 0) {

        dados.partilhas[id] = Object.fromEntries(
          Object.entries(potencias)
            .map(([s, p]) => [s, p / total])
        );
      }
    }

    fontes.push(
      cad
        ? "Grupos hidráulicos associados pelo cadastro do caso."
        : "Grupos hidráulicos associados pelo cadastro atual do projeto."
    );
  }

  if (token !== generation) return;

  // Compatibilidade com relatórios anteriores.

  const legado = !hidro.columns.includes(
    "agua_oportunidade_rs_hm3"
  );

  const arquivo = fileInfo(estudo, "valor_agua.xlsx");

  if (legado && arquivo) {

    const resp = await fetch(
      "/api/relatorio/agua",
      arquivo.file
        ? {method: "POST", body: arquivo.file}
        : {}
    );

    if (!resp.ok) {
      throw Error(await resp.text());
    }

    const [cab = [], ...rows] = await resp.json();

    if (token !== generation) return;

    for (const row of rows) {

      const unidade = row[
        cab.indexOf("unidade_marginal")
      ];

      terminais.set(
        String(row[cab.indexOf("uhe")]),
        {
          valor: row[cab.indexOf("valor_agua")],

          fator: unidade === "R$/hm³"
            ? 1
            : unidade === "mil R$/hm³"
              ? 1000
              : null
        }
      );
    }
  }

  // Estágios horários disponíveis.

  const horas = [
    ...new Set(
      Object.values(balanco.groups)
        .flatMap(s => Object.keys(s))
    )
  ].sort();

  if (!horas.length) {

    throw Error(
      "O balanço não contém estágios horários."
    );
  }

  const painel = section("Curva de oferta e demanda");
  const filtros = node("div", null, "filters");

  if (
    legado &&
    arquivo &&
    arquivo.modified < Date.parse(estudo.inicio)
  ) {

    painel.append(
      node(
        "p",
        "A planilha de valor da água é anterior à " +
        "execução registrada. Confira a origem dos " +
        "valores usados na aproximação."
      )
    );
  }

  // Seletores da interface.

  function seletor(rotulo, opcoes) {

    const label = node("label", rotulo);
    const select = node("select");

    for (const [texto, valor] of opcoes) {
      select.add(new Option(texto, valor));
    }

    label.append(select);
    filtros.append(label);

    return select;
  }

  const regioes = Object.keys(balanco.groups);

  const mercado = seletor("Submercado", [

    ...regioes.map(s => [
      markets[s] || "Submercado " + s,
      s
    ]),

    ["SIN · Todos os submercados", "SIN"]
  ]);

  const hora = seletor(
    "Estágio horário",
    horas.map(t => [dateText(t), t])
  );

  const modo = seletor("Oferta", [
    ["Capacidade estimada", "capacidade"],
    ["Geração despachada", "geracao"]
  ]);

  // Novo seletor de escala vertical.

  const escala = seletor("Escala vertical", [
    ["Automática (foco no CMO)", "auto"],
    ["Completa", "completa"],
    ["Logarítmica simétrica", "symlog"]
  ]);

  const classificar = seletor("Térmicas fora do mérito", [
    ["Separar (estimativa)", "sim"],
    ["Não separar", "nao"]
  ]);

  const produtividade = seletor("Produtibilidade hidráulica", [
    ["Física / constante", "fisica"],
    ["Média do despacho", "media"],
    ["Marginal do modelo", "marginal"]
  ]);
  const temMarginal = hidro.columns.includes("produtibilidade_marginal_fpha");
  if (!temMarginal) {
    produtividade.options[2].disabled = true;
    produtividade.options[2].text = "Marginal (relatório indisponível)";
  }

  let unidade;

  if (
    [...terminais.values()]
      .some(v => v.fator == null)
  ) {

    unidade = seletor(
      "Unidade do arquivo de valor da água",
      [
        ["Não identificada", "0"],
        ["R$/hm³", "1"],
        ["mil R$/hm³", "1000"]
      ]
    );
  }

  // Elementos gráficos.

  const resumo = node("div");
  const plot = node("div", null, "plot");
  const canvas = node("canvas");

  canvas.setAttribute(
    "aria-label",
    "Curva de oferta por custo crescente e demanda " +
    "do estágio. Valores na tabela."
  );

  plot.append(canvas);

  // Legenda.

  const legenda = node("div", null, "supplyLegend");

  for (const [tipo, cor] of Object.entries(coresOferta)) {

    const item = node("span");
    const marca = node("i");

    marca.style.background = cor;

    item.append(marca, tipo);
    legenda.append(item);
  }

  const nota = node("p");
  const notaEscala = node("p");
  const notaProd = node("p");

  const detalhe = section("Blocos em ordem de custo");
  const lista = node("div");

  const listaSemPreco = node("div");
  detalhe.append(lista, listaSemPreco);

  painel.append(
    filtros,
    resumo,
    plot,
    legenda,
    nota,
    notaEscala,
    notaProd
  );

  painel.append(

    node(
      "p",

      legado

        ? "Hidráulicas com dados antigos usam o valor da " +
          "meta terminal como aproximação para todas as " +
          "horas. A produtibilidade é calculada pela " +
          "geração e pela vazão turbinada quando o " +
          "relatório não a informa."

        : "O custo hidráulico usa a diferença de valor " +
          "da água entre origem e jusante, considerando " +
          "o tempo de viagem, e a produtibilidade da " +
          "UHE na hora selecionada."
    )
  );

  painel.append(

    node(
      "p",
      "Renováveis e térmicas inflexíveis entram a custo " +
      "incremental zero. Quando habilitada, a classificação fora do mérito " +
      "atribui custo incremental zero somente à geração acima da inflexibilidade " +
      "quando o CVU supera o CMO local em mais de R$ 0,01/MWh. " +
      "É uma aproximação, não uma comprovação de restrição operativa; " +
      "o CVU original e os custos do despacho permanecem inalterados. " +
      "Na curva regional, os recebimentos " +
      "entram pelo fluxo despachado e pelo CMO da origem " +
      "na hora. A demanda inclui carga, bombeamento " +
      "e exportações, acrescidas da carga do SAE e descontadas as injeções do SAE."
    )
  );

  host.append(painel, detalhe);

  let curva;

  // Atualização do gráfico e dos relatórios.

  function atualizar() {

    curva = montarOferta(
      hora.value,
      modo.value === "capacidade",
      dados,
      terminais,
      Number(unidade?.value || 0),
      mercado.value,
      classificar.value === "sim",
      produtividade.value
    );

    const {
      demanda,
      marginal,
      acumulado,
      avisos,
      blocos
    } = curva;

    resumo.replaceChildren(

      statCards([

        ["Demanda (MW)", number(demanda)],

        ["Oferta com preço (MW)", number(acumulado)],

        ...(classificar.value === "sim" ? [["Térmica fora do mérito (MW)", number(curva.termicaRestricao)]] : []),

        ...(mercado.value === "SIN" ? [] : [

          [
            "Recebido (MW)",
            intercambio
              ? number(curva.recebido)
              : "—"
          ],

          [
            "Exportado (MW)",
            intercambio
              ? number(curva.exportado)
              : "—"
          ],

          [
            "CMO local (R$/MWh)",
            number(curva.cmo)
          ]
        ]),

        [
          "Bloco no cruzamento (R$/MWh)",
          marginal
            ? number(marginal.custo)
            : "—"
        ]
      ])
    );

    nota.textContent = [

      ...avisos,

      ...(!marginal && demanda > 0
        ? ["A oferta com preço não alcança a demanda."]
        : []),

      ...(mercado.value === "SIN" ? [] : fontes)

    ].join(" ");

    const descricaoProd = {
      fisica: "Produtibilidade física do estágio (ou coeficiente constante da formulação); relatórios legados podem usar a média, com aviso.",
      media: "Produtibilidade média: geração otimizada dividida pelo turbinamento. Indefinida quando não há turbinamento significativo.",
      marginal: "Produtibilidade marginal do modelo: inclinação equivalente dos hiperplanos da FPHA ponderada pelos duais, ou coeficiente constante nas demais usinas. Não representa todas as restrições do despacho."
    };
    notaProd.textContent = descricaoProd[produtividade.value] +
      " A escolha altera apenas o preço hidráulico, não a quantidade ofertada. " +
      (!temMarginal ? "A opção marginal requer a coluna produtibilidade_marginal_fpha no hidro.xlsx e sua exposição pela API da view." :
        "Produtibilidades ausentes, não positivas ou próximas de zero não são substituídas por outra no modo marginal ou médio.");

    // Avisos referentes à escala selecionada.

    if (escala.value === "auto") {

      const referencia = Math.max(
        100,
        Math.abs(curva.cmo ?? marginal?.custo ?? 0)
      );

      const foraEscala = blocos.filter(
        b => b.custo > 2 * referencia ||
             b.custo < -referencia
      );

      const mwFora = foraEscala.reduce(
        (total, b) => total + b.mw,
        0
      );

      notaEscala.textContent = foraEscala.length

        ? "Escala automática: " +
          foraEscala.length +
          " bloco(s), correspondentes a " +
          number(mwFora) +
          " MW, ultrapassam os limites visuais do gráfico. " +
          "Os segmentos tracejados representam esses blocos. " +
          "Os custos originais permanecem disponíveis na tabela."

        : "Escala automática com foco na região do custo marginal.";

    } else if (escala.value === "symlog") {

      notaEscala.textContent =
        "Escala logarítmica simétrica: os custos extremos " +
        "são comprimidos visualmente, preservando valores " +
        "positivos, negativos e nulos.";

    } else {

      notaEscala.textContent =
        "Escala linear completa, sem limitação visual dos custos.";
    }

    if (escala.value === "auto" && marginal) {
      const ref = Math.max(100, Math.abs(curva.cmo ?? marginal.custo));
      if (marginal.custo > 2 * ref || marginal.custo < -ref) {
        notaEscala.textContent += " O cruzamento está fora da escala visual; consulte o cartão para seu valor real.";
      }
    }

    // Tabela com os custos originais, sem transformação.

    const formatarProd = v => Number.isFinite(v)
      ? v.toLocaleString("pt-BR", {maximumFractionDigits: 8}) : "—";
    lista.replaceChildren(

      table(

        [
          "Fonte",
          "Usina / submercado",
          "Bloco (MW)",
          "Acumulado (MW)",
          "Custo na curva (R$/MWh)",
          "CVU original (R$/MWh)",
          "Prod. física/constante",
          "Prod. média",
          "Prod. marginal",
          "Prod. usada (MW/(m³/s))",
          "Origem da produtibilidade"
        ],

        blocos.map(b => [
          b.tipo,
          b.nome,
          number(b.mw),
          number(b.fim),
          number(b.custo),
          Number.isFinite(b.cvu) ? number(b.cvu) : "—",
          formatarProd(b.prod?.fisica),
          formatarProd(b.prod?.media),
          formatarProd(b.prod?.marginal),
          formatarProd(b.prod?.usada),
          b.prod?.fonte ?? "—"
        ])
      )
    );

    listaSemPreco.replaceChildren();
    if (curva.hidroSemPreco.length) {
      listaSemPreco.append(node("p", "Blocos hidráulicos sem preço (não incluídos na curva)"),
        table(["Usina", "Oferta (MW)", "Prod. física/constante", "Prod. média", "Prod. marginal", "Prod. usada", "Motivo"],
          curva.hidroSemPreco.map(b => [b.nome, number(b.mw), formatarProd(b.prod.fisica),
            formatarProd(b.prod.media), formatarProd(b.prod.marginal), formatarProd(b.prod.usada), b.motivo])));
    }
    desenharOferta(canvas, curva, escala.value);
  }

  filtros.onchange = atualizar;

  atualizar();

  // Redimensionamento automático.

  const observer = new ResizeObserver(
    () => desenharOferta(canvas, curva, escala.value)
  );

  observer.observe(plot);

  const remover = new MutationObserver(() => {

    if (!plot.isConnected) {

      observer.disconnect();
      remover.disconnect();
    }
  });

  remover.observe(host, {childList: true});
}

