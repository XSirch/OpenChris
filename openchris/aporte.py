"""Aporte da carteira inteira: quanto do dinheiro novo vai para cada classe.

O aporte completa primeiro a reserva de emergência, até a meta. O resto vai para as classes do
Diagrama do Cerrado que estão mais abaixo da meta, contada sobre o diagrama já com o dinheiro novo e
sem vender nada: a classe que mais falta recebe primeiro, até ficar tão perto da meta quanto a
seguinte, e assim por diante. Se todas chegam à meta e ainda sobra, o resto segue a proporção das
metas. Classes em `aporte.fora` de carteira.json (os FIIs, por decisão do dono) não recebem.

Dentro da renda fixa, a parte dela se divide do mesmo jeito entre os indexadores (`rf_indexadores`).
A parte de Ações Nacionais vira as compras da aba Ações (acoes.py), montadas pelo chamador.
"""
from .carteira import RESERVA


def fora(cfg):
    return {c.strip() for c in ((cfg or {}).get("aporte") or {}).get("fora", []) if c.strip()}


def nivelar(faltas, valor):
    """Divide o valor entre as faltas, a maior primeiro, até todas ficarem iguais: {nome: quanto}."""
    positivas = sorted(((n, f) for n, f in faltas.items() if f > 0), key=lambda kv: -kv[1])
    if valor >= sum(f for _, f in positivas):
        return dict(positivas)
    acumulado, nivel = 0.0, 0.0
    for k, (_, f) in enumerate(positivas):
        acumulado += f
        nivel = (acumulado - valor) / (k + 1)
        if k + 1 == len(positivas) or nivel >= positivas[k + 1][1]:
            break
    return {n: f - nivel for n, f in positivas if f > nivel}


def dividir(valores, metas, valor, excluir=()):
    """{nome: quanto} do valor entre os grupos, pelas metas, sem vender nada. A soma é o valor."""
    elegiveis = {n: m for n, m in metas.items() if m > 0 and n not in excluir}
    if not elegiveis or valor <= 0:
        return {}
    total = sum(valores.values()) + valor
    partes = nivelar({n: m * total - valores.get(n, 0) for n, m in elegiveis.items()}, valor)
    resto = valor - sum(partes.values())
    if resto > 0.005:  # todas na meta: o resto segue a proporção das metas
        soma = sum(elegiveis.values())
        for n, m in elegiveis.items():
            partes[n] = partes.get(n, 0) + resto * m / soma
    partes = {n: round(v, 2) for n, v in partes.items() if round(v, 2) > 0}
    if partes:  # o arredondamento não pode criar nem sumir centavos
        maior = max(partes, key=partes.get)
        partes[maior] = round(partes[maior] + round(valor, 2) - round(sum(partes.values()), 2), 2)
    return partes


def calcular(painel, cfg, valor):
    """Divisão do aporte: reserva, classes do diagrama e indexadores da renda fixa."""
    if painel is None or valor <= 0:
        return None
    reserva = round(min(valor, painel["reserva"]["falta"]), 2)
    resto = round(valor - reserva, 2)
    excluir, metas = fora(cfg), cfg.get("metas", {})
    atuais = {c["nome"]: c["valor"] for c in painel["classes"]}
    partes = dividir(atuais, metas, resto, excluir)
    diagrama, depois = painel["diagrama"], painel["diagrama"] + resto
    classes = []
    for c in painel["classes"]:
        if not (c["meta"] or c["valor"]):
            continue
        recebe = partes.get(c["nome"], 0.0)
        classes.append({"nome": c["nome"], "meta": c["meta"], "atual": c["valor"], "aporte": recebe,
                        "pct": c["valor"] / diagrama if diagrama else 0.0,
                        "pct_depois": (c["valor"] + recebe) / depois if depois else 0.0,
                        "fora": c["nome"] in excluir})
    rf = dividir({i["nome"]: i["valor"] for i in painel["indexadores"]}, cfg.get("rf_indexadores", {}),
                 partes.get("Renda Fixa", 0.0))
    etfs = {}
    for tk, classe in (cfg.get("classe_por_ticker") or {}).items():
        if classe in partes and classe not in ("Renda Fixa", "Ações Nacionais"):
            etfs.setdefault(classe, []).append(tk)
    na_carteira = {a["ticker"] for a in painel["rv"]}
    for classe, tks in etfs.items():  # os que você já tem primeiro
        tks.sort(key=lambda t: (t not in na_carteira, t))
    return {"valor": round(valor, 2), "reserva": reserva, "reserva_falta": painel["reserva"]["falta"],
            "diagrama": resto, "classes": classes, "renda_fixa": [{"nome": n, "aporte": v} for n, v in rf.items()],
            "etfs": etfs, "fora": sorted(excluir), "acoes": None, "nome_reserva": RESERVA}
