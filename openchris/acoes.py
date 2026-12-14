"""Aba Ações: a carteira-alvo de ações e o plano do mês para chegar nela.

A carteira-alvo é a lista `acoes.ativos` de carteira.json. O peso de cada ação é proporcional à
nota dela no Diagrama do Cerrado (`notas_auvp`); nota zero ou negativa dá peso zero, e ação sem nota
fica com a média das notas conhecidas até a nota ser preenchida. Com `acoes.pesos` ({ticker: %}),
valem esses pesos fixos, e a nota fica só para consulta. O que está na classe
"Ações Nacionais" e não está na lista fica para vender: a venda é liberada quando a cotação chega
ao preço médio ou, se não chegar, quando vence o prazo (`acoes.prazo_venda_meses`, contado de
`acoes.ativado_em`), e então a venda com prejuízo abate o IR. Os tickers em `acoes.vender` são
vendas já decididas, que não esperam preço médio nem prazo. Vendas de ações com lucro respeitam o
teto de R$ 20 mil vendidos no mês, para continuarem isentas.

O dinheiro das vendas, mais o aporte informado, compra uma ação por vez na que está mais abaixo
do peso. O sistema não envia ordens: ele monta a lista, o usuário executa na corretora e a Pluggy
traz as operações para o livro de preço médio (custos.py). O índice a bater (`acoes.referencia`,
o AUVP11) aparece só no gráfico comparativo (comparativo.py).
"""
import re
from datetime import date, timedelta

CLASSE = "Ações Nacionais"
TETO_ISENCAO = 20_000
NOMES = {"ITUB": "Itaú Unibanco", "PETR": "Petrobras", "BBDC": "Bradesco", "B3SA": "B3", "ITSA": "Itaúsa", "WEGE": "WEG",
         "BPAC": "BTG Pactual", "SBSP": "Sabesp", "ABEV": "Ambev", "RDOR": "Rede D'Or", "CMIG": "Cemig",
         "BBSE": "BB Seguridade", "TIMS": "TIM", "TOTS": "Totvs", "SAPR": "Sanepar", "CPFE": "CPFL Energia",
         "PSSA": "Porto Seguro", "CMIN": "CSN Mineração", "CYRE": "Cyrela", "CURY": "Cury", "POMO": "Marcopolo",
         "DIRR": "Direcional", "ODPV": "Odontoprev", "JHSF": "JHSF", "ABCB": "Banco ABC", "LEVE": "Mahle Metal Leve",
         "EZTC": "EZTec", "INTB": "Intelbras", "BBAS": "Banco do Brasil", "BRAP": "Bradespar", "VALE": "Vale",
         "EGIE": "Engie", "TAEE": "Taesa", "VIVT": "Vivo", "KLBN": "Klabin", "SUZB": "Suzano"}


def nome_curto(tk):
    return NOMES.get(tk[:4], tk)


def conf(cfg):
    return (cfg or {}).get("acoes") or {}


def lista(cfg):
    """Tickers da carteira-alvo."""
    return [t.strip().upper() for t in conf(cfg).get("ativos", []) if t.strip()]


def referencia(cfg):
    return (conf(cfg).get("referencia") or "AUVP11").strip().upper()


def pesos_fixos(cfg):
    """{ticker: %} definido à mão em `acoes.pesos`; vazio quando o peso vem da nota."""
    return {t.strip().upper(): float(v) for t, v in (conf(cfg).get("pesos") or {}).items()}


def pesos_de(cfg):
    """{ticker: peso} da carteira-alvo, somando 1, e os tickers sem nota (que ficaram com a média)."""
    alvo, fixos = lista(cfg), pesos_fixos(cfg)
    if fixos:
        total = sum(fixos[t] for t in alvo)
        return {t: fixos[t] / total for t in alvo}, []
    notas = cfg.get("notas_auvp") or {}
    conhecidas = [max(float(notas[t]), 0) for t in alvo if notas.get(t) is not None]
    media = sum(conhecidas) / len(conhecidas) if conhecidas else 1.0
    sem_nota = [t for t in alvo if notas.get(t) is None]
    base = {t: media if t in sem_nota else max(float(notas[t]), 0) for t in alvo}
    total = sum(base.values())
    if not total:  # nenhuma nota positiva: pesos iguais
        return {t: 1 / len(alvo) for t in alvo}, sem_nota
    return {t: v / total for t, v in base.items()}, sem_nota


def mais_meses(dia, meses):
    ano, mes = divmod(dia.month - 1 + meses, 12)
    ano, mes = dia.year + ano, mes + 1
    ultimo = (date(ano + (mes == 12), mes % 12 + 1, 1) - timedelta(days=1)).day
    return date(ano, mes, min(dia.day, ultimo))


