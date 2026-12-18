/* Painel de benefícios concedidos pelo INSS.
 *
 * Os dados vêm de dados/painel.json (gerado por pipeline/exportar_web.py): recortes
 * pré-agregados em formato colunar, com as categorias codificadas como índices.
 * Os filtros (período, local, grupo) viram máscaras e cada gráfico soma só as linhas
 * que passam por elas, tudo no navegador.
 */
"use strict";

const MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
const fmtInt = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 0 });
const fmtCompacto = new Intl.NumberFormat("pt-BR", { notation: "compact", maximumFractionDigits: 1 });
const fmt1 = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const fmt2 = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const pct = (v, casas = 1) => (casas === 0 ? fmtInt.format(Math.round(v)) : fmt1.format(v)) + "%";

let P = null;          // conteúdo de painel.json
let MASC = null;       // máscaras dos filtros atuais
let CORES = null;      // cores do tema atual
const graficos = {};   // nome -> { cartao, el, inst, tabela }
const estado = { inicio: 0, fim: 0, local: { tipo: "brasil" }, macros: new Set(), periodo: "ult12" };

/* ---------- utilitários ---------- */

function rotuloMes(m) {
  const [ano, mes] = m.split("-");
  return `${MESES[+mes - 1]}/${ano.slice(2)}`;
}

