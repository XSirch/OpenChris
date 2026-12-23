"""Marcação a mercado: valor de hoje contra o valor esperado pela taxa desde o aporte.

Entram os títulos com preço de mercado (Tesouro Direto, debêntures, CRI e CRA), que têm taxa contratada, e os
fundos e ETFs de renda fixa, que não têm e por isso são comparados com o CDI. CDB, LCI e LCA ficam fora: o banco
informa o saldo pela curva, sem marcação.

A oportunidade é a regra do dono da carteira: rendimento pelo menos `limite` maior que o esperado. Dois pisos evitam
alarme falso logo depois do aporte, quando poucos reais já são uma porcentagem grande: `dias_minimos` de idade média
do dinheiro e `ganho_minimo` sobre o valor aplicado.

Valores brutos dos dois lados: o saldo da Pluggy já vem sem o imposto; o campo amount, não.
Índices: séries 11 (Selic), 12 (CDI) e 433 (IPCA) do Banco Central.
"""
import copy
import json
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta

from . import aportes, comparativo, custos, pluggy
from .carteira import (aplicar_negociacoes, aplicar_pendentes, ativo, classe_base, com_sinal, dia, eh_reserva,
                       negociacoes, num, ticker)

log = logging.getLogger("openchris.marcacao")
PADRAO = {"limite": 0.20, "dias_minimos": 30, "ganho_minimo": 0.01}
FOLGA = 0.05        # a oportunidade só se encerra 5 pontos abaixo do limite, para não avisar em zigue-zague
ATRASO = 5          # dias úteis que um preço ou índice pode ter e ainda gerar aviso
SEM_COMPRA = 0.02   # parte das cotas que pode estar sem compra registrada; ela acompanha as compras conhecidas
CURVA = {"CDB", "LCI", "LCA", "LC", "LF", "LIG", "RDB"}
SERIES = {"SELIC": 11, "CDI": 12, "IPCA": 433}


def arquivo():
    return pluggy.pasta() / "marcacao.json"