def eh_acao(tk, cfg):
    """Ação ou unit (conta para a isenção de R$ 20 mil); ETFs e fundos ficam em classe_por_ticker."""
    return bool(re.fullmatch(r"[A-Z]{4}\d{1,2}", tk)) and tk not in cfg.get("classe_por_ticker", {})


def vendido_no_mes(vendas, cfg, hoje):
    """Valor de ações vendidas no mês (conta para o teto de R$ 20 mil da isenção)."""
    mes = hoje.strftime("%Y-%m")
    total = 0.0
    for v in vendas:
        if str(v.get("data", ""))[:7] == mes and eh_acao((v.get("ticker") or "").upper(), cfg):
            total += float(v.get("quantidade") or 0) * float(v.get("preco") or 0)
    return total


def posicoes(painel):
    """Posições da classe somadas por ticker entre corretoras."""
    pos = {}
    for a in painel["rv"]:
        if a["classe"] != CLASSE:
            continue
        p = pos.setdefault(a["ticker"], {"ticker": a["ticker"], "qtd": 0.0, "valor": 0.0, "custo": 0.0,
                                         "sem_custo": False, "preco": a["preco"], "instituicoes": []})
        p["qtd"] += a["quantidade"] or 0
        p["valor"] += a["valor"] or 0
        if a["custo"]:
            p["custo"] += a["custo"]
        else:
            p["sem_custo"] = True
        if a["instituicao"] not in p["instituicoes"]:
            p["instituicoes"].append(a["instituicao"])
    for p in pos.values():
        p["preco_medio"] = p["custo"] / p["qtd"] if p["qtd"] and not p["sem_custo"] else None
    return pos


