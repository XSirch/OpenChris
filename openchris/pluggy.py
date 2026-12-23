"""Busca contas, investimentos e transações na Pluggy e agenda a atualização diária."""
import json
import logging
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger("openchris.pluggy")
BASE = "https://api.pluggy.ai"
FUSO = ZoneInfo("America/Sao_Paulo")
HORA = time(8, 0)
DIAS = 365
BANCOS = [("nu pagamentos", "Nubank"), ("nubank", "Nubank"), ("itau", "Itaú"), ("itaú", "Itaú"),
          ("personnalite", "Itaú"), ("btg", "BTG Pactual"), ("xp ", "XP"), ("inter", "Inter"),
          ("bradesco", "Bradesco"), ("santander", "Santander"), ("rico", "Rico"), ("c6", "C6")]
trava = threading.Lock()


def pasta():
    caminho = Path(os.getenv("OPENCHRIS_STATE", "instance"))
    caminho.mkdir(parents=True, exist_ok=True)
    return caminho


def arquivo_dados():
    return pasta() / "pluggy_raw.json"


def arquivo_historico():
    return pasta() / "historico.json"


def historico():
    try:
        return json.loads(arquivo_historico().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def registrar_historico():
    """Grava um ponto por dia a partir dos dados atuais; o do mesmo dia é substituído."""
    from . import carteira
    raw = json.loads(arquivo_dados().read_text(encoding="utf-8"))
    ponto = carteira.ponto_historico(carteira.montar(raw, carteira.carregar_config()))  # fechamento da Pluggy
    pontos = [p for p in historico() if p["data"] != ponto["data"]] + [ponto]
    gravar(arquivo_historico(), sorted(pontos, key=lambda p: p["data"]))


def arquivo_status():
    return pasta() / "atualizacao.json"


def configurada():
    return bool(os.getenv("PLUGGY_CLIENT_ID") and os.getenv("PLUGGY_CLIENT_SECRET"))


def chamar(metodo, caminho, chave=None, params=None, corpo=None):
    url = BASE + caminho + ("?" + urllib.parse.urlencode(params) if params else "")
    cabecalhos = {"Content-Type": "application/json", "Accept": "application/json"}
    if chave:
        cabecalhos["X-API-KEY"] = chave
    pedido = urllib.request.Request(url, data=json.dumps(corpo).encode() if corpo is not None else None,
                                    method=metodo, headers=cabecalhos)
    try:
        with urllib.request.urlopen(pedido, timeout=60) as resposta:
            return json.loads(resposta.read().decode())
    except urllib.error.HTTPError as erro:
        raise RuntimeError(f"A Pluggy respondeu HTTP {erro.code} em {caminho.split('?')[0]}.") from None


def paginas(chave, caminho, **params):
    resultados, pagina = [], 1
    while True:
        r = chamar("GET", caminho, chave, {"page": pagina, "pageSize": 500, **params})
        if isinstance(r, list):
            return r
        resultados += r.get("results", [])
        if pagina >= r.get("totalPages", 1):
            return resultados
        pagina += 1


def cursor(chave, caminho, **params):
    """Em /v2, 'next' traz a query da próxima página."""
    resultados, sufixo, vistos = [], "", set()
    while True:
        r = chamar("GET", caminho + sufixo, chave, None if sufixo else params)
        resultados += r.get("results", [])
        sufixo = r.get("next")
        if not sufixo or not str(sufixo).startswith("?") or sufixo in vistos:
            return resultados
        vistos.add(sufixo)


def instituicao(item, contas):
    """O nome do conector diz o banco no acesso direto do Passport; no conector MeuPluggy, é o nome da conta."""
    textos = [(item.get("connector") or {}).get("name") or ""]
    textos += [" ".join(str(conta.get(k) or "") for k in ("name", "marketingName")) for conta in contas]
    for texto in map(str.lower, textos):
        for trecho, nome in BANCOS:
            if trecho in texto:
                return nome
    return (item.get("connector") or {}).get("name") or item.get("id")


def resumir_negociacao(t):
    return {"id": t.get("id"), "tipo": t.get("type"), "data": (t.get("tradeDate") or t.get("date") or "")[:10],
            "quantidade": t.get("quantity"), "preco": t.get("value"), "valor": t.get("amount"),
            "descricao": t.get("description")}


def chave_posicao(instituicao, inv):
    """Identifica a posição de bolsa sem o id da Pluggy, que muda quando a conexão é refeita."""
    from . import carteira
    codigo = carteira.ticker(inv)
    return f"{instituicao}|{codigo}" if codigo and inv.get("type") in ("EQUITY", "ETF") and carteira.ativo(inv) else None


def investimentos_anteriores():
    """{id ou "banco|ticker": investimento} da última leitura gravada."""
    try:
        raw = json.loads(arquivo_dados().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    pares = [(item.get("institution"), inv) for item in raw.get("items", []) for inv in item.get("investments", [])]
    return {**{chave_posicao(inst, inv): inv for inst, inv in pares if chave_posicao(inst, inv)},
            **{inv["id"]: inv for _, inv in pares if inv.get("id")}}


def buscar_negociacoes(chave, investimentos, anteriores, desde, bancos=None):
    """Preenche inv["negociacoes"] e inv["_refletida"]. Falha em um investimento mantém o que já se sabia dele."""
    from . import carteira

    def uma(inv):
        antes = anteriores.get(inv.get("id")) or anteriores.get(chave_posicao((bancos or {}).get(inv.get("id")), inv)) or {}
        if inv.get("status") not in (None, "ACTIVE") and (inv.get("date") or "9999")[:10] < desde:
            inv["negociacoes"] = []
            return
        try:
            inv["negociacoes"] = [resumir_negociacao(t) for t in paginas(chave, f"/investments/{inv['id']}/transactions")]
        except Exception as falha:
            log.warning("negociacoes_falharam motivo=%s", type(falha).__name__)
            inv["negociacoes"] = antes.get("negociacoes", [])
        inv["_refletida"] = carteira.refletida_ate(inv, antes)
        inv["_mudou"] = not antes or inv.get("quantity") != antes.get("quantity") or antes.get("_mudou", False)

    with ThreadPoolExecutor(max_workers=6) as grupo:
        list(grupo.map(uma, investimentos))


def buscar(agora=None):
    agora = agora or datetime.now(FUSO)
    chave = chamar("POST", "/auth", corpo={"clientId": os.environ["PLUGGY_CLIENT_ID"],
                                           "clientSecret": os.environ["PLUGGY_CLIENT_SECRET"]})["apiKey"]
    ids = [i.strip() for i in os.getenv("PLUGGY_ITEM_IDS", "").split(",") if i.strip()]
    if not ids:
        r = chamar("GET", "/items", chave)
        ids = [i["id"] for i in (r.get("results", []) if isinstance(r, dict) else r)]
    if not ids:
        raise RuntimeError("Nenhuma conexão da Pluggy encontrada. Defina PLUGGY_ITEM_IDS.")
    desde = (agora.date() - timedelta(days=DIAS)).isoformat()
    anteriores = investimentos_anteriores()
    raw = {"fetchedAt": agora.replace(tzinfo=None).isoformat(timespec="seconds"), "items": []}
    for item_id in ids:
        item = chamar("GET", f"/items/{item_id}", chave)
        contas = paginas(chave, "/accounts", itemId=item_id)
        for conta in contas:
            transacoes = cursor(chave, "/v2/transactions", accountId=conta["id"])
            conta["transactions"] = [t for t in transacoes if (t.get("date") or "")[:10] >= desde]
        raw["items"].append({"item": {"id": item.get("id"), "status": item.get("status")},
                             "institution": instituicao(item, contas), "accounts": contas,
                             "investments": paginas(chave, "/investments", itemId=item_id)})
    buscar_negociacoes(chave, [inv for item in raw["items"] for inv in item["investments"]], anteriores, desde,
                       {inv.get("id"): item["institution"] for item in raw["items"] for inv in item["investments"]})
    return raw


def gravar(caminho, conteudo):
    temporario = caminho.with_suffix(".tmp")
    temporario.write_text(json.dumps(conteudo, ensure_ascii=False), encoding="utf-8")
    temporario.replace(caminho)


def status():
    try:
        return json.loads(arquivo_status().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def atualizar():
    """Busca na Pluggy e grava. Devolve None se deu certo ou a mensagem de erro."""
    if not configurada():
        return "Defina PLUGGY_CLIENT_ID e PLUGGY_CLIENT_SECRET para buscar os dados."
    if not trava.acquire(blocking=False):
        return "Já existe uma atualização em andamento."
    try:
        erro = None
        try:
            raw = buscar()
            gravar(arquivo_dados(), raw)
            registrar_historico()
            from . import carteira, custos  # compras e vendas novas atualizam o preço médio
            try:
                custos.reconciliar(raw, carteira.carregar_config(), datetime.now(FUSO).date())
            except Exception:
                log.exception("preco_medio_falhou")
            from . import cotacoes, marcacao  # acompanhamento diário da marcação a mercado
            try:
                marcacao.atualizar(raw, carteira.carregar_config(), cotacoes.carregar(), datetime.now(FUSO).date())
            except Exception:
                log.exception("marcacao_falhou")
        except Exception as falha:  # rede, credencial ou resposta inesperada: o painel mantém os dados antigos
            erro = str(falha) if isinstance(falha, RuntimeError) else f"Falha ao consultar a Pluggy ({type(falha).__name__})."
            log.error("atualizacao_falhou motivo=%s", erro)
        gravar(arquivo_status(), {"tentativa": datetime.now(FUSO).isoformat(timespec="seconds"), "erro": erro})
        return erro
    finally:
        trava.release()


def ultima_marca(agora):
    """As 8h mais recentes que já passaram."""
    marca = datetime.combine(agora.date(), HORA, FUSO)
    return marca if agora >= marca else marca - timedelta(days=1)


def dados_em_dia(agora):
    try:
        feito = datetime.fromisoformat(json.loads(arquivo_dados().read_text(encoding="utf-8"))["fetchedAt"])
    except (OSError, ValueError, KeyError):
        return False
    return feito.replace(tzinfo=FUSO) >= ultima_marca(agora)


def agenda(parar=None):
    """Atualiza às 8h de Brasília; ao iniciar, recupera a atualização do dia se ela foi perdida."""
    parar = parar or threading.Event()
    falhas = 0
    if arquivo_dados().exists() and not historico():
        registrar_historico()  # primeiro ponto do gráfico de evolução
    while not parar.is_set():
        agora = datetime.now(FUSO)
        if configurada() and not dados_em_dia(agora) and falhas < 6:
            falhas = falhas + 1 if atualizar() else 0
            espera = 1800 if falhas else 0  # nova tentativa a cada 30 min, até 6 por dia
        else:
            falhas = 0
            proxima = ultima_marca(agora) + timedelta(days=1)
            espera = (proxima - agora).total_seconds() + 1
        parar.wait(max(espera, 0))


def iniciar_agenda():
    threading.Thread(target=agenda, name="agenda-pluggy", daemon=True).start()
