// OpenChris: microinterações do painel. Sem dependências; cada parte só liga se a página tiver o elemento.
const raiz = document.documentElement;
const calmo = matchMedia('(prefers-reduced-motion: reduce)').matches;
const moeda = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });
const pctFmt = new Intl.NumberFormat('pt-BR', { style: 'percent', minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'exceptZero' });
const dataFmt = new Intl.DateTimeFormat('pt-BR', { day: '2-digit', month: 'short', year: 'numeric' });
const brl = (v, sinal) => (sinal && v > 0.004 ? '+' : '') + moeda.format(v).replace('-', '−');
const tom = (v) => (v > 0.005 ? 'ganho' : v < -0.005 ? 'perda' : '');
const limpo = (t) => t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
const guarda = { ler(k) { try { return localStorage.getItem(k); } catch { return null; } }, por(k, v) { try { localStorage.setItem(k, v); } catch {} } };
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const lerJson = (id) => { const n = document.getElementById(id); return n ? JSON.parse(n.textContent) : null; };
const dados = lerJson('dados');
const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

/* ---------- marcador deslizante (abas e controles segmentados) ---------- */
function moverMarcador(grupo, alvo) {
  const m = grupo && grupo.querySelector('.abas-marcador, .seg-marcador');
  if (!m || !alvo) return;
  const g = grupo.getBoundingClientRect(), a = alvo.getBoundingClientRect();
  m.style.transform = `translateX(${a.left - g.left + grupo.scrollLeft}px) scaleX(${a.width / 100})`;
}
const abas = $('.abas');
const reposicionar = [() => moverMarcador(abas, $('[aria-current="page"]', abas))];
// ao trocar de aba o destaque desliza até o destino enquanto a página carrega
abas?.addEventListener('click', (e) => {
  const a = e.target.closest('a'); if (!a || a.getAttribute('aria-current')) return;
  $$('a', abas).forEach((x) => x.removeAttribute('aria-current')); a.setAttribute('aria-current', 'page');
  moverMarcador(abas, a);
});

/* ---------- ocultar valores ---------- */
const MASCARA = 'R$ ••••••';
const fig = $('#patrimonio');
const TOTAL = fig ? Number(fig.dataset.v) : 0;
let figuraAtual = TOTAL;
function pintarFigura(v) {
  if (!fig) return;
  figuraAtual = v;
  if (raiz.hasAttribute('data-oculto')) { fig.textContent = MASCARA; return; }
  const [int, cent] = moeda.format(v).split(',');
  fig.innerHTML = `${int}<span class="centavos">,${cent}</span>`;
}
function aplicarOculto(oculto) {
  raiz.toggleAttribute('data-oculto', oculto);
  const b = $('#ocultar');
  b?.setAttribute('aria-pressed', oculto);
  b?.setAttribute('aria-label', oculto ? 'Mostrar valores' : 'Ocultar valores');
  $$('.din').forEach((el) => {
    if (el.dataset.txt === undefined) el.dataset.txt = el.textContent;
    el.textContent = oculto ? MASCARA : el.dataset.txt;
  });
  pintarFigura(figuraAtual);
}
$('#ocultar')?.addEventListener('click', () => {
  const novo = !raiz.hasAttribute('data-oculto');
  guarda.por('oc-oculto', novo ? '1' : '');
  aplicarOculto(novo);
});
addEventListener('keydown', (e) => {
  if (e.key.toLowerCase() === 'h' && !e.target.closest('input, select, textarea') && !e.ctrlKey && !e.metaKey && !e.altKey) $('#ocultar')?.click();
});

/* ---------- figura do patrimônio, com contagem ---------- */
function contar(de, ate, ms = 700) {
  if (calmo) return pintarFigura(ate);
  const t0 = performance.now();
  const passo = (t) => {
    const k = Math.min(1, (t - t0) / ms), e = 1 - Math.pow(1 - k, 4);
    pintarFigura(de + (ate - de) * e);
    if (k < 1) requestAnimationFrame(passo);
  };
  requestAnimationFrame(passo);
}