def calcular(painel, cfg, hoje=None, aporte=0.0, cotacoes=None, vendas=()):
    """Plano do mês: posições contra o alvo, vendas liberadas e compras para o aporte."""
    hoje = hoje or date.today()
    alvo = lista(cfg)
    if not alvo or painel is None:
        return None
    c, cotacoes, avisos = conf(cfg), cotacoes or {}, []
    pesos, sem_nota = pesos_de(cfg)
    notas = cfg.get("notas_auvp") or {}
    prazo_meses = c.get("prazo_venda_meses", 12)
    pos = posicoes(painel)
    desde = date.fromisoformat(c.get("ativado_em") or hoje.isoformat())
    limite = mais_meses(desde, prazo_meses)
    decididas = {t.strip().upper() for t in c.get("vender", [])}

    # Saindo: tudo da classe que não está na carteira-alvo
    saindo, vendas_mes = [], vendido_no_mes(vendas, cfg, hoje)
    for tk, p in sorted(pos.items(), key=lambda kv: -kv[1]["valor"]):
        if tk in pesos or p["qtd"] <= 0:
            continue
        medio, preco = p["preco_medio"], p["preco"]
        resultado = (preco - medio) * p["qtd"] if medio and preco else None
        if medio and preco and preco >= medio:
            situacao = "liberada"
        elif tk in decididas:
            situacao = "decidida"
        elif hoje >= limite:
            situacao = "prazo"
        else:
            situacao = "aguardando"
        prazo_total = (limite - desde).days or 1
        saindo.append({"ticker": tk, "nome": nome_curto(tk), "qtd": p["qtd"], "preco": preco, "preco_medio": medio,
                       "valor": p["valor"], "progresso_preco": min(preco / medio, 1) if medio and preco else None,
                       "progresso_prazo": min(max((hoje - desde).days / prazo_total, 0), 1),
                       "resultado": resultado, "falta": medio / preco - 1 if medio and preco and preco < medio else None,
                       "desde": desde, "limite": limite, "situacao": situacao, "acao": eh_acao(tk, cfg),
                       "instituicoes": p["instituicoes"]})

    # Teto da isenção: vendas com prejuízo primeiro; as com lucro só cabem até R$ 20 mil no mês
    acumulado = vendas_mes
    for s in sorted((s for s in saindo if s["situacao"] != "aguardando"), key=lambda s: s["resultado"] or 0):
        if s["acao"]:
            if (s["resultado"] or 0) > 0 and acumulado + s["valor"] > TETO_ISENCAO:
                s["situacao"] = "adiada"
                continue
            acumulado += s["valor"]
    vender = [s for s in saindo if s["situacao"] in ("liberada", "prazo", "decidida")]
    recursos = sum(s["valor"] for s in vender)
    dinheiro = max(aporte, 0) + recursos

    # Alvo sobre o que já está na carteira-alvo mais o dinheiro novo
    base = sum(pos[tk]["valor"] for tk in pesos if tk in pos) + dinheiro
    classe = sum(p["valor"] for p in pos.values())  # o peso de hoje conta também o que está saindo
    linhas = []
    for tk, peso in pesos.items():
        p = pos.get(tk, {})
        preco = p.get("preco") or (cotacoes.get(tk) or {}).get("preco")
        atual = p.get("valor", 0.0)
        linhas.append({"ticker": tk, "emissor": nome_curto(tk), "peso": peso, "nota": notas.get(tk), "sem_nota": tk in sem_nota,
                       "alvo": peso * base, "atual": atual,
                       "peso_atual": atual / classe if classe else 0.0,
                       "diferenca": peso * base - atual, "preco": preco, "comprar": 0, "valor_compra": 0.0})

    # Compra uma ação por vez na que está mais longe do alvo, enquanto o dinheiro der
    sobra = dinheiro
    while True:
        candidatos = [l for l in linhas if l["preco"] and l["preco"] <= sobra and l["diferenca"] - l["valor_compra"] > 0]
        if not candidatos:
            break
        l = max(candidatos, key=lambda l: l["diferenca"] - l["valor_compra"])
        l["comprar"] += 1
        l["valor_compra"] = round(l["valor_compra"] + l["preco"], 2)
        sobra = round(sobra - l["preco"], 2)
    compras = [{"ticker": l["ticker"], "qtd": l["comprar"], "preco": l["preco"], "valor": l["valor_compra"],
                "codigo": l["ticker"] + ("F" if l["comprar"] % 100 else "")}
               for l in sorted(linhas, key=lambda l: -l["valor_compra"]) if l["comprar"]]
    sem_cotacao = sorted(l["ticker"] for l in linhas if not l["preco"])

    # Aderência: 1 − metade da soma das diferenças de peso, contando o que está saindo; hoje e depois das ordens
    def aderencia_de(valores, fora):
        total = sum(valores.values()) + fora
        if not total:
            return 0.0
        return 1 - (sum(abs(valores.get(tk, 0) / total - peso) for tk, peso in pesos.items()) + fora / total) / 2

    fora = sum(s["valor"] for s in saindo)
    depois = {l["ticker"]: l["atual"] + l["valor_compra"] for l in linhas}
    fora_depois = fora - recursos
    total_depois = sum(depois.values()) + fora_depois
    for l in linhas:
        l["peso_depois"] = depois[l["ticker"]] / total_depois if total_depois else 0.0
    aderencia = aderencia_de({l["ticker"]: l["atual"] for l in linhas}, fora)
    aderencia_depois = aderencia_de(depois, fora_depois)

    # O que fazer neste mês, numa frase
    adiadas = [s for s in saindo if s["situacao"] == "adiada"]
    partes = []
    if vender:
        partes.append(f"vender {', '.join(s['ticker'] for s in vender)}")
    if compras:
        partes.append(f"comprar {len(compras)} {'ativo' if len(compras) == 1 else 'ativos'}")
    if not partes:
        resumo = ("Nada a vender este mês. Informe o aporte para ver as compras." if not dinheiro
                  else "Nada a vender este mês, e o valor não compra nenhuma ação abaixo do peso.")
    else:
        resumo = f"Este mês: {' e '.join(partes)}."
    if adiadas:
        resumo += f" {', '.join(s['ticker'] for s in adiadas)} fica para o mês que vem (teto de R$ 20 mil)."

    for s in saindo:
        if s["situacao"] == "liberada":
            avisos.append(f"{s['ticker']} chegou ao preço médio: a venda está liberada na aba Ações.")
        elif s["situacao"] == "prazo":
            avisos.append(f"O prazo de {s['ticker']} venceu em {s['limite']:%d/%m/%Y}: a aba Ações sugere vender "
                          "mesmo com prejuízo, que abate o IR.")
        elif s["situacao"] == "adiada":
            avisos.append(f"A venda de {s['ticker']} fica para o mês que vem, para as vendas de ações do mês "
                          "não passarem de R$ 20 mil e o lucro continuar isento.")

    return {"definida_em": desde,
            # data_indice, pendente, verificado_em, top e cobertura: campos antigos, para o app já instalado
            "data_indice": desde, "pendente": False, "verificado_em": None, "top": len(alvo), "cobertura": 1.0,
            "descricao": f"{len(alvo)} ações escolhidas, uma por setor, com peso "
                         f"{'definido à mão' if pesos_fixos(cfg) else 'pela nota AUVP'}", "referencia": referencia(cfg),
            "pesos_fixos": bool(pesos_fixos(cfg)), "sem_nota": sem_nota,
            "linhas": sorted(linhas, key=lambda l: -l["peso"]),
            "saindo": saindo, "vender": vender, "compras": compras, "sem_cotacao": sem_cotacao,
            "aporte": aporte, "recursos_vendas": recursos, "dinheiro": dinheiro, "sobra": sobra,
            "vendas_mes": vendas_mes, "teto": TETO_ISENCAO, "aderencia": aderencia,
            "aderencia_depois": aderencia_depois, "resumo": resumo, "valor_classe": classe,
            "corretora": c.get("corretora", "Nubank"), "prazo_meses": prazo_meses, "avisos": avisos}
