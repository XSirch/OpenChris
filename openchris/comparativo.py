"""Séries para o gráfico comparativo da aba Ações: poupança, CDI, Ibovespa, AUVP11 e a carteira-alvo.

Fontes públicas, sem chave:
- Ibovespa, AUVP11 e as ações da carteira-alvo: fechamento ajustado (com proventos) do endpoint de
  gráficos do Yahoo Finance, o mesmo de cotacoes.py.
- CDI: série 12 do SGS do Banco Central (taxa diária, % ao dia útil).
- Poupança: série 195 do SGS (rendimento de cada aniversário, % no mês). Vale o aniversário do dia 1º,
  distribuído pelos dias do mês.

As séries começam no primeiro pregão do AUVP11 e são gravadas como índice (1,0 no início). Cada ação
da carteira-alvo vai em separado: o navegador monta a carteira de pesos iguais a partir do começo do
período escolhido, como se as dez tivessem sido compradas naquele dia.
"""
import json
import logging
import threading
import urllib.request
from datetime import date, datetime, timedelta

from . import pluggy

log = logging.getLogger("openchris.comparativo")
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{}?interval=1d&range=5y&events=div"
SGS = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{}/dados?formato=json&dataInicial={:%d/%m/%Y}&dataFinal={:%d/%m/%Y}"
VALIDADE = timedelta(hours=12)
_rodando = threading.Lock()


def arquivo():
    return pluggy.pasta() / "comparativo.json"


