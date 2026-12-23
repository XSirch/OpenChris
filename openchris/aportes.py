"""Últimos aportes: o que entrou em investimentos nos últimos 12 meses, do mais novo ao mais antigo.

As compras vêm das negociações da Pluggy. Quando ela não as traz, valem a data e o valor de aplicação da
renda fixa, as compras do livro de preço médio e as compras pendentes de carteira.json. Um débito de
aplicação na conta que não corresponde a nenhuma compra aparece sem ativo identificado.
"""
from collections import defaultdict
from datetime import date, timedelta

from .carteira import APLICACAO, PROVENTOS, ativo, classe_base, eh_reserva, dia, negociacoes, num, ticker, RESERVA

DIAS = 365
PRAZO = 5          # dias entre o pregão e o débito na conta
ANTES = 2          # a aplicação em CDB pode sair da conta antes da data do título
NAO_SAO = ("CONTA REMUNERADA", "REMUNERAÇÃO", "REMUNERACAO",  # aplicação automática do saldo
           "BOLETO", "PIX ", "IMOBILIÁRIO")                    # contas que a Pluggy categoriza como investimento


def _linha(quando, nome, inst, classe, valor, origem, qtd=None, preco=None, bolsa=False):
    return {"data": quando, "ativo": nome, "instituicao": inst, "classe": classe, "valor": round(valor, 2),
            "quantidade": qtd if bolsa else None, "preco": preco if bolsa else None, "origem": origem, "bolsa": bolsa}


def _compras(raw, cfg, livro):
    saida, vistas, classes = [], defaultdict(list), {}
    for item in raw["items"]:
        inst = item["institution"]
        for inv in item["investments"]:
            bolsa = inv.get("type") in ("EQUITY", "ETF") and bool(ticker(inv))
            nome = ticker(inv) if bolsa else inv.get("name") or "Investimento"
            cls = RESERVA if eh_reserva(inv, cfg) else classe_base(inv, cfg)
            if bolsa:
                classes[nome] = cls
            compras = [n for n in negociacoes(inv) if n["tipo"] == "BUY"]
            for n in compras:
                valor = n["valor"] or n["quantidade"] * n["preco"]
                saida.append(_linha(n["data"], nome, inst, cls, valor, "pluggy", n["quantidade"], n["preco"], bolsa))
                if bolsa:
                    vistas[(nome, inst)].append(n)
            if not compras and not bolsa and ativo(inv) and dia(inv.get("purchaseDate")) and num(inv.get("amountOriginal")):
                saida.append(_linha(dia(inv["purchaseDate"]), nome, inst, cls, num(inv["amountOriginal"]), "posicao"))

    def classe_de(tk):
        return classes.get(tk) or (RESERVA if tk in cfg["reserva"]["regras"] else cfg["classe_por_ticker"].get(tk, "Ações Nacionais"))

    for op in (livro or {}).get("operacoes", []):
        quando, chave = date.fromisoformat(op["data"]), (op["ticker"], op["instituicao"])
        if op["tipo"] != "compra" or op.get("negociacoes") or not op["preco"]:
            continue
        if any(abs(n["quantidade"] - op["qtd"]) < 1e-9 and abs((n["data"] - quando).days) <= 15 for n in vistas[chave]):
            continue
        saida.append(_linha(quando, op["ticker"], op["instituicao"], classe_de(op["ticker"]), op["qtd"] * op["preco"],
                            "livro", op["qtd"], op["preco"], True))
    for c in cfg.get("compras_pendentes", []):
        qtd, preco, quando = float(c["quantidade"]), float(c.get("preco") or 0), dia(c.get("data"))
        if qtd > 0 and preco and quando:
            tk = c["ticker"].upper()
            saida.append(_linha(quando, tk, c["instituicao"], classe_de(tk), qtd * preco, "pendente", qtd, preco, True))
    return saida


def _debitos(raw):
    for item in raw["items"]:
        for conta in item["accounts"]:
            if conta.get("type") == "CREDIT":
                continue
            for t in conta.get("transactions", []):
                valor, texto, quando = num(t.get("amount")) or 0, t.get("description") or "", dia(t.get("date"))
                if (quando and valor <= -1 and t.get("category") in APLICACAO | {PROVENTOS}
                        and not any(a in texto.upper() for a in NAO_SAO)):
                    yield {"data": quando, "valor": -valor, "descricao": texto, "instituicao": item["institution"]}


def listar(raw, cfg, livro, hoje):
    """cfg já sem as compras pendentes que o livro registrou (custos.sem_pendentes_liquidadas)."""
    compras = _compras(raw, cfg, livro)
    livres, saida = set(range(len(compras))), list(compras)
    for d in sorted(_debitos(raw), key=lambda d: d["data"]):
        # O débito pode ser de uma compra só ou de tudo o que foi comprado na bolsa no pregão, com taxas
        perto = [n for n in livres if compras[n]["instituicao"] == d["instituicao"]
                 and -ANTES <= (d["data"] - compras[n]["data"]).days <= PRAZO]
        pregoes = defaultdict(list)
        for n in perto:
            if compras[n]["bolsa"]:
                pregoes[compras[n]["data"]].append(n)
        opcoes = []
        for grupo in [[n] for n in perto] + list(pregoes.values()):
            total = sum(compras[n]["valor"] for n in grupo)
            if abs(total - d["valor"]) <= max(1, total * .005):
                opcoes.append((abs(total - d["valor"]), grupo))
        if opcoes:
            livres -= set(min(opcoes)[1])
        else:
            saida.append(dict(_linha(d["data"], None, d["instituicao"], None, d["valor"], "conta"), descricao=d["descricao"]))
    desde = hoje - timedelta(days=DIAS)
    return sorted((dict({"descricao": ""}, **a) for a in saida if desde <= a["data"] <= hoje),
                  key=lambda a: (a["data"], a["valor"]), reverse=True)
