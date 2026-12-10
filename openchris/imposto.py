"""Prejuízo a compensar no imposto de renda, por grupo da declaração.

As vendas vêm de vendas.json na pasta de estado (registradas pelo site) e de ir.vendas em
carteira.json. A Pluggy não traz o preço das vendas: o que ela marca como venda nos FIIs são os
rendimentos. O resultado de cada venda é (preço − preço médio) × quantidade − custos, e o preço
médio fica gravado na venda quando ela é registrada.

Regras usadas (Receita Federal, renda variável no mercado à vista):
- Ações, ETFs de ações e BDRs são "operações comuns" (15%); day trade (20%) e FIIs/Fiagros (20%)
  têm apuração e prejuízo próprios, sem compensação entre grupos.
- Vendas de ações até R$ 20 mil no mês têm o lucro isento; o lucro isento não consome prejuízo,
  mas o prejuízo desses meses continua compensável.
- ETFs de renda fixa e criptomoedas ficam fora: o IR do ETF de renda fixa é retido na fonte.
"""
import json
import re
import secrets
from collections import defaultdict
from datetime import date

from . import pluggy
from .carteira import classe_base, num, ticker

GRUPOS = {
    "acoes": {"nome": "Ações, ETFs e BDRs", "detalhe": "operações comuns", "aliquota": 0.15},
    "day_trade": {"nome": "Day trade", "detalhe": "ações, no mesmo dia", "aliquota": 0.20},
    "fii": {"nome": "FIIs e Fiagros", "detalhe": "fundos imobiliários", "aliquota": 0.20},
}
FORA = "fora"
ISENCAO_ACOES = 20_000


def arquivo():
    return pluggy.pasta() / "vendas.json"


