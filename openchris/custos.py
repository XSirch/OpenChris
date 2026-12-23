"""Preço médio automático de ações, ETFs e FIIs.

A partir da base (quantidades da Pluggy e preços médios de carteira.json no dia em que o livro foi
criado), cada atualização da Pluggy é comparada com a anterior: quantidade maior vira compra,
quantidade menor vira venda. O preço e a data vêm das negociações da Pluggy; sem elas, da compra pendente
de carteira.json; senão, do fechamento informado pela Pluggy, marcado como estimado para ser corrigido pela nota.

O preço médio é por ticker, somando todas as instituições, como a Receita pede. Vendas não mudam
o preço médio; elas vão para o contador de prejuízo (imposto.py) com o preço médio do momento.
"""
import copy
import json
import secrets
from datetime import date, timedelta

from . import imposto, pluggy
from .carteira import aplicar_negociacoes, ativo, negociacoes, num, precos_medios, ticker

BOLSA = ("EQUITY", "ETF")


def arquivo():
    return pluggy.pasta() / "custos.json"


def carregar():
    try:
        return json.loads(arquivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def quantidades(raw):
    """{"TICKER|Instituição": [quantidade, último preço]} das posições ativas de bolsa."""
    saida = {}
    for item in raw.get("items", []):
        for inv in item.get("investments", []):
            if inv.get("type") in BOLSA and ativo(inv) and ticker(inv) and (num(inv.get("quantity")) or 0) > 0:
                chave = f"{ticker(inv)}|{item['institution']}"
                qtd = num(inv["quantity"])
                preco = num(inv.get("value")) or (num(inv.get("balance")) or 0) / qtd
                anterior = saida.get(chave, [0, preco])
                saida[chave] = [anterior[0] + qtd, preco]
    return saida


def ultimos_precos(raw):
    """Último preço por "TICKER|Instituição", inclusive de posições já zeradas."""
    saida = {}
    for item in raw.get("items", []):
        for inv in item.get("investments", []):
            if inv.get("type") in BOLSA and ticker(inv) and (num(inv.get("value")) or 0) > 0:
                saida[f"{ticker(inv)}|{item['institution']}"] = num(inv["value"])
    return saida


def criar_base(raw, cfg, hoje):
    pm, posicoes, sem = precos_medios(cfg), {}, []
    for chave, (qtd, _) in quantidades(raw).items():
        tk, inst = chave.split("|", 1)
        medio = pm.get((tk, inst)) or pm.get((tk, ""))
        if medio is None:
            sem.append(tk)
        pos = posicoes.setdefault(tk, {"qtd": 0.0, "custo": 0.0, "sem_custo": 0.0})
        pos["qtd"] += qtd
        if medio is None:
            pos["sem_custo"] += qtd
        else:
            pos["custo"] += qtd * medio
    return {"base_em": hoje.isoformat(), "posicoes": posicoes,
            "vista": {k: v[0] for k, v in quantidades(raw).items()}, "operacoes": [], "sem_preco_base": sorted(set(sem))}


def posicoes(livro, ate=None):
    """Reaplica as operações sobre a base: {ticker: {qtd, custo, pm}}. Com `ate`, só as feitas até essa data."""
    pos = {tk: dict(v) for tk, v in livro["posicoes"].items()}
    for op in sorted(livro["operacoes"], key=lambda o: (o["data"], o["id"])):
        if ate and op["data"] > ate.isoformat():
            break
        p = pos.setdefault(op["ticker"], {"qtd": 0.0, "custo": 0.0, "sem_custo": 0.0})
        com_custo = p["qtd"] - p.get("sem_custo", 0)
        medio = p["custo"] / com_custo if com_custo > 0 else None
        if op["tipo"] == "compra":
            p["qtd"] += op["qtd"]
            p["custo"] += op["qtd"] * (op["preco"] or 0)
        else:
            op_pm = medio
            p["custo"] -= op["qtd"] * (op_pm or 0)
            p["qtd"] -= op["qtd"]
            if p["qtd"] <= 1e-9:
                p.update(qtd=0.0, custo=0.0, sem_custo=0.0)
    for p in pos.values():
        com_custo = p["qtd"] - p.get("sem_custo", 0)
        p["pm"] = p["custo"] / com_custo if com_custo > 1e-9 else None
    return pos


def precos(livro):
    return {tk: p["pm"] for tk, p in posicoes(livro).items() if p["pm"]} if livro else {}


def negociacao_da_mudanca(raw, livro, tk, inst, delta, hoje):
    """As negociações da Pluggy que explicam a mudança de quantidade: {preco, data, ids}, ou None."""
    tipo, nome = ("BUY", "compra") if delta > 0 else ("SELL", "venda")
    ops = [o for o in livro["operacoes"] if (o["ticker"], o["instituicao"], o["tipo"]) == (tk, inst, nome)]
    usadas = {i for o in ops for i in o.get("negociacoes", [])}
    limite = max([o["data"] for o in ops if not o.get("negociacoes")] + [(hoje - timedelta(days=45)).isoformat()])
    livres = [n for item in raw["items"] if item["institution"] == inst for inv in item["investments"]
              if inv.get("type") in BOLSA and ticker(inv) == tk for n in negociacoes(inv)
              if n["tipo"] == tipo and n["id"] not in usadas and n["data"].isoformat() > limite]
    soma, partes = 0.0, []
    for n in sorted(livres, key=lambda n: n["data"], reverse=True):  # as mais novas explicam a mudança
        soma, partes = soma + n["quantidade"], partes + [n]
        if abs(soma - abs(delta)) < 1e-6:
            return {"preco": round(sum(p["quantidade"] * p["preco"] for p in partes) / soma, 6),
                    "data": partes[0]["data"], "ids": [p["id"] for p in partes]}
        if soma > abs(delta):
            break
    return None


def reconciliar(raw, cfg, hoje=None):
    """Compara a Pluggy com a última leitura e registra compras e vendas. Devolve as operações novas."""
    hoje = hoje or date.today()
    raw = copy.deepcopy(raw)
    aplicar_negociacoes(raw)
    livro = carregar()
    if livro is None:
        pluggy.gravar(arquivo(), criar_base(raw, cfg, hoje))
        return []
    atuais, ultimos = quantidades(raw), ultimos_precos(raw)
    pendentes = {(c["ticker"].upper(), c["instituicao"]): c for c in cfg.get("compras_pendentes", [])}
    novas = []
    for chave in sorted(set(atuais) | set(livro["vista"])):
        tk, inst = chave.split("|", 1)
        antes, (agora, fechamento) = livro["vista"].get(chave, 0), atuais.get(chave, [0, None])
        delta = round(agora - antes, 6)
        if abs(delta) < 1e-9:
            continue
        pendente, quando = pendentes.get((tk, inst)), hoje
        negociada = negociacao_da_mudanca(raw, livro, tk, inst, delta, hoje)
        if negociada:
            preco, quando, origem = negociada["preco"], negociada["data"], "pluggy"
        elif delta > 0:
            casa = pendente and abs(float(pendente["quantidade"]) - delta) < 1e-9 and float(pendente.get("preco") or 0) > 0
            preco = float(pendente["preco"]) if casa else fechamento
            origem = "compra pendente" if casa else "estimado"
            if casa and pendente.get("data"):
                quando = date.fromisoformat(pendente["data"])
        else:
            preco = fechamento or ultimos.get(chave) or ultimo_preco(livro, tk)
            origem = "estimado"
        op = {"id": secrets.token_hex(4), "data": quando.isoformat(), "ticker": tk, "instituicao": inst,
              "tipo": "compra" if delta > 0 else "venda", "qtd": abs(delta), "preco": preco, "origem": origem}
        if negociada:
            op["negociacoes"] = negociada["ids"]
        nota = None
        if op["tipo"] == "venda":
            op["preco_medio"] = posicoes(livro).get(tk, {}).get("pm")
            nota = imposto.registrada(tk, inst, op["qtd"], quando, {o["id"] for o in livro["operacoes"]})
        if nota:  # já lançada pela nota: a Pluggy confirma a venda em vez de criar outra
            op.update(id=nota["id"], data=nota["data"], preco=float(nota["preco"]), origem="nota")
            imposto.atualizar(nota["id"], obs=f"lançada pela nota e confirmada pela Pluggy em {hoje:%d/%m/%Y}")
        elif op["tipo"] == "venda":
            imposto.registrar_com_id(op["id"], {
                "data": op["data"], "ticker": tk, "instituicao": inst, "quantidade": op["qtd"], "preco": preco,
                "preco_medio": op["preco_medio"], "custos": 0, "estimado": not negociada,
                "obs": f"detectada na Pluggy em {hoje:%d/%m/%Y}; " + ("preço da negociação" if negociada else "preço estimado pelo fechamento, confirme pela nota")})
        livro["operacoes"].append(op)
        novas.append(op)
    livro["vista"] = {k: v[0] for k, v in atuais.items()}
    pluggy.gravar(arquivo(), livro)
    return novas


def sem_pendentes_liquidadas(cfg, livro):
    """Tira de compras_pendentes o que o livro já registrou, para não somar a mesma compra ou venda duas vezes."""
    if not livro:
        return cfg
    feitas = [(o["ticker"], o["instituicao"], o["qtd"] if o["tipo"] == "compra" else -o["qtd"]) for o in livro["operacoes"]]
    restantes = []
    for c in cfg.get("compras_pendentes", []):
        par = (c["ticker"].upper(), c["instituicao"], float(c["quantidade"]))
        casou = next((f for f in feitas if f[:2] == par[:2] and abs(f[2] - par[2]) < 1e-9), None)
        if casou:
            feitas.remove(casou)
        else:
            restantes.append(c)
    return dict(cfg, compras_pendentes=restantes)


def ultimo_preco(livro, tk):
    precos_op = [o["preco"] for o in livro["operacoes"] if o["ticker"] == tk and o["preco"]]
    return precos_op[-1] if precos_op else None


def corrigir(ident, preco, data=None):
    """Troca o preço (e a data) de uma operação; a venda correspondente no contador de IR acompanha."""
    livro = carregar()
    op = next((o for o in (livro or {}).get("operacoes", []) if o["id"] == ident), None)
    if op is None:
        return False
    op["preco"], op["origem"] = preco, "corrigido"
    if data:
        op["data"] = data.isoformat()
    if op["tipo"] == "venda":
        imposto.atualizar(ident, preco=preco, data=op["data"], estimado=False,
                          obs=f"detectada na Pluggy; preço confirmado em {date.today():%d/%m/%Y}")
    pluggy.gravar(arquivo(), livro)
    return True


def avisos(livro):
    """Operações com preço estimado pelo fechamento: a confirmar pelo extrato de negociação da B3."""
    return [f"{o['ticker']} ({o['instituicao']}): {o['tipo']} de {o['qtd']:g} cotas detectada pela Pluggy em "
            f"{date.fromisoformat(o['data']):%d/%m/%Y}, com o preço de fechamento. Falta confirmar o preço pela B3."
            for o in (livro or {}).get("operacoes", []) if o["origem"] == "estimado"]


def resumo(livro):
    """Para a tela: operações mais recentes primeiro e quantas ainda têm preço estimado."""
    if not livro:
        return None
    ops = sorted(livro["operacoes"], key=lambda o: (o["data"], o["id"]), reverse=True)
    return {"base_em": date.fromisoformat(livro["base_em"]), "operacoes": ops,
            "estimadas": sum(o["origem"] == "estimado" for o in ops), "sem_preco_base": livro.get("sem_preco_base", [])}
