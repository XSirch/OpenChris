"""Monta o painel da carteira a partir dos dados brutos da Pluggy e de carteira.json.

As regras são as mesmas da planilha (C:\\Fin\\pluggy_sync.py): classes do Diagrama do
Cerrado (AUVP), reserva de emergência fora do diagrama e renda fixa dividida por indexador.
"""
import base64
import copy
import gzip
import json
import os
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

CONFIG = Path(__file__).with_name("carteira.json")
CONFIG_LOCAL = Path(__file__).with_name("carteira.local.json")
RESERVA = "Reserva de emergência"
CONTAS = "Saldo em contas"
CLASSE_POR_TIPO = {"FIXED_INCOME": "Renda Fixa", "COE": "Renda Fixa", "SECURITY": "Renda Fixa",
                   "ETF": "ETF (classificar)", "MUTUAL_FUND": "Fundos (classificar)", "OTHER": "Outros"}
SUBTIPO_ACAO = {"REAL_ESTATE_FUND": "Fundos Imobiliários", "BDR": "Ações Internacionais",
                "DERIVATIVES": "Derivativos", "OPTION": "Derivativos"}
COBERTOS_FGC = {"CDB", "LCI", "LCA", "LC", "RDB"}
LIMITE_FGC = 250_000
PROVENTOS = "Proceeds interests and dividends"
APLICACAO = {"Investments", "Fixed income", "Variable income", "Mutual funds"}
TIPO_CONTA = {"CHECKING_ACCOUNT": "Conta corrente", "SAVINGS_ACCOUNT": "Poupança", "CREDIT_CARD": "Cartão"}


OBRIGATORIAS = ("metas", "rf_indexadores", "rf_indexador_por_ticker", "classe_por_ticker", "categorias_internas",
                "reserva", "precos_medios")
GUARDAR = 30  # versões anteriores mantidas em carteira-versoes/


def arquivo_config():
    return Path(os.getenv("OPENCHRIS_STATE", "instance")) / "carteira.json"


def origem_config():
    """De onde vem a carteira em uso: servidor (arquivo salvo), ambiente, local ou exemplo."""
    f = arquivo_config()
    if f.exists():
        return {"fonte": "servidor", "salva_em": datetime.fromtimestamp(f.stat().st_mtime, ZoneInfo("America/Sao_Paulo"))}
    if os.getenv("OPENCHRIS_CARTEIRA", "").strip():
        return {"fonte": "ambiente", "salva_em": None}
    return {"fonte": "local" if CONFIG_LOCAL.exists() else "exemplo", "salva_em": None}


def validar_pesos(acoes_cfg):
    """Pesos fixos (`acoes.pesos`, em %): um por ação da lista, sem sobras, somando 100."""
    pesos = acoes_cfg.get("pesos")
    if not pesos:
        return None
    if not isinstance(pesos, dict):
        return "acoes.pesos precisa ser um objeto com ticker e peso."
    for t, v in pesos.items():
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not 0 <= v <= 100:
            return f"O peso de {t} precisa ser um número de 0 a 100."
    ativos, com_peso = {t.strip().upper() for t in acoes_cfg.get("ativos", [])}, {t.strip().upper() for t in pesos}
    if ativos - com_peso:
        return f"Falta o peso de {', '.join(sorted(ativos - com_peso))}. Dê um peso a todas as ações ou a nenhuma."
    if com_peso - ativos:
        return f"Há peso para {', '.join(sorted(com_peso - ativos))}, fora da carteira-alvo."
    soma = sum(pesos.values())
    if abs(soma - 100) > 0.1:
        return "Os pesos somam " + f"{soma:g}".replace(".", ",") + "%; precisam somar 100%."
    return None