def carregar():
    try:
        return json.loads(arquivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _json(url):
    pedido = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(pedido, timeout=30) as resposta:
        return json.loads(resposta.read().decode())


def yahoo(simbolo, baixar=_json):
    """{data ISO: fechamento ajustado} de um símbolo do Yahoo (ex.: ^BVSP, ITUB4.SA)."""
    r = baixar(YAHOO.format(simbolo.replace("^", "%5E")))["chart"]["result"][0]
    ind = r["indicators"]
    precos = (ind.get("adjclose") or [{}])[0].get("adjclose") or ind["quote"][0]["close"]
    serie = {}
    for ts, preco in zip(r.get("timestamp") or [], precos):
        if preco:
            serie[datetime.fromtimestamp(ts, pluggy.FUSO).date().isoformat()] = float(preco)
    return serie


def sgs(numero, inicio, fim, baixar=_json):
    return baixar(SGS.format(numero, inicio, fim))


def br(texto):
    d, m, a = texto.split("/")
    return date(int(a), int(m), int(d))


def cdi(datas, inicio, fim, baixar=_json):
    """Índice do CDI em cada data: a taxa de um dia útil rende do fechamento anterior até o seguinte."""
    taxas = {br(x["data"]).isoformat(): float(x["valor"]) / 100 for x in sgs(12, inicio, fim, baixar)}
    indice, valor, anterior = [], 1.0, None
    for d in datas:
        if anterior is not None:
            for dia, taxa in taxas.items():
                if anterior < dia <= d:
                    valor *= 1 + taxa
        indice.append(valor)
        anterior = d
    return indice


def poupanca(datas, inicio, fim, baixar=_json):
    """Índice da poupança: o rendimento do aniversário do dia 1º, espalhado pelos dias do mês."""
    meses = {}
    for x in sgs(195, inicio - timedelta(days=40), fim, baixar):
        d = br(x["data"])
        if d.day == 1:
            meses[(d.year, d.month)] = float(x["valor"]) / 100
    ultimo = meses[max(meses)] if meses else 0.0

    def fator(d):  # rendimento acumulado do início do mês de d até o dia d, juros compostos por dia
        taxa = meses.get((d.year, d.month), ultimo)
        prox = date(d.year + d.month // 12, d.month % 12 + 1, 1)
        dias = (prox - date(d.year, d.month, 1)).days
        return (1 + taxa) ** ((d.day - 1) / dias)

    def acumulado(d):
        valor, cursor = 1.0, date(inicio.year, inicio.month, 1)
        while (cursor.year, cursor.month) < (d.year, d.month):
            valor *= 1 + meses.get((cursor.year, cursor.month), ultimo)
            cursor = date(cursor.year + cursor.month // 12, cursor.month % 12 + 1, 1)
        return valor * fator(d)

    base = acumulado(inicio)
    return [acumulado(date.fromisoformat(d)) / base for d in datas]


def alinhar(serie, datas):
    """Valores nas datas pedidas, repetindo o último conhecido (feriados e dias sem negócio)."""
    saida, ultimo = [], None
    conhecidas = sorted(serie)
    i = 0
    for d in datas:
        while i < len(conhecidas) and conhecidas[i] <= d:
            ultimo = serie[conhecidas[i]]
            i += 1
        saida.append(ultimo)
    return saida


def indice(valores):
    """Divide pelo primeiro valor conhecido; antes dele fica None."""
    primeiro = next((v for v in valores if v), None)
    return [round(v / primeiro, 6) if v and primeiro else None for v in valores]


def montar(tickers, referencia="AUVP11", hoje=None, baixar=_json):
    hoje = hoje or datetime.now(pluggy.FUSO).date()
    ref = yahoo(f"{referencia}.SA", baixar)
    ibov = yahoo("^BVSP", baixar)
    if not ref or not ibov:
        raise ValueError("Sem histórico do AUVP11 ou do Ibovespa.")
    inicio = date.fromisoformat(min(ref))
    datas = sorted(d for d in ibov if d >= inicio.isoformat())
    acoes = {}
    for tk in tickers:
        try:
            acoes[tk] = indice(alinhar(yahoo(f"{tk}.SA", baixar), datas))
        except Exception as falha:
            log.warning("comparativo_sem_historico ticker=%s motivo=%s", tk, type(falha).__name__)
    return {"atualizado": datetime.now(pluggy.FUSO).isoformat(timespec="minutes"), "inicio": inicio.isoformat(),
            "referencia": referencia, "datas": datas,
            "series": {"Poupança": [round(v, 6) for v in poupanca(datas, inicio, hoje, baixar)],
                       "CDI": [round(v, 6) for v in cdi(datas, inicio, hoje, baixar)],
                       "Ibovespa": indice(alinhar(ibov, datas)),
                       referencia: indice(alinhar(ref, datas))},
            "acoes": acoes}


def no_ano(dados, pesos):
    """Para o app: rendimento de cada série mês a mês no ano corrente e o acumulado no ano.

    Mesma conta do gráfico do site: a carteira-alvo é comprada com o peso alvo no último pregão do ano
    anterior (ou no primeiro do histórico) e não é rebalanceada.
    """
    datas = (dados or {}).get("datas") or []
    if not datas:
        return None
    ano = datas[-1][:4]
    antes = [k for k, d in enumerate(datas) if d < f"{ano}-01-01"]
    i0 = antes[-1] if antes else 0
    ref = dados.get("referencia", "AUVP11")
    acoes = [(pesos.get(t, 0) if pesos else 1, v) for t, v in dados.get("acoes", {}).items() if v[i0]]
    soma = sum(p for p, _ in acoes)
    carteira = [sum(p * (v[k] or v[i0]) / v[i0] for p, v in acoes) / soma if soma else None for k in range(len(datas))]
    nomes = ["Carteira-alvo", ref, "Ibovespa", "CDI", "Poupança"]
    series = [carteira] + [dados["series"].get(n) or [None] * len(datas) for n in nomes[1:]]

    def rend(s, a, b):
        return round(s[b] / s[a] - 1, 6) if s[a] and s[b] else None

    fins = [k for k in range(i0, len(datas)) if datas[k][:4] == ano and (k == len(datas) - 1 or datas[k + 1][:7] != datas[k][:7])]
    meses, inicio = [], i0
    for k in fins:
        meses.append({"mes": datas[k][:7], "r": [rend(s, inicio, k) for s in series]})
        inicio = k
    return {"ano": int(ano), "desde": datas[i0], "ate": datas[-1], "referencia": ref, "series": nomes,
            "meses": meses, "total": [rend(s, i0, len(datas) - 1) for s in series]}


def atualizar(tickers, referencia="AUVP11"):
    if not _rodando.acquire(blocking=False):
        return None
    try:
        dados = montar(tickers, referencia)
        pluggy.gravar(arquivo(), dados)
        return dados
    except Exception as falha:
        log.warning("comparativo_falhou motivo=%s", type(falha).__name__)
        return None
    finally:
        _rodando.release()


def velho(dados, tickers):
    if not dados.get("atualizado") or set(tickers) - set(dados.get("acoes", {})):
        return True
    return datetime.now(pluggy.FUSO).replace(tzinfo=None) - datetime.fromisoformat(dados["atualizado"]).replace(tzinfo=None) > VALIDADE


def garantir(tickers, referencia="AUVP11"):
    """Devolve o que está gravado e, se estiver velho, atualiza em segundo plano."""
    dados = carregar()
    if velho(dados, tickers):
        threading.Thread(target=atualizar, args=(list(tickers), referencia), name="comparativo", daemon=True).start()
    return dados