function esc(texto) {
  return String(texto).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function cssVar(nome) {
  return getComputedStyle(document.documentElement).getPropertyValue(nome).trim();
}

function lerCores() {
  const serie = [1, 2, 3, 4, 5, 6].map((i) => cssVar(`--s${i}`));
  return {
    serie,
    sequencial: [1, 2, 3, 4, 5, 6, 7].map((i) => cssVar(`--q${i}`)),
    ordinal: [1, 2, 3, 4, 5, 6].map((i) => cssVar(`--o${i}`)),
    texto: cssVar("--texto"), texto2: cssVar("--texto-2"), grade: cssVar("--grade"), eixo: cssVar("--eixo"),
    superficie: cssVar("--superficie"), acento: cssVar("--acento"), borda: cssVar("--borda"),
  };
}

function corDoMacro(macro) {
  return CORES.serie[P.ordem_macro.indexOf(macro)];
}

/* ---------- filtros -> máscaras ---------- */

function ufNoLocal(uf) {
  const l = estado.local;
  if (l.tipo === "brasil") return true;
  if (l.tipo === "regiao") return P.ufs[uf] && P.ufs[uf].regiao === l.valor;
  return uf === l.valor;
}

function montarMascaras() {
  const D = P.dominios;
  return {
    mes: D.MES.map((_, i) => i >= estado.inicio && i <= estado.fim),
    uf: D.UF.map((uf) => ufNoLocal(uf)),
    grupo: D.GRUPO_BENEFICIO.map((g) => estado.macros.has(P.macro_grupo[g])),
  };
}

/**
 * Soma as medidas de um cubo agrupando por `dims`, respeitando os filtros.
 * opcoes.ignorar: filtros a não aplicar ("UF" no mapa, por exemplo).
 * opcoes.meses: [inicio, fim] para usar outro período (comparação com o ano anterior).
 * Devolve Map(chave -> Float64Array das medidas); chave = índice (1 dim) ou "i|j|..." (várias).
 */
function agregar(nomeCubo, dims, medidas = ["QTD_CONCESSOES"], opcoes = {}) {
  const cubo = P.cubos[nomeCubo];
  const col = cubo.colunas;
  const ignorar = opcoes.ignorar || [];
  const usaUf = !ignorar.includes("UF");
  const usaGrupo = !ignorar.includes("GRUPO_BENEFICIO");
  const [m0, m1] = opcoes.meses || [estado.inicio, estado.fim];
  const colsDims = dims.map((d) => col[d]);
  const colsMed = medidas.map((m) => col[m]);
  const resultado = new Map();
  for (let i = 0; i < cubo.linhas; i++) {
    const mes = col.MES[i];
    if (mes < m0 || mes > m1) continue;
    if (usaUf && !MASC.uf[col.UF[i]]) continue;
    if (usaGrupo && !MASC.grupo[col.GRUPO_BENEFICIO[i]]) continue;
    const chave = colsDims.length === 1 ? colsDims[0][i] : colsDims.map((c) => c[i]).join("|");
    let acc = resultado.get(chave);
    if (!acc) { acc = new Float64Array(medidas.length); resultado.set(chave, acc); }
    for (let k = 0; k < colsMed.length; k++) acc[k] += colsMed[k][i];
  }
  return resultado;
}

const total = (mapa, k = 0) => { let s = 0; for (const v of mapa.values()) s += v[k]; return s; };

/** Soma da população dos meses do período (denominador das taxas mensais). */
function populacaoPeriodo(filtroUf, sexo = null, meses = [estado.inicio, estado.fim]) {
  let soma = 0;
  for (let i = meses[0]; i <= meses[1]; i++) {
    const porUf = P.populacao[P.dominios.MES[i].slice(0, 4)];
    for (const uf in porUf) {
      if (!filtroUf(uf)) continue;
      soma += sexo ? porUf[uf][sexo] : porUf[uf].Feminino + porUf[uf].Masculino;
    }
  }
  return soma;
}

/* ---------- opções comuns dos gráficos ---------- */

function base() {
  const c = CORES;
  return {
    animationDuration: 250,
    animationDurationUpdate: 250,
    textStyle: { fontFamily: cssVar("--fonte"), color: c.texto2 },
    tooltip: {
      confine: true,
      backgroundColor: c.superficie,
      borderColor: c.borda,
      borderWidth: 1,
      padding: [8, 12],
      textStyle: { color: c.texto, fontSize: 13 },
      extraCssText: "border-radius:10px;box-shadow:0 6px 24px rgba(0,0,0,.12);",
    },
    grid: { left: 4, right: 24, top: 44, bottom: 4, containLabel: true },
    legend: {
      type: "scroll", top: 0, left: 0, right: 0, itemWidth: 10, itemHeight: 10, itemGap: 16, icon: "roundRect",
      pageIconColor: c.texto2, pageIconInactiveColor: c.grade, pageTextStyle: { color: c.texto2 },
      textStyle: { color: c.texto2, fontSize: 13 },
    },
  };
}

function eixoCategoria(dados, extra = {}) {
  return {
    type: "category", data: dados,
    axisLine: { lineStyle: { color: CORES.eixo } }, axisTick: { show: false },
    axisLabel: { color: CORES.texto2, fontSize: 12, hideOverlap: true }, ...extra,
  };
}

function eixoValor(extra = {}) {
  return {
    type: "value",
    splitLine: { lineStyle: { color: CORES.grade, width: 1 } },
    axisLine: { show: false }, axisTick: { show: false },
    axisLabel: { color: CORES.texto2, fontSize: 12, hideOverlap: true, formatter: (v) => fmtCompacto.format(v) }, ...extra,
  };
}

/** Linha do tooltip: valor em destaque, rótulo depois, com uma pequena linha na cor da série. */
function linhaDica(cor, rotulo, valor) {
  const chave = cor ? `<span style="display:inline-block;width:12px;height:2px;margin-right:8px;vertical-align:middle;background:${cor}"></span>` : "";
  return `<div style="display:flex;align-items:center;gap:4px;margin-top:2px">${chave}<b style="min-width:64px;display:inline-block">${esc(valor)}</b><span style="color:${CORES.texto2}">${esc(rotulo)}</span></div>`;
}
const tituloDica = (t) => `<div style="color:${CORES.texto2};margin-bottom:4px">${esc(t)}</div>`;

/* ---------- registro e desenho dos gráficos ---------- */

function registrarGraficos() {
  document.querySelectorAll("[data-grafico]").forEach((cartao) => {
    const nome = cartao.dataset.grafico;
    const el = cartao.querySelector(".grafico");
    const g = { cartao, el, inst: el ? echarts.init(el, null, { renderer: "canvas" }) : null, tabela: null };
    graficos[nome] = g;
    const botao = cartao.querySelector(".botao-tabela");
    botao.addEventListener("click", () => {
      const ativo = botao.getAttribute("aria-pressed") !== "true";
      botao.setAttribute("aria-pressed", String(ativo));
      const visual = cartao.querySelector(".grafico, .segmentos");
      visual.hidden = ativo;
      cartao.querySelector(".tabela").hidden = !ativo;
      if (ativo) desenharTabela(g);
      else if (g.inst) g.inst.resize();
    });
  });
  const ro = new ResizeObserver(() => Object.values(graficos).forEach((g) => g.inst && g.inst.resize()));
  ro.observe(document.querySelector("main"));
}

function nota(nome, texto) {
  const el = graficos[nome].cartao.querySelector("[data-nota]");
  if (texto !== undefined) el.textContent = texto;
}

function definir(nome, opcoes, tabela, rotuloAcessivel) {
  const g = graficos[nome];
  g.tabela = tabela;
  if (g.inst) {
    g.inst.setOption(opcoes, { notMerge: true });
    g.el.setAttribute("aria-label", rotuloAcessivel || g.cartao.querySelector("h3").textContent);
  }
  const t = g.cartao.querySelector(".tabela");
  if (!t.hidden) desenharTabela(g);
}

function vazio(nome, mensagem = "Sem dados para os filtros selecionados.") {
  definir(nome, {
    graphic: {
      type: "text", left: "center", top: "middle",
      style: {
        text: mensagem, fill: CORES.texto2, fontSize: 14, lineHeight: 20, align: "center", fontFamily: cssVar("--fonte"),
        width: Math.max(160, (graficos[nome].el.clientWidth || 300) - 48), overflow: "break",
      },
    },
  }, { cabecalho: ["Aviso"], linhas: [[mensagem]] });
}

function desenharTabela(g) {
  const destino = g.cartao.querySelector(".tabela");
  destino.replaceChildren();
  if (!g.tabela) return;
  const tabela = document.createElement("table");
  const cab = tabela.createTHead().insertRow();
  g.tabela.cabecalho.forEach((titulo, i) => {
    const th = document.createElement("th");
    th.textContent = titulo;
    if (i > 0) th.className = "num";
    cab.appendChild(th);
  });
  const corpo = tabela.createTBody();
  g.tabela.linhas.forEach((linha) => {
    const tr = corpo.insertRow();
    linha.forEach((valor, i) => {
      const td = tr.insertCell();
      td.textContent = valor;
      if (i > 0) td.className = "num";
    });
  });
  destino.appendChild(tabela);
}

/* ---------- indicadores ---------- */

function kpi(rotulo, valor, detalhe, destaque = false) {
  const div = document.createElement("div");
  div.className = "kpi" + (destaque ? " kpi--destaque" : "");
  const r = document.createElement("div"); r.className = "kpi__rotulo"; r.textContent = rotulo;
  const v = document.createElement("div"); v.className = "kpi__valor"; v.textContent = valor;
  div.append(r, v);
  if (detalhe) {
    const d = document.createElement("div"); d.className = "kpi__detalhe";
    if (typeof detalhe === "string") d.textContent = detalhe; else d.append(...detalhe);
    div.append(d);
  }
  return div;
}

function desenharKpis() {
  const meses = estado.fim - estado.inicio + 1;
  const med = agregar("medidas", [], ["QTD_CONCESSOES", "SOMA_SM"]);
  const [qtd, somaSm] = med.get("") || [0, 0];
  const pop = populacaoPeriodo(ufNoLocal);
  const desp = agregar("despacho", ["DESPACHO"]);
  const judicial = desp.get(P.dominios.DESPACHO.indexOf("Ação judicial"));
  const pctJudicial = qtd ? ((judicial ? judicial[0] : 0) / qtd) * 100 : 0;

  // Comparação com o mesmo período 12 meses antes, se existir nos dados.
  let detalheTotal = `${meses} ${meses === 1 ? "mês" : "meses"} selecionados`;
  if (estado.inicio - 12 >= 0) {
    const anterior = total(agregar("medidas", [], ["QTD_CONCESSOES"], { meses: [estado.inicio - 12, estado.fim - 12] }));
    if (anterior > 0) {
      const variacao = ((qtd - anterior) / anterior) * 100;
      const span = document.createElement("span");
      span.className = variacao >= 0 ? "delta--sobe" : "delta--desce";
      span.textContent = `${variacao >= 0 ? "▲" : "▼"} ${pct(Math.abs(variacao))}`;
      detalheTotal = [span, " vs. mesmo período do ano anterior"];
    }
  }

  document.getElementById("kpis").replaceChildren(
    kpi("Concessões no período", fmtInt.format(qtd), detalheTotal, true),
    kpi("Média mensal", fmtCompacto.format(qtd / meses), "concessões por mês"),
    kpi("Taxa mensal", pop ? fmt1.format((qtd / pop) * 1e5) : "–", "por 100 mil habitantes"),
    kpi("Valor inicial médio", qtd ? fmt2.format(somaSm / qtd) : "–", "salários mínimos"),
    kpi("Por ação judicial", pct(pctJudicial), "das concessões"),
  );

  // Por sexo, com a população de cada sexo como denominador.
  const porSexo = agregar("perfil", ["SEXO"]);
  const D = P.dominios.SEXO;
  const f = (porSexo.get(D.indexOf("Feminino")) || [0])[0];
  const m = (porSexo.get(D.indexOf("Masculino")) || [0])[0];
  const popF = populacaoPeriodo(ufNoLocal, "Feminino");
  const popM = populacaoPeriodo(ufNoLocal, "Masculino");
  document.getElementById("kpis-sexo").replaceChildren(
    kpi("Mulheres", f + m ? pct((f / (f + m)) * 100) : "–", "das concessões"),
    kpi("Taxa entre mulheres", popF ? fmt1.format((f / popF) * 1e5) : "–", "concessões por 100 mil mulheres por mês"),
    kpi("Taxa entre homens", popM ? fmt1.format((m / popM) * 1e5) : "–", "concessões por 100 mil homens por mês"),
  );
}

/* ---------- visão geral ---------- */

function desenharSerie() {
  const D = P.dominios;
  const porMesGrupo = agregar("perfil", ["MES", "GRUPO_BENEFICIO"]);
  const meses = D.MES.slice(estado.inicio, estado.fim + 1);
  const macros = P.ordem_macro.filter((m) => estado.macros.has(m));
  const valores = Object.fromEntries(macros.map((m) => [m, new Array(meses.length).fill(0)]));
  for (const [chave, v] of porMesGrupo) {
    const [mes, grupo] = chave.split("|").map(Number);
    valores[P.macro_grupo[D.GRUPO_BENEFICIO[grupo]]][mes - estado.inicio] += v[0];
  }
  const totais = meses.map((_, i) => macros.reduce((s, m) => s + valores[m][i], 0));
  if (!totais.some((t) => t > 0)) return vazio("serie");

  const iMax = totais.indexOf(Math.max(...totais));
  nota("serie", `Por grande grupo de benefício · maior mês: ${rotuloMes(meses[iMax])}, com ${fmtInt.format(totais[iMax])} concessões`);

  definir("serie", {
    ...base(),
    tooltip: {
      ...base().tooltip, trigger: "axis", axisPointer: { type: "shadow", shadowStyle: { color: CORES.borda } },
      formatter: (itens) => {
        const i = itens[0].dataIndex;
        return tituloDica(rotuloMes(meses[i])) + linhaDica(null, "Total", fmtInt.format(totais[i]))
          + itens.slice().reverse().map((it) => linhaDica(it.color, it.seriesName, fmtInt.format(it.value))).join("");
      },
    },
    xAxis: eixoCategoria(meses.map(rotuloMes)),
    yAxis: eixoValor(),
    series: macros.map((m) => ({
      name: m, type: "bar", stack: "total", data: valores[m], barMaxWidth: 24,
      itemStyle: { color: corDoMacro(m), borderColor: CORES.superficie, borderWidth: 1 },
      emphasis: { focus: "series" },
    })),
  }, {
    cabecalho: ["Mês", ...macros, "Total"],
    linhas: meses.map((mes, i) => [rotuloMes(mes), ...macros.map((m) => fmtInt.format(valores[m][i])), fmtInt.format(totais[i])]),
  }, "Gráfico de colunas empilhadas com as concessões por mês e por grande grupo de benefício");
}

function desenharGrupos() {
  const D = P.dominios;
  const porGrupo = agregar("perfil", ["GRUPO_BENEFICIO"]);
  const linhas = [...porGrupo].map(([g, v]) => ({ nome: D.GRUPO_BENEFICIO[g], qtd: v[0] })).filter((l) => l.qtd > 0)
    .sort((a, b) => b.qtd - a.qtd);
  if (!linhas.length) return vazio("grupos");
  const soma = linhas.reduce((s, l) => s + l.qtd, 0);
  graficos.grupos.el.style.height = `${Math.max(220, linhas.length * 34 + 30)}px`;
  graficos.grupos.inst.resize();

  definir("grupos", {
    ...base(),
    grid: { ...base().grid, top: 4, right: 64 },
    tooltip: {
      ...base().tooltip, trigger: "item",
      formatter: (it) => tituloDica(it.name) + linhaDica(null, "concessões", fmtInt.format(it.value))
        + linhaDica(null, "do total", pct((it.value / soma) * 100)),
    },
    xAxis: eixoValor({ axisLabel: { show: false } }),
    yAxis: eixoCategoria(linhas.map((l) => l.nome), { inverse: true, axisLabel: { color: CORES.texto, fontSize: 13 } }),
    series: [{
      type: "bar", data: linhas.map((l) => l.qtd), barMaxWidth: 20,
      itemStyle: { color: CORES.serie[0], borderRadius: [0, 4, 4, 0] },
      label: { show: true, position: "right", color: CORES.texto2, formatter: (it) => fmtCompacto.format(it.value) },
    }],
  }, {
    cabecalho: ["Tipo de benefício", "Concessões", "% do total"],
    linhas: linhas.map((l) => [l.nome, fmtInt.format(l.qtd), pct((l.qtd / soma) * 100)]),
  });
}

/* ---------- onde ---------- */

function taxasPorUf() {
  const D = P.dominios;
  const porUf = agregar("perfil", ["UF"], ["QTD_CONCESSOES"], { ignorar: ["UF"] });
  return Object.keys(P.ufs).map((uf) => {
    const qtd = (porUf.get(D.UF.indexOf(uf)) || [0])[0];
    const pop = populacaoPeriodo((u) => u === uf);
    return { uf, nome: P.ufs[uf].nome, regiao: P.ufs[uf].regiao, qtd, taxa: pop ? (qtd / pop) * 1e5 : 0 };
  });
}

function desenharMapa(dados) {
  if (!dados.some((d) => d.qtd > 0)) return vazio("mapa");
  const taxas = dados.map((d) => d.taxa);
  const filtrando = estado.local.tipo !== "brasil";
  definir("mapa", {
    ...base(),
    tooltip: {
      ...base().tooltip, trigger: "item",
      formatter: (it) => {
        const d = dados.find((x) => x.uf === it.name);
        return d ? tituloDica(`${d.nome} (${d.uf})`) + linhaDica(null, "por 100 mil hab./mês", fmt1.format(d.taxa))
          + linhaDica(null, "concessões", fmtInt.format(d.qtd)) : "";
      },
    },
    visualMap: {
      type: "continuous", min: Math.floor(Math.min(...taxas)), max: Math.ceil(Math.max(...taxas)),
      left: 0, bottom: 0, orient: "horizontal", itemWidth: 10, itemHeight: 160, calculable: false,
      text: ["maior", "menor"], textStyle: { color: CORES.texto2, fontSize: 12 },
      inRange: { color: CORES.sequencial }, formatter: (v) => fmt1.format(v),
    },
    series: [{
      // aspectScale ~ cos(15°): o Brasil fica perto do Equador; o padrão do ECharts (0,75) achata o mapa.
      type: "map", map: "BR", roam: false, selectedMode: false, showLegendSymbol: false, aspectScale: 0.96,
      layoutCenter: ["50%", "48%"], layoutSize: "92%",
      itemStyle: { borderColor: CORES.superficie, borderWidth: 1 },
      emphasis: { label: { show: true, color: CORES.texto, fontWeight: 600 }, itemStyle: { areaColor: CORES.serie[1] } },
      label: { show: false },
      data: dados.map((d) => ({
        name: d.uf, value: d.taxa,
        itemStyle: filtrando && ufNoLocal(d.uf) ? { borderColor: CORES.texto, borderWidth: 2 } : undefined,
      })),
    }],
  }, {
    cabecalho: ["UF", "Concessões", "Por 100 mil hab./mês"],
    linhas: dados.slice().sort((a, b) => b.taxa - a.taxa).map((d) => [`${d.nome} (${d.uf})`, fmtInt.format(d.qtd), fmt1.format(d.taxa)]),
  }, "Mapa do Brasil com a taxa de concessões por 100 mil habitantes em cada UF");
}

function desenharRankingUf(dados) {
  if (!dados.some((d) => d.qtd > 0)) return vazio("ranking-uf");
  const ordenado = dados.slice().sort((a, b) => b.taxa - a.taxa);
  const filtrando = estado.local.tipo !== "brasil";
  const media = (() => {
    const pop = populacaoPeriodo(() => true);
    return pop ? (ordenado.reduce((s, d) => s + d.qtd, 0) / pop) * 1e5 : 0;
  })();
  definir("ranking-uf", {
    ...base(),
    grid: { ...base().grid, top: 28, right: 48 },
    tooltip: {
      ...base().tooltip, trigger: "item",
      formatter: (it) => {
        const d = ordenado[it.dataIndex];
        return tituloDica(`${d.nome} (${d.uf})`) + linhaDica(null, "por 100 mil hab./mês", fmt1.format(d.taxa))
          + linhaDica(null, "concessões", fmtInt.format(d.qtd));
      },
    },
    xAxis: eixoValor({ axisLabel: { show: false } }),
    yAxis: eixoCategoria(ordenado.map((d) => d.uf), { inverse: true, axisLabel: { color: CORES.texto, fontSize: 12 } }),
    series: [{
      type: "bar", barMaxWidth: 12,
      data: ordenado.map((d) => ({
        value: d.taxa,
        itemStyle: { color: CORES.serie[0], opacity: filtrando && !ufNoLocal(d.uf) ? 0.3 : 1, borderRadius: [0, 4, 4, 0] },
      })),
      label: { show: true, position: "right", color: CORES.texto2, fontSize: 11, formatter: (it) => fmt1.format(it.value) },
      markLine: {
        silent: true, symbol: "none",
        lineStyle: { color: CORES.texto2, type: [6, 4], width: 1.5 },
        label: { formatter: `Brasil: ${fmt1.format(media)}`, color: CORES.texto2, position: "start", distance: 6 },
        data: [{ xAxis: media }],
      },
    }],
  }, {
    cabecalho: ["UF", "Por 100 mil hab./mês", "Concessões"],
    linhas: ordenado.map((d) => [`${d.nome} (${d.uf})`, fmt1.format(d.taxa), fmtInt.format(d.qtd)]),
  });
}

/* ---------- quem ---------- */

function desenharPiramide() {
  const D = P.dominios;
  const dados = agregar("perfil", ["FAIXA_ETARIA", "SEXO"]);
  const faixas = D.FAIXA_ETARIA.filter((f) => f !== "Não informada");
  const fem = faixas.map(() => 0), masc = faixas.map(() => 0);
  for (const [chave, v] of dados) {
    const [fx, sx] = chave.split("|").map(Number);
    const i = faixas.indexOf(D.FAIXA_ETARIA[fx]);
    if (i < 0) continue;
    if (D.SEXO[sx] === "Feminino") fem[i] += v[0]; else if (D.SEXO[sx] === "Masculino") masc[i] += v[0];
  }
  const soma = fem.reduce((a, b) => a + b, 0) + masc.reduce((a, b) => a + b, 0);
  if (!soma) return vazio("piramide");
  const [cF, cM] = [CORES.serie[0], CORES.serie[1]];

  definir("piramide", {
    ...base(),
    legend: { ...base().legend, data: ["Mulheres", "Homens"] },
    grid: { ...base().grid, left: 8, right: 8 },
    tooltip: {
      ...base().tooltip, trigger: "axis", axisPointer: { type: "shadow", shadowStyle: { color: CORES.borda } },
      formatter: (itens) => {
        const i = itens[0].dataIndex;
        return tituloDica(`${faixas[i]} anos`)
          + linhaDica(cF, `mulheres (${pct((fem[i] / soma) * 100)})`, fmtInt.format(fem[i]))
          + linhaDica(cM, `homens (${pct((masc[i] / soma) * 100)})`, fmtInt.format(masc[i]));
      },
    },
    xAxis: eixoValor({ axisLabel: { color: CORES.texto2, fontSize: 12, formatter: (v) => fmtCompacto.format(Math.abs(v)) } }),
    yAxis: eixoCategoria(faixas, { axisLabel: { color: CORES.texto, fontSize: 12 } }),
    series: [
      { name: "Mulheres", type: "bar", stack: "p", barMaxWidth: 24, data: fem.map((v) => -v),
        itemStyle: { color: cF, borderRadius: [4, 0, 0, 4] } },
      { name: "Homens", type: "bar", stack: "p", barMaxWidth: 24, data: masc,
        itemStyle: { color: cM, borderRadius: [0, 4, 4, 0] } },
    ],
  }, {
    cabecalho: ["Faixa etária", "Mulheres", "Homens", "Total"],
    linhas: faixas.map((f, i) => [f, fmtInt.format(fem[i]), fmtInt.format(masc[i]), fmtInt.format(fem[i] + masc[i])]),
  }, "Pirâmide etária das concessões, mulheres à esquerda e homens à direita");
}

function barrasRanqueadas(nome, linhas, rotuloValor = "concessões") {
  const soma = linhas.reduce((s, l) => s + l.qtd, 0);
  if (!soma) return vazio(nome);
  definir(nome, {
    ...base(),
    grid: { ...base().grid, top: 4, right: 56 },
    tooltip: {
      ...base().tooltip, trigger: "item",
      formatter: (it) => tituloDica(it.name) + linhaDica(null, rotuloValor, fmtInt.format(linhas[it.dataIndex].qtd))
        + linhaDica(null, "do total", pct(it.value)),
    },
    xAxis: eixoValor({ axisLabel: { show: false } }),
    yAxis: eixoCategoria(linhas.map((l) => l.nome), { inverse: true, axisLabel: { color: CORES.texto, fontSize: 12 } }),
    series: [{
      type: "bar", barMaxWidth: 20, data: linhas.map((l) => (l.qtd / soma) * 100),
      itemStyle: { color: CORES.serie[0], borderRadius: [0, 4, 4, 0] },
      label: { show: true, position: "right", color: CORES.texto2, formatter: (it) => pct(it.value) },
    }],
  }, {
    cabecalho: ["Categoria", "Concessões", "% do total"],
    linhas: linhas.map((l) => [l.nome, fmtInt.format(l.qtd), pct((l.qtd / soma) * 100)]),
  });
}

function desenharFiliacao() {
  const D = P.dominios;
  const dados = agregar("filiacao", ["FILIACAO"]);
  barrasRanqueadas("filiacao", D.FILIACAO.map((nome, i) => ({ nome, qtd: (dados.get(i) || [0])[0] })).filter((l) => l.qtd > 0)
    .sort((a, b) => b.qtd - a.qtd));
}

function desenharClientela() {
  const D = P.dominios;
  const g = graficos.clientela;
  const dados = agregar("clientela", ["CLIENTELA"]);
  const partes = D.CLIENTELA.map((nome, i) => ({ nome, qtd: (dados.get(i) || [0])[0], cor: CORES.serie[i] })).filter((p) => p.qtd > 0);
  const soma = partes.reduce((s, p) => s + p.qtd, 0);
  const alvo = g.cartao.querySelector(".segmentos");
  alvo.replaceChildren();
  g.tabela = {
    cabecalho: ["Clientela", "Concessões", "% do total"],
    linhas: partes.map((p) => [p.nome, fmtInt.format(p.qtd), pct((p.qtd / soma) * 100)]),
  };
  if (!g.cartao.querySelector(".tabela").hidden) desenharTabela(g);
  if (!soma) { alvo.textContent = "Sem dados para os filtros selecionados."; return; }

  const barra = document.createElement("div");
  barra.className = "segmentos__barra";
  const largura = alvo.clientWidth || 600;
  partes.forEach((p) => {
    const parte = document.createElement("div");
    parte.className = "segmentos__parte";
    parte.style.flex = `${p.qtd} 1 0`;
    parte.style.background = p.cor;
    parte.tabIndex = 0;
    parte.title = `${p.nome}: ${fmtInt.format(p.qtd)} (${pct((p.qtd / soma) * 100)})`;
    parte.setAttribute("aria-label", parte.title);
    const texto = pct((p.qtd / soma) * 100, 0);
    if ((p.qtd / soma) * largura > texto.length * 8 + 16) parte.textContent = texto;
    barra.appendChild(parte);
  });
  const legenda = document.createElement("div");
  legenda.className = "segmentos__legenda";
  partes.forEach((p) => {
    const item = document.createElement("span");
    const cor = document.createElement("i");
    cor.style.background = p.cor;
    item.append(cor, document.createTextNode(p.nome));
    legenda.appendChild(item);
  });
  alvo.append(barra, legenda);
  alvo.setAttribute("aria-label", partes.map((p) => `${p.nome} ${pct((p.qtd / soma) * 100)}`).join(", "));
}

/* ---------- saúde ---------- */

function desenharCid() {
  const D = P.dominios;
  const porCid = agregar("cid", ["CID_CAPITULO"]);
  const naoInf = D.CID_CAPITULO.indexOf("Não informado");
  const informados = [...porCid].filter(([i]) => i !== naoInf).map(([i, v]) => ({ nome: D.CID_CAPITULO[i], qtd: v[0] }))
    .sort((a, b) => b.qtd - a.qtd);
  const semCid = (porCid.get(naoInf) || [0])[0];
  const somaInf = informados.reduce((s, l) => s + l.qtd, 0);
  if (!somaInf) {
    ["cid", "cid-mulheres", "cid-tendencia"].forEach((n) => vazio(n, "Os grupos selecionados não têm CID. Inclua incapacidade, aposentadorias, BPC ou outros benefícios."));
    return;
  }
  nota("cid", `% das concessões com CID informado · ${pct((semCid / (somaInf + semCid)) * 100)} vieram sem CID`);

  // Até 10 capítulos; o resto vira "Demais capítulos".
  const topo = informados.slice(0, 10);
  const resto = informados.slice(10).reduce((s, l) => s + l.qtd, 0);
  if (resto) topo.push({ nome: "Demais capítulos", qtd: resto });
  barrasRanqueadas("cid", topo);

  // Participação feminina por capítulo, com a média como referência.
  const porCidSexo = agregar("cid", ["CID_CAPITULO", "SEXO"]);
  const fem = new Map(), tot = new Map();
  for (const [chave, v] of porCidSexo) {
    const [c, s] = chave.split("|").map(Number);
    if (c === naoInf) continue;
    tot.set(c, (tot.get(c) || 0) + v[0]);
    if (D.SEXO[s] === "Feminino") fem.set(c, (fem.get(c) || 0) + v[0]);
  }
  const capitulos = informados.slice(0, 10).map((l) => D.CID_CAPITULO.indexOf(l.nome))
    .map((c) => ({ nome: D.CID_CAPITULO[c], qtd: tot.get(c) || 0, pf: tot.get(c) ? ((fem.get(c) || 0) / tot.get(c)) * 100 : 0 }))
    .sort((a, b) => b.pf - a.pf);
  const somaF = [...fem.values()].reduce((a, b) => a + b, 0);
  const somaT = [...tot.values()].reduce((a, b) => a + b, 0);
  const media = somaT ? (somaF / somaT) * 100 : 0;
  definir("cid-mulheres", {
    ...base(),
    grid: { ...base().grid, top: 28, right: 56 },
    tooltip: {
      ...base().tooltip, trigger: "item",
      formatter: (it) => tituloDica(it.name) + linhaDica(null, "de mulheres", pct(it.value))
        + linhaDica(null, "concessões no capítulo", fmtInt.format(capitulos[it.dataIndex].qtd)),
    },
    xAxis: eixoValor({ max: 100, axisLabel: { color: CORES.texto2, fontSize: 12, formatter: (v) => `${v}%` } }),
    yAxis: eixoCategoria(capitulos.map((c) => c.nome), { inverse: true, axisLabel: { color: CORES.texto, fontSize: 12 } }),
    series: [{
      type: "bar", barMaxWidth: 20, data: capitulos.map((c) => c.pf),
      itemStyle: { color: CORES.serie[0], borderRadius: [0, 4, 4, 0] },
      label: { show: true, position: "right", color: CORES.texto2, formatter: (it) => pct(it.value, 0) },
      markLine: {
        silent: true, symbol: "none", lineStyle: { color: CORES.texto2, type: [6, 4], width: 1.5 },
        label: { formatter: `Média: ${pct(media, 0)}`, color: CORES.texto2, position: "start", distance: 6 },
        data: [{ xAxis: media }],
      },
    }],
  }, {
    cabecalho: ["Capítulo da CID", "% mulheres", "Concessões"],
    linhas: capitulos.map((c) => [c.nome, pct(c.pf), fmtInt.format(c.qtd)]),
  });

  // Tendência: participação mensal dos 3 principais capítulos entre os informados.
  const principais = informados.slice(0, 3).map((l) => D.CID_CAPITULO.indexOf(l.nome));
  const porMes = agregar("cid", ["MES", "CID_CAPITULO"]);
  const meses = D.MES.slice(estado.inicio, estado.fim + 1);
  const totMes = new Array(meses.length).fill(0);
  const serie = Object.fromEntries(principais.map((c) => [c, new Array(meses.length).fill(0)]));
  for (const [chave, v] of porMes) {
    const [m, c] = chave.split("|").map(Number);
    if (c === naoInf) continue;
    totMes[m - estado.inicio] += v[0];
    if (serie[c]) serie[c][m - estado.inicio] += v[0];
  }
  const share = (c) => serie[c].map((v, i) => (totMes[i] ? (v / totMes[i]) * 100 : null));
  definir("cid-tendencia", {
    ...base(),
    tooltip: {
      ...base().tooltip, trigger: "axis", axisPointer: { type: "line", lineStyle: { color: CORES.eixo } },
      formatter: (itens) => tituloDica(rotuloMes(meses[itens[0].dataIndex]))
        + itens.map((it) => linhaDica(it.color, it.seriesName, it.value == null ? "–" : pct(it.value))).join(""),
    },
    xAxis: eixoCategoria(meses.map(rotuloMes), { boundaryGap: false }),
    yAxis: eixoValor({ axisLabel: { color: CORES.texto2, fontSize: 12, formatter: (v) => `${v}%` } }),
    series: principais.map((c, k) => ({
      name: D.CID_CAPITULO[c], type: "line", data: share(c), showSymbol: false, symbolSize: 8,
      lineStyle: { width: 2, color: CORES.serie[k] }, itemStyle: { color: CORES.serie[k] },
      emphasis: { focus: "series" },
    })),
  }, {
    cabecalho: ["Mês", ...principais.map((c) => D.CID_CAPITULO[c])],
    linhas: meses.map((mes, i) => [rotuloMes(mes), ...principais.map((c) => (totMes[i] ? pct((serie[c][i] / totMes[i]) * 100) : "–"))]),
  });
}

/* ---------- como é concedido ---------- */

function desenharDespacho() {
  const D = P.dominios;
  const dados = agregar("despacho", ["MES", "DESPACHO"]);
  const meses = D.MES.slice(estado.inicio, estado.fim + 1);
  const tipos = D.DESPACHO;
  const contagem = tipos.map(() => new Array(meses.length).fill(0));
  for (const [chave, v] of dados) {
    const [m, d] = chave.split("|").map(Number);
    contagem[d][m - estado.inicio] += v[0];
  }
  const totMes = meses.map((_, i) => contagem.reduce((s, c) => s + c[i], 0));
  if (!totMes.some((t) => t > 0)) return vazio("despacho");
  const share = contagem.map((c) => c.map((v, i) => (totMes[i] ? (v / totMes[i]) * 100 : 0)));

  definir("despacho", {
    ...base(),
    tooltip: {
      ...base().tooltip, trigger: "axis", axisPointer: { type: "shadow", shadowStyle: { color: CORES.borda } },
      formatter: (itens) => {
        const i = itens[0].dataIndex;
        return tituloDica(rotuloMes(meses[i])) + itens.slice().reverse()
          .map((it) => linhaDica(it.color, `${it.seriesName} (${fmtInt.format(contagem[it.seriesIndex][i])})`, pct(it.value))).join("");
      },
    },
    xAxis: eixoCategoria(meses.map(rotuloMes)),
    yAxis: eixoValor({ max: 100, axisLabel: { color: CORES.texto2, fontSize: 12, formatter: (v) => `${v}%` } }),
    series: tipos.map((t, k) => ({
      name: t, type: "bar", stack: "d", data: share[k], barMaxWidth: 24,
      itemStyle: { color: CORES.serie[k], borderColor: CORES.superficie, borderWidth: 1 },
      emphasis: { focus: "series" },
    })),
  }, {
    cabecalho: ["Mês", ...tipos],
    linhas: meses.map((mes, i) => [rotuloMes(mes), ...tipos.map((_, k) => pct(share[k][i]))]),
  }, "Colunas 100% empilhadas com a participação de cada tipo de despacho por mês");
}

function desenharTempo() {
  const D = P.dominios;
  const dados = agregar("tempo", ["FAIXA_DIAS"]);
  const faixas = D.FAIXA_DIAS.map((nome, i) => ({ nome, qtd: (dados.get(i) || [0])[0] }));
  const soma = faixas.reduce((s, f) => s + f.qtd, 0);
  if (!soma) return vazio("tempo");
  // A média é distorcida por concessões judiciais com início retroativo; a distribuição conta melhor.
  const ate45 = faixas.slice(0, 2).reduce((s, f) => s + f.qtd, 0);
  const maisDeAno = faixas[faixas.length - 1].qtd;
  nota("tempo", `${pct((ate45 / soma) * 100)} despachados em até 45 dias do início e ${pct((maisDeAno / soma) * 100)} depois de mais de 1 ano. O início (DIB) pode ser anterior ao pedido, como em decisões judiciais retroativas.`);

  definir("tempo", {
    ...base(),
    grid: { ...base().grid, top: 28 },
    tooltip: {
      ...base().tooltip, trigger: "item",
      formatter: (it) => tituloDica(it.name) + linhaDica(null, "das concessões", pct(it.value))
        + linhaDica(null, "concessões", fmtInt.format(faixas[it.dataIndex].qtd)),
    },
    xAxis: eixoCategoria(faixas.map((f) => f.nome), { axisLabel: { color: CORES.texto, fontSize: 12 } }),
    yAxis: eixoValor({ axisLabel: { color: CORES.texto2, fontSize: 12, formatter: (v) => `${v}%` } }),
    series: [{
      type: "bar", barMaxWidth: 24,
      data: faixas.map((f, i) => ({ value: (f.qtd / soma) * 100, itemStyle: { color: CORES.ordinal[i], borderRadius: [4, 4, 0, 0] } })),
      label: { show: true, position: "top", color: CORES.texto2, formatter: (it) => pct(it.value) },
    }],
  }, {
    cabecalho: ["Tempo até o despacho", "% das concessões", "Concessões"],
    linhas: faixas.map((f) => [f.nome, pct((f.qtd / soma) * 100), fmtInt.format(f.qtd)]),
  });
}

/* ---------- estado no endereço da página ---------- */

function salvarNoEndereco() {
  const partes = [`periodo=${estado.periodo === "custom" ? `${P.dominios.MES[estado.inicio]}:${P.dominios.MES[estado.fim]}` : estado.periodo}`];
  if (estado.local.tipo !== "brasil") partes.push(`local=${estado.local.tipo}:${encodeURIComponent(estado.local.valor)}`);
  if (estado.macros.size < P.ordem_macro.length) {
    partes.push(`grupos=${P.ordem_macro.map((m, i) => (estado.macros.has(m) ? i : null)).filter((i) => i !== null).join(",")}`);
  }
  history.replaceState(null, "", `#${partes.join("&")}`);
}

function lerDoEndereco() {
  const params = new URLSearchParams(location.hash.slice(1));
  return { periodo: params.get("periodo"), local: params.get("local"), grupos: params.get("grupos") };
}

/* ---------- atualização geral ---------- */

function atualizar() {
  MASC = montarMascaras();
  salvarNoEndereco();
  const main = document.getElementById("conteudo");
  main.setAttribute("aria-busy", "true");
  requestAnimationFrame(() => {
    desenharKpis();
    desenharSerie();
    desenharGrupos();
    const ufs = taxasPorUf();
    desenharMapa(ufs);
    desenharRankingUf(ufs);
    desenharPiramide();
    desenharFiliacao();
    desenharClientela();
    desenharCid();
    desenharDespacho();
    desenharTempo();
    main.setAttribute("aria-busy", "false");
  });
}

/* ---------- controles ---------- */

function opcoesPeriodo() {
  const meses = P.dominios.MES;
  const n = meses.length;
  const opcoes = [{ id: "ult12", rotulo: "Últimos 12 meses", ini: Math.max(0, n - 12), fim: n - 1 }];
  const anos = [...new Set(meses.map((m) => m.slice(0, 4)))].reverse();
  anos.forEach((ano) => {
    const ini = meses.findIndex((m) => m.startsWith(ano));
    const fim = meses.length - 1 - [...meses].reverse().findIndex((m) => m.startsWith(ano));
    const completo = fim - ini === 11;
    opcoes.push({ id: ano, rotulo: completo ? ano : `${ano} (${rotuloMes(meses[ini]).split("/")[0]}–${rotuloMes(meses[fim]).split("/")[0]})`, ini, fim });
  });
  opcoes.push({ id: "tudo", rotulo: `Todo o período (${rotuloMes(meses[0])} a ${rotuloMes(meses[n - 1])})`, ini: 0, fim: n - 1 });
  opcoes.push({ id: "custom", rotulo: "Personalizado…" });
  return opcoes;
}

function montarControles() {
  const D = P.dominios;
  const periodos = opcoesPeriodo();
  const selPeriodo = document.getElementById("filtro-periodo");
  periodos.forEach((p) => selPeriodo.add(new Option(p.rotulo, p.id)));

  const selIni = document.getElementById("filtro-inicio");
  const selFim = document.getElementById("filtro-fim");
  D.MES.forEach((m, i) => { selIni.add(new Option(rotuloMes(m), i)); selFim.add(new Option(rotuloMes(m), i)); });

  const aplicarPeriodo = (id) => {
    estado.periodo = id;
    const p = periodos.find((x) => x.id === id);
    document.getElementById("intervalo").hidden = id !== "custom";
    if (id !== "custom") { estado.inicio = p.ini; estado.fim = p.fim; }
    selIni.value = estado.inicio; selFim.value = estado.fim;
  };
  selPeriodo.addEventListener("change", () => { aplicarPeriodo(selPeriodo.value); atualizar(); });
  const mudarIntervalo = (quem) => {
    let ini = +selIni.value, fim = +selFim.value;
    if (ini > fim) { if (quem === "ini") fim = ini; else ini = fim; }
    estado.inicio = ini; estado.fim = fim; selIni.value = ini; selFim.value = fim;
    atualizar();
  };
  selIni.addEventListener("change", () => mudarIntervalo("ini"));
  selFim.addEventListener("change", () => mudarIntervalo("fim"));

  const selLocal = document.getElementById("filtro-local");
  selLocal.add(new Option("Brasil", "brasil"));
  const grRegiao = document.createElement("optgroup"); grRegiao.label = "Regiões";
  ["Norte", "Nordeste", "Centro-Oeste", "Sudeste", "Sul"].forEach((r) => grRegiao.appendChild(new Option(r, `regiao:${r}`)));
  const grUf = document.createElement("optgroup"); grUf.label = "Unidades da Federação";
  Object.entries(P.ufs).sort((a, b) => a[1].nome.localeCompare(b[1].nome, "pt-BR"))
    .forEach(([uf, info]) => grUf.appendChild(new Option(`${info.nome} (${uf})`, `uf:${uf}`)));
  selLocal.append(grRegiao, grUf);
  selLocal.addEventListener("change", () => { definirLocal(selLocal.value); atualizar(); });

  const chips = document.getElementById("filtro-grupos");
  P.ordem_macro.forEach((macro, i) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "chip"; b.dataset.macro = macro;
    const cor = document.createElement("span"); cor.className = "chip__cor"; cor.style.background = CORES.serie[i];
    b.append(cor, document.createTextNode(macro));
    b.addEventListener("click", () => {
      if (estado.macros.has(macro)) {
        if (estado.macros.size === 1) return; // ao menos um grupo
        estado.macros.delete(macro);
      } else estado.macros.add(macro);
      sincronizarChips();
      atualizar();
    });
    chips.appendChild(b);
  });

  document.getElementById("limpar").addEventListener("click", () => {
    selPeriodo.value = "ult12"; aplicarPeriodo("ult12");
    selLocal.value = "brasil"; definirLocal("brasil");
    estado.macros = new Set(P.ordem_macro); sincronizarChips();
    atualizar();
  });

  // Clique no mapa ou no ranking seleciona a UF (clicar de novo volta para Brasil).
  const cliqueUf = (uf) => {
    const valor = estado.local.tipo === "uf" && estado.local.valor === uf ? "brasil" : `uf:${uf}`;
    selLocal.value = valor; definirLocal(valor); atualizar();
  };
  graficos.mapa.inst.on("click", (e) => e.name && P.ufs[e.name] && cliqueUf(e.name));
  graficos["ranking-uf"].inst.on("click", (e) => e.name && P.ufs[e.name] && cliqueUf(e.name));

  document.getElementById("botao-tema").addEventListener("click", () => {
    const escuro = cssVar("color-scheme") === "dark" || getComputedStyle(document.documentElement).colorScheme === "dark";
    document.documentElement.dataset.theme = escuro ? "light" : "dark";
    localStorage.setItem("tema", escuro ? "claro" : "escuro");
    aplicarTema();
  });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", aplicarTema);

  // Estado inicial: o do endereço, se houver; senão últimos 12 meses, Brasil, todos os grupos.
  const salvo = lerDoEndereco();
  estado.macros = new Set(P.ordem_macro);
  if (salvo.grupos) {
    const escolhidos = salvo.grupos.split(",").map(Number).filter((i) => P.ordem_macro[i]).map((i) => P.ordem_macro[i]);
    if (escolhidos.length) estado.macros = new Set(escolhidos);
  }
  if (salvo.local) {
    const valor = decodeURIComponent(salvo.local);
    if ([...selLocal.options].some((o) => o.value === valor)) { selLocal.value = valor; definirLocal(valor); }
  }
  const intervalo = salvo.periodo && salvo.periodo.match(/^(\d{4}-\d{2}):(\d{4}-\d{2})$/);
  if (intervalo && D.MES.includes(intervalo[1]) && D.MES.includes(intervalo[2])) {
    selPeriodo.value = "custom"; aplicarPeriodo("custom");
    estado.inicio = D.MES.indexOf(intervalo[1]); estado.fim = Math.max(estado.inicio, D.MES.indexOf(intervalo[2]));
    selIni.value = estado.inicio; selFim.value = estado.fim;
  } else {
    const id = periodos.some((p) => p.id === salvo.periodo && p.id !== "custom") ? salvo.periodo : "ult12";
    selPeriodo.value = id; aplicarPeriodo(id);
  }
  sincronizarChips();
}