def validar_config(cfg):
    """Erro em texto, ou None se a carteira pode ser usada."""
    if not isinstance(cfg, dict):
        return "A carteira precisa ser um objeto JSON."
    faltam = [k for k in OBRIGATORIAS if k not in cfg]
    if faltam:
        return f"Faltam campos: {', '.join(faltam)}."
    if not isinstance(cfg["reserva"], dict) or "regras" not in cfg["reserva"]:
        return "reserva precisa ter regras."
    acoes_cfg = cfg.get("acoes")
    if acoes_cfg is not None:
        if not isinstance(acoes_cfg, dict) or not isinstance(acoes_cfg.get("ativos", []), list):
            return "acoes.ativos precisa ser uma lista de tickers."
        erro = validar_pesos(acoes_cfg)
        if erro:
            return erro
    marcacao = cfg.get("marcacao")
    if marcacao is not None:
        if not isinstance(marcacao, dict) or set(marcacao) - {"limite", "dias_minimos", "ganho_minimo"}:
            return "marcacao aceita só limite, dias_minimos e ganho_minimo."
        for k, v in marcacao.items():
            if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0 or (k == "limite" and v == 0):
                return f"marcacao.{k} precisa ser um número positivo."
    for t, n in (cfg.get("notas_auvp") or {}).items():
        if not isinstance(n, (int, float)) or isinstance(n, bool):
            return f"A nota de {t} não é um número."
    return None


def salvar_config(cfg):
    """Grava a carteira na pasta de estado, guardando a versão anterior. Devolve o erro ou None."""
    erro = validar_config(cfg)
    if erro:
        return erro
    f = arquivo_config()
    f.parent.mkdir(parents=True, exist_ok=True)
    if f.exists():
        pasta = f.parent / "carteira-versoes"
        pasta.mkdir(exist_ok=True)
        (pasta / f"carteira-{datetime.now():%Y%m%dT%H%M%S%f}.json").write_bytes(f.read_bytes())
        for velho in sorted(pasta.glob("carteira-*.json"))[:-GUARDAR]:
            velho.unlink()
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(f)
    return None


def versoes_config():
    pasta = arquivo_config().parent / "carteira-versoes"
    return sorted(pasta.glob("carteira-*.json")) if pasta.exists() else []


def desfazer_config():
    """Volta para a versão salva antes da atual. Devolve o erro ou None."""
    versoes = versoes_config()
    if not versoes:
        return "Não há versão anterior para voltar."
    ultima = versoes[-1]
    tmp = arquivo_config().with_suffix(".tmp")
    tmp.write_bytes(ultima.read_bytes())
    tmp.replace(arquivo_config())
    ultima.unlink()
    return None


def carregar_config():
    """Os dados da carteira, do mais específico para o exemplo do pacote.

    1. carteira.json na pasta de estado (salvo pelo site ou por tools/enviar_carteira.py, sem novo deploy);
    2. a variável OPENCHRIS_CARTEIRA, com o JSON ou o JSON comprimido em gzip e base64 (EasyPanel);
    3. openchris/carteira.local.json, fora do Git (uso local e o compose gerado por tools/export_compose.py);
    4. openchris/carteira.json, o exemplo público, sem dados pessoais.
    """
    local = Path(os.getenv("OPENCHRIS_STATE", "instance")) / "carteira.json"
    if local.exists():
        return json.loads(local.read_text(encoding="utf-8"))
    ambiente = os.getenv("OPENCHRIS_CARTEIRA", "").strip()
    if ambiente:
        if not ambiente.startswith("{"):
            ambiente = gzip.decompress(base64.b64decode(ambiente)).decode("utf-8")
        return json.loads(ambiente)
    return json.loads((CONFIG_LOCAL if CONFIG_LOCAL.exists() else CONFIG).read_text(encoding="utf-8"))


def num(valor):
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def dia(valor):
    try:
        return datetime.fromisoformat(valor.replace("Z", "+00:00")).date() if valor else None
    except ValueError:
        return None


def ticker(inv):
    codigo = (inv.get("code") or "").strip().upper()
    if len(codigo) >= 6 and codigo.endswith("F") and codigo[-2].isdigit():
        codigo = codigo[:-1]  # mercado fracionário
    return codigo


def ativo(inv):
    return inv.get("status") in (None, "ACTIVE")