/* ---------- gráfico de evolução com mira ---------- */
const caixa = $('#evolucao');
let serie = [], escala = null, desenhar = () => {};
if (caixa && dados) {
  const ns = 'http://www.w3.org/2000/svg';
  const variacaoEl = $('#fig-variacao'), rotuloEl = $('#fig-rotulo');
  const variacaoOriginal = variacaoEl.innerHTML;
  const pontos = dados.historico.pontos.map((p) => ({ d: new Date(p.data + 'T12:00:00'), v: p.total }));
  const el = (tag, at = {}) => { const n = document.createElementNS(ns, tag); for (const k in at) n.setAttribute(k, at[k]); return n; };
  const curtoData = (d) => dataFmt.format(d).replace(/ de /g, ' ').replace('.', '');

  desenhar = (dias, animar) => {
    serie = pontos.slice(-dias);
    const W = caixa.clientWidth || 800, H = Math.max(240, Math.min(320, innerWidth * 0.32)), pe = 22, topo = 8, dir = 64;
    const vs = serie.map((p) => p.v);
    let min = Math.min(...vs), max = Math.max(...vs);
    const folga = (max - min) * 0.12 || 1000; min -= folga; max += folga;
    const x = (i) => (i / Math.max(1, serie.length - 1)) * (W - dir);
    const y = (v) => topo + (1 - (v - min) / (max - min)) * (H - topo - pe);
    escala = { x, y, W, H, dir };
    const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, 'aria-hidden': 'true', preserveAspectRatio: 'none' });
    svg.innerHTML = '<defs><linearGradient id="degrade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--color-accent)" stop-opacity=".22"/><stop offset="1" stop-color="var(--color-accent)" stop-opacity="0"/></linearGradient></defs>';
    const comp = new Intl.NumberFormat('pt-BR', { notation: 'compact', maximumFractionDigits: 0 });
    for (let i = 0; i <= 4; i++) {
      const v = min + ((max - min) * i) / 4, yy = y(v);
      svg.append(el('line', { class: 'grade-y', x1: 0, x2: W - dir + 8, y1: yy, y2: yy }));
      const t = el('text', { class: 'eixo', x: W, y: yy + 4, 'text-anchor': 'end' }); t.textContent = 'R$ ' + comp.format(v); svg.append(t);
    }
    const curtoPeriodo = serie.length <= 120;
    const mesFmt = new Intl.DateTimeFormat('pt-BR', curtoPeriodo ? { day: '2-digit', month: 'short' } : { month: 'short', year: '2-digit' });
    const marcas = Math.min(serie.length, curtoPeriodo ? 4 : 6);
    for (let i = 0; i < marcas; i++) {
      const k = marcas === 1 ? 0 : Math.round((i / (marcas - 1)) * (serie.length - 1) * 0.92 + serie.length * 0.04);
      const t = el('text', { class: 'eixo', x: x(k), y: H - 4, 'text-anchor': 'middle' }); t.textContent = mesFmt.format(serie[k].d).replace(/\./g, '').replace(' de ', ' '); svg.append(t);
    }
    const d = serie.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.v).toFixed(1)}`).join('');
    const g = el('g', { class: 'desenho' + (animar && !calmo ? ' do-zero' : '') });
    g.append(el('path', { class: 'area', d: `${d}L${x(serie.length - 1)},${H - pe}L${x(0)},${H - pe}Z` }), el('path', { class: 'linha', d }));
    svg.append(g);
    const mira = el('g', { class: 'mira' });
    mira.append(el('line', { y1: topo, y2: H - pe }), el('circle', { r: 5 }));
    svg.append(mira);
    caixa.querySelector('svg')?.remove();
    caixa.prepend(svg);
    if (!caixa.querySelector('.dica')) caixa.insertAdjacentHTML('beforeend', '<div class="dica" aria-hidden="true"></div>');
    if (animar && !calmo) requestAnimationFrame(() => requestAnimationFrame(() => g.classList.remove('do-zero')));
  };

  const mirar = (i) => {
    const p = serie[i], { x, y } = escala, mira = caixa.querySelector('.mira'), dica = caixa.querySelector('.dica');
    const linha = mira.querySelector('line'), bola = mira.querySelector('circle');
    linha.setAttribute('x1', x(i)); linha.setAttribute('x2', x(i));
    bola.setAttribute('cx', x(i)); bola.setAttribute('cy', y(p.v));
    caixa.classList.add('mirando');
    const escondido = raiz.hasAttribute('data-oculto');
    dica.innerHTML = `${curtoData(p.d)}<b>${escondido ? MASCARA : brl(p.v)}</b>`;
    const px = (x(i) / escala.W) * caixa.clientWidth, larg = dica.offsetWidth;
    dica.style.transform = `translate(${Math.max(0, Math.min(caixa.clientWidth - larg, px - larg / 2))}px, ${y(p.v) * (caixa.clientHeight / escala.H) - 64}px)`;
    // a figura principal acompanha o ponto, como num app de corretora
    pintarFigura(p.v);
    const base = serie[0].v, dif = p.v - base;
    rotuloEl.textContent = 'Patrimônio em ' + curtoData(p.d);
    variacaoEl.innerHTML = `<span class="chip ${tom(dif)}">${escondido ? MASCARA : brl(dif, true)} ${base ? pctFmt.format(dif / base) : ''}</span><span>no período</span>`;
  };
  const soltar = () => {
    if (!caixa.classList.contains('mirando')) return;
    caixa.classList.remove('mirando');
    rotuloEl.textContent = 'Patrimônio total';
    variacaoEl.innerHTML = variacaoOriginal;
    aplicarOculto(raiz.hasAttribute('data-oculto'));
    pintarFigura(TOTAL);
  };
  let iMira = -1;
  caixa.tabIndex = 0;
  caixa.addEventListener('pointermove', (e) => {
    if (!escala) return;
    const r = caixa.getBoundingClientRect(), px = ((e.clientX - r.left) / r.width) * escala.W;
    iMira = Math.max(0, Math.min(serie.length - 1, Math.round((px / (escala.W - escala.dir)) * (serie.length - 1))));
    mirar(iMira);
  });
  caixa.addEventListener('pointerleave', soltar);
  caixa.addEventListener('blur', soltar);
  caixa.addEventListener('keydown', (e) => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End', 'Escape'].includes(e.key)) return;
    e.preventDefault();
    if (e.key === 'Escape') return soltar();
    if (iMira < 0) iMira = serie.length - 1;
    iMira = e.key === 'Home' ? 0 : e.key === 'End' ? serie.length - 1 : Math.max(0, Math.min(serie.length - 1, iMira + (e.key === 'ArrowLeft' ? -1 : 1) * (e.shiftKey ? 7 : 1)));
    mirar(iMira);
  });
}

/* ---------- controles segmentados ---------- */
function segmentado(grupo, aoEscolher) {
  if (!grupo) return;
  const botoes = $$('button', grupo);
  const marcar = (b) => { botoes.forEach((x) => x.setAttribute('aria-pressed', x === b)); moverMarcador(grupo, b); };
  botoes.forEach((b) => b.addEventListener('click', () => { if (b.getAttribute('aria-pressed') === 'true') return; marcar(b); aoEscolher(b); }));
  grupo.addEventListener('keydown', (e) => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    const i = botoes.indexOf(document.activeElement); if (i < 0) return;
    const n = botoes[(i + (e.key === 'ArrowRight' ? 1 : botoes.length - 1)) % botoes.length]; n.focus(); n.click();
  });
  reposicionar.push(() => moverMarcador(grupo, $('[aria-pressed="true"]', grupo)));
}
segmentado($('#periodo'), (b) => { guarda.por('oc-periodo', b.dataset.dias); desenhar(Number(b.dataset.dias), true); });
segmentado($('#comp-periodo'), (b) => window.ocComparativo?.(Number(b.dataset.meses)));
segmentado($('#vista'), (b) => {
  $$('.vista-metas').forEach((v) => { v.hidden = v.dataset.vista !== b.dataset.vista; });
  crescer($(`.vista-metas[data-vista="${b.dataset.vista}"]`));
});

/* ---------- metas: linha e segmento destacam um ao outro ---------- */
$$('.vista-metas').forEach((v) => {
  const focar = (k) => {
    if (k) v.setAttribute('data-foco', k); else v.removeAttribute('data-foco');
    $$('[data-k]', v).forEach((n) => n.classList.toggle('foco', n.dataset.k === k));
  };
  $$('[data-k]', v).forEach((n) => {
    n.addEventListener('pointerenter', () => focar(n.dataset.k));
    n.addEventListener('focus', () => focar(n.dataset.k));
  });
  v.addEventListener('pointerleave', () => focar(null));
  v.addEventListener('focusout', (e) => { if (!v.contains(e.relatedTarget)) focar(null); });
});

/* ---------- barras crescem ao aparecer ---------- */
function crescer(escopo) {
  if (calmo || !escopo) return;
  const barras = $$('.medidor > span, .trilho > span, .barra-v', escopo);
  barras.forEach((b) => { b.style.transition = 'none'; b.dataset.p ??= getComputedStyle(b).getPropertyValue('--p'); b.style.setProperty('--p', 0); });
  requestAnimationFrame(() => requestAnimationFrame(() => barras.forEach((b, i) => {
    b.style.transition = ''; b.style.transitionDelay = Math.min(i * 30, 300) + 'ms'; b.style.setProperty('--p', b.dataset.p);
  })));
}

/* ---------- atualizar e formulários que esperam o servidor ---------- */
$$('button[data-espera]').forEach((botao) => {
  botao.form.addEventListener('submit', () => {
    botao.dataset.estado = 'busy'; botao.setAttribute('aria-busy', 'true');
    const r = botao.querySelector('.rotulo-btn'); if (r) r.textContent = botao.dataset.espera;
    setTimeout(() => { botao.disabled = true; }, 0);
  });
});
$$('form[data-confirmar]:not(.remover)').forEach((form) => {
  form.addEventListener('submit', (ev) => { if (!confirm(form.dataset.confirmar)) ev.preventDefault(); });
});

/* ---------- ordenar tabela ---------- */
$$('table.ordenavel').forEach((tabela) => {
  const corpo = tabela.tBodies[0];
  $$('.ordena', tabela).forEach((b) => b.addEventListener('click', () => {
    const th = b.closest('th'), col = [...th.parentNode.children].indexOf(th);
    const desc = th.getAttribute('aria-sort') !== 'descending';
    $$('thead th', tabela).forEach((x) => x.removeAttribute('aria-sort'));
    th.setAttribute('aria-sort', desc ? 'descending' : 'ascending');
    const texto = b.dataset.tipo === 't';
    const linhas = [...corpo.rows].sort((a, z) => {
      const va = a.cells[col].dataset.s, vz = z.cells[col].dataset.s;
      const r = texto ? va.localeCompare(vz) : Number(va) - Number(vz);
      return desc ? -r : r;
    });
    // FLIP: as linhas deslizam para a nova posição
    const antes = new Map(linhas.map((l) => [l, l.getBoundingClientRect().top]));
    linhas.forEach((l) => corpo.append(l));
    if (calmo) return;
    linhas.forEach((l) => {
      const dy = antes.get(l) - l.getBoundingClientRect().top; if (!dy) return;
      l.animate([{ transform: `translateY(${dy}px)` }, { transform: 'none' }], { duration: 260, easing: 'cubic-bezier(0.16, 1, 0.3, 1)' });
    });
  }));
});

/* ---------- filtro dos lançamentos ---------- */
const filtro = $('#filtro');
if (filtro) {
  const linhasLanc = $$('#tabela-lancamentos tbody tr');
  linhasLanc.forEach((l) => [...l.cells].forEach((c) => { if (!c.querySelector('.din')) c.dataset.orig = c.textContent; }));
  let espera;
  const filtrar = () => {
    const termo = limpo(filtro.value.trim());
    let n = 0;
    linhasLanc.forEach((l) => {
      const ok = !termo || limpo(l.textContent).includes(termo);
      l.hidden = !ok; if (ok) n++;
      [...l.cells].forEach((c) => {
        if (c.dataset.orig === undefined) return;
        const o = c.dataset.orig, i = termo ? limpo(o).indexOf(termo) : -1;
        c.textContent = '';
        if (i < 0) { c.textContent = o; return; }
        const m = document.createElement('mark'); m.textContent = o.slice(i, i + termo.length);
        c.append(o.slice(0, i), m, o.slice(i + termo.length));
      });
    });
    $('#sem-resultado').hidden = n > 0;
    $('#contagem').textContent = termo ? `${n} lançamento${n === 1 ? '' : 's'}` : '';
    filtro.removeAttribute('data-esperando');
  };
  filtro.addEventListener('input', () => { filtro.setAttribute('data-esperando', ''); clearTimeout(espera); espera = setTimeout(filtrar, 250); });
  $('#limpar').addEventListener('click', () => { filtro.value = ''; filtrar(); filtro.focus(); });
}

/* ---------- máscaras: o cursor fica no fim, onde a digitação rápida acontece ---------- */
const dec = new Intl.NumberFormat('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const intf = new Intl.NumberFormat('pt-BR');
const num = (s) => Number(String(s).replace(/[^\d,.-]/g, '').replace(/\./g, '').replace(',', '.'));
const paraData = (s) => { const [d, m, a] = String(s).split('/').map(Number); const x = new Date(a, m - 1, d); return a > 1900 && x.getFullYear() === a && x.getMonth() === m - 1 && x.getDate() === d ? x : null; };
const deData = (x) => [x.getDate(), x.getMonth() + 1].map((n) => String(n).padStart(2, '0')).join('/') + '/' + x.getFullYear();
const mascaras = {
  moeda: (v) => { const d = v.replace(/\D/g, '').replace(/^0+/, '').slice(0, 11); return d ? dec.format(Number(d) / 100) : ''; },
  inteiro: (v) => { const d = v.replace(/\D/g, '').replace(/^0+/, '').slice(0, 9); return d ? intf.format(Number(d)) : ''; },
  data: (v) => { const d = v.replace(/\D/g, '').slice(0, 8); return [d.slice(0, 2), d.slice(2, 4), d.slice(4)].filter(Boolean).join('/'); },
  ticker: (v) => v.toUpperCase().replace(/[^\p{L}\d ]/gu, '').replace(/^ +/, '').slice(0, 30),
};
$$('[data-mascara]').forEach((c) => {
  const m = mascaras[c.dataset.mascara];
  c.addEventListener('input', () => { const depois = m(c.value); if (c.value !== depois) c.value = depois; });
});
$$('[data-mascara="data"]').forEach((c) => c.addEventListener('keydown', (e) => {
  if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
  e.preventDefault();
  const hoje = paraData(c.dataset.hoje), x = paraData(c.value) || new Date(hoje);
  x.setDate(x.getDate() + (e.key === 'ArrowUp' ? 1 : -1));
  if (hoje && x > hoje) return;
  c.value = deData(x); c.dispatchEvent(new Event('input'));
}));

/* ---------- toast com desfazer ---------- */
function toast(msg, acao) {
  const caixaT = $('.toasts');
  const t = document.createElement('div'); t.className = 'toast';
  t.innerHTML = `<span>${esc(msg)}</span>`;
  let timer, feito = false;
  const sair = (desfeito) => {
    if (feito) return; feito = true; clearTimeout(timer);
    if (!desfeito) acao?.depois?.();
    if (calmo) return t.remove();
    t.classList.add('sai'); t.addEventListener('animationend', () => t.remove(), { once: true });
  };
  if (acao) {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'btn btn--quieto'; b.textContent = acao.rotulo;
    b.addEventListener('click', () => { acao.fazer(); sair(true); }); t.append(b);
  }
  const iniciar = () => (timer = setTimeout(() => sair(false), 6000));
  t.addEventListener('pointerenter', () => clearTimeout(timer)); t.addEventListener('pointerleave', iniciar);
  t.addEventListener('focusin', () => clearTimeout(timer)); t.addEventListener('focusout', iniciar);
  caixaT.append(t); iniciar();
  return { concluir: () => sair(false) };
}

/* ---------- remover venda: some na hora, com seis segundos para desfazer ---------- */
const pendentes = new Set();
$$('form.remover').forEach((form) => form.addEventListener('submit', (e) => {
  e.preventDefault();
  const tr = form.closest('tr'), pai = tr.parentNode, depois = tr.nextSibling;
  tr.remove(); pendentes.add(form);
  toast(`Venda de ${form.dataset.ticker} removida.`, {
    rotulo: 'Desfazer',
    fazer: () => { pendentes.delete(form); pai.insertBefore(tr, depois); tr.classList.remove('nova'); void tr.offsetWidth; tr.classList.add('nova'); },
    depois: () => { pendentes.delete(form); document.body.append(form); form.hidden = true; HTMLFormElement.prototype.submit.call(form); },
  });
}));
// se a página fechar antes dos seis segundos, a remoção segue mesmo assim
addEventListener('pagehide', () => pendentes.forEach((f) => navigator.sendBeacon(f.action, new FormData(f))));

/* ---------- registrar venda ---------- */
const form = $('#form-venda');
if (form) {
  const campo = (n) => form.elements[n];
  const ajudaDe = (c) => c.closest('.campo').querySelector('.ajuda');
  const carteira = (lerJson('ativos') || []).map((a) => ({ ...a, n: a.n || '' }));
  const porTicker = new Map(carteira.map((a) => [a.t, a]));
  const remotos = new Map();
  let escolhido = null;

  const preencher = (c, v) => { c.value = v; c.classList.remove('preenchido'); void c.offsetWidth; c.classList.add('preenchido'); c.dispatchEvent(new Event('input')); };

  /* busca de ativo enquanto digita: a carteira na hora, a B3 pelo servidor */
  const tk = campo('ticker'), lista = $('#sugestoes'), combo = tk.closest('.combo');
  let ativo = -1, achados = [], espBusca, pedido;
  const destacar = (txt, termo) => {
    const i = termo ? limpo(txt).indexOf(limpo(termo)) : -1;
    return i < 0 ? esc(txt) : `${esc(txt.slice(0, i))}<mark>${esc(txt.slice(i, i + termo.length))}</mark>${esc(txt.slice(i + termo.length))}`;
  };
  const buscar = (termo) => {
    const t = limpo(termo.trim());
    if (!t) return [];
    const todos = new Map(carteira.map((a) => [a.t, a]));
    (remotos.get(t) || []).forEach((a) => todos.set(a.t, { ...a, ...(porTicker.get(a.t) || {}), n: a.n || porTicker.get(a.t)?.n || '' }));
    return [...todos.values()].map((a) => {
      const tt = a.t.toLowerCase(), nn = limpo(a.n || '');
      const r = tt.startsWith(t) ? 0 : tt.includes(t) ? 1 : nn.split(/\s+/).some((p) => p.startsWith(t)) ? 2 : nn.includes(t) ? 3 : remotos.get(t)?.some((x) => x.t === a.t) ? 4 : 9;
      return { a, r: r + (a.q ? 0 : 0.5) };
    }).filter((x) => x.r < 9).sort((x, y) => x.r - y.r || x.a.t.localeCompare(y.a.t)).slice(0, 8).map((x) => x.a);
  };
  const rotuloDe = (a) => a.n || a.c || '';
  const abrir = (termo) => {
    if (document.activeElement !== tk) return;
    achados = buscar(termo); ativo = achados.length ? 0 : -1;
    const buscando = combo.hasAttribute('data-buscando');
    lista.innerHTML = achados.length
      ? achados.map((a, i) => `<li role="option" id="op-${i}" aria-selected="${i === ativo}"><b>${destacar(a.t, termo.trim())}</b><small class="${a.q ? 'tem' : ''}">${a.q ? `${intf.format(a.q)} em carteira` : 'fora da carteira'}</small><span>${destacar(rotuloDe(a), termo.trim())}</span></li>`).join('')
      : `<li class="vazio" role="option" aria-disabled="true">${buscando ? 'Buscando na B3' : `Nenhum ativo com “${esc(termo.trim())}”. Pode registrar assim mesmo.`}</li>`;
    lista.hidden = false; tk.setAttribute('aria-expanded', 'true');
    if (ativo >= 0) tk.setAttribute('aria-activedescendant', 'op-0'); else tk.removeAttribute('aria-activedescendant');
  };
  const fechar = () => { clearTimeout(espBusca); combo.removeAttribute('data-buscando'); lista.hidden = true; tk.setAttribute('aria-expanded', 'false'); tk.removeAttribute('aria-activedescendant'); ativo = -1; };
  const mover = (d) => {
    if (!achados.length) return;
    ativo = (ativo + d + achados.length) % achados.length;
    $$('li', lista).forEach((li, i) => li.setAttribute('aria-selected', i === ativo));
    tk.setAttribute('aria-activedescendant', 'op-' + ativo);
    lista.children[ativo].scrollIntoView({ block: 'nearest' });
  };
  const ajT = $('#ajuda-ticker'), ajQ = $('#ajuda-qtd'), ajP = ajudaDe(campo('preco')), ajPM = $('#ajuda-pm');
  const escolher = (a) => {
    escolhido = a; tk.value = a.t; fechar();
    ajT.classList.remove('erro'); tk.removeAttribute('aria-invalid');
    if (a.q) {
      ajT.textContent = `${rotuloDe(a) ? rotuloDe(a) + ', ' : ''}${intf.format(a.q)} em carteira`;
      ajQ.innerHTML = `Você tem ${intf.format(a.q)}. <button type="button" data-tudo>Vender todas</button>`;
      ajP.innerHTML = a.p ? `Cotação agora R$ ${dec.format(a.p)}. <button type="button" data-cotacao>Usar</button>` : '';
      if (a.pm) { preencher(campo('preco_medio'), dec.format(a.pm)); ajPM.textContent = 'Preço médio da carteira'; }
      const sel = campo('instituicao'); if (a.i && [...sel.options].some((o) => o.value === a.i)) sel.value = a.i;
    } else {
      ajT.textContent = `${a.n ? a.n + ', ' : ''}fora da carteira`;
      ajQ.textContent = ''; ajP.textContent = '';
      campo('preco_medio').value = ''; ajPM.textContent = 'Informe o preço médio';
    }
    if (campo('quantidade').dataset.tocado) validar(campo('quantidade'));
    campo('quantidade').focus(); previa();
  };
  const semEscolha = () => { escolhido = null; ajT.textContent = 'Digite o código ou o nome'; ajQ.textContent = ''; ajP.textContent = ''; ajPM.textContent = 'Vem da carteira'; };
  tk.addEventListener('input', () => {
    if (escolhido && tk.value !== escolhido.t) semEscolha();
    clearTimeout(espBusca); pedido?.abort();
    const termo = tk.value.trim();
    if (!termo) return fechar();
    abrir(termo); // a carteira responde na hora
    if (termo.length < 2 || remotos.has(limpo(termo))) return;
    combo.setAttribute('data-buscando', '');
    espBusca = setTimeout(async () => {
      pedido = new AbortController();
      try {
        const r = await fetch('/imposto/ativos?q=' + encodeURIComponent(termo), { signal: pedido.signal, headers: { Accept: 'application/json' } });
        remotos.set(limpo(termo), r.ok ? (await r.json()).ativos : []);
      } catch (e) { if (e.name === 'AbortError') return; remotos.set(limpo(termo), []); }
      combo.removeAttribute('data-buscando');
      if (tk.value.trim() === termo) abrir(termo);
    }, 250);
  });
  tk.addEventListener('keydown', (e) => {
    const aberta = !lista.hidden;
    if (e.key === 'ArrowDown') { e.preventDefault(); aberta ? mover(1) : tk.value && abrir(tk.value); }
    else if (e.key === 'ArrowUp' && aberta) { e.preventDefault(); mover(-1); }
    else if (e.key === 'Enter' && aberta && ativo >= 0) { e.preventDefault(); escolher(achados[ativo]); }
    else if (e.key === 'Enter') { e.preventDefault(); }
    else if (e.key === 'Escape' && aberta) { e.preventDefault(); fechar(); }
    else if (e.key === 'Tab' && aberta && ativo >= 0 && tk.value.trim()) { escolher(achados[ativo]); }
  });
  tk.addEventListener('blur', () => setTimeout(() => {
    fechar();
    const v = tk.value.trim(), exato = porTicker.get(v) || [...remotos.values()].flat().find((a) => a.t === v);
    if (exato && escolhido?.t !== exato.t) escolher(porTicker.get(v) || exato);
  }, 0));
  lista.addEventListener('mousedown', (e) => e.preventDefault());
  lista.addEventListener('click', (e) => { const li = e.target.closest('li[id]'); if (li) escolher(achados[+li.id.slice(3)]); });
  form.addEventListener('click', (e) => {
    if (e.target.matches('[data-tudo]') && escolhido) { preencher(campo('quantidade'), intf.format(escolhido.q)); campo('preco').focus(); }
    if (e.target.matches('[data-cotacao]') && escolhido) { preencher(campo('preco'), dec.format(escolhido.p)); campo('custos').focus(); }
  });

  /* validação: só depois de sair do campo, e então a cada tecla */
  const hoje = paraData(campo('data').dataset.hoje);
  const regras = {
    data: (v) => { const x = paraData(v); return !x ? 'Use dia/mês/ano, como 05/12/2026.' : hoje && x > hoje ? 'A data não pode ser futura.' : ''; },
    ticker: (v) => (/^[A-Z0-9]{4,7}$/.test(v) ? '' : 'Escolha um ativo da lista ou digite o código, como BRCR11.'),
    quantidade: (v) => (!(num(v) > 0) ? 'Informe quantas cotas ou ações foram vendidas.' : escolhido?.q && num(v) > escolhido.q ? `Você tem só ${intf.format(escolhido.q)}.` : ''),
    preco: (v) => (num(v) > 0 ? '' : 'Informe o preço de venda da nota.'),
  };
  const ajudaOriginal = new Map();
  const validar = (c) => {
    const regra = regras[c.name]; if (!regra) return true;
    const ajuda = ajudaDe(c), msg = regra(c.value.trim());
    if (!ajuda.classList.contains('erro')) ajudaOriginal.set(c, ajuda.innerHTML);
    c.setAttribute('aria-invalid', !!msg);
    if (msg) ajuda.textContent = msg; else if (ajuda.classList.contains('erro')) ajuda.innerHTML = ajudaOriginal.get(c) || '';
    ajuda.classList.toggle('erro', !!msg);
    return !msg;
  };
  $$('input', form).forEach((c) => {
    c.addEventListener('blur', () => setTimeout(() => { if (c.value && (c !== tk || lista.hidden)) { c.dataset.tocado = '1'; validar(c); } }, 10));
    c.addEventListener('input', () => { if (c.dataset.tocado) validar(c); previa(); });
  });
  const resultado = () => {
    const pm = num(campo('preco_medio').value) || escolhido?.pm, q = num(campo('quantidade').value), pv = num(campo('preco').value);
    if (!(q > 0 && pv > 0 && pm > 0) || (escolhido?.q && q > escolhido.q)) return null;
    return (pv - pm) * q - (num(campo('custos').value) || 0);
  };
  const previa = () => {
    const r = resultado(), alvo = $('#previa');
    alvo.textContent = r === null ? 'preencha os campos' : brl(r, true);
    alvo.className = r === null ? '' : tom(r);
  };
  // Enter num campo pula para o próximo vazio, em vez de enviar pela metade
  form.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' || !e.target.matches('input:not([type=checkbox])') || e.target === tk) return;
    const ordem = $$('input:not([type=hidden]):not([type=checkbox])', form), i = ordem.indexOf(e.target);
    const proximo = ordem.slice(i + 1).find((c) => !c.value && c.required);
    if (proximo) { e.preventDefault(); proximo.focus(); }
  });
  form.addEventListener('submit', (e) => {
    const campos = $$('input[name]:not([type=hidden]):not([type=checkbox])', form);
    campos.forEach((c) => (c.dataset.tocado = '1'));
    const invalido = campos.find((c) => !validar(c));
    if (invalido) { e.preventDefault(); invalido.focus(); return; }
    const b = $('.btn--cheio', form); b.setAttribute('aria-busy', 'true'); b.textContent = 'Registrando';
  });
  previa();
}

/* ---------- recarrega para trazer cotações novas, sem atrapalhar quem está digitando ---------- */
const ocupado = () => (filtro && filtro.value) || pendentes.size || (form && $$('input:not([type=hidden])', form).some((c) => c.value && c.name !== 'data')) || document.activeElement?.matches('input, select');
const intervalo = Number(document.body.dataset.recarregar);
if (intervalo) setInterval(() => { if (document.visibilityState === 'visible' && !ocupado()) location.reload(); }, intervalo * 1000);
let escondidaEm = 0;
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden') escondidaEm = Date.now();
  else if (escondidaEm && Date.now() - escondidaEm > 120000 && !ocupado()) location.reload();
});

/* ---------- início ---------- */
aplicarOculto(guarda.ler('oc-oculto') === '1');
const periodoSalvo = guarda.ler('oc-periodo');
if (periodoSalvo) $$('#periodo button').forEach((b) => b.setAttribute('aria-pressed', b.dataset.dias === periodoSalvo));
if (caixa) desenhar(Number($('#periodo [aria-pressed="true"]')?.dataset.dias || 90), true);
if (fig) contar(0, TOTAL);
crescer($('main'));
reposicionar.forEach((f) => f());
let largura = innerWidth;
addEventListener('resize', () => {
  if (innerWidth === largura) return; largura = innerWidth;
  if (caixa) desenhar(serie.length, false);
  reposicionar.forEach((f) => f());
});
document.fonts?.ready.then(() => reposicionar.forEach((f) => f()));

// Aba Ações: copiar as ordens e lembrar o que já foi feito neste mês
(() => {
  const botao = document.getElementById("copiar-ordens");
  if (botao) botao.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(botao.dataset.ordens); botao.textContent = "Copiado"; }
    catch { botao.textContent = "Não deu para copiar"; }
    setTimeout(() => { botao.textContent = "Copiar ordens"; }, 2000);
  });
  const mes = new Date().toISOString().slice(0, 7);
  document.querySelectorAll("input[data-ordem]").forEach((caixa) => {
    const chave = `ordem:${mes}:${caixa.dataset.ordem}`;
    caixa.checked = localStorage.getItem(chave) === "1";
    caixa.addEventListener("change", () => caixa.checked ? localStorage.setItem(chave, "1") : localStorage.removeItem(chave));
  });
})();

// Relatório anual do imposto: imprimir ou salvar em PDF
(() => {
  const botao = document.getElementById("imprimir");
  if (botao) botao.addEventListener("click", () => window.print());
})();