function definirLocal(valor) {
  if (valor === "brasil") estado.local = { tipo: "brasil" };
  else { const [tipo, v] = valor.split(":"); estado.local = { tipo, valor: v }; }
}

function sincronizarChips() {
  document.querySelectorAll(".chip").forEach((b) => b.setAttribute("aria-pressed", String(estado.macros.has(b.dataset.macro))));
}

function aplicarTema() {
  CORES = lerCores();
  document.querySelectorAll(".chip").forEach((b) => {
    b.querySelector(".chip__cor").style.background = corDoMacro(b.dataset.macro);
  });
  atualizar();
}

/* ---------- início ---------- */

async function iniciar() {
  try {
    const [painel, malha] = await Promise.all([
      fetch("dados/painel.json").then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }),
      fetch("dados/br_uf.json").then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }),
    ]);
    P = painel;
    echarts.registerMap("BR", malha);
  } catch (erro) {
    const aviso = document.getElementById("erro");
    aviso.textContent = location.protocol === "file:"
      ? "Abra o painel por um servidor local (ex.: python -m http.server dentro da pasta docs); o navegador bloqueia a leitura dos dados a partir de file://."
      : "Não foi possível carregar os dados do painel.";
    aviso.hidden = false;
    return;
  }
  CORES = lerCores();
  const meses = P.dominios.MES;
  document.getElementById("subtitulo").textContent =
    `Todas as concessões de benefícios do INSS de ${rotuloMes(meses[0])} a ${rotuloMes(meses[meses.length - 1])}: aposentadorias, auxílios, pensões, salário-maternidade e BPC. Dados abertos do governo, atualizados até ${rotuloMes(meses[meses.length - 1])}.`;
  document.getElementById("fontes").textContent = `${P.fonte.concessoes}. ${P.fonte.populacao}.`;
  registrarGraficos();
  montarControles();
  atualizar();
}

document.addEventListener("DOMContentLoaded", iniciar);