def classe_base(inv, cfg):
    if inv.get("_classe"):
        return inv["_classe"]
    tipo, sub = inv.get("type"), inv.get("subtype")
    if ticker(inv) in cfg["classe_por_ticker"]:  # ticker de ETF ou CNPJ de fundo
        return cfg["classe_por_ticker"][ticker(inv)]
    if tipo == "EQUITY":
        if sub in SUBTIPO_ACAO:
            return SUBTIPO_ACAO[sub]
        # ISIN BRxxxxCTFnnn é cota de fundo listado (ETF)
        return "ETF (classificar)" if (inv.get("isin") or "")[6:9] == "CTF" else "Ações Nacionais"
    if tipo == "MUTUAL_FUND" and sub == "FIXED_INCOME_FUND":
        return "Renda Fixa"
    return CLASSE_POR_TIPO.get(tipo, "Outros")


def eh_reserva(inv, cfg):
    if inv.get("_classe"):
        return False
    texto = f"{ticker(inv)} {inv.get('name') or ''} {inv.get('issuer') or ''}".upper()
    return any(regra in texto for regra in cfg["reserva"]["regras"])


def classe(inv, cfg):
    return RESERVA if eh_reserva(inv, cfg) else classe_base(inv, cfg)


def indexador(inv, cfg):
    """Pós (Selic/CDI), IPCA+ ou Prefixado; vazio fora da renda fixa do diagrama."""
    if classe(inv, cfg) != "Renda Fixa":
        return ""
    if ticker(inv) in cfg["rf_indexador_por_ticker"]:
        return cfg["rf_indexador_por_ticker"][ticker(inv)]
    tipo = (inv.get("rateType") or "").upper()
    if "IPCA" in tipo:
        return "IPCA+"
    if tipo in ("CDI", "SELIC") or inv.get("_classe"):
        return "Pós (Selic/CDI)"
    if tipo in ("PRE", "PREFIXADO") or num(inv.get("fixedAnnualRate")):
        return "Prefixado"
    return "Pós (Selic/CDI)"


def precos_medios(cfg):
    return {(p["ticker"].upper(), p.get("instituicao") or ""): float(p["preco"]) for p in cfg["precos_medios"]}


def negociacoes(inv):
    """Compras e vendas da Pluggy, em ordem de data. Rendimentos, que ela marca como venda sem preço, ficam fora."""
    saida = []
    for n in inv.get("negociacoes") or []:
        qtd, preco, quando = num(n.get("quantidade")), num(n.get("preco")), dia(n.get("data"))
        if n.get("tipo") in ("BUY", "SELL") and quando and (qtd or 0) > 0 and (preco or 0) > 0:
            saida.append({"id": n.get("id"), "tipo": n["tipo"], "data": quando, "quantidade": qtd, "preco": preco,
                          "valor": num(n.get("valor"))})
    return sorted(saida, key=lambda n: n["data"])


def com_sinal(n):
    return n["quantidade"] if n["tipo"] == "BUY" else -n["quantidade"]


def refletida_ate(inv, antes):
    """Data do último pregão que a quantidade da Pluggy já inclui.

    A data da posição não basta: a corretora pode levar dias para refletir uma negociação. Enquanto a
    quantidade não muda, vale a data anterior; quando muda, procura quais negociações explicam a mudança.
    """
    posicao = (inv.get("date") or "")[:10]
    base = antes.get("_refletida") or (antes.get("date") or "")[:10]
    if not base or not posicao:
        return posicao
    delta = (num(inv.get("quantity")) or 0) - (num(antes.get("quantity")) or 0)
    if abs(delta) < 1e-9:
        return base
    soma, achada, novas = 0.0, None, [n for n in negociacoes(inv) if n["data"].isoformat() > base]
    for k, n in enumerate(novas):
        soma += com_sinal(n)
        ultima_do_dia = k + 1 == len(novas) or novas[k + 1]["data"] != n["data"]
        if ultima_do_dia and abs(soma - delta) < 1e-9:
            achada = n["data"].isoformat()
    return achada or posicao