def carregar():
    try:
        return json.loads(arquivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def registrar(venda):
    """Uma venda já detectada pela Pluggy (mesmo ticker e quantidade, até 10 dias) é confirmada, não duplicada."""
    vendas = carregar()
    for v in vendas:
        if (v.get("estimado") and v["ticker"] == venda["ticker"] and abs(float(v["quantidade"]) - venda["quantidade"]) < 1e-9
                and abs((date.fromisoformat(v["data"]) - date.fromisoformat(venda["data"])).days) <= 10):
            v.update(venda, estimado=False, obs="detectada na Pluggy e confirmada pela nota")
            pluggy.gravar(arquivo(), vendas)
            from . import custos  # o livro de preço médio acompanha o preço confirmado
            livro = custos.carregar()
            if livro and any(o["id"] == v["id"] for o in livro["operacoes"]):
                custos.corrigir(v["id"], venda["preco"], date.fromisoformat(venda["data"]))
            return v
    venda = dict(venda, id=secrets.token_hex(4))
    pluggy.gravar(arquivo(), vendas + [venda])
    return venda


def registrada(ticker, instituicao, quantidade, quando, ligadas=()):
    """A venda lançada pela nota (não estimada) que corresponde à detectada pela Pluggy: mesmo ticker,
    corretora e quantidade, até 10 dias de diferença, e ainda não ligada a uma operação do livro."""
    for v in carregar():
        if (not v.get("estimado") and v.get("id") and v["id"] not in ligadas and v["ticker"] == ticker
                and v.get("instituicao") in (None, "", instituicao) and abs(float(v["quantidade"]) - quantidade) < 1e-9
                and abs((date.fromisoformat(v["data"]) - quando).days) <= 10):
            return v
    return None


def registrar_com_id(ident, venda):
    """Venda detectada automaticamente (custos.py), com o mesmo id da operação no livro."""
    vendas = [v for v in carregar() if v.get("id") != ident]
    pluggy.gravar(arquivo(), vendas + [dict(venda, id=ident)])


def atualizar(ident, **campos):
    vendas = carregar()
    for v in vendas:
        if v.get("id") == ident:
            v.update(campos)
    pluggy.gravar(arquivo(), vendas)


def remover(ident):
    vendas = carregar()
    restantes = [v for v in vendas if v.get("id") != ident]
    if len(restantes) != len(vendas):
        pluggy.gravar(arquivo(), restantes)
    return len(restantes) != len(vendas)


def preco_medio(cfg, tk, inst):
    """Preço médio de carteira.json: o da instituição ou, sem ele, o único que houver para o ticker."""
    tk = tk.upper()
    precos = [p for p in cfg.get("precos_medios", []) if p["ticker"].upper() == tk]
    for p in precos:
        if (p.get("instituicao") or "") == (inst or ""):
            return float(p["preco"])
    return float(precos[0]["preco"]) if len(precos) == 1 else None


def investimento(raw, tk):
    """A posição do ticker na Pluggy, mesmo já vendida, para descobrir o tipo do ativo."""
    for item in (raw or {}).get("items", []):
        for inv in item.get("investments", []):
            if ticker(inv) == tk and inv.get("type") in ("EQUITY", "ETF"):
                return inv
    return None


def classificar(venda, raw, cfg):
    """(grupo, é ação à vista) da venda; grupo None quando não dá para saber."""
    tk = venda["ticker"].upper()
    inv = investimento(raw, tk)
    cls = classe_base(inv, cfg) if inv else cfg.get("classe_por_ticker", {}).get(tk)
    acao = bool(re.fullmatch(r"[A-Z]{4}\d", tk)) or bool(
        inv and inv.get("type") == "EQUITY" and inv.get("subtype") in (None, "STOCK")
        and (inv.get("isin") or "")[6:9] != "CTF" and tk not in cfg.get("classe_por_ticker", {}))
    if venda.get("day_trade"):
        return "day_trade", False
    if venda.get("grupo") in GRUPOS or venda.get("grupo") == FORA:
        grupo = venda["grupo"]
    elif cls == "Fundos Imobiliários":
        grupo = "fii"
    elif cls in ("Renda Fixa", "Renda Fixa Internacional", "Criptomoedas"):
        grupo = FORA
    elif cls or acao:
        grupo = "acoes"
    else:
        grupo = None
    return grupo, grupo == "acoes" and acao and cls in (None, "Ações Nacionais")


def calcular(vendas, cfg, raw=None, hoje=None):
    hoje = hoje or date.today()
    ir = cfg.get("ir", {})
    anterior = {g: float(ir.get("prejuizo_anterior", {}).get(g, 0) or 0) for g in GRUPOS}
    desde = ir.get("prejuizo_anterior_ate")
    linhas, avisos = [], []
    for v in list(ir.get("vendas", [])) + list(vendas):
        tk = (v.get("ticker") or "").upper()
        qtd, preco, custos = num(v.get("quantidade")), num(v.get("preco")), num(v.get("custos")) or 0
        quando = date.fromisoformat(v["data"]) if v.get("data") else None
        medio = num(v.get("preco_medio"))
        if medio is None:
            medio = preco_medio(cfg, tk, v.get("instituicao"))
        grupo, acao = classificar(v, raw, cfg)
        falta = [nome for nome, valor in (("data", quando), ("quantidade", qtd), ("preço de venda", preco),
                                          ("preço médio", medio), ("grupo", grupo)) if not valor]
        valor = qtd * preco if qtd and preco else None
        linha = {"id": v.get("id"), "data": quando, "ticker": tk, "instituicao": v.get("instituicao") or "",
                 "quantidade": qtd, "preco": preco, "preco_medio": medio, "custos": custos, "valor": valor,
                 "resultado": valor - qtd * medio - custos if valor and medio else None,
                 "grupo": grupo, "acao": acao, "day_trade": bool(v.get("day_trade")),
                 "origem": "site" if v.get("id") else "carteira.json", "obs": v.get("obs") or "", "estimado": bool(v.get("estimado")), "falta": falta}
        if desde and quando and quando.isoformat() <= desde:
            continue  # já está no prejuízo anterior informado
        linhas.append(linha)
        if v.get("estimado") and not falta:
            avisos.append(f"A venda de {qtd:g} {tk} em {quando:%d/%m} foi detectada pela Pluggy com o preço de fechamento: "
                          "confirme o preço pela nota de corretagem em Posições.")
        if falta:
            avisos.append(f"Venda de {tk or '?'} sem {', '.join(falta)}: ela fica fora do contador até ser completada.")

    # Vendas lançadas como pendentes em carteira.json que ainda não foram registradas
    registradas = defaultdict(float)
    for l in linhas:
        registradas[l["ticker"]] += l["quantidade"] or 0
    for c in cfg.get("compras_pendentes", []):
        tk, qtd = c["ticker"].upper(), -float(c["quantidade"])
        if qtd > 0 and registradas[tk] < qtd:
            avisos.append(f"A venda de {qtd:g} {tk} ainda não foi registrada aqui: informe o preço de venda.")

    validas = sorted((l for l in linhas if not l["falta"]), key=lambda l: l["data"])
    meses, grupos = [], []
    for chave, info in GRUPOS.items():
        saldo = anterior[chave]
        gerado = compensado_total = imposto_total = isento_total = 0.0
        por_mes = defaultdict(list)
        for l in validas:
            if l["grupo"] == chave:
                por_mes[l["data"].strftime("%Y-%m")].append(l)
        for mes in sorted(por_mes):
            vs = por_mes[mes]
            alienacao_acoes = sum(l["valor"] for l in vs if l["acao"])
            res_acoes = sum(l["resultado"] for l in vs if l["acao"])
            res_outros = sum(l["resultado"] for l in vs if not l["acao"])
            isento = res_acoes if chave == "acoes" and res_acoes > 0 and alienacao_acoes <= ISENCAO_ACOES else 0.0
            base = res_outros + res_acoes - isento
            compensado = imposto = 0.0
            if base < 0:
                saldo -= base
                gerado -= base
            else:
                compensado = min(saldo, base)
                saldo -= compensado
                imposto = (base - compensado) * info["aliquota"]
            compensado_total += compensado
            imposto_total += imposto
            isento_total += isento
            meses.append({"mes": mes, "grupo": chave, "vendas": sum(l["valor"] for l in vs),
                          "resultado": res_acoes + res_outros, "isento": isento, "base": base,
                          "compensado": compensado, "imposto": imposto, "saldo": saldo})
        grupos.append({"chave": chave, **info, "anterior": anterior[chave], "gerado": gerado,
                       "compensado": compensado_total, "imposto": imposto_total, "isento": isento_total,
                       "saldo": saldo, "vendas": sum(len(v) for v in por_mes.values())})

    linhas.sort(key=lambda l: (l["data"] or hoje, l["ticker"]), reverse=True)
    return {"grupos": grupos, "meses": sorted(meses, key=lambda m: m["mes"], reverse=True),
            "vendas": linhas, "avisos": avisos, "total": sum(g["saldo"] for g in grupos),
            "imposto": sum(g["imposto"] for g in grupos), "anterior_ate": desde,
            "nomes": {**{k: v["nome"] for k, v in GRUPOS.items()}, FORA: "Fora da compensação"}}


# --- Ano-calendário: o que vai para a declaração ------------------------------------------------
NOMES_MESES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro",
               "Outubro", "Novembro", "Dezembro"]
