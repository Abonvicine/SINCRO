"use strict";
const $ = id => document.getElementById(id);
const size = 40;
let catalog, file = "", doc, page = 0, busy = false;
const changes = new Map(), deleted = new Set();
const dirty = () => doc && (changes.size || deleted.size || (!doc.abas && $("source").value !== doc.texto));
function message(text, error = false) {
  $("notice").textContent = text;
  $("notice").classList.toggle("error", error);
}
function controls() {
  $("save").disabled = busy || !dirty() || Boolean(catalog?.cadastros[file]);
  $("workspace").inert = busy;
  for (const id of ["reload","append","sheet","override"]) $(id).disabled = busy;
}
function modified() {
  controls();
  message(dirty() ? "Alterações pendentes." : "");
}
async function request(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
function list() {
  $("files").replaceChildren();
  for (const [prefix,label] of [["","Configuração"],["entradas/","Entradas"],["sistema/","Sistema"]]) {
    const names = catalog.arquivos.filter(n => (n.includes("/") ? n.startsWith(prefix) && prefix : !prefix)
      && n.toLowerCase().includes($("search").value.toLowerCase()));
    if (!names.length) continue;
    const heading = document.createElement("h2");
    heading.className = "navTitle"; heading.textContent = label; $("files").append(heading);
    for (const n of names) {
      const b = document.createElement("button");
      b.textContent = n.split("/").pop(); b.classList.toggle("active", n === file);
      b.onclick = () => openFile(n); $("files").append(b);
    }
  }
}
async function openFile(name, sheet = "") {
  if (busy || (dirty() && !confirm("Descartar as alterações pendentes?"))) {
    if (doc?.aba) $("sheet").value = doc.aba;
    return;
  }
  busy = true; controls(); message("Lendo arquivo…");
  try {
    const result = await request("/api/arquivo?" + new URLSearchParams({nome:name, aba:sheet}));
    file = name; doc = result; doc.originalLength = doc.linhas?.length; changes.clear(); deleted.clear(); page = 0;
    const book = Boolean(doc.abas), target = catalog.cadastros[file];
    $("folder").textContent = file.includes("/") ? file.split("/")[0] : "Configuração";
    $("title").textContent = file.split("/").pop(); $("workspace").hidden = false;
    $("source").hidden = book; $("gridBox").hidden = !book;
    $("sheetBox").hidden = !book; $("append").hidden = !book;
    $("override").hidden = !target || !catalog.arquivos.includes(target);
    if (target) $("override").textContent = "Editar em " + target.split("/").pop();
    if (book) {
      $("sheet").replaceChildren(...doc.abas.map(s => new Option(s,s)));
      $("sheet").value = doc.aba; render();
    } else {
      $("source").value = doc.texto; doc.texto = $("source").value; $("source").readOnly = Boolean(target);
    }
    message(target ? "Cadastro de referência. Registre as mudanças na planilha de alterações." : "");
    list();
  } catch (e) {
    if (doc?.aba) $("sheet").value = doc.aba;
    message(e.message, true);
  } finally { busy = false; controls(); }
}
function render() {
  const rows = doc.linhas, count = Math.max(0,rows.length-1), start = 1+page*size;
  const grid = $("grid"); grid.replaceChildren();
  const header = grid.createTHead().insertRow();
  for (const label of ["Linha",...(rows[0] || []),"Ação"]) {
    const th = document.createElement("th"); th.textContent = label; header.append(th);
  }
  const body = grid.createTBody();
  for (let i=start; i<Math.min(start+size,rows.length); i++) {
    const tr = body.insertRow(), r = i+1;
    tr.classList.toggle("deleted",deleted.has(r)); tr.insertCell().textContent = r;
    for (let c=0;c<rows[0].length;c++) {
      const key = r + "," + (c+1), input = document.createElement("input");
      const original = String(rows[i][c] ?? "");
      input.value = changes.has(key) ? changes.get(key)[2] : original;
      input.setAttribute("aria-label",rows[0][c]+" · linha "+r);
      input.disabled = deleted.has(r); input.classList.toggle("edited",changes.has(key));
      input.oninput = () => {
        if (input.value === original) changes.delete(key);
        else changes.set(key,[r,c+1,input.value]);
        input.classList.toggle("edited",changes.has(key)); modified();
      };
      tr.insertCell().append(input);
    }
    const remove = document.createElement("button");
    remove.textContent = deleted.has(r) ? "Desfazer" : "Excluir";
    remove.onclick = () => {
      if (deleted.has(r)) deleted.delete(r); else deleted.add(r);
      render(); modified();
    };
    tr.insertCell().append(remove);
  }
  $("page").textContent = count ? (start+"–"+Math.min(start+size-1,count)+" de "+count+" linhas") : "Nenhuma linha";
  $("prev").disabled = !page; $("next").disabled = start+size>count;
}
$("source").oninput = modified;
$("prev").onclick = () => {page--; render();};
$("next").onclick = () => {page++; render();};
$("append").onclick = () => {
  doc.linhas.push([]); page = Math.floor((doc.linhas.length-2)/size); render();
  $("grid").querySelector("tbody tr:last-child input")?.focus();
};
$("reload").onclick = () => openFile(file, doc?.aba);
$("override").onclick = () => openFile(catalog.cadastros[file]);
$("search").oninput = list;
$("sheet").onchange = () => openFile(file,$("sheet").value);
$("save").onclick = async () => {
  if (busy || !dirty()) return;
  busy = true; controls();
  try {
    const data = {nome:file, revisao:doc.revisao};
    if (doc.abas) {
      const cells = [...changes.values()].filter(([r])=>!deleted.has(r));
      const last = cells.reduce((max,[r])=>Math.max(max,r),doc.originalLength);
      Object.assign(data,{aba:doc.aba,celulas:cells,excluir:[...deleted].filter(r=>r<=last)});
    }
    else data.texto = $("source").value;
    const saved = await request("/api/salvar",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
    doc.revisao = saved.revisao;
    if (doc.abas) {
      for (const [r,c,v] of changes.values()) doc.linhas[r-1][c-1] = v;
      const last = data.celulas.reduce((max,[r])=>Math.max(max,r),doc.originalLength);
      doc.linhas = doc.linhas.slice(0,last).filter((_,i)=>!deleted.has(i+1));
      doc.originalLength = doc.linhas.length;
      page = Math.min(page,Math.max(0,Math.ceil((doc.linhas.length-1)/size)-1));
    } else doc.texto = data.texto;
    changes.clear(); deleted.clear(); if (doc.abas) render();
    message("Alterações salvas no deck.");
  } catch (e) {message(e.message,true);}
  finally {busy = false; controls();}
};
window.addEventListener("beforeunload", e => {if (dirty()) {e.preventDefault(); e.returnValue = "";}});
(async () => {
  try {catalog = await request("/api/deck"); $("study").textContent = catalog.nome; list(); await openFile("config.json");}
  catch(e) {message(e.message,true);}
})();