def aplicar_negociacoes(raw):
    """Soma à posição as negociações que a Pluggy já lista, mas ainda não refletiu na quantidade."""
    for item in raw["items"]:
        for inv in item["investments"]:
            if inv.get("type") not in ("EQUITY", "ETF") or not ativo(inv):
                continue
            posicao = dia(inv.get("date"))
            refletida = dia(inv.get("_refletida")) or posicao
            if not posicao:
                continue
            # Dez dias depois do pregão, a posição da corretora já é a verdade
            novas = [n for n in negociacoes(inv) if n["data"] > refletida and n["data"] > posicao - timedelta(days=10)]
            atual = num(inv.get("quantity")) or 0
            # Venda de todas as cotas no próprio dia de uma posição que não mudou desde então: já não há cotas
            do_dia = [n for n in negociacoes(inv) if n["data"] == refletida and n["data"] > posicao - timedelta(days=10)]
            if atual and inv.get("_mudou") is False and abs(sum(com_sinal(n) for n in do_dia) + atual) < 1e-9:
                novas = do_dia + novas
            delta = sum(com_sinal(n) for n in novas)
            if abs(delta) < 1e-9:
                continue
            unitario = num(inv.get("value")) or ((num(inv.get("balance")) or 0) / atual if atual else novas[-1]["preco"])
            resta = max(atual + delta, 0)
            inv["quantity"], inv["balance"] = resta, round(resta * unitario, 2)
            inv["_obs"] = f"{delta:+g} pela negociação de {novas[-1]['data']:%d/%m}"
            if resta < 1e-9:
                inv["status"] = "SOLD"


def aplicar_pendentes(raw, cfg, pm, avisos):
    """Aplica compras (e vendas, com quantidade negativa) até a Pluggy mostrar a quantidade nova."""
    for compra in cfg.get("compras_pendentes", []):
        tk, inst = compra["ticker"].upper(), compra["instituicao"]
        qtd, preco, antes = float(compra["quantidade"]), float(compra["preco"]), float(compra["qtd_antes"])
        item = next((i for i in raw["items"] if i["institution"] == inst), None)
        if item is None:
            avisos.append(f"Compra pendente de {tk}: instituição {inst} não encontrada.")
            continue
        inv = next((i for i in item["investments"] if ativo(i) and ticker(i) == tk), None)
        atual = (num(inv.get("quantity")) or 0) if inv else 0
        if qtd < 0:  # venda que a Pluggy ainda não mostra
            if atual <= antes + qtd:
                avisos.append(f"{tk} ({inst}): a venda de {-qtd:g} cotas já aparece na Pluggy. "
                              "Remova-a das compras pendentes.")
            elif inv is not None:
                resta = max(atual + qtd, 0)
                if resta == 0:
                    inv["status"] = "SOLD"
                else:
                    unitario = num(inv.get("value")) or (num(inv.get("balance")) or 0) / atual
                    inv["quantity"], inv["balance"] = resta, round(resta * unitario, 2)
                    inv["_obs"] = f"{-qtd:g} vendidas"
            continue
        if atual >= antes + qtd:
            avisos.append(f"{tk} ({inst}): a compra de {qtd:g} cotas já liquidou. "
                          "Remova-a das compras pendentes; o preço médio já foi atualizado.")
            continue
        pm_antigo = pm.get((tk, inst)) or pm.get((tk, ""))
        if inv is None:
            inv = {"type": "EQUITY", "subtype": "STOCK", "code": tk, "name": tk, "status": "ACTIVE",
                   "quantity": 0, "value": preco, "balance": 0}
            item["investments"].append(inv)
        unitario = num(inv.get("value")) or preco
        inv["quantity"] = atual + qtd
        inv["balance"] = round((num(inv.get("balance")) or 0) + qtd * unitario, 2)
        inv["_obs"] = f"+{qtd:g} em liquidação"
        pm[(tk, inst)] = (pm_antigo * atual + preco * qtd) / (atual + qtd) if pm_antigo and atual else preco


def aplicar_manuais(raw, cfg):
    """Posições que a Pluggy não traz, como a previdência."""
    for pos in cfg.get("posicoes_manuais", []):
        item = next((i for i in raw["items"] if i["institution"] == pos["instituicao"]), None)
        if item is None:
            item = {"item": {}, "institution": pos["instituicao"], "accounts": [], "investments": []}
            raw["items"].append(item)
        item["investments"].append({
            "type": "MANUAL", "subtype": "Manual", "name": pos["nome"], "status": "ACTIVE",
            "balance": float(pos["saldo"]), "amountOriginal": num(pos.get("aplicado")) or None,
            "_classe": pos["classe"], "_obs": f"saldo informado em {dia(pos.get('data')):%d/%m/%Y}"
            if dia(pos.get("data")) else "saldo informado manualmente"})


