"""Cotações da B3 para os ativos de bolsa, com atraso de poucos minutos.

Fonte: endpoint público de gráficos do Yahoo Finance (não oficial, sem chave). Se ele falhar,
o painel continua com o preço de fechamento informado pela Pluggy.
"""
import json
import re
import logging
import threading
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time

from . import carteira, pluggy

log = logging.getLogger("openchris.cotacoes")
URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}.SA?interval=1d&range=1d"
PREGAO = (time(10, 0), time(18, 45))
NO_PREGAO, FORA_DO_PREGAO = 300, 3600  # segundos entre buscas


def arquivo():
    return pluggy.pasta() / "cotacoes.json"


def carregar():
    try:
        return json.loads(arquivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def cotar(ticker):
    pedido = urllib.request.Request(URL.format(ticker), headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(pedido, timeout=15) as resposta:
            meta = json.loads(resposta.read().decode())["chart"]["result"][0]["meta"]
        preco, anterior = float(meta["regularMarketPrice"]), meta.get("chartPreviousClose")
        hora = datetime.fromtimestamp(meta["regularMarketTime"], pluggy.FUSO).replace(tzinfo=None)
        return {"preco": preco, "anterior": float(anterior) if anterior else None,
                "hora": hora.isoformat(timespec="minutes")}
    except Exception as falha:  # ticker desconhecido, rede ou formato: fica o preço da Pluggy
        log.warning("cotacao_indisponivel ticker=%s motivo=%s", ticker, type(falha).__name__)
        return None


def atualizar():
    """Busca a cotação de cada ticker da carteira e grava o que conseguiu."""
    try:
        raw = json.loads(pluggy.arquivo_dados().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    from . import acoes  # ações da carteira-alvo que você ainda não tem também precisam de preço
    cfg = carteira.carregar_config()
    tickers = sorted({a["ticker"] for a in carteira.montar(raw, cfg)["rv"]} | set(acoes.lista(cfg)))
    with ThreadPoolExecutor(max_workers=6) as fila:
        obtidas = {t: c for t, c in zip(tickers, fila.map(cotar, tickers)) if c}
    if obtidas:
        pluggy.gravar(arquivo(), {**carregar(), **obtidas})
    return obtidas


_tentativas = {}


def completar(tickers):
    """Cota na hora os tickers que ainda não têm preço gravado (ex.: ações novas da carteira-alvo)."""
    agora = datetime.now()
    faltam = sorted(t for t in set(tickers) - set(carregar())
                    if (agora - _tentativas.get(t, datetime.min)).total_seconds() > 600)
    if not faltam:
        return {}
    _tentativas.update({t: agora for t in faltam})  # sem resposta, tenta de novo só depois de 10 min
    with ThreadPoolExecutor(max_workers=6) as fila:
        obtidas = {t: c for t, c in zip(faltam, fila.map(cotar, faltam)) if c}
    if obtidas:
        pluggy.gravar(arquivo(), {**carregar(), **obtidas})
    return obtidas


BUSCA = "https://query2.finance.yahoo.com/v1/finance/search?q={}&quotesCount=10&newsCount=0&listsCount=0"
_buscas = {}


def buscar(termo):
    """Ativos da B3 cujo código ou nome combina com o termo, pela busca do Yahoo. Guarda as respostas."""
    termo = " ".join(str(termo).split())[:30]
    if len(termo) < 2:
        return []
    chave = termo.lower()
    if chave in _buscas:
        return _buscas[chave]
    pedido = urllib.request.Request(BUSCA.format(urllib.parse.quote(termo)), headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(pedido, timeout=5) as resposta:
            achados = json.loads(resposta.read().decode()).get("quotes", [])
    except Exception as falha:
        log.warning("busca_indisponivel motivo=%s", type(falha).__name__)
        return []
    ativos = [{"t": q["symbol"][:-3], "n": (q.get("longname") or q.get("shortname") or "").strip()}
              for q in achados if re.fullmatch(r"[A-Z0-9]{4}\d{1,2}\.SA", str(q.get("symbol", "")))]
    if len(_buscas) > 500:
        _buscas.clear()
    _buscas[chave] = ativos
    return ativos


def no_pregao(agora):
    return agora.weekday() < 5 and PREGAO[0] <= agora.time() <= PREGAO[1]


def agenda(parar=None):
    parar = parar or threading.Event()
    while not parar.is_set():
        try:
            atualizar()
        except Exception as falha:
            log.error("cotacoes_falharam motivo=%s", type(falha).__name__)
        parar.wait(NO_PREGAO if no_pregao(datetime.now(pluggy.FUSO)) else FORA_DO_PREGAO)


def iniciar_agenda():
    threading.Thread(target=agenda, name="agenda-cotacoes", daemon=True).start()
