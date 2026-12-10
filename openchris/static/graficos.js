(() => {
  const dados = JSON.parse(document.getElementById('dados').textContent);
  const estilo = getComputedStyle(document.documentElement);
  const tok = (n) => estilo.getPropertyValue(n).trim();
  const tema = {
    texto: tok('--color-ink'),
    suave: tok('--color-ink-2'),
    apagado: tok('--color-muted'),
    linha: tok('--color-rule'),
    cartao: tok('--color-paper-2'),
    trilho: tok('--color-rule'),
    dicaFundo: tok('--color-paper-3'),
    dicaBorda: tok('--color-rule-2'),
    ganho: tok('--color-gain'),
    perda: tok('--color-loss'),
    alerta: tok('--color-warn'),
    segunda: tok('--color-second'),
    fonte: 'Sora, system-ui, sans-serif',
  };
  const calmo = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const cor = (nome) => dados.cores[nome] || tema.apagado;
  const moeda = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });
  const brl = (v) => moeda.format(v).replace('-', '−');
  const curto = (v) => {
    const a = Math.abs(v);
    if (a >= 1e6) return `${(v / 1e6).toLocaleString('pt-BR', { maximumFractionDigits: 2 })} mi`;
    if (a >= 1e3) return `${(v / 1e3).toLocaleString('pt-BR', { maximumFractionDigits: a >= 1e4 ? 0 : 1 })} mil`;
    return v.toLocaleString('pt-BR', { maximumFractionDigits: 0 });
  };
  const pct = (v, casas = 1) => `${(v * 100).toLocaleString('pt-BR', { minimumFractionDigits: casas, maximumFractionDigits: casas })}%`;
  const sinal = (v) => (v > 0 ? '+' : '');

  const dica = {
    backgroundColor: tema.dicaFundo, borderColor: tema.dicaBorda, borderWidth: 1, padding: [9, 12],
    textStyle: { color: tema.texto, fontFamily: tema.fonte, fontSize: 13 },
    extraCssText: 'border-radius:12px;',
  };
  const eixoValor = (extra = {}) => ({
    type: 'value', axisLabel: { color: tema.apagado, fontFamily: tema.fonte, formatter: curto },
    splitLine: { lineStyle: { color: tema.linha } }, ...extra,
  });
  const eixoRotulo = (itens, extra = {}) => ({
    type: 'category', data: itens, axisTick: { show: false }, axisLine: { lineStyle: { color: tema.linha } },
    axisLabel: { color: tema.suave, fontFamily: tema.fonte }, ...extra,
  });
  const base = { textStyle: { fontFamily: tema.fonte }, animation: !calmo, animationDuration: 600 };
  const linhaDica = (nome, valor, corMarca) =>
    `<div style="display:flex;gap:14px;justify-content:space-between;align-items:center">` +
    `<span><i style="display:inline-block;width:9px;height:9px;border-radius:3px;margin-right:7px;background:${corMarca}"></i>${nome}</span>` +
    `<b>${valor}</b></div>`;
  const legenda = { bottom: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 10, itemGap: 18, textStyle: { color: tema.suave, fontFamily: tema.fonte } };

  // Tabela mês a mês do comparativo: rendimento de cada série no mês, com as séries marcadas
  const escapa = (t) => String(t).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const tabelaMeses = (datas, linhas, ref, inicioParcial) => {
    const tabela = document.getElementById('comp-meses');
    if (!tabela) return;
    const fins = [];  // índice do último pregão de cada mês
    datas.forEach((d, k) => { if (k === datas.length - 1 || datas[k + 1].slice(0, 7) !== d.slice(0, 7)) fins.push(k); });
    const valor = (l, k) => (l.dados[k] === null ? null : 1 + l.dados[k]);
    const meses = fins.map((k, j) => {
      const antes = j ? fins[j - 1] : 0;
      return { mes: datas[k].slice(0, 7), parcial: j === 0 && inicioParcial,
        r: linhas.map((l) => { const a = valor(l, antes), b = valor(l, k); return a && b ? b / a - 1 : null; }) };
    });
    const iC = linhas.findIndex((l) => l.nome === 'Carteira-alvo');
    const iR = linhas.findIndex((l) => l.nome === ref);
    const dif = iC >= 0 && iR >= 0;
    const cel = (x) => { if (x === null) return '<td class="n">—</td>'; const v = Math.round(x * 1000) / 1000 || 0;
      return `<td class="n ${v > 0 ? 'ganho' : v < 0 ? 'perda' : ''}">${sinal(v)}${pct(v)}</td>`; };
    const nomeMes = (m) => new Date(`${m}-15T12:00`).toLocaleDateString('pt-BR', { month: 'short', year: 'numeric' }).replace('. de ', '/').replace(' de ', '/');
    const linhaTabela = (rotulo, r) => `<tr><th scope="row">${rotulo}</th>${r.map(cel).join('')}` +
      (dif ? cel(r[iC] !== null && r[iR] !== null ? r[iC] - r[iR] : null) : '') + '</tr>';
    const total = linhas.map((l) => { const v = fim(l); return v === null || v === undefined ? null : v; });
    if (!linhas.length) { tabela.innerHTML = '<tbody><tr><td>Marque ao menos uma série.</td></tr></tbody>'; return; }
    tabela.innerHTML = `<thead><tr><th scope="col">Mês</th>${linhas.map((l) => `<th scope="col" class="n">${escapa(l.nome)}</th>`).join('')}` +
      (dif ? `<th scope="col" class="n">Carteira − ${escapa(ref)}</th>` : '') + '</tr></thead>' +
      `<tbody>${[...meses].reverse().map((m) => linhaTabela(nomeMes(m.mes) + (m.parcial ? ' <small>desde o dia ' + Number(datas[0].slice(8)) + '</small>' : ''), m.r)).join('')}</tbody>` +
      `<tfoot>${linhaTabela('No período', total)}</tfoot>`;
  };
  const fim = (l) => l.dados[l.dados.length - 1];

  const montadores = {
    composicao: () => ({
      tooltip: { ...dica, trigger: 'item', formatter: (p) => linhaDica(p.name, `${brl(p.value)} · ${pct(p.percent / 100)}`, p.color) },
      title: {
        text: curto(dados.patrimonio), subtext: 'patrimônio', left: 'center', top: '39%',
        textStyle: { color: tema.texto, fontFamily: tema.fonte, fontSize: 22, fontWeight: 700 },
        subtextStyle: { color: tema.apagado, fontFamily: tema.fonte, fontSize: 12 }, itemGap: 4,
      },
      series: [{
        type: 'pie', radius: ['62%', '90%'], padAngle: 2, minAngle: 3, label: { show: false },
        itemStyle: { borderRadius: 7 }, emphasis: { scaleSize: 5 },
        data: dados.composicao.map((f) => ({ name: f.nome, value: f.valor, itemStyle: { color: cor(f.nome) } })),
      }],
    }),

    reserva: () => {
      const valor = Math.round(dados.reserva.pct * 100);
      return {
        series: [{
          type: 'gauge', startAngle: 220, endAngle: -40, min: 0, max: Math.max(100, valor), radius: '100%', center: ['50%', '56%'],
          progress: { show: true, width: 16, roundCap: true, itemStyle: { color: cor('Reserva de emergência') } },
          axisLine: { roundCap: true, lineStyle: { width: 16, color: [[1, tema.trilho]] } },
          pointer: { show: false }, axisTick: { show: false }, splitLine: { show: false }, axisLabel: { show: false },
          detail: { valueAnimation: !calmo, formatter: '{value}%', offsetCenter: [0, '2%'], color: tema.texto, fontFamily: tema.fonte, fontSize: 34, fontWeight: 700 },
          title: { offsetCenter: [0, '30%'], color: tema.apagado, fontFamily: tema.fonte, fontSize: 12 },
          data: [{ value: valor, name: 'da meta' }],
        }],
      };
    },

    historico: () => {
      const h = dados.historico;
      return {
        tooltip: {
          ...dica, trigger: 'axis',
          formatter: (itens) => {
            const ponto = h.pontos[itens[0].dataIndex];
            const linhas = itens.filter((i) => i.value[1] > 0).reverse().map((i) => linhaDica(i.seriesName, brl(i.value[1]), i.color));
            return `<div style="margin-bottom:6px;color:${tema.suave}">${new Date(`${ponto.data}T12:00`).toLocaleDateString('pt-BR')}</div>` +
              linhas.join('') + `<div style="margin-top:6px;border-top:1px solid ${tema.dicaBorda};padding-top:6px">${linhaDica('Patrimônio', brl(ponto.total), 'transparent')}</div>`;
          },
        },
        legend: legenda,
        grid: { left: 8, right: 16, top: 16, bottom: 44, containLabel: true },
        xAxis: { type: 'time', axisLine: { lineStyle: { color: tema.linha } }, splitLine: { show: false },
          axisLabel: { color: tema.suave, fontFamily: tema.fonte, hideOverlap: true, formatter: (v) => new Date(v).toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' }) } },
        yAxis: eixoValor(),
        series: h.series.map((nome, i) => ({
          name: nome, type: 'line', stack: 'total', smooth: 0.25, symbol: 'circle', symbolSize: 5, showSymbol: h.pontos.length < 40,
          lineStyle: { width: 2, color: cor(nome) }, itemStyle: { color: cor(nome) }, areaStyle: { color: cor(nome), opacity: 0.32 },
          data: h.pontos.map((p) => [p.data, p.valores[i]]),
        })),
      };
    },

    instituicoes: () => {
      const d = dados.instituicoes;
      return {
        tooltip: {
          ...dica, trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(255,255,255,.04)' } },
          formatter: (itens) => `<div style="margin-bottom:6px;color:${tema.suave}">${itens[0].name}</div>` +
            itens.filter((i) => i.value > 0).map((i) => linhaDica(i.seriesName, brl(i.value), i.color)).join(''),
        },
        grid: { left: 14, right: 30, top: 6, bottom: 4, containLabel: true },
        xAxis: eixoValor({ splitNumber: 4 }),
        yAxis: eixoRotulo(d.nomes, { inverse: true, axisLine: { show: false } }),
        series: d.classes.map((nome, i) => ({
          name: nome, type: 'bar', stack: 'total', barWidth: 22, data: d.valores[i],
          itemStyle: { color: cor(nome), borderColor: tema.cartao, borderWidth: 1, borderRadius: 3 },
        })),
      };
    },

    mapa: () => {
      const totalRv = dados.rv.reduce((soma, a) => soma + a.valor, 0) || 1;
      return {
      tooltip: {
        ...dica,
        formatter: (p) => {
          const a = p.data.ativo;
          if (!a) return '';
          return `<div style="margin-bottom:6px"><b>${a.ticker}</b> <span style="color:${tema.suave}">· ${a.classe} · ${a.instituicao}</span></div>` +
            linhaDica('Valor', brl(a.valor), 'transparent') +
            (a.rentab === null ? '' : linhaDica('Rentabilidade', `${sinal(a.rentab)}${pct(a.rentab)}`.replace('-', '−'), 'transparent')) +
            (a.lucro === null ? '' : linhaDica('Resultado', `${sinal(a.lucro)}${brl(a.lucro)}`, 'transparent'));
        },
      },
      visualMap: { show: false, type: 'continuous', dimension: 1, min: -30, max: 30, inRange: { color: [tema.perda, tema.dicaBorda, tema.ganho] } },
      series: [{
        type: 'treemap', left: 0, right: 0, top: 0, bottom: 0, roam: false, nodeClick: false, breadcrumb: { show: false },
        visualDimension: 1, squareRatio: 1.3,
        itemStyle: { borderColor: tema.cartao, borderWidth: 2, gapWidth: 2, borderRadius: 6 },
        label: {
          color: tema.texto, fontFamily: tema.fonte, fontWeight: 600, fontSize: 13, overflow: 'truncate',
          formatter: (p) => {
            const a = p.data.ativo;
            const parte = a.valor / totalRv;
            if (parte < 0.004) return '';
            if (parte < 0.02 || a.rentab === null) return `{p|${a.ticker}}`;
            return `${a.ticker}\n{r|${sinal(a.rentab)}${pct(a.rentab)}}`.replace('-', '−');
          },
          rich: { r: { fontSize: 11, fontWeight: 500, color: 'rgba(242,243,245,.86)', lineHeight: 16 }, p: { fontSize: 10, fontWeight: 600 } },
        },
        data: dados.rv.map((a) => ({
          name: `${a.ticker} · ${a.instituicao}`, ativo: a,
          value: [a.valor, a.rentab === null ? 0 : Math.max(-30, Math.min(30, a.rentab * 100))],
        })),
      }],
      };
    },

    lucros: () => {
      const d = dados.lucros;
      return {
        tooltip: { ...dica, trigger: 'item', formatter: (p) => linhaDica(p.name, `${sinal(p.value)}${brl(p.value)}`, p.color) },
        grid: { left: 4, right: 20, top: 4, bottom: 4, containLabel: true },
        xAxis: eixoValor({ splitNumber: 4 }),
        yAxis: eixoRotulo(d.map((x) => x.ticker), { axisLine: { show: false }, axisLabel: { color: tema.suave, fontFamily: tema.fonte, fontSize: 11, interval: 0 } }),
        series: [{
          type: 'bar', barMaxWidth: 14,
          data: d.map((x) => ({ value: Math.round(x.lucro * 100) / 100, itemStyle: { color: x.lucro >= 0 ? tema.ganho : tema.perda, borderRadius: x.lucro >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4] } })),
        }],
      };
    },

    vencimentos: () => {
      const d = dados.vencimentos;
      const serie = (nome, campo, corSerie) => ({
        name: nome, type: 'bar', stack: 'total', barMaxWidth: 46, data: d.map((v) => v[campo]),
        itemStyle: { color: corSerie, borderColor: tema.cartao, borderWidth: 1, borderRadius: 4 },
      });
      return {
        tooltip: {
          ...dica, trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(255,255,255,.04)' } },
          formatter: (itens) => `<div style="margin-bottom:6px;color:${tema.suave}">Vence em ${itens[0].name}</div>` +
            itens.filter((i) => i.value > 0).map((i) => linhaDica(i.seriesName, brl(i.value), i.color)).join(''),
        },
        legend: legenda,
        grid: { left: 4, right: 12, top: 26, bottom: 36, containLabel: true },
        xAxis: eixoRotulo(d.map((v) => String(v.ano))),
        yAxis: eixoValor({ splitNumber: 4 }),
        series: [
          serie('Reserva de emergência', 'reserva', cor('Reserva de emergência')),
          { ...serie('Diagrama', 'diagrama', cor('Renda Fixa')),
            label: { show: true, position: 'top', color: tema.suave, fontFamily: tema.fonte, fontSize: 11, formatter: (p) => curto(d[p.dataIndex].reserva + d[p.dataIndex].diagrama) } },
        ],
      };
    },

    emissores: () => {
      const d = dados.emissores;
      return {
        tooltip: { ...dica, trigger: 'item', formatter: (p) => linhaDica(d[p.dataIndex].nome, `${brl(d[p.dataIndex].valor)} · ${pct(d[p.dataIndex].pct)} do limite`, p.color) },
        grid: { left: 4, right: 56, top: 4, bottom: 4, containLabel: true },
        xAxis: { type: 'value', min: 0, max: 100, axisLabel: { color: tema.apagado, fontFamily: tema.fonte, formatter: '{value}%' }, splitLine: { lineStyle: { color: tema.linha } } },
        yAxis: eixoRotulo(d.map((e) => e.nome), { inverse: true, axisLine: { show: false }, axisLabel: { color: tema.suave, fontFamily: tema.fonte, fontSize: 11, width: 118, overflow: 'truncate' } }),
        series: [{
          type: 'bar', barWidth: 16, showBackground: true, backgroundStyle: { color: tema.trilho, borderRadius: 4 },
          data: d.map((e) => ({ value: Math.min(100, e.pct * 100), itemStyle: { color: e.pct > 1 ? tema.perda : e.pct > 0.8 ? tema.alerta : cor('Renda Fixa'), borderRadius: 4 } })),
          label: { show: true, position: 'right', color: tema.suave, fontFamily: tema.fonte, fontSize: 11, formatter: (p) => curto(d[p.dataIndex].valor) },
        }],
      };
    },

    gastos: () => {
      const g = dados.gastos;
      const fechados = g.parcial ? g.consumo.slice(0, -1) : g.consumo;
      const media = fechados.length ? fechados.reduce((a, b) => a + b, 0) / fechados.length : 0;
      return {
        tooltip: { ...dica, trigger: 'item', formatter: (p) => linhaDica(p.name + (g.parcial && p.dataIndex === g.consumo.length - 1 ? ' (mês em andamento)' : ''), brl(p.value), p.color) },
        grid: { left: 4, right: 64, top: 30, bottom: 4, containLabel: true },
        xAxis: eixoRotulo(g.meses),
        yAxis: eixoValor({ splitNumber: 4 }),
        series: [{
          type: 'bar', barMaxWidth: 38,
          data: g.consumo.map((v, i) => ({
            value: Math.round(v * 100) / 100,
            itemStyle: { borderRadius: [5, 5, 0, 0], opacity: g.parcial && i === g.consumo.length - 1 ? 0.45 : 1,
              color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: tema.segunda }, { offset: 1, color: tema.segunda }]) },
          })),
          label: { show: true, position: 'top', color: tema.suave, fontFamily: tema.fonte, fontSize: 11, formatter: (p) => curto(p.value) },
          markLine: media ? {
            silent: true, symbol: 'none', lineStyle: { color: tema.suave, type: 'dashed', width: 1 },
            label: { color: tema.suave, fontFamily: tema.fonte, fontSize: 11, position: 'end', formatter: `média\n${curto(media)}` },
            data: [{ yAxis: media }],
          } : undefined,
        }],
      };
    },

    fluxo: () => {
      const f = dados.fluxo;
      const serie = (nome, valores, corSerie) => ({
        name: nome, type: 'bar', barMaxWidth: 18, barGap: '15%', data: valores.map((v) => Math.round(v * 100) / 100),
        itemStyle: { color: corSerie, borderRadius: [4, 4, 0, 0] },
      });
      return {
        tooltip: {
          ...dica, trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(255,255,255,.04)' } },
          formatter: (itens) => `<div style="margin-bottom:6px;color:${tema.suave}">${itens[0].name}</div>` +
            itens.map((i) => linhaDica(i.seriesName, brl(i.value), i.color)).join('') +
            linhaDica('Líquido aplicado', brl(f.aplicacoes[itens[0].dataIndex] - f.resgates[itens[0].dataIndex]), 'transparent'),
        },
        legend: legenda,
        grid: { left: 4, right: 12, top: 14, bottom: 36, containLabel: true },
        xAxis: eixoRotulo(f.meses),
        yAxis: eixoValor({ splitNumber: 4 }),
        series: [serie('Aplicações', f.aplicacoes, tema.segunda), serie('Resgates', f.resgates, cor('Ações Nacionais'))],
      };
    },

    proventos: () => {
      const f = dados.fluxo;
      return {
        tooltip: { ...dica, trigger: 'item', formatter: (p) => linhaDica(p.name, brl(p.value), p.color) },
        grid: { left: 4, right: 8, top: 14, bottom: 4, containLabel: true },
        xAxis: eixoRotulo(f.meses, { axisLabel: { color: tema.suave, fontFamily: tema.fonte, fontSize: 10, interval: 1 } }),
        yAxis: eixoValor({ splitNumber: 3 }),
        series: [{ type: 'bar', barMaxWidth: 16, data: f.proventos.map((v) => Math.round(v * 100) / 100), itemStyle: { color: tema.ganho, borderRadius: [4, 4, 0, 0] } }],
      };
    },

    // --- Aba Ações ---
    acoesAderencia: () => {
      const e = dados.acoes;
      const hoje = Math.round(e.aderencia * 100);
      const depois = Math.round(e.aderencia_depois * 100);
      const itens = [{ value: hoje, name: 'hoje', itemStyle: { color: tema.segunda } }];
      if (depois > hoje) itens.unshift({ value: depois, name: '', itemStyle: { color: tema.segunda, opacity: 0.35 } });
      return {
        series: [{
          type: 'gauge', startAngle: 220, endAngle: -40, min: 0, max: 100, radius: '100%', center: ['50%', '56%'],
          progress: { show: true, overlap: true, width: 16, roundCap: true },
          axisLine: { roundCap: true, lineStyle: { width: 16, color: [[1, tema.trilho]] } },
          pointer: { show: false }, axisTick: { show: false }, splitLine: { show: false }, axisLabel: { show: false },
          detail: { show: false }, title: { show: false },
          data: itens,
        }],
        graphic: [
          { type: 'text', left: 'center', top: '40%', style: { text: `${hoje}%`, fill: tema.texto, font: `700 34px ${tema.fonte}`, align: 'center' } },
          { type: 'text', left: 'center', top: '62%', style: { text: depois > hoje ? `${depois}% depois das ordens` : 'do índice', fill: tema.apagado, font: `12px ${tema.fonte}`, align: 'center' } },
        ],
      };
    },

    acoesPesos: () => {
      // Só o que você tem hoje contra o peso alvo; as compras sugeridas ficam fora do gráfico
      const d = dados.acoes.pesos;
      const nomes = d.map((x) => x.t);
      return {
        tooltip: {
          ...dica, trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(255,255,255,.04)' } },
          formatter: (itens) => {
            const x = d[itens[0].dataIndex];
            return `<div style="margin-bottom:6px"><b>${x.t}</b> <span style="color:${tema.suave}">· ${x.nome}</span></div>` +
              linhaDica('Peso alvo', pct(x.alvo), tema.texto) + linhaDica('Seu peso hoje', pct(x.hoje), cor('Ações Nacionais'));
          },
        },
        legend: { ...legenda, data: ['Hoje', 'Peso alvo'] },
        grid: { left: 4, right: 24, top: 4, bottom: 40, containLabel: true },
        xAxis: { type: 'value', axisLabel: { color: tema.apagado, fontFamily: tema.fonte, formatter: (v) => `${v}%` }, splitLine: { lineStyle: { color: tema.linha } } },
        yAxis: eixoRotulo(nomes, { inverse: true, axisLine: { show: false }, axisLabel: { color: tema.suave, fontFamily: tema.fonte, fontSize: 11, interval: 0 } }),
        series: [
          { name: 'Hoje', type: 'bar', barWidth: 12, data: d.map((x) => +(x.hoje * 100).toFixed(2)),
            itemStyle: { color: cor('Ações Nacionais'), borderRadius: 4 } },
          { name: 'Peso alvo', type: 'scatter', symbol: 'rect', symbolSize: [3, 20], z: 5, data: d.map((x) => +(x.alvo * 100).toFixed(2)),
            itemStyle: { color: tema.texto } },
        ],
      };
    },

    acoesCompras: () => {
      const d = dados.acoes.compras;
      const total = d.reduce((s, x) => s + x.valor, 0);
      return {
        tooltip: { ...dica, trigger: 'item', formatter: (p) => linhaDica(`${p.name}`, `${brl(p.value)} · ${pct(p.percent / 100)}`, p.color) },
        title: {
          text: brl(total).replace(/,\d\d$/, ''), subtext: 'em compras', left: 'center', top: '38%',
          textStyle: { color: tema.texto, fontFamily: tema.fonte, fontSize: 18, fontWeight: 700 },
          subtextStyle: { color: tema.apagado, fontFamily: tema.fonte, fontSize: 12 }, itemGap: 4,
        },
        series: [{
          type: 'pie', radius: ['60%', '88%'], padAngle: 2, minAngle: 4, itemStyle: { borderRadius: 6 },
          label: { show: false }, emphasis: { scaleSize: 4 },
          data: d.map((x, i) => ({ name: x.t, value: x.valor, itemStyle: { color: tema.segunda, opacity: 1 - (i / Math.max(d.length, 1)) * 0.7 } })),
        }],
      };
    },

    acoesSaindo: () => {
      const d = dados.acoes.saindo;
      const corPreco = (x) => (x.situacao === 'liberada' ? tema.ganho : ['prazo', 'decidida'].includes(x.situacao) ? tema.perda : cor('Ações Nacionais'));
      return {
        tooltip: {
          ...dica, trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(255,255,255,.04)' } },
          formatter: (itens) => {
            const x = d[itens[0].dataIndex];
            return `<div style="margin-bottom:6px"><b>${x.t}</b> <span style="color:${tema.suave}">· ${x.nome}</span></div>` +
              linhaDica('Cotação / preço médio', x.preco_pm === null ? 'sem preço médio' : pct(x.preco_pm), corPreco(x)) +
              linhaDica('Prazo corrido', `${pct(x.prazo, 0)} (até ${x.limite})`, tema.apagado);
          },
        },
        legend: { ...legenda, data: ['Cotação até o preço médio', 'Prazo corrido'] },
        grid: { left: 12, right: 110, top: 4, bottom: 40, containLabel: true },
        xAxis: { type: 'value', min: 0, max: 100, axisLabel: { color: tema.apagado, fontFamily: tema.fonte, formatter: (v) => `${v}%` }, splitLine: { lineStyle: { color: tema.linha } } },
        yAxis: eixoRotulo(d.map((x) => x.t), { inverse: true, axisLine: { show: false } }),
        series: [
          { name: 'Cotação até o preço médio', type: 'bar', barWidth: 14, barGap: '30%', showBackground: true, backgroundStyle: { color: tema.trilho, borderRadius: 4 }, itemStyle: { color: cor('Ações Nacionais') },
            data: d.map((x) => ({ value: x.preco_pm === null ? 0 : +(x.preco_pm * 100).toFixed(1), itemStyle: { color: corPreco(x), borderRadius: 4 } })),
            label: { show: true, position: 'right', color: tema.suave, fontFamily: tema.fonte, fontSize: 11,
              formatter: (p) => { const x = d[p.dataIndex]; return x.situacao === 'liberada' ? 'liberada' : x.situacao === 'decidida' ? 'venda decidida' : x.falta === null ? '' : `precisa subir ${pct(x.falta)}`; } } },
          { name: 'Prazo corrido', type: 'bar', barWidth: 6, data: d.map((x) => +(x.prazo * 100).toFixed(1)),
            itemStyle: { color: tema.apagado, borderRadius: 3 } },
        ],
      };
    },

    comparativo: (meses = 0) => {
      const c = dados.comparativo;
      const ref = c.referencia;
      // início do período: o primeiro pregão a partir de hoje menos N meses
      let i0 = 0;
      if (meses) {
        const corte = new Date(`${c.datas[c.datas.length - 1]}T12:00`);
        corte.setMonth(corte.getMonth() - meses);
        const iso = corte.toISOString().slice(0, 10);
        i0 = Math.max(c.datas.findIndex((d) => d >= iso), 0);
      }
      const datas = c.datas.slice(i0);
      const rebase = (v) => { const b = v[i0]; return v.slice(i0).map((x) => (x && b ? x / b - 1 : null)); };
      // carteira-alvo: cada ação comprada com o seu peso alvo no primeiro dia do período, sem rebalancear
      const acoes = Object.entries(c.acoes).filter(([, v]) => v[i0]).map(([t, v]) => [c.pesos ? (c.pesos[t] || 0) : 1, v]);
      const somaPesos = acoes.reduce((s, [p]) => s + p, 0);
      const carteira = datas.map((_, k) => (somaPesos
        ? acoes.reduce((s, [p, v]) => s + p * (v[i0 + k] || v[i0]) / v[i0], 0) / somaPesos - 1 : null));
      const linhas = [
        { nome: 'Carteira-alvo', dados: carteira, cor: cor('Ações Nacionais'), largura: 3 },
        { nome: ref, dados: rebase(c.series[ref]), cor: tema.texto, largura: 2, traco: 'dashed' },
        { nome: 'Ibovespa', dados: rebase(c.series.Ibovespa), cor: cor('Ações Internacionais'), largura: 1.5 },
        { nome: 'CDI', dados: rebase(c.series.CDI), cor: cor('Renda Fixa'), largura: 1.5 },
        { nome: 'Poupança', dados: rebase(c.series['Poupança']), cor: tema.apagado, largura: 1.5 },
      ];
      // caixas de seleção: cada uma pinta-se com a cor da linha; o gráfico mostra só as marcadas
      const caixas = [...document.querySelectorAll('[data-serie]')];
      linhas.forEach((l) => { const c = caixas.find((x) => x.dataset.serie === l.nome); if (c) c.style.accentColor = l.cor; });
      const marcadas = caixas.length ? new Set(caixas.filter((c) => c.checked).map((c) => c.dataset.serie)) : null;
      const fim = (l) => l.dados[l.dados.length - 1];
      tabelaMeses(datas, linhas.filter((l) => !marcadas || marcadas.has(l.nome)), ref,
        i0 === 0 || c.datas[i0 - 1].slice(0, 7) === c.datas[i0].slice(0, 7));
      const resumo = document.getElementById('comp-resumo');
      if (resumo) {
        const dif = fim(linhas[0]) - fim(linhas[1]);
        const desde = new Date(`${datas[0]}T12:00`).toLocaleDateString('pt-BR');
        resumo.textContent = `Desde ${desde}: carteira-alvo ${sinal(fim(linhas[0]))}${pct(fim(linhas[0]))}, ${ref} ${sinal(fim(linhas[1]))}${pct(fim(linhas[1]))}` +
          ` (${dif >= 0 ? 'à frente' : 'atrás'} por ${pct(Math.abs(dif))}), CDI ${sinal(fim(linhas[3]))}${pct(fim(linhas[3]))}.`;
      }
      return {
        tooltip: {
          ...dica, trigger: 'axis',
          formatter: (itens) => `<div style="margin-bottom:6px;color:${tema.suave}">${new Date(`${datas[itens[0].dataIndex]}T12:00`).toLocaleDateString('pt-BR')}</div>` +
            [...itens].sort((a, b) => b.value[1] - a.value[1]).map((i) => linhaDica(i.seriesName, `${sinal(i.value[1])}${pct(i.value[1])}`, i.color)).join(''),
        },
        legend: { ...legenda, show: !marcadas, data: linhas.map((l) => l.nome),
          selected: Object.fromEntries(linhas.map((l) => [l.nome, !marcadas || marcadas.has(l.nome)])) },
        grid: { left: 8, right: 16, top: 16, bottom: marcadas ? 8 : 44, containLabel: true },
        xAxis: { type: 'time', axisLine: { lineStyle: { color: tema.linha } }, splitLine: { show: false },
          axisLabel: { color: tema.suave, fontFamily: tema.fonte, hideOverlap: true, formatter: (v) => new Date(v).toLocaleDateString('pt-BR', { month: 'short', year: '2-digit' }) } },
        yAxis: { type: 'value', axisLabel: { color: tema.apagado, fontFamily: tema.fonte, formatter: (v) => pct(v, 0) }, splitLine: { lineStyle: { color: tema.linha } } },
        series: linhas.map((l) => ({
          name: l.nome, type: 'line', showSymbol: false, smooth: 0.15, z: l.largura > 2 ? 3 : 2,
          lineStyle: { width: l.largura, color: l.cor, type: l.traco || 'solid' }, itemStyle: { color: l.cor },
          data: datas.map((d, k) => [d, l.dados[k] === null ? null : +l.dados[k].toFixed(5)]),
        })),
      };
    },

    irMeses: () => {
      const d = dados.ir;
      const cores = { acoes: cor('Ações Nacionais'), fii: cor('Fundos Imobiliários'), day_trade: tema.alerta };
      return {
        tooltip: {
          ...dica, trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(255,255,255,.04)' } },
          formatter: (itens) => `<div style="margin-bottom:6px"><b>${itens[0].axisValue}</b></div>` +
            itens.filter((i) => i.value !== null && i.value !== undefined).map((i) => {
              const g = d.grupos.find((x) => x.nome === i.seriesName);
              const ir = g && g.imposto[i.dataIndex] ? ` · IR ${brl(g.imposto[i.dataIndex])}` : '';
              return linhaDica(i.seriesName, `${i.seriesType === 'bar' ? sinal(i.value) : ''}${brl(i.value)}${ir}`, i.color);
            }).join(''),
        },
        legend: legenda,
        grid: { left: 8, right: 16, top: 16, bottom: 40, containLabel: true },
        xAxis: eixoRotulo(d.meses),
        yAxis: eixoValor(),
        series: [
          ...d.grupos.map((g) => ({
            name: g.nome, type: 'bar', barMaxWidth: 22, itemStyle: { color: cores[g.chave], borderRadius: 4 },
            data: g.resultado.map((v) => (v === null ? null : { value: v, itemStyle: v < 0 ? { color: tema.perda, borderRadius: 4 } : undefined })),
          })),
          { name: 'Prejuízo a compensar', type: 'line', step: 'end', symbol: 'none', connectNulls: false,
            lineStyle: { color: tema.apagado, width: 2, type: 'dashed' }, itemStyle: { color: tema.apagado }, data: d.saldo },
        ],
      };
    },

    irBens: () => {
      const d = dados.ir.bens;
      const cores = { acao: cor('Ações Nacionais'), bdr: cor('Ações Internacionais'), fii: cor('Fundos Imobiliários'), etf: tema.segunda, etf_rf: cor('Renda Fixa') };
      const tipos = [...new Set(d.map((b) => b.tipo))];
      const temAnterior = d.some((b) => b.anterior !== null);
      return {
        tooltip: {
          ...dica, trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(255,255,255,.04)' } },
          formatter: (itens) => {
            const b = d[itens[0].dataIndex];
            return `<div style="margin-bottom:6px"><b>${b.t}</b> <span style="color:${tema.suave}">· ${b.rotulo}</span></div>` +
              linhaDica('Custo de aquisição', brl(b.custo), cores[b.tipo]) +
              (b.anterior === null ? '' : linhaDica('No fim do ano anterior', brl(b.anterior), tema.apagado));
          },
        },
        legend: { ...legenda, data: [...tipos.map((t) => d.find((b) => b.tipo === t).rotulo), ...(temAnterior ? ['Fim do ano anterior'] : [])] },
        grid: { left: 12, right: 90, top: 4, bottom: 40, containLabel: true },
        xAxis: eixoValor(),
        yAxis: eixoRotulo(d.map((b) => b.t), { inverse: true, axisLine: { show: false } }),
        series: [
          ...tipos.map((t) => ({
            name: d.find((b) => b.tipo === t).rotulo, type: 'bar', stack: 'custo', barWidth: 12, itemStyle: { color: cores[t], borderRadius: 4 },
            data: d.map((b) => (b.tipo === t ? b.custo : null)),
            label: { show: true, position: 'right', color: tema.suave, fontFamily: tema.fonte, fontSize: 11, formatter: (p) => (p.value ? curto(p.value) : '') },
          })),
          ...(temAnterior ? [{ name: 'Fim do ano anterior', type: 'bar', barWidth: 5, itemStyle: { color: tema.apagado, borderRadius: 3 }, data: d.map((b) => b.anterior) }] : []),
        ],
      };
    },
  };

  try {
    const salvas = JSON.parse(localStorage.getItem('oc-comp-series') || 'null');
    if (Array.isArray(salvas)) document.querySelectorAll('[data-serie]').forEach((c) => { c.checked = salvas.includes(c.dataset.serie); });
  } catch {}
  const graficos = [];
  document.querySelectorAll('[data-grafico]').forEach((el) => {
    const montar = montadores[el.dataset.grafico];
    if (!montar) return;
    const grafico = echarts.init(el, null, { renderer: 'svg' });
    grafico.setOption({ ...base, ...montar() });
    graficos.push(grafico);
    if (el.dataset.grafico === 'comparativo') {
      let meses = 0;
      window.ocComparativo = (m) => { meses = m; grafico.setOption(montadores.comparativo(meses), { replaceMerge: ['series'] }); };
      document.querySelectorAll('[data-serie]').forEach((c) => c.addEventListener('change', () => {
        try { localStorage.setItem('oc-comp-series', JSON.stringify([...document.querySelectorAll('[data-serie]:checked')].map((x) => x.dataset.serie))); } catch {}
        grafico.dispatchAction({ type: c.checked ? 'legendSelect' : 'legendUnSelect', name: c.dataset.serie });
        montadores.comparativo(meses);  // refaz a tabela mês a mês com as séries marcadas
      }));
    }
  });
  let espera;
  addEventListener('resize', () => {
    clearTimeout(espera);
    espera = setTimeout(() => graficos.forEach((g) => g.resize()), 120);
  });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => graficos.forEach((g) => g.resize()));
})();