def aplicar_teto_reserva(raw, cfg):
    """Com reserva.excedente_ordem, a reserva conta só até a meta e o resto vira Renda Fixa pós.

    O excedente sai primeiro dos tickers listados (cotas inteiras), depois dos outros itens da
    reserva, do menor para o maior saldo. A posição é dividida em duas linhas.
    """
    ordem = cfg["reserva"].get("excedente_ordem")
    if ordem is None:
        return
    itens = [(item, inv) for item in raw["items"] for inv in item["investments"]
             if ativo(inv) and eh_reserva(inv, cfg)]
    excesso = sum(num(inv.get("balance")) or 0 for _, inv in itens) - cfg["reserva"]["meta"]
    prioridade = {t: n for n, t in enumerate(ordem)}
    itens.sort(key=lambda par: (prioridade.get(ticker(par[1]), len(prioridade)), num(par[1].get("balance")) or 0))
    for item, inv in itens:
        if excesso <= 0.01:
            break
        saldo, qtd = num(inv.get("balance")) or 0, num(inv.get("quantity"))
        if saldo <= 0:
            continue
        fracao = min(excesso / saldo, 1)
        if qtd and ticker(inv):
            cotas = min(round(qtd * fracao), qtd)
            if not cotas:
                continue
            fracao = cotas / qtd
        if fracao >= 1:
            inv["_classe"], inv["_obs"] = "Renda Fixa", "excedente da reserva"
            excesso -= saldo
            continue
        parte = dict(inv, _classe="Renda Fixa", _obs="excedente da reserva")
        parte["balance"] = round(saldo * fracao, 2)
        inv["balance"] = round(saldo - parte["balance"], 2)
        for chave in ("quantity", "amountOriginal"):
            valor = num(inv.get(chave))
            if valor:
                parte[chave] = round(valor * fracao, 6)
                inv[chave] = round(valor - parte[chave], 6)
        item["investments"].append(parte)
        excesso -= parte["balance"]


def taxa(inv):
    indice, tipo, fixa = num(inv.get("rate")), inv.get("rateType"), num(inv.get("fixedAnnualRate"))
    if indice is not None and tipo:
        return f"{indice:g}% {tipo}" + (f" + {fixa:g}%" if fixa else "")
    return f"{fixa:g}% a.a." if fixa else ""


def metas(valores, alvos, total):
    linhas = []
    for nome in list(alvos) + sorted(set(valores) - set(alvos)):
        valor, meta = valores.get(nome, 0), alvos.get(nome, 0)
        pct = valor / total if total else 0
        linhas.append({"nome": nome, "valor": valor, "pct": pct, "meta": meta,
                       "desvio": (pct - meta) * 100, "para_atingir": meta * total - valor})
    return linhas


def onde_reserva(rv, rf, meta):
    """Onde a reserva está, do maior para o menor: papéis do mesmo emissor na mesma instituição viram uma linha.
    `pct` é a parte da meta (ou do total, se a reserva passar dela), para o anel mostrar também o que falta."""
    grupos = {}
    for p in rv + rf:
        if p["classe"] != RESERVA:
            continue
        nome = p.get("ticker")
        if not nome:
            emissor = re.split(r"\s+(?:S\.?\s?/?A\b|-)", p["emissor"].strip(), maxsplit=1)[0].title().replace("Itau", "Itaú")
            nome = f"{p['tipo']} {emissor}" if emissor else re.sub(r"\s*\(.*\)$", "", p["nome"])
        g = grupos.setdefault((nome, p["instituicao"]), {"nome": nome, "instituicao": p["instituicao"], "valor": 0.0, "papeis": 0})
        g["valor"] += p.get("valor", p.get("saldo")) or 0
        g["papeis"] += 1
    linhas = sorted((g for g in grupos.values() if g["valor"] > 0), key=lambda g: -g["valor"])
    base = max(meta, sum(g["valor"] for g in linhas)) or 1
    return [dict(g, pct=g["valor"] / base) for g in linhas]