# Grupo e código da ficha Bens e Direitos (tabela em vigor desde a declaração de 2022)
BENS = {
    "acao": ("03", "01", "Ações"),
    "bdr": ("04", "04", "BDRs"),
    "fii": ("07", "03", "Fundos imobiliários"),
    "etf": ("07", "09", "ETFs de ações e demais"),
    "etf_rf": ("07", "08", "ETFs de renda fixa"),
}


def tipo_bem(tk, raw, cfg):
    inv = investimento(raw, tk)
    cls = classe_base(inv, cfg) if inv else cfg.get("classe_por_ticker", {}).get(tk)
    if cls == "Fundos Imobiliários":
        return "fii"
    if re.fullmatch(r"[A-Z]{4}(3[2-5]|39)", tk):
        return "bdr"
    if (inv and inv.get("type") == "ETF") or re.fullmatch(r"[A-Z0-9]{4}11", tk) and cfg.get("classe_por_ticker", {}).get(tk):
        return "etf_rf" if cls in ("Renda Fixa", "Renda Fixa Internacional") else "etf"
    return "acao"


def anos(ir, livro, hoje):
    """Anos com algo a declarar, do mais recente para o mais antigo."""
    vistos = {hoje.year} | {int(m["mes"][:4]) for m in ir["meses"]} | {v["data"].year for v in ir["vendas"] if v["data"]}
    if livro:
        vistos.add(int(livro["base_em"][:4]))
    return sorted(vistos, reverse=True)