def carregar():
    try:
        return json.loads(arquivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def regras(cfg):
    return {**PADRAO, **(cfg.get("marcacao") or {})}


# ---- rendimento esperado ----

def dias_uteis(series, inicio, fim):
    """Dias úteis de [inicio, fim): os das séries do Banco Central e, depois da última, segunda a sexta."""
    conhecidos = series["CDI"]
    ultimo = max(conhecidos)
    dias = [date.fromisoformat(d) for d in conhecidos if inicio.isoformat() <= d < fim.isoformat()]
    d = max(date.fromisoformat(ultimo) + timedelta(days=1), inicio)
    while d < fim:
        if d.weekday() < 5:
            dias.append(d)
        d += timedelta(days=1)
    return sorted(dias)


def _ipca(series, inicio, fim):
    """O IPCA do mês m corrige do dia 15 de m ao dia 15 de m+1, por dia útil, como no Tesouro IPCA+."""
    meses, fator = series["IPCA"], 1.0
    ultimo = meses[max(meses)]
    a, m = (inicio.year, inicio.month) if inicio.day >= 15 else (inicio.year - (inicio.month == 1), (inicio.month - 2) % 12 + 1)
    while date(a, m, 15) < fim:
        de, ate = date(a, m, 15), date(a + m // 12, m % 12 + 1, 15)
        total, usados = len(dias_uteis(series, de, ate)), len(dias_uteis(series, max(de, inicio), min(ate, fim)))
        if total:
            fator *= (1 + meses.get(f"{a}-{m:02d}-01", ultimo)) ** (usados / total)
        a, m = ate.year, ate.month
    return fator


def fator(taxa, series, inicio, fim):
    """Quanto R$ 1 aplicado em `inicio` deveria valer em `fim`. A taxa de um dia rende até o dia útil seguinte."""
    dias = dias_uteis(series, inicio, fim)
    valor = (1 + (taxa["fixa"] or 0) / 100) ** (len(dias) / 252)
    if taxa["indice"] == "IPCA":
        return valor * _ipca(series, inicio, fim)
    if taxa["indice"]:
        diaria = series[taxa["indice"]]
        ultima = diaria[max(diaria)]
        for d in dias:
            valor *= 1 + diaria.get(d.isoformat(), ultima) * taxa["pct"] / 100
    return valor


def taxa_contratada(inv):
    """{indice, pct, fixa, texto} ou None quando a Pluggy não informa a taxa."""
    tipo, fixa, pct = (inv.get("rateType") or "").upper(), num(inv.get("fixedAnnualRate")), num(inv.get("rate"))
    mais = f" + {fixa:g}%".replace(".", ",") if fixa else ""
    if "IPCA" in tipo:
        return {"indice": "IPCA", "pct": 100, "fixa": fixa, "texto": "IPCA" + mais}
    if tipo in ("CDI", "SELIC"):
        pct = pct or 100
        return {"indice": tipo, "pct": pct, "fixa": fixa, "texto": f"{pct:g}% {'Selic' if tipo == 'SELIC' else tipo}".replace(".", ",") + mais}
    if tipo in ("", "PRE", "PREFIXADO") and fixa:
        return {"indice": None, "pct": 0, "fixa": fixa, "texto": f"{fixa:g}%".replace(".", ",") + " a.a."}
    return None


CDI = {"indice": "CDI", "pct": 100, "fixa": 0, "texto": "CDI"}


# ---- aportes de cada ativo ----

def _lotes_bolsa(inv, inst, compras, medio):
    """[(data, valor)] das cotas que restam, ou None se faltar alguma compra. Venda reduz todos os lotes por igual."""
    qtd, eventos = num(inv.get("quantity")) or 0, []
    for c in compras:
        if c["bolsa"] and (c["ativo"], c["instituicao"]) == (ticker(inv), inst):
            eventos.append((c["data"], 0, c["quantidade"], c["valor"]))
    eventos += [(n["data"], 1, com_sinal(n), 0) for n in negociacoes(inv) if n["tipo"] == "SELL"]
    lotes, tem = [], 0.0
    for quando, _, q, valor in sorted(eventos, key=lambda e: e[:2]):
        if q > 0:
            lotes.append([quando, valor])
        elif tem > 0:
            resta = max(tem + q, 0) / tem
            lotes = [[d, v * resta] for d, v in lotes] if resta > 1e-9 else []
        tem = max(tem + q, 0)
    if not lotes or tem < qtd * (1 - SEM_COMPRA) - 1e-6:
        return None
    total = sum(v for _, v in lotes) * qtd / tem
    custo = medio * qtd if medio and abs(medio * qtd / total - 1) < .05 else total  # o custo do painel inclui as taxas
    soma = sum(v for _, v in lotes)
    return [(d, v / soma * custo) for d, v in lotes]


def _lotes_fundo(inv, inst, raw, sozinho):
    """Compras informadas pela Pluggy ou, sem elas, os débitos de aquisição de cotas na conta do mesmo banco."""
    compras = [n for n in negociacoes(inv) if n["tipo"] == "BUY"]
    if compras and not any(n["tipo"] == "SELL" for n in negociacoes(inv)):
        return [(n["data"], n["valor"] or n["quantidade"] * n["preco"]) for n in compras]
    debitos = [(d["data"], d["valor"]) for d in aportes._debitos(raw) if d["instituicao"] == inst
               and "COTAS" in d["descricao"].upper() and "FUNDO" in d["descricao"].upper()]
    total, valor = sum(v for _, v in debitos), num(inv.get("amount")) or num(inv.get("balance")) or 0
    return debitos if sozinho and total and .8 <= valor / total <= 1.5 else None


def _acompanhados(raw, cfg):
    """(tipo, inv, instituição) do que sofre marcação a mercado."""
    for item in raw["items"]:
        for inv in item["investments"]:
            if not ativo(inv) or inv.get("type") == "MANUAL":
                continue
            renda_fixa = classe_base(inv, cfg).startswith("Renda Fixa") or eh_reserva(inv, cfg)
            if inv.get("type") in ("FIXED_INCOME", "SECURITY"):
                if (inv.get("subtype") or "CDB").upper() not in CURVA:
                    yield "titulo", inv, item["institution"]
            elif inv.get("type") in ("EQUITY", "ETF") and ticker(inv):
                if renda_fixa and inv.get("subtype") != "REAL_ESTATE_FUND":
                    yield "etf", inv, item["institution"]
            elif inv.get("type") == "MUTUAL_FUND" and renda_fixa:
                yield "fundo", inv, item["institution"]


def preparar(raw, cfg):
    raw = copy.deepcopy(raw)
    aplicar_negociacoes(raw)
    aplicar_pendentes(raw, cfg, {}, [])
    return raw


# ---- comparação ----

def _avaliar(linha, lotes, taxa, series, regra, hoje):
    quando = linha["preco_em"]
    if any(d < date.fromisoformat(min(series["CDI"])) - timedelta(days=5) for d, _ in lotes):
        return dict(linha, situacao="sem_calculo", motivo="Aguardando os índices desde o aporte.")
    aplicado = sum(v for _, v in lotes)
    esperado = sum(v * fator(taxa, series, d, quando) for d, v in lotes) - aplicado
    rendimento = linha["valor"] - aplicado
    idade = sum((quando - d).days * v for d, v in lotes) / aplicado
    linha.update(aplicado=round(aplicado, 2), desde_aporte=min(d for d, _ in lotes), rendimento=round(rendimento, 2),
                 esperado=round(esperado, 2), valor_esperado=round(aplicado + esperado, 2),
                 diferenca=round(rendimento - esperado, 2), idade=round(idade))
    if esperado <= 0.005:
        return dict(linha, situacao="cedo", motivo="Aporte recente: ainda não há rendimento esperado para comparar.")
    linha["pct"] = rendimento / esperado - 1
    atraso = max(len(dias_uteis(series, quando, hoje)),
                 len(dias_uteis(series, date.fromisoformat(max(series["CDI"])), hoje)))
    if atraso > ATRASO:
        return dict(linha, situacao="antigo", motivo="Preço ou índice desatualizado: sem aviso até atualizar.")
    if linha["pct"] < regra["limite"] - 1e-9:
        return dict(linha, situacao="acima" if linha["pct"] > 0 else "abaixo")
    if idade < regra["dias_minimos"]:
        return dict(linha, situacao="cedo", motivo=f"Passou do limite, mas o dinheiro tem só {idade:.0f} dias aplicado.")
    if rendimento - esperado < regra["ganho_minimo"] * aplicado - 1e-9:
        return dict(linha, situacao="pequeno", motivo="Passou do limite, mas o ganho extra ainda é pequeno.")
    return dict(linha, situacao="oportunidade")


def calcular(raw, cfg, livro, cotacoes, series, hoje):
    """raw já preparado (preparar) e cfg sem as compras pendentes que o livro registrou."""
    regra, medios = regras(cfg), custos.precos(livro)
    compras, saida = aportes._compras(raw, cfg, livro), []
    itens = list(_acompanhados(raw, cfg))
    fundos = defaultdict(int)
    for tipo, _, inst in itens:
        fundos[inst] += tipo == "fundo"
    for tipo, inv, inst in itens:
        tk, valor, quando = ticker(inv), num(inv.get("amount")) or num(inv.get("balance")) or 0, dia(inv.get("date"))
        nome, liquido, compra = inv.get("name") or tk, None, dia(inv.get("purchaseDate"))
        if tipo == "etf":
            nome, cot = tk, (cotacoes or {}).get(tk)
            valor, quando = num(inv.get("balance")) or 0, quando or hoje
            if cot:
                valor, quando = round(num(inv["quantity"]) * cot["preco"], 2), dia(cot.get("hora")) or quando
            taxa, lotes = CDI, _lotes_bolsa(inv, inst, compras, medios.get(tk))
        else:
            original = num(inv.get("amountOriginal"))
            lotes = [(compra, original)] if compra and original else None
            if tipo == "fundo":
                taxa, lotes = CDI, lotes or _lotes_fundo(inv, inst, raw, fundos[inst] == 1)
            else:
                taxa, liquido = taxa_contratada(inv), num(inv.get("amountWithdrawal"))
        chave = "|".join([tk or nome, inst] + ([compra.isoformat()] if tipo == "titulo" and compra else []))
        linha = {"chave": chave, "nome": nome, "instituicao": inst, "tipo": tipo, "reserva": eh_reserva(inv, cfg),
                 "referencia": taxa["texto"] if taxa else "", "valor": valor, "liquido": liquido, "preco_em": quando,
                 "aplicado": None, "desde_aporte": None, "rendimento": None, "esperado": None, "valor_esperado": None,
                 "diferenca": None, "pct": None, "idade": None, "motivo": ""}
        cupom = (inv.get("couponPayment") or {}).get("hasCoupon") or "JUROS SEMESTRAIS" in nome.upper()
        falta = ("A Pluggy não informa a taxa contratada." if not taxa else
                 "Título com cupom: os juros já recebidos distorcem a conta." if cupom else
                 "Faltam a data ou o valor de algum aporte." if not lotes else
                 "Sem a data do preço." if not quando else
                 "Aguardando os índices do Banco Central." if not series or not all(series.get(k) for k in SERIES) else "")
        saida.append(dict(linha, situacao="sem_calculo", motivo=falta) if falta
                     else _avaliar(linha, lotes, taxa, series, regra, hoje))
    ordem = ("oportunidade", "pequeno", "cedo", "acima", "abaixo", "antigo", "sem_calculo")
    return sorted(saida, key=lambda x: (ordem.index(x["situacao"]), -x["valor"]))


def acompanhar(itens, abertas, limite, hoje):
    """Oportunidades em aberto, {chave: desde}. Cada uma vale um aviso; reabre só depois de cair e voltar."""
    novas = {}
    for x in itens:
        desde = abertas.get(x["chave"])
        if x["situacao"] == "oportunidade":
            novas[x["chave"]] = desde or hoje.isoformat()
        elif desde and (x["pct"] is None or x["situacao"] == "antigo" or x["pct"] >= limite - FOLGA):
            novas[x["chave"]] = desde
    return novas


def buscar_series(inicio, hoje, baixar=comparativo._json):
    inicio = max(inicio - timedelta(days=45), hoje - timedelta(days=3640))  # o SGS responde até 10 anos
    return {nome: {comparativo.br(x["data"]).isoformat(): float(x["valor"]) / 100
                   for x in comparativo.sgs(numero, inicio, hoje, baixar)} for nome, numero in SERIES.items()}


def _entradas(raw, cfg):
    livro = custos.carregar()
    cfg = custos.sem_pendentes_liquidadas(cfg, livro)
    return preparar(raw, cfg), cfg, livro


def atualizar(raw, cfg, cotacoes, hoje, baixar=comparativo._json):
    """Uma vez por atualização da Pluggy: renova os índices e decide as oportunidades do dia."""
    raw, cfg, livro = _entradas(raw, cfg)
    guardado = carregar()
    datas = [dia(inv.get("purchaseDate")) for _, inv, _ in _acompanhados(raw, cfg)]
    datas += [c["data"] for c in aportes._compras(raw, cfg, livro) if c["bolsa"]] + [hoje - timedelta(days=365)]
    series = guardado.get("series") or {}
    try:
        series = buscar_series(min(d for d in datas if d), hoje, baixar)
    except Exception as falha:  # sem o Banco Central valem os índices anteriores; velhos demais, não geram aviso
        log.warning("indices_falharam motivo=%s", type(falha).__name__)
    itens = calcular(raw, cfg, livro, cotacoes, series, hoje)
    abertas = acompanhar(itens, guardado.get("abertas") or {}, regras(cfg)["limite"], hoje)
    pluggy.gravar(arquivo(), {"em": datetime.now(pluggy.FUSO).isoformat(timespec="seconds"), "series": series, "abertas": abertas})
    return itens


def painel(raw, cfg, cotacoes, hoje):
    """Para a tela: valores com a cotação mais nova e os avisos decididos na atualização diária."""
    raw, cfg, livro = _entradas(raw, cfg)
    guardado = carregar()
    abertas, itens = guardado.get("abertas") or {}, calcular(raw, cfg, livro, cotacoes, guardado.get("series"), hoje)
    for x in itens:
        x["aviso_desde"] = dia(abertas.get(x["chave"])) if x["situacao"] == "oportunidade" else None
    return {"itens": itens, "regra": regras(cfg), "em": datetime.fromisoformat(guardado["em"]) if guardado.get("em") else None}