def montar(raw, cfg, hoje=None, cotacoes=None, precos=None):
    """cotacoes: {ticker: {preco, anterior, hora}} substitui o preço de fechamento da Pluggy.
    precos: {ticker: preço médio} do livro automático (custos.py), no lugar de carteira.json."""
    hoje = hoje or date.today()
    cotacoes = cotacoes or {}
    raw = copy.deepcopy(raw)
    avisos, pm = [], precos_medios(cfg)
    for tk, medio in (precos or {}).items():
        for chave in [k for k in pm if k[0] == tk] + [(tk, "")]:
            pm[chave] = medio
    aplicar_negociacoes(raw)
    aplicar_pendentes(raw, cfg, pm, avisos)
    aplicar_manuais(raw, cfg)
    aplicar_teto_reserva(raw, cfg)
    notas = cfg.get("notas_auvp", {})

    rv, rf, contas, lancamentos = [], [], [], []
    por_classe, por_indexador = defaultdict(float), defaultdict(float)
    for item in raw["items"]:
        inst = item["institution"]
        for inv in item["investments"]:
            if not ativo(inv):
                continue
            saldo, cls, idx = num(inv.get("balance")) or 0, classe(inv, cfg), indexador(inv, cfg)
            bolsa = inv.get("type") in ("EQUITY", "ETF") and ticker(inv)
            cotacao = cotacoes.get(ticker(inv)) if bolsa else None
            if cotacao and num(inv.get("quantity")):
                saldo = round(num(inv["quantity"]) * cotacao["preco"], 2)
            por_classe[cls] += saldo
            if idx:
                por_indexador[idx] += saldo
            nome = inv.get("name") or ""
            if cls.endswith("(classificar)"):
                avisos.append(f"{ticker(inv) or nome} ainda não tem classe definida em carteira.json.")
            if bolsa:
                qtd = num(inv.get("quantity")) or 0
                preco = cotacao["preco"] if cotacao else num(inv.get("value")) or (saldo / qtd if qtd else 0)
                anterior = cotacao.get("anterior") if cotacao else None
                medio = pm.get((ticker(inv), inst)) or pm.get((ticker(inv), ""))
                custo = round(medio * qtd, 2) if medio and qtd else num(inv.get("amountOriginal"))
                rv.append({"ticker": ticker(inv), "nome": nome, "obs": inv.get("_obs", ""), "classe": cls,
                           "instituicao": inst, "quantidade": qtd, "preco": preco, "valor": saldo,
                           "preco_medio": custo / qtd if custo and qtd else None, "custo": custo,
                           "lucro": saldo - custo if custo else None,
                           "rentab": saldo / custo - 1 if custo else None,
                           "indexador": idx, "nota": notas.get(ticker(inv)),
                           "ao_vivo": bool(cotacao), "var_dia": preco / anterior - 1 if anterior else None,
                           "ganho_dia": qtd * (preco - anterior) if anterior else None})
            else:
                aplicado, vence, r12 = num(inv.get("amountOriginal")), dia(inv.get("dueDate")), \
                    num(inv.get("lastTwelveMonthsRate"))
                rf.append({"nome": nome, "obs": inv.get("_obs", ""), "tipo": inv.get("subtype") or inv.get("type"),
                           "classe": cls, "instituicao": inst, "emissor": inv.get("issuer") or "",
                           "taxa": taxa(inv), "aplicacao": dia(inv.get("purchaseDate")), "vencimento": vence,
                           "dias": (vence - hoje).days if vence else None, "aplicado": aplicado, "saldo": saldo,
                           "liquido": num(inv.get("amountWithdrawal")),
                           "rendimento": saldo - aplicado if aplicado else None,
                           "rentab_12m": r12 / 100 if r12 is not None else None, "indexador": idx})
        for conta in item["accounts"]:
            credito = conta.get("creditData") or {}
            contas.append({"instituicao": inst, "nome": conta.get("name"),
                           "tipo": TIPO_CONTA.get(conta.get("subtype"), conta.get("subtype") or conta.get("type")),
                           "banco": conta.get("type") == "BANK", "saldo": num(conta.get("balance")) or 0,
                           "limite": num(credito.get("creditLimit"))})
            for t in conta.get("transactions", []):
                valor = num(t.get("amount")) or 0
                if conta.get("type") == "CREDIT" and valor > 0:
                    valor = -valor  # a Pluggy traz compra no cartão como positiva
                lancamentos.append({"data": dia(t.get("date")), "instituicao": inst, "conta": conta.get("name"),
                                    "cartao": conta.get("type") == "CREDIT",
                                    "descricao": t.get("description") or "",
                                    "categoria": t.get("category") or "(sem categoria)", "valor": valor})

    rv.sort(key=lambda p: -p["valor"])
    rf.sort(key=lambda p: -p["saldo"])
    total_rv, total_rf = sum(p["valor"] for p in rv), sum(p["saldo"] for p in rf)
    for p in rv:
        p["pct"] = p["valor"] / total_rv if total_rv else 0
    for p in rf:
        p["pct"] = p["saldo"] / total_rf if total_rf else 0
    cotadas = [p for p in rv if p["ao_vivo"]]
    ganho_dia = sum(p["ganho_dia"] or 0 for p in cotadas)
    custo_rv = sum(p["custo"] or 0 for p in rv)
    com_custo = sum(p["valor"] for p in rv if p["custo"])

    reserva = por_classe.pop(RESERVA, 0)
    diagrama = sum(por_classe.values())
    meta_reserva = cfg["reserva"]["meta"]
    saldo_contas = sum(c["saldo"] for c in contas if c["banco"])
    classes = metas(por_classe, cfg["metas"], diagrama)

    # Gastos: saídas por categoria nos últimos 12 meses
    internas = set(cfg["categorias_internas"])
    lancamentos = [l for l in lancamentos if l["data"]]
    lancamentos.sort(key=lambda l: l["data"], reverse=True)
    saidas = defaultdict(lambda: defaultdict(float))
    passados = [l for l in lancamentos if l["data"] <= hoje]  # agendados ficam fora dos totais mensais
    for l in passados:
        if l["valor"] < 0:
            saidas[l["data"].strftime("%Y-%m")][l["categoria"]] -= l["valor"]
    meses = sorted(saidas)[-12:]
    categorias = sorted({c for m in meses for c in saidas[m]})
    linhas = [{"nome": c, "interna": c in internas, "valores": [saidas[m].get(c, 0) for m in meses]}
              for c in categorias]
    for linha in linhas:
        linha["total"] = sum(linha["valores"])
    linhas.sort(key=lambda l: (l["interna"], -l["total"]))
    consumo = [sum(l["valores"][i] for l in linhas if not l["interna"]) for i in range(len(meses))]
    topo = [{"mes": m, "categorias": sorted(((c, v) for c, v in saidas[m].items() if c not in internas),
                                             key=lambda par: -par[1])[:7]} for m in meses[-2:]]
    recentes = [l for l in lancamentos if (hoje - l["data"]).days <= 62]

    # Aplicações, resgates e proventos pelas transações das contas (cartão fica de fora)
    fluxo = defaultdict(lambda: {"proventos": 0.0, "aplicacoes": 0.0, "resgates": 0.0})
    for l in passados:
        if l["cartao"] or l["categoria"] not in APLICACAO | {PROVENTOS}:
            continue
        mes = fluxo[l["data"].strftime("%Y-%m")]
        if l["valor"] < 0:
            mes["aplicacoes"] -= l["valor"]  # inclui a liquidação de compras na corretora
        elif l["categoria"] == PROVENTOS:
            mes["proventos"] += l["valor"]
        else:
            mes["resgates"] += l["valor"]
    meses_fluxo = sorted(fluxo)[-12:]

    composicao = [{"nome": c["nome"], "valor": c["valor"]} for c in classes if c["valor"] > 0]
    composicao += [{"nome": RESERVA, "valor": reserva}, {"nome": CONTAS, "valor": saldo_contas}]
    por_instituicao = defaultdict(lambda: defaultdict(float))
    for p in rv:
        por_instituicao[p["instituicao"]][p["classe"]] += p["valor"]
    for p in rf:
        por_instituicao[p["instituicao"]][p["classe"]] += p["saldo"]
    instituicoes = sorted(({"nome": nome, "total": sum(partes.values()), "partes": dict(partes)}
                           for nome, partes in por_instituicao.items()), key=lambda i: -i["total"])
    por_ano, por_emissor = defaultdict(lambda: {"reserva": 0.0, "diagrama": 0.0}), defaultdict(float)
    for p in rf:
        if p["vencimento"]:
            por_ano[p["vencimento"].year]["reserva" if p["classe"] == RESERVA else "diagrama"] += p["saldo"]
        if p["tipo"] in COBERTOS_FGC and p["emissor"]:
            por_emissor[p["emissor"]] += p["saldo"]
    vencimentos = [{"ano": ano, **por_ano[ano]} for ano in sorted(por_ano)]
    emissores = sorted(({"nome": nome, "valor": valor, "pct": valor / LIMITE_FGC}
                        for nome, valor in por_emissor.items()), key=lambda e: -e["valor"])
    proximos = sorted((p for p in rf if p["dias"] is not None and 0 <= p["dias"] <= 365), key=lambda p: p["dias"])

    return {
        "atualizado_em": dia(raw.get("fetchedAt")) and datetime.fromisoformat(raw["fetchedAt"]),
        "avisos": avisos,
        "investido": diagrama + reserva,
        "diagrama": diagrama,
        "patrimonio": diagrama + reserva + saldo_contas,
        "saldo_contas": saldo_contas,
        "reserva": {"valor": reserva, "meta": meta_reserva, "pct": reserva / meta_reserva if meta_reserva else 0,
                    "falta": max(meta_reserva - reserva, 0), "regras": cfg["reserva"]["regras"],
                    "onde": onde_reserva(rv, rf, meta_reserva)},
        "classes": classes,
        "indexadores": metas(por_indexador, cfg["rf_indexadores"], sum(por_indexador.values())),
        "composicao": composicao,
        "instituicoes": instituicoes,
        "rv": rv,
        "rv_total": {"valor": total_rv, "custo": custo_rv, "lucro": com_custo - custo_rv,
                     "rentab": com_custo / custo_rv - 1 if custo_rv else None,
                     "ganho_dia": ganho_dia, "var_dia": ganho_dia / (total_rv - ganho_dia) if cotadas and total_rv != ganho_dia else None},
        "cotado_em": max((datetime.fromisoformat(cotacoes[p["ticker"]]["hora"]) for p in cotadas), default=None),
        "sem_cotacao": sorted({p["ticker"] for p in rv if not p["ao_vivo"]}) if cotadas else [],
        "rf": rf,
        "rf_total": {"aplicado": sum(p["aplicado"] or 0 for p in rf), "saldo": total_rf,
                     "rendimento": sum(p["rendimento"] or 0 for p in rf)},
        "vencimentos": vencimentos,
        "proximos_vencimentos": proximos,
        "emissores": emissores,
        "limite_fgc": LIMITE_FGC,
        "contas": contas,
        "gastos": {"meses": meses, "linhas": linhas, "consumo": consumo,
                   "total": [sum(l["valores"][i] for l in linhas) for i in range(len(meses))]},
        "gastos_topo": topo,
        "fluxo": {"meses": meses_fluxo, **{k: [fluxo[m][k] for m in meses_fluxo]
                                           for k in ("proventos", "aplicacoes", "resgates")}},
        "lancamentos": recentes,
        "notas_data": dia(cfg.get("notas_auvp_data")),
    }


def ponto_historico(painel):
    """Resumo do dia para o gráfico de evolução do patrimônio."""
    return {"data": painel["atualizado_em"].date().isoformat(), "patrimonio": round(painel["patrimonio"], 2),
            "investido": round(painel["investido"], 2), "reserva": round(painel["reserva"]["valor"], 2),
            "contas": round(painel["saldo_contas"], 2),
            "classes": {c["nome"]: round(c["valor"], 2) for c in painel["classes"] if c["valor"]}}