def anual(ir, livro, raw, cfg, ano, hoje=None):
    """Relatório do ano-calendário: renda variável mês a mês e Bens e Direitos em 31/12."""
    from . import custos
    hoje = hoje or date.today()
    fechado = hoje > date(ano, 12, 31)
    fim = date(ano, 12, 31) if fechado else hoje
    ultimo_mes = 12 if fechado else hoje.month if hoje.year == ano else 0

    # Renda variável: os doze meses de cada grupo, com o saldo de prejuízo correndo
    quadros = []
    for g in ir["grupos"]:
        do_grupo = sorted((m for m in ir["meses"] if m["grupo"] == g["chave"]), key=lambda m: m["mes"])
        antes = [m for m in do_grupo if m["mes"] < f"{ano}-01"]
        saldo = inicial = antes[-1]["saldo"] if antes else g["anterior"]
        por_mes = {m["mes"]: m for m in do_grupo}
        linhas = []
        for n in range(1, 13):
            m = por_mes.get(f"{ano}-{n:02d}")
            if m:
                saldo = m["saldo"]
            linhas.append({"n": n, "nome": NOMES_MESES[n - 1], "futuro": n > ultimo_mes,
                           "vendas": m["vendas"] if m else 0.0, "resultado": m["resultado"] if m else 0.0,
                           "isento": m["isento"] if m else 0.0, "base": m["base"] if m else 0.0,
                           "compensado": m["compensado"] if m else 0.0, "imposto": m["imposto"] if m else 0.0,
                           "saldo": saldo})
        soma = lambda campo: sum(l[campo] for l in linhas)  # noqa: E731
        quadros.append({"chave": g["chave"], "nome": g["nome"], "detalhe": g["detalhe"], "aliquota": g["aliquota"],
                        "saldo_inicial": inicial, "saldo_final": saldo, "meses": linhas,
                        "vendas": soma("vendas"), "resultado": soma("resultado"), "isento": soma("isento"),
                        "compensado": soma("compensado"), "imposto": soma("imposto"),
                        "movimento": any(l["vendas"] for l in linhas)})

    # Bens e Direitos: custo de aquisição em 31/12 do ano e do ano anterior
    bens, base_em = [], None
    if livro:
        base_em = date.fromisoformat(livro["base_em"])
        virada = date(ano - 1, 12, 31)
        agora = custos.posicoes(livro, fim)
        antes = custos.posicoes(livro, virada) if base_em <= virada else None
        onde = defaultdict(set)
        for chave in list(livro.get("vista", {})) + [f"{o['ticker']}|{o['instituicao']}" for o in livro["operacoes"]]:
            tk, inst = chave.split("|", 1)
            onde[tk].add(inst)
        for tk in sorted(set(agora) | set(antes or {})):
            p, a = agora.get(tk, {}), (antes or {}).get(tk, {})
            if not p.get("qtd") and not a.get("qtd"):
                continue
            if fim < base_em:
                continue
            tipo = tipo_bem(tk, raw, cfg)
            grupo, codigo, rotulo = BENS[tipo]
            inv = investimento(raw, tk)
            nome = (inv or {}).get("name") or tk
            qtd, custo = p.get("qtd", 0.0), p.get("custo", 0.0)
            unidade = "ações" if tipo == "acao" else "BDRs" if tipo == "bdr" else "cotas"
            insts = sorted(i for i in onde[tk] if i)
            texto = f"{qtd:g} {unidade} de {tk}".replace(".", ",")
            if nome and nome.upper() != tk:
                texto += f" ({nome})"
            if insts:
                texto += f", custódia {' e '.join(insts)}"
            if p.get("pm"):
                texto += ", custo médio de R$ " + f"{p['pm']:.2f}".replace(".", ",")
            if not qtd:
                texto = f"{tk}" + (f" ({nome})" if nome and nome.upper() != tk else "") + f": posição vendida em {ano}"
            bens.append({"ticker": tk, "nome": nome, "tipo": tipo, "rotulo": rotulo, "grupo": grupo, "codigo": codigo,
                         "qtd": qtd, "pm": p.get("pm"), "custo": custo, "anterior": a.get("custo") if antes is not None else None,
                         "incompleto": bool(p.get("sem_custo")), "instituicoes": insts, "discriminacao": texto + "."})
        bens.sort(key=lambda b: (b["grupo"], b["codigo"], -b["custo"]))

    do_ano = [v for v in ir["vendas"] if v["data"] and v["data"].year == ano]
    avisos = []
    if not fechado:
        avisos.append(f"{ano} ainda não terminou: os valores vão até {fim:%d/%m/%Y} e mudam com novas operações.")
    estimadas = sum(1 for v in do_ano if v["estimado"])
    if estimadas:
        avisos.append(f"{estimadas} venda{'s' if estimadas > 1 else ''} de {ano} está com preço estimado: confirme pela nota de corretagem.")
    if any(v["falta"] for v in do_ano):
        avisos.append("Há vendas incompletas neste ano; elas não entram nos totais.")
    if base_em and base_em > date(ano - 1, 12, 31):
        avisos.append(f"O livro de preço médio começou em {base_em:%d/%m/%Y}: a situação em 31/12/{ano - 1} vem da sua declaração anterior.")
    if any(b["incompleto"] for b in bens):
        avisos.append("Alguns ativos estão sem preço médio de parte da posição: o custo deles está incompleto.")
    return {"ano": ano, "fechado": fechado, "ate": fim, "quadros": quadros, "bens": bens, "vendas": do_ano,
            "avisos": avisos, "base_em": base_em,
            "imposto": sum(q["imposto"] for q in quadros), "isento": sum(q["isento"] for q in quadros),
            "resultado": sum(q["resultado"] for q in quadros), "vendido": sum(q["vendas"] for q in quadros),
            "prejuizo_final": sum(q["saldo_final"] for q in quadros),
            "custo_total": sum(b["custo"] for b in bens),
            "custo_anterior": sum(b["anterior"] for b in bens) if bens and all(b["anterior"] is not None for b in bens) else None,
            "por_tipo": [{"rotulo": BENS[t][2], "grupo": BENS[t][0], "codigo": BENS[t][1],
                          "custo": sum(b["custo"] for b in bens if b["tipo"] == t)}
                         for t in BENS if any(b["tipo"] == t for b in bens)],
            "darfs": [{"mes": l["nome"], "grupo": q["nome"], "imposto": l["imposto"]}
                      for q in quadros for l in q["meses"] if l["imposto"] > 0.005]}
